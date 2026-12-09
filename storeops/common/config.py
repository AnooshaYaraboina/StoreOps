"""Central configuration. Every value can be overridden with an environment variable,
so the same code runs locally (one launcher, SQLite) and in Docker Compose (Postgres, Qdrant)."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.getenv("STOREOPS_DATA_DIR", ROOT / "var"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DOCS_DIR = Path(__file__).resolve().parents[1] / "data" / "docs"

HOST = os.getenv("STOREOPS_BIND_HOST", "127.0.0.1")

AGENT_PORTS = {
    "command": 8110,
    "knowledge": 8111,
    "support": 8112,
    "inventory": 8113,
    "insights": 8114,
    "marketing": 8115,
}
MCP_PORTS = {
    "orders": 8201,
    "inventory": 8202,
    "analytics": 8203,
    "reviews": 8204,
    "catalog": 8205,
    "notify": 8206,
}
GATEWAY_PORT = int(os.getenv("GATEWAY_PORT", "8000"))


def agent_url(name: str) -> str:
    return os.getenv(f"AGENT_{name.upper()}_URL", f"http://127.0.0.1:{AGENT_PORTS[name]}")


def mcp_url(name: str) -> str:
    return os.getenv(f"MCP_{name.upper()}_URL", f"http://127.0.0.1:{MCP_PORTS[name]}/mcp")


GATEWAY_URL = os.getenv("GATEWAY_URL", f"http://127.0.0.1:{GATEWAY_PORT}")


def database_url(owner: str) -> str:
    """Each service owns its own database (Golden Rule 3). Never shared."""
    return os.getenv(f"DATABASE_URL_{owner.upper()}", f"sqlite:///{DATA_DIR / (owner + '.db')}")


# --- secrets (dev defaults; override in production) ---------------------------------
SERVICE_TOKEN_SECRET = os.getenv("SERVICE_TOKEN_SECRET", "dev-service-secret-change-me-0123456789")
USER_TOKEN_SECRET = os.getenv("USER_TOKEN_SECRET", "dev-user-secret-change-me-0123456789abc")
APPROVAL_TOKEN_SECRET = os.getenv("APPROVAL_TOKEN_SECRET", "dev-approval-secret-change-me-012345678")

# --- LLM -------------------------------------------------------------------------------
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "auto")  # auto | anthropic | mock
LLM_MODEL = os.getenv("LLM_MODEL", "claude-opus-5-5")
LLM_EFFORT = os.getenv("LLM_EFFORT", "low")

# --- limits (Golden Rule 5) --------------------------------------------------------------
REQUEST_TIMEOUT_S = float(os.getenv("REQUEST_TIMEOUT_S", "45"))
A2A_TIMEOUT_S = float(os.getenv("A2A_TIMEOUT_S", "40"))
MCP_TIMEOUT_S = float(os.getenv("MCP_TIMEOUT_S", "10"))
MAX_STEPS = int(os.getenv("MAX_STEPS", "25"))
MAX_COST_USD = float(os.getenv("MAX_COST_USD", "0.50"))

# --- RAG -------------------------------------------------------------------------------
QDRANT_URL = os.getenv("QDRANT_URL", "")  # empty -> in-memory vector index

OTLP_ENDPOINT = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")  # e.g. http://jaeger:4318
STOCK_CHECK_INTERVAL_MIN = float(os.getenv("STOCK_CHECK_INTERVAL_MIN", "0"))  # 0 = disabled
