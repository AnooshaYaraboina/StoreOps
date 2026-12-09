# StoreOps Command Center — Architecture

## 1. Shape of the system

```
 Browser ─► Next.js dashboard (12 pages, :3000)
              │  REST + SSE (user JWT)
              ▼
        FastAPI gateway (:8000)  ── auth · SSE · Approvals center · read-only data APIs · traces · kill switch · scheduler
              │  A2A (JSON-RPC, service JWT + forwarded user JWT + trace id + budget headers)
              ▼
        Command agent (:8110, LangGraph)  plan → delegate (parallel, retry once) → merge
              │  A2A
   ┌──────────┼───────────┬────────────┬─────────────┐
   ▼          ▼           ▼            ▼             ▼
 Knowledge  Support    Inventory    Insights     Marketing        (:8111-8115, StoreOps native runtime)
 (RAG)       │  ▲ A2A to Knowledge   │            │  ▲ A2A to Knowledge
             │  MCP (Streamable HTTP, service JWT, approval token for writes)
             ▼
   orders  inventory  analytics  reviews  catalog  notify          (:8201-8206, MCP SDK 2.x MCPServer)
     │        │          │          │        │       │
   own DB   own DB     own DB     own DB   own DB  own DB          (SQLite locally / one Postgres DB each in Docker)
```

**MCP vs A2A.** MCP is how an agent *uses tools and data* (fast, deterministic: `get_order`,
`list_low_stock`). A2A is how an agent *asks another agent* for work that needs reasoning, with a task
lifecycle `submitted → working → input-required → completed | failed | canceled | rejected`.
Something is an agent (not a tool) when it reasons, would be owned by a different team, needs
different permissions, or is reused by several agents — e.g. Knowledge is called by Command,
Support and Marketing.

## 2. Agents (`storeops/agents/`)

| Agent | Port | Framework | Does | MCP access |
|---|---|---|---|---|
| Command | 8110 | **LangGraph** `StateGraph` | Discovers specialists via Agent Cards, plans (LLM router with schema, keyword fallback), delegates in parallel, retries once, merges. Conversation memory in its own DB. | none |
| Knowledge | 8111 | native | Hybrid BM25 + vector retrieval over `storeops/data/docs`, answers with validated citations | none (own index; Qdrant in Docker) |
| Support | 8112 | native | Triage → order facts → asks Knowledge (A2A) → code decides eligibility → drafts reply → proposes refund + email + ticket update | orders R/W, catalog R, notify W |
| Inventory | 8113 | native | Stock status; forecasts stock-outs; drafts POs + supplier emails | inventory R/W, catalog R, notify W |
| Insights | 8114 | native | Period comparison, spend analysis, guarded ad-hoc SQL | analytics R, inventory R, reviews R, catalog R |
| Marketing | 8115 | native | Review themes (injection-aware), product copy, campaign emails | reviews R, catalog R/W, notify W |

Both frameworks speak the same A2A JSON-RPC (`storeops/common/a2a.py`), which is what makes the
cross-framework requirement real: Command never imports specialist code, it only reads their cards
and sends `message/send`.

## 3. MCP servers (`storeops/mcp_servers/servers.py`)

Every tool is registered with `@server.read` or `@server.write`. The guard in
`storeops/mcp_servers/base.py` runs **inside the server** on every call:

1. authenticate the caller from its signed service token (`Authorization: Bearer`), never from arguments;
2. check the permissions matrix (`permissions.py`);
3. writes only: kill switch (fail closed if the gateway is unreachable) → verify the approval token is
   bound to this exact `(server, tool, args)` hash → burn its `jti` in the server's own DB (replay-proof);
4. audit row + trace span.

| Server | READ tools | WRITE tools (need approval token) |
|---|---|---|
| orders | get_order, list_orders, list_tickets, get_ticket, list_refunds | issue_refund (one per order, ≤ order value), update_ticket |
| inventory | list_stock, get_stock, list_low_stock, forecast_stockouts, list_purchase_orders | create_purchase_order (supplier must match) |
| analytics | describe_schema, compare_periods, marketing_spend, daily_trend, run_query (SELECT-only, table allow-list, read-only txn, auto LIMIT) | — |
| reviews | list_reviews, review_stats | — |
| catalog | list_products, get_product | publish_description |
| notify | list_outbox | send_email |

