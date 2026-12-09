"""Local dev launcher: seeds data, then starts the gateway, 6 MCP servers and 6 agents.

    uv run python -m storeops.run_all            # start everything
    uv run python -m storeops.run_all --reseed   # wipe and regenerate demo data first

(Docker Compose runs the same modules as separate containers.)
"""
from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time

import httpx

from storeops.common import config

SERVICES = (
    [("gateway", ["-m", "storeops.gateway.app"], f"{config.GATEWAY_URL}/health")]
    + [(f"mcp-{n}", ["-m", "storeops.mcp_servers.run", n], f"http://127.0.0.1:{p}/health") for n, p in config.MCP_PORTS.items()]
    + [(a, ["-m", f"storeops.agents.{a}"], f"http://127.0.0.1:{p}/health") for a, p in config.AGENT_PORTS.items()]
)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reseed", action="store_true")
    args = ap.parse_args()
    from storeops.data.seed import seed_all

    if args.reseed:
        for f in config.DATA_DIR.glob("*.db"):
            f.unlink()
    seed_all(force=False)

    logs = config.DATA_DIR / "logs"
    logs.mkdir(exist_ok=True)
    procs = []
    for name, argv, _ in SERVICES:
        env = {**os.environ, "STOREOPS_SERVICE": name}
        out = open(logs / f"{name}.log", "w")
        procs.append((name, subprocess.Popen([sys.executable, *argv], env=env, stdout=out, stderr=subprocess.STDOUT)))

    def stop(*_):
        for _, p in procs:
            p.terminate()
        for _, p in procs:
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
        sys.exit(0)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    deadline = time.time() + 40
    pending = {n: url for n, _, url in SERVICES}
    while pending and time.time() < deadline:
        for n, url in list(pending.items()):
            try:
                if httpx.get(url, timeout=1).status_code == 200:
                    pending.pop(n)
            except httpx.HTTPError:
                pass
        time.sleep(0.5)
    from storeops.common.llm import provider

    print(f"StoreOps running - gateway {config.GATEWAY_URL}  (LLM provider: {provider()})")
    if pending:
        print("WARNING: not healthy:", ", ".join(pending), f"- see {logs}")
    else:
        print("All 13 services healthy. Logs in", logs, "- Ctrl-C to stop.")
    while True:
        for n, p in procs:
            if p.poll() is not None:
                print(f"{n} exited with code {p.returncode}; see {logs / (n + '.log')}")
                stop()
        time.sleep(1)


if __name__ == "__main__":
    main()
