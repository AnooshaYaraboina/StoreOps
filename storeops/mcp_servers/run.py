"""Run one MCP server:  python -m storeops.mcp_servers.run <orders|inventory|analytics|reviews|catalog|notify>"""
import logging
import sys

import uvicorn

from storeops.common import config
from storeops.mcp_servers.servers import BUILDERS


def main(name: str) -> None:
    logging.basicConfig(level=logging.WARNING)
    from storeops.data import seed

    getattr(seed, f"seed_{name}")(False)  # each server seeds only its own database, if empty
    server = BUILDERS[name]()
    uvicorn.run(server.app(), host=config.HOST, port=config.MCP_PORTS[name], log_level="warning")


if __name__ == "__main__":
    main(sys.argv[1])
