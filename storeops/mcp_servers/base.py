"""Shared plumbing for the six MCP servers.

Every tool is registered as either READ or WRITE. The guard around each tool:
1. authenticates the caller from its signed service token (never from tool arguments),
2. checks the permissions matrix,
3. for writes: checks the kill switch, verifies a human-approval token bound to this exact
   (server, tool, args) and burns it so it can never be replayed (no duplicate refunds),
4. writes an audit row and a trace span.
"""
import contextvars
import functools
import inspect
import json
import logging
import time

import httpx
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from starlette.responses import JSONResponse
from starlette.routing import Route

from storeops.common import config
from storeops.common.auth import AuthError, bearer, mint_service_token, verify_approval_token, verify_service_token, verify_user_token
from storeops.common.pii import mask
from storeops.common.tracing import adopt, set_service, span

from .permissions import allowed

log = logging.getLogger("storeops.mcp")

APPROVAL_HEADER = "x-approval-token"
approval_ctx: contextvars.ContextVar[dict | None] = contextvars.ContextVar("approval", default=None)
caller_ctx: contextvars.ContextVar[str] = contextvars.ContextVar("caller", default="")


class PermissionDenied(ToolError):
    pass


_kill_cache = {"t": 0.0, "on": True}


async def kill_switch_on() -> bool:
    """Fail closed: if the gateway can't be reached, writes are blocked."""
    if time.time() - _kill_cache["t"] < 2:
        return _kill_cache["on"]
    try:
        async with httpx.AsyncClient(timeout=2) as c:
            r = await c.get(
                f"{config.GATEWAY_URL}/internal/kill-switch",
                headers={"Authorization": f"Bearer {mint_service_token('mcp', 60)}"},
            )
            on = bool(r.json().get("enabled"))
    except Exception:
        on = True
    _kill_cache.update(t=time.time(), on=on)
    return on


