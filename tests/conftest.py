"""Test isolation: a temp data dir and test ports, set BEFORE storeops modules are imported."""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="storeops-test-")
os.environ["STOREOPS_DATA_DIR"] = _tmp
os.environ["LLM_PROVIDER"] = "mock"
os.environ["GATEWAY_URL"] = "http://127.0.0.1:1"  # unreachable on purpose
os.environ["MCP_ORDERS_URL"] = "http://127.0.0.1:18201/mcp"
os.environ["MCP_NOTIFY_URL"] = "http://127.0.0.1:18206/mcp"
