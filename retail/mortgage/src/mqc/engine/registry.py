"""Named plug-ins. Config refers to them by name, so adding one never edits the core."""
from __future__ import annotations

from typing import Callable, Generic, TypeVar

T = TypeVar("T", bound=Callable)


class Registry(Generic[T]):
    def __init__(self, kind: str):
        self.kind = kind
        self._items: dict[str, T] = {}

    def register(self, name: str) -> Callable[[T], T]:
        def deco(fn: T) -> T:
            if name in self._items and self._items[name] is not fn:
                raise ValueError(f"{self.kind} '{name}' is already registered")
            self._items[name] = fn
            return fn
        return deco

    def get(self, name: str) -> T:
        if name not in self._items:
            raise KeyError(f"unknown {self.kind} '{name}'; registered: {', '.join(sorted(self._items)) or 'none'}")
        return self._items[name]

    def __contains__(self, name: str) -> bool:
        return name in self._items

    def names(self) -> list[str]:
        return sorted(self._items)


CHECKS: Registry = Registry("rule check")             # fn(facts, policy, params) -> CheckOutcome
FACTS: Registry = Registry("derived fact")            # fn(row, ctx) -> value
PREDICATES: Registry = Registry("sample predicate")   # fn(value, target, ctx) -> bool
JUDGMENT_RUNNERS: Registry = Registry("judgment runner")  # async fn(loan_id, test, env) -> dict
POPULATIONS: Registry = Registry("population source")     # fn(settings, cfg) -> PopulationSource
SAMPLE_STRATEGIES: Registry = Registry("sample strategy")  # fn(groups, cfg, pop, rng) -> list[(loan_id, rule)]
