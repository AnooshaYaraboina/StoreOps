"""PII masking applied to traces, events, logs and anything sent to the LLM."""
from __future__ import annotations

import re
from typing import Any

EMAIL = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
PHONE = re.compile(r"(?<!\w)(\+?\d[\d\s().-]{7,}\d)(?!\w)")
CARD = re.compile(r"\b(?:\d[ -]?){12,15}(\d{4})\b")


def mask_text(text: str) -> str:
    if not text:
        return text
    text = CARD.sub(lambda m: "****-****-****-" + m.group(1), text)
    text = EMAIL.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", text)
    text = PHONE.sub(lambda m: "***-***-" + re.sub(r"\D", "", m.group(1))[-4:], text)
    return text


def mask(value: Any) -> Any:
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, dict):
        return {k: mask(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [mask(v) for v in value]
    return value
