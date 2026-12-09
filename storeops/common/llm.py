"""LLM client used by every agent.

* `anthropic` provider - Claude via the official Anthropic SDK, structured JSON outputs,
  server-side refusal fallbacks, cost accounting against the request budget.
* `mock` provider - deterministic, offline. Each call site passes `mock=` (a value or a
  zero-arg callable) so the whole system, the tests and the demos run without an API key.

The LLM never receives identity: prompts contain business data only; user identity travels in
signed tokens handled by code (Golden Rule 1).
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Callable

from . import config
from .limits import LimitExceeded, current_budget
from .pii import mask
from .tracing import span

log = logging.getLogger("storeops.llm")

# $ per 1M tokens (input, output)
PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-2": (8.0, 40.0),
}


class LLMError(Exception):
    pass


def provider() -> str:
    p = config.LLM_PROVIDER
    if p == "auto":
        return "anthropic" if (os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")) else "mock"
    return p


class LLM:
    def __init__(self, model: str | None = None):
        self.model = model or config.LLM_MODEL
        self._client = None

    @property
    def provider(self) -> str:
        return provider()

    def _anthropic(self):
        if self._client is None:
            import anthropic

            self._client = anthropic.AsyncAnthropic(timeout=config.REQUEST_TIMEOUT_S, max_retries=1)
        return self._client

    async def complete(
        self,
        *,
        system: str,
        prompt: str,
        schema: dict | None = None,
        mock: Any | Callable[[], Any] = None,
        purpose: str = "llm",
        max_tokens: int = 4000,
        effort: str | None = None,
    ) -> Any:
        """Return text, or a parsed dict when `schema` is given."""
        budget = current_budget()
        budget.step(f"llm:{purpose}")
        prompt = mask(prompt)  # PII never leaves the process unmasked
        async with span(f"llm.{purpose}", kind="llm", provider=self.provider, model=self.model) as attrs:
            if self.provider == "mock":
                attrs["cost_usd"] = 0
                out = mock() if callable(mock) else mock
                if out is None:
                    out = {} if schema else ""
                return out
            try:
                return await self._call_anthropic(system, prompt, schema, max_tokens, effort, attrs, budget)
            except LLMError as e:
                if mock is None:
                    raise
                # degrade gracefully to the deterministic path; visible in the trace
                log.warning("LLM call %s failed (%s); using deterministic fallback", purpose, e)
                attrs["fallback"] = f"deterministic ({e})"[:200]
                return mock() if callable(mock) else mock

    async def _call_anthropic(self, system, prompt, schema, max_tokens, effort, attrs, budget):
        import anthropic

        output_config: dict[str, Any] = {"effort": effort or config.LLM_EFFORT}
        if schema:
            output_config["format"] = {"type": "json_schema", "schema": _strict(schema)}
        kwargs: dict[str, Any] = dict(
            model=self.model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config=output_config,
        )
        try:
            if self.model in ("claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2"):
                resp = await self._anthropic().beta.messages.create(
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
                )
            else:
                resp = await self._anthropic().messages.create(**kwargs)
        except anthropic.RateLimitError as e:
            raise LLMError(f"rate limited: {e}") from e
        except anthropic.APIStatusError as e:
            raise LLMError(f"API error {e.status_code}: {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise LLMError(f"connection error: {e}") from e

        pin, pout = PRICES.get(resp.model, PRICES.get(self.model, (4.0, 20.0)))
        cost = (resp.usage.input_tokens * pin + resp.usage.output_tokens * pout) / 1e6
        attrs.update(input_tokens=resp.usage.input_tokens, output_tokens=resp.usage.output_tokens, cost_usd=round(cost, 6))
        try:
            budget.charge(cost)
        except LimitExceeded:
            attrs["budget_exceeded"] = True
            raise
        if resp.stop_reason == "refusal":
            raise LLMError("model declined the request")
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        if schema:
            try:
                return json.loads(text)
            except json.JSONDecodeError as e:
                raise LLMError(f"invalid JSON from model: {text[:200]}") from e
        return text


def _strict(schema: dict) -> dict:
    """Structured outputs need additionalProperties:false and every property required."""
    s = dict(schema)
    if s.get("type") == "object":
        props = {k: _strict(v) for k, v in s.get("properties", {}).items()}
        s["properties"] = props
        s["required"] = list(props)
        s["additionalProperties"] = False
    elif s.get("type") == "array" and "items" in s:
        s["items"] = _strict(s["items"])
    return s


_default: LLM | None = None


def get_llm() -> LLM:
    global _default
    if _default is None:
        _default = LLM()
    return _default
