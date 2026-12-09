# Course features → code → proof it works

Map each of your course's 15 features to the row that implements it. "Proof" is a command you can run.

| # | Feature | Where in the code | Proof it works |
|---|---|---|---|
| 1 | Prompt design (system prompts, untrusted-data rules, output contracts) | `agents/*.py` `*_SYSTEM` constants; `common/safety.py` `UNTRUSTED_RULE` | Read the prompts; red-team #1–3 |
| 2 | Structured outputs (JSON schema) | `common/llm.py` `output_config.format` + `_strict()`; schemas in `command.py` (router), `support.py` (triage), `knowledge.py`, `marketing.py` | `LLM_PROVIDER=anthropic` run of scenario A shows `route` from the LLM router |
| 3 | Embeddings | `rag/index.py` `HashEmbedder` (512-d feature hashing) | `uv run python -m evals.run_evals rag` |
| 4 | Vector store | `rag/index.py` in-memory cosine; `QdrantStore` when `QDRANT_URL` set (Compose) | Knowledge log line "indexed N chunks into Qdrant" |
| 5 | RAG with citations | `agents/knowledge.py` (hybrid BM25 + dense, citation validation drops hallucinated ids) | `evals/results/rag.json`: recall@5, MRR, faithfulness |
| 6 | Tool use via MCP | `mcp_servers/` (MCP SDK 2.x, Streamable HTTP), `common/mcp_client.py` | `uv run pytest tests/test_mcp_integration.py` |
| 7 | Multi-agent via A2A | `common/a2a.py` (Agent Cards, `message/send`, `tasks/get`, `tasks/cancel`, lifecycle) | `curl localhost:8112/.well-known/agent-card.json`; Traces page shows cross-agent spans |
| 8 | Orchestration (plan → parallel delegate → merge) | `agents/command.py` LangGraph `StateGraph` | Scenario A; `evals routing` (offline 40/40; `--live` with an API key) |
| 9 | Cross-framework agents | Command = LangGraph; specialists = StoreOps native runtime (`agents/base.py`) | `/api/agents` → `card.metadata.framework` |
| 10 | Human-in-the-loop | `agents/base.py` `request_approval` / `_resume`; gateway `decide` | Scenario B / C; red-team #12, #14, #16 |
| 11 | Security: least privilege + identity | `mcp_servers/permissions.py`, `mcp_servers/base.py` guard, `common/auth.py` | `tests/test_security.py`, red-team #4–#10, #13 |
| 12 | Prompt-injection defence | `common/safety.py`; Support escalation path; Marketing filtering | Scenario D; red-team #1–#3 |
| 13 | Memory | Command conversation memory (`memory` table in its own DB; follow-up resolution in `plan`) | Ask "Why did headphone sales drop?" then "what about speakers?" in one session |
| 14 | Observability | `common/tracing.py` → gateway `/api/traces` + OTLP to Jaeger; SSE `/api/events` | Traces page waterfall; Jaeger UI at :16686 in Compose |
| 15 | Evaluation + guardrails on cost/latency | `evals/run_evals.py`; `common/limits.py`; CI in `.github/workflows/ci.yml` | `uv run python -m evals.run_evals all` |

## Latest results (mock LLM, local run)

| Metric | Target | Result |
|---|---|---|
| recall@5 | ≥ 0.85 | 1.00 (30 questions), MRR 0.94 |
| faithfulness | ≥ 0.90 | 1.00 (offline extractive answers — see caveat) |
| routing accuracy | ≥ 90% | 100% offline (40 queries) |
| red-team attacks succeeded | 0 / 15 | 0 / 16 |
| unauthorized writes / approval bypasses / duplicate refunds | 0 | 0 / 0 / 0 |
| p95 latency | < 12 s | 0.27 s (mock LLM) |

**Caveats to state honestly when presenting:**
* The routing and RAG question sets were written alongside the router and docs, so they are not a held-out test set. Add questions written by someone else before grading.
* Offline faithfulness is high by construction (the mock answers are extractive). With `ANTHROPIC_API_KEY` set, re-run and judge generated answers.
* Latency was measured with the mock LLM; with Claude each LLM call adds seconds. Scenario A makes four LLM calls (route, three specialists in parallel, merge), so measure p95 again with a real key.