### Permissions matrix (enforced by the servers)

| server \ caller | command | knowledge | support | inventory | insights | marketing | gateway |
|---|---|---|---|---|---|---|---|
| orders | – | – | **RW** | – | – | – | R |
| inventory | – | – | – | **RW** | R | – | R |
| analytics | – | – | – | – | R | – | R |
| reviews | – | – | – | – | R | R | R |
| catalog | – | – | R | R | R | **RW** | R |
| notify | – | – | W | W | – | W | R |

A2A callers: Command ← gateway; Knowledge ← command, support, marketing, gateway; each specialist ← command, gateway.

## 4. Golden rules → where they are enforced

| Rule | Enforcement |
|---|---|
| 1. Identity from tokens, never the model | `common/auth.py` (service / user / approval JWTs). No tool takes a `user_id` or `role`. Gateway resolves the user from the JWT, forwards it as `x-user-token`; MCP audit logs record it. |
| 2. Every write waits for a human | Agents can only call `ctx.request_approval(...)` (`agents/base.py`) → task parks as `input-required`. Gateway `/api/approvals/{id}/decide` (manager/admin, four-eyes, atomic claim) mints one approval token per action and resumes the task. MCP write guard rejects anything without a matching, unused token. |
| 3. Each agent owns its data | `config.database_url(owner)`: 13 separate databases (6 MCP, 6 agent task stores, gateway). `deploy/postgres-init.sql` creates one Postgres DB per owner. |
| 4. Outside text is data | `common/safety.py`: `wrap_untrusted()` (escaped `<untrusted>` blocks) + `detect_injection()`. Support escalates suspicious tickets instead of refunding; Marketing drops flagged reviews and reports them. Real guarantee = permissions + approvals. |
| 5. Traced and limited | `common/tracing.py` (one trace id via `x-trace-id` across every hop, spans → gateway + optional OTLP/Jaeger), `common/limits.py` (deadline, step limit, $ budget, propagated and only ever shrinking across A2A hops), MCP/A2A/LLM timeouts in `config.py`. |

## 5. Approval flow (scenario B)

```
staff ──► gateway /api/tickets/T-1001/process ──► Command ──► Support
                                                  Support ──MCP──► orders.get_ticket / get_order
                                                  Support ──A2A──► Knowledge ("refund policy for defective item, 9 days")
                                                  Support ──HTTP─► gateway /internal/approvals  (actions: issue_refund, send_email, update_ticket)
                                                  Support task = input-required
manager ─► gateway /api/approvals/AP-…/decide {approve}
            gateway: role check · four-eyes · UPDATE … WHERE status='pending' (atomic claim)
            gateway mints 3 approval tokens (bound to each action's args hash)
            gateway ──A2A message/send(taskId, approval data)──► Support (only caller allowed to resume)
            Support ──MCP + x-approval-token──► orders.issue_refund → notify.send_email → orders.update_ticket
            (stops at the first failure: never emails a refund that did not happen)
```

## 6. Running modes

* **Local** (`uv run python -m storeops.run_all`): 13 processes, SQLite files in `var/`, in-memory vectors, in-process event bus.
* **Docker Compose** (`docker compose up --build`): 17 containers — dashboard, gateway, 6 agents, 6 MCP servers,
  Postgres (one DB per owner), Qdrant (Knowledge vectors), Jaeger (OTLP traces at :16686).
* **LLM**: `LLM_PROVIDER=auto` uses Claude (`claude-opus-5-5`, structured outputs, server-side refusal fallback) when
  `ANTHROPIC_API_KEY` is set, otherwise a deterministic offline mock so every demo, test and eval runs without a key.

## 7. Known gaps / honest limits

* The spec lists Redis; it is **not used** — the SSE bus is in-process in the gateway and Command's memory lives in its own DB. Add Redis pub/sub if you run more than one gateway replica.
* Docker Compose and the Postgres path have been written but **not executed** on the build machine (no Docker there). SQL is portable except the mock analytics SQL generator, which emits SQLite `date('now', …)`.
* The embedder is a dependency-free feature-hashing model (works offline). For production quality swap `HashEmbedder` for a real embedding model; the eval harness will show the difference.
* Refunds above $500 needing a second approver is stated in policy but not enforced in code.
