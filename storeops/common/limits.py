"""Every request has a deadline, a step limit and a cost budget (Golden Rule 5).

The remaining budget travels between agents in headers so a delegated task cannot spend
more than its parent had left.
"""
from __future__ import annotations

import contextvars
import time
from dataclasses import dataclass, field

from . import config

BUDGET_HEADER = "x-budget-usd"
DEADLINE_HEADER = "x-deadline"
STEPS_HEADER = "x-max-steps"


class LimitExceeded(Exception):
    pass


@dataclass
class Budget:
    max_cost_usd: float = config.MAX_COST_USD
    max_steps: int = config.MAX_STEPS
    deadline: float = field(default_factory=lambda: time.time() + config.REQUEST_TIMEOUT_S)
    spent_usd: float = 0.0
    steps: int = 0

    def step(self, what: str = "") -> None:
        self.steps += 1
        if self.steps > self.max_steps:
            raise LimitExceeded(f"step limit {self.max_steps} exceeded ({what})")
        if time.time() > self.deadline:
            raise LimitExceeded(f"deadline exceeded ({what})")

    def charge(self, usd: float) -> None:
        self.spent_usd += usd
        if self.spent_usd > self.max_cost_usd:
            raise LimitExceeded(f"cost budget ${self.max_cost_usd:.2f} exceeded (spent ${self.spent_usd:.4f})")

    @property
    def remaining_usd(self) -> float:
        return max(0.0, self.max_cost_usd - self.spent_usd)

    @property
    def remaining_s(self) -> float:
        return max(0.5, self.deadline - time.time())

    def headers(self) -> dict[str, str]:
        return {
            BUDGET_HEADER: f"{self.remaining_usd:.6f}",
            DEADLINE_HEADER: f"{self.deadline:.3f}",
            STEPS_HEADER: str(max(1, self.max_steps - self.steps)),
        }

    @classmethod
    def from_headers(cls, h) -> "Budget":
        b = cls()
        try:
            if h.get(BUDGET_HEADER):
                b.max_cost_usd = min(b.max_cost_usd, float(h[BUDGET_HEADER]))
            if h.get(DEADLINE_HEADER):
                b.deadline = min(b.deadline, float(h[DEADLINE_HEADER]))
            if h.get(STEPS_HEADER):
                b.max_steps = min(b.max_steps, int(h[STEPS_HEADER]))
        except ValueError:
            pass
        return b


budget_var: contextvars.ContextVar[Budget | None] = contextvars.ContextVar("budget", default=None)


def current_budget() -> Budget:
    b = budget_var.get()
    if b is None:
        b = Budget()
        budget_var.set(b)
    return b