class StoreMCP:
    def __init__(self, name: str, instructions: str):
        self.name = name
        set_service(f"mcp-{name}")
        self.mcp = MCPServer(f"storeops-{name}", instructions=instructions)
        self.engine = create_engine(config.database_url(f"mcp_{name}"))
        self.tools: list[dict] = []
        from storeops.data.schema import SCHEMAS

        SCHEMAS[name]().create_all(self.engine)

    # ------------------------------------------------------------------ registration
    def read(self, fn):
        return self._register(fn, "read")

    def write(self, fn):
        return self._register(fn, "write")

    def _register(self, fn, access: str):
        sig = inspect.signature(fn)

        @functools.wraps(fn)
        async def wrapper(**kwargs) -> str:
            ctx: Context = kwargs.pop("ctx")
            # one JSON document per call, so lists of any length round-trip unambiguously
            return json.dumps(await self._guarded(fn, access, kwargs, ctx), default=str)

        params = [p for p in sig.parameters.values()] + [
            inspect.Parameter("ctx", inspect.Parameter.KEYWORD_ONLY, annotation=Context)
        ]
        wrapper.__signature__ = sig.replace(parameters=params, return_annotation=str)
        wrapper.__annotations__ = {**{k: v for k, v in fn.__annotations__.items() if k != "return"}, "ctx": Context, "return": str}
        del wrapper.__wrapped__  # make the MCP SDK use our signature (with ctx)
        desc = f"[{access.upper()}] {inspect.getdoc(fn) or ''}"
        self.mcp.tool(name=fn.__name__, description=desc)(wrapper)
        self.tools.append({"name": fn.__name__, "access": access, "description": inspect.getdoc(fn) or ""})
        return fn

    # ------------------------------------------------------------------ guard
    async def _guarded(self, fn, access: str, args: dict, ctx: Context):
        headers = {k.lower(): v for k, v in (ctx.headers or {}).items()}
        adopt(headers)
        user_name, approval_id, err = None, None, None
        caller = "?"
        async with span(f"mcp.{self.name}.{fn.__name__}", kind="tool", access=access, args=json.dumps(args, default=str)[:500]) as attrs:
            try:
                try:
                    caller = verify_service_token(bearer(headers.get("authorization")))
                except AuthError as e:
                    raise PermissionDenied(f"unauthenticated: {e}")
                attrs["caller"] = caller
                if headers.get("x-user-token"):
                    try:
                        user_name = verify_user_token(headers["x-user-token"]).username
                    except AuthError:
                        user_name = None
                if not allowed(self.name, caller, access):
                    raise PermissionDenied(f"'{caller}' has no {access} permission on the {self.name} server")
                token = None
                if access == "write":
                    if await kill_switch_on():
                        raise PermissionDenied("kill switch is ON - all writes are blocked")
                    tok = headers.get(APPROVAL_HEADER)
                    if not tok:
                        raise PermissionDenied("write requires a human approval token")
                    try:
                        claims = verify_approval_token(tok, self.name, fn.__name__, args)
                    except AuthError as e:
                        raise PermissionDenied(str(e))
                    approval_id = claims["aid"]
                    self._burn(claims, fn.__name__)
                    token = approval_ctx.set(claims)
                ctoken = caller_ctx.set(caller)
                try:
                    result = fn(**args)
                    if inspect.isawaitable(result):
                        result = await result
                finally:
                    caller_ctx.reset(ctoken)
                    if token:
                        approval_ctx.reset(token)
                return result
            except Exception as e:
                err = f"{type(e).__name__}: {e}"
                attrs["denied"] = isinstance(e, PermissionDenied)
                if isinstance(e, (ValueError, KeyError)):  # business-rule errors are safe to show
                    raise ToolError(str(e)) from e
                raise
            finally:
                self._audit(caller, user_name, fn.__name__, access, args, err, approval_id, headers.get("x-trace-id"))

    def _burn(self, claims: dict, tool: str) -> None:
        try:
            with self.engine.begin() as c:
                c.execute(
                    text("INSERT INTO used_approvals (jti, approval_id, tool, ts) VALUES (:j,:a,:t,:ts)"),
                    {"j": claims["jti"], "a": claims["aid"], "t": tool, "ts": time.time()},
                )
        except IntegrityError:
            raise PermissionDenied("approval token already used (replay blocked)")

    def _audit(self, caller, user_name, tool, access, args, err, approval_id, trace_id):
        try:
            with self.engine.begin() as c:
                c.execute(
                    text(
                        "INSERT INTO audit_log (ts, caller, user_name, tool, access, args, ok, error, approval_id, trace_id) "
                        "VALUES (:ts,:c,:u,:t,:a,:g,:ok,:e,:ap,:tr)"
                    ),
                    {
                        "ts": time.time(), "c": caller, "u": user_name, "t": tool, "a": access,
                        "g": json.dumps(mask(args), default=str)[:2000], "ok": 0 if err else 1, "e": err,
                        "ap": approval_id, "tr": trace_id,
                    },
                )
        except Exception:
            log.exception("audit write failed")

    # ------------------------------------------------------------------ helpers
    def q(self, sql: str, **params) -> list[dict]:
        with self.engine.begin() as c:
            return [dict(r._mapping) for r in c.execute(text(sql), params)]

    def x(self, sql: str, **params) -> int:
        with self.engine.begin() as c:
            return c.execute(text(sql), params).rowcount

    def app(self):
        app = self.mcp.streamable_http_app(stateless_http=True, json_response=True)

        async def health(_req):
            return JSONResponse({"status": "ok", "server": self.name, "tools": self.tools})

        async def audit(req):
            try:
                caller = verify_service_token(bearer(req.headers.get("authorization")))
            except AuthError:
                return JSONResponse({"error": "unauthorized"}, status_code=401)
            if caller != "gateway":
                return JSONResponse({"error": "forbidden"}, status_code=403)
            return JSONResponse(self.q("SELECT * FROM audit_log ORDER BY id DESC LIMIT 200"))

        app.router.routes.append(Route("/health", health))
        app.router.routes.append(Route("/audit", audit))
        return app
