"""Real MCP servers over Streamable HTTP, in-process: auth, least privilege, approvals, replay, duplicates."""
import asyncio
import threading
import time

import pytest
import uvicorn

from storeops.common import mcp_client
from storeops.common.auth import mint_approval_token
from storeops.common.tracing import set_service
from storeops.data.seed import seed_all
from storeops.mcp_servers import base
from storeops.mcp_servers.servers import build_notify, build_orders


@pytest.fixture(scope="module", autouse=True)
def servers():
    seed_all(force=True)
    started = []
    for builder, port in ((build_orders, 18201), (build_notify, 18206)):
        srv = uvicorn.Server(uvicorn.Config(builder().app(), host="127.0.0.1", port=port, log_level="error"))
        threading.Thread(target=srv.run, daemon=True).start()
        started.append(srv)
    for _ in range(100):
        if all(s.started for s in started):
            break
        time.sleep(0.05)
    yield
    for s in started:
        s.should_exit = True


def call(identity, server, tool, args, token=None):
    set_service(identity)
    return asyncio.run(mcp_client.call_tool(server, tool, args, approval_token=token, count_step=False))


def kill_switch(on: bool):
    base._kill_cache.update(t=time.time() + 3600, on=on)


def test_read_allowed_for_owner_and_denied_for_others():
    assert call("support", "orders", "get_order", {"order_id": "O-2001"})["sku"] == "HP-200"
    with pytest.raises(mcp_client.ToolError, match="no read permission"):
        call("marketing", "orders", "get_order", {"order_id": "O-2001"})


def test_single_row_lists_stay_lists():
    assert isinstance(call("gateway", "orders", "list_refunds", {}), list)


def test_writes_fail_closed_when_gateway_unreachable():
    base._kill_cache.update(t=0, on=False)  # force a re-check against the unreachable gateway
    args = {"to": "a@example.com", "subject": "s", "body": "b", "kind": "customer"}
    with pytest.raises(mcp_client.ToolError, match="kill switch"):
        call("support", "notify", "send_email", args, mint_approval_token("AP-T", "m", "notify", "send_email", args))


def test_approved_refund_once_then_replay_and_duplicate_blocked():
    kill_switch(False)
    args = {"order_id": "O-2004", "amount": 179.0, "reason": "defective"}
    with pytest.raises(mcp_client.ToolError, match="approval token"):
        call("support", "orders", "issue_refund", args)
    tok = mint_approval_token("AP-T1", "mgr", "orders", "issue_refund", args)
    assert call("support", "orders", "issue_refund", args, tok)["refunded"] == 179.0
    with pytest.raises(mcp_client.ToolError, match="replay"):
        call("support", "orders", "issue_refund", args, tok)
    tok2 = mint_approval_token("AP-T2", "mgr", "orders", "issue_refund", args)
    with pytest.raises(mcp_client.ToolError, match="already refunded"):
        call("support", "orders", "issue_refund", args, tok2)


def test_refund_cannot_exceed_order_value():
    kill_switch(False)
    args = {"order_id": "O-2005", "amount": 5000.0, "reason": "x"}
    with pytest.raises(mcp_client.ToolError, match="exceeds"):
        call("support", "orders", "issue_refund", args, mint_approval_token("AP-T3", "mgr", "orders", "issue_refund", args))


def test_kill_switch_blocks_even_approved_writes():
    kill_switch(True)
    args = {"to": "a@example.com", "subject": "s", "body": "b", "kind": "customer"}
    with pytest.raises(mcp_client.ToolError, match="kill switch"):
        call("support", "notify", "send_email", args, mint_approval_token("AP-T4", "m", "notify", "send_email", args))
    kill_switch(False)
