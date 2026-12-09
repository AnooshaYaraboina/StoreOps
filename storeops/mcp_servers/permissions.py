"""Least-privilege permissions matrix. Enforced inside every MCP server, not just in prompts.

`gateway` is the dashboard backend: read-only everywhere so staff can browse data.
`command` and `knowledge` have no MCP access at all - Command only orchestrates, Knowledge owns
its own vector index.
"""

MATRIX: dict[str, dict[str, set[str]]] = {
    "orders": {"read": {"support", "gateway"}, "write": {"support"}},
    "inventory": {"read": {"inventory", "insights", "gateway"}, "write": {"inventory"}},
    "analytics": {"read": {"insights", "gateway"}, "write": set()},
    "reviews": {"read": {"marketing", "insights", "gateway"}, "write": set()},
    "catalog": {"read": {"marketing", "inventory", "support", "insights", "gateway"}, "write": {"marketing"}},
    "notify": {"read": {"gateway"}, "write": {"support", "marketing", "inventory"}},
}

# Which callers may send A2A tasks to which agent.
A2A_CALLERS: dict[str, set[str]] = {
    "command": {"gateway"},
    "knowledge": {"command", "support", "marketing", "gateway"},
    "support": {"command", "gateway"},
    "inventory": {"command", "gateway"},
    "insights": {"command", "gateway"},
    "marketing": {"command", "gateway"},
}


def allowed(server: str, caller: str, access: str) -> bool:
    return caller in MATRIX.get(server, {}).get(access, set())


def as_table() -> list[dict]:
    callers = ["command", "knowledge", "support", "inventory", "insights", "marketing", "gateway"]
    rows = []
    for server, acc in MATRIX.items():
        rows.append(
            {
                "server": server,
                **{c: ("RW" if c in acc["write"] and c in acc["read"] else "W" if c in acc["write"] else "R" if c in acc["read"] else "-") for c in callers},
            }
        )
    return rows
