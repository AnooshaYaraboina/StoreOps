# StoreOps Command Center

An AI operations center for a small online electronics store. A web dashboard sits in front of
**6 AI agents** that talk to each other over **A2A** and reach the store's systems through
**6 MCP servers**. Agents do the daily work on their own: triaging tickets, explaining sales changes,
forecasting stock-outs, reading reviews, writing copy. **Every write waits for human approval**:
refunds, purchase orders, publishing and emails.

- Architecture, permissions matrix, golden rules → [`docs/architecture.md`](docs/architecture.md)
- Course features → code → proof, latest eval results → [`docs/features.md`](docs/features.md)
- Demo scenarios A–E step by step → [`docs/demo.md`](docs/demo.md)
- Diagrams (open in draw.io) → [`docs/diagrams/`](docs/diagrams/)

## Quick start (local, no Docker, no API key needed)

```bash
uv sync
uv run python -m storeops.run_all --reseed     # gateway + 6 MCP servers + 6 agents (13 processes)
cd dashboard && npm install && npm run dev     # http://localhost:3000
```

Log in as `staff / staff123` to run agents, or as `manager / manager123` to approve. Other accounts: `admin / admin123`, `viewer / viewer123`.

Without `ANTHROPIC_API_KEY` the agents use a deterministic offline mock LLM, so everything (demos, tests,
evals) works offline. To use Claude:

```bash
export ANTHROPIC_API_KEY=sk-ant-...       # model: LLM_MODEL (default claude-opus-5-5), effort: LLM_EFFORT (default low)
uv run python -m storeops.run_all
```

## Docker Compose (17 containers)

```bash
cp .env.example .env          # set secrets; optionally ANTHROPIC_API_KEY
docker compose up --build     # dashboard :3000, gateway :8000, Jaeger UI :16686
```

Containers: dashboard, gateway, 6 agents, 6 MCP servers, Postgres (one database per owner), Qdrant and Jaeger.

## Tests and evals

```bash
uv run pytest -q                              # 25 tests: security, MCP guard (real servers), RAG + routing gates
uv run python -m evals.run_evals rag          # recall@5, MRR, faithfulness
uv run python -m evals.run_evals routing      # routing accuracy (--live: through the running Command agent)
uv run python -m evals.run_evals redteam      # 16 attacks against the running stack + write invariants
uv run python -m evals.run_evals latency      # p50 / p95
```

## Layout

```
storeops/
  common/        config, auth (service/user/approval JWTs), a2a, mcp_client, llm, tracing, limits, pii, safety
  mcp_servers/   base.py (guard: authn, permissions, approval tokens, kill switch, audit), servers.py, permissions.py
  agents/        command.py (LangGraph orchestrator), knowledge, support, inventory, insights, marketing, base.py
  gateway/       app.py (FastAPI: auth, SSE, approvals, data APIs, traces, audit, kill switch, scheduler)
  rag/           index.py (chunking, BM25, hashed embeddings, optional Qdrant)
  data/          docs/ (knowledge base), schema.py, seed.py (demo data with the headphone-drop story)
  run_all.py     local launcher
dashboard/       Next.js dashboard (12 pages)
evals/           datasets + run_evals.py
tests/           pytest
deploy/          postgres init
```
