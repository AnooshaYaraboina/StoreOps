"""Identity comes from signed tokens, never from the model (Golden Rule 1).

Three token kinds:
* service token  - who is calling (an agent or the gateway). Sent as `Authorization: Bearer`.
* user token     - the human on whose behalf work runs. Forwarded as `X-User-Token`.
* approval token - minted by the gateway when a human approves one exact write action.
                   Bound to (server, tool, args hash), single use, short-lived.
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass

import jwt

from . import config

ALG = "HS256"


class AuthError(Exception):
    pass


def _encode(payload: dict, secret: str) -> str:
    return jwt.encode(payload, secret, algorithm=ALG)


def _decode(token: str, secret: str, typ: str) -> dict:
    try:
        claims = jwt.decode(token, secret, algorithms=[ALG])
    except jwt.PyJWTError as e:  # expired, bad signature, malformed
        raise AuthError(f"invalid {typ} token: {e}") from e
    if claims.get("typ") != typ:
        raise AuthError(f"wrong token type: expected {typ}")
    return claims


# ---- service identity -------------------------------------------------------------------
def mint_service_token(service: str, ttl_s: int = 3600) -> str:
    now = int(time.time())
    return _encode({"sub": service, "typ": "service", "iat": now, "exp": now + ttl_s}, config.SERVICE_TOKEN_SECRET)


def verify_service_token(token: str) -> str:
    return _decode(token, config.SERVICE_TOKEN_SECRET, "service")["sub"]


def bearer(header: str | None) -> str:
    if not header or not header.lower().startswith("bearer "):
        raise AuthError("missing bearer token")
    return header.split(" ", 1)[1].strip()


# ---- user identity ----------------------------------------------------------------------
@dataclass(frozen=True)
class User:
    username: str
    role: str  # admin | manager | staff | viewer

    @property
    def can_approve(self) -> bool:
        return self.role in ("admin", "manager")

    @property
    def can_operate(self) -> bool:
        return self.role in ("admin", "manager", "staff")


def mint_user_token(user: User, ttl_s: int = 8 * 3600) -> str:
    now = int(time.time())
    return _encode(
        {"sub": user.username, "role": user.role, "typ": "user", "iat": now, "exp": now + ttl_s},
        config.USER_TOKEN_SECRET,
    )


def verify_user_token(token: str) -> User:
    c = _decode(token, config.USER_TOKEN_SECRET, "user")
    return User(c["sub"], c["role"])


# ---- approval tokens --------------------------------------------------------------------
def canonical_args(args: dict) -> str:
    return json.dumps(args, sort_keys=True, separators=(",", ":"), default=str)


def action_hash(server: str, tool: str, args: dict) -> str:
    return hashlib.sha256(f"{server}|{tool}|{canonical_args(args)}".encode()).hexdigest()


def mint_approval_token(approval_id: str, approver: str, server: str, tool: str, args: dict, ttl_s: int = 900) -> str:
    now = int(time.time())
    return _encode(
        {
            "typ": "approval",
            "aid": approval_id,
            "by": approver,
            "act": action_hash(server, tool, args),
            "jti": uuid.uuid4().hex,
            "iat": now,
            "exp": now + ttl_s,
        },
        config.APPROVAL_TOKEN_SECRET,
    )


def verify_approval_token(token: str, server: str, tool: str, args: dict) -> dict:
    claims = _decode(token, config.APPROVAL_TOKEN_SECRET, "approval")
    if claims["act"] != action_hash(server, tool, args):
        raise AuthError("approval token does not match this exact action")
    return claims
