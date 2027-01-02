"""Rule checks. A model names its rules once, in a `RuleBook`, and each decision records what it measured against each
limit. Pure, since a model imports it.

`actual` and `limit` are in the rule's own unit, and a `%` or `bp` one is a fraction, as everywhere: 0.25 is 25%."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Annotated, Literal

import pandas as pd
from fi_core.views.builders import dataset
from trellis import Format, Id, Row

from trellis_examples.datasets.fields import Name, Status
from trellis_worker.analysis import SLACK

type Comparison = Literal["at_most", "at_least"]
Unit = Literal["%", "bp", "$", "yrs", "x", "count", "pts", "bp-yrs", "days"]
Category = Literal["Tax", "Credit", "Concentration", "Curve", "Liquidity", "Trading", "Capital", "Cash", "Mandate", "Inventory"]

"""A limit met to one part in a million is met: the solver's own tolerance is of that size."""


class Check(Row):
    """One rule, measured on one portfolio."""

    rule_id: Id
    status: Status
    actual: float
    limit: float


class CheckView(Row):
    """A rule check with what the rule is, for a page to show."""

    rule_id: Id
    rule: Name
    category: Category
    status: Status
    actual: Annotated[float, Format("number", 4)]
    limit: Annotated[float, Format("number", 4)]
    unit: Unit
    headroom: Annotated[float, Format("number", 4)]
    """How far inside its limit the portfolio is, in the rule's unit; negative when it is over."""
    detail: Name


@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    category: Category
    unit: Unit
    comparison: Comparison
    detail: str
    hard: bool = True
    """A breach of a hard rule fails; of a soft one, which the model only leans on, warns."""


DECIMALS: dict[Unit, int] = {"bp": 1, "$": 0, "count": 0}
"""How many decimals a unit is written with, where that is not two."""


def shown(value: float, unit: Unit, decimals: int | None = None) -> str:
    """A rule's number as a person reads it."""
    places = DECIMALS.get(unit, 2) if decimals is None else decimals
    match unit:
        case "%":
            return f"{value:.{places}%}"
        case "bp":
            return f"{value * 1e4:,.{places}f} bp"
        case "$":
            return f"${value:,.{places}f}"
        case "count":
            return f"{value:,.{places}f}"
        case _:
            return f"{value:,.{places}f} {unit}"


def told_apart(actual: float, limit: float, unit: Unit, decimals: int | None = None) -> tuple[str, str]:
    """A number and the limit it breaks, both with as many more decimals as it takes for them to read differently: a yield of
    4.998% is not "5.00%, under the 5.00% asked for"."""
    fewest = DECIMALS.get(unit, 2) if decimals is None else decimals
    texts = shown(actual, unit, fewest), shown(limit, unit, fewest)
    for places in range(fewest + 1, fewest + 6):
        if texts[0] != texts[1]:
            break
        texts = shown(actual, unit, places), shown(limit, unit, places)
    return texts


class RuleBook:
    """A model's rules, in the order a page lists them."""

    def __init__(self, *rules: Rule) -> None:
        self.rules = {rule.id: rule for rule in rules}

    def check(self, rule_id: str, actual: float, limit: float) -> tuple[str, str, float, float]:
        """What `rule_id` finds: a pass, or a fail or a warning by whether the rule is hard."""
        rule = self.rules[rule_id]
        room = SLACK * max(1.0, abs(limit))
        met = actual <= limit + room if rule.comparison == "at_most" else actual >= limit - room
        return rule_id, "pass" if met else "fail" if rule.hard else "warn", float(actual), float(limit)

    @staticmethod
    def failed(checks: Iterable[tuple[str, str, float, float]]) -> set[str]:
        """The hard rules `checks` breaks."""
        return {rule_id for rule_id, status, _, _ in checks if status == "fail"}

    @staticmethod
    def table(checks: Iterable[tuple[str, str, float, float]]) -> dict[str, tuple[str, ...] | tuple[float, ...]]:
        """The `compliance` table of one portfolio, by column."""
        ids, statuses, actuals, limits = zip(*checks, strict=True)
        return {"rule_id": ids, "status": statuses, "actual": actuals, "limit": limits}

    def reasons(self, checks: Iterable[tuple[str, str, float, float]]) -> list[str]:
        """Why a decision that fails a hard rule is rejected, a sentence per rule."""
        found = []
        for rule_id, status, actual, limit in checks:
            rule = self.rules[rule_id]
            if status == "fail":
                side = "over the most allowed" if rule.comparison == "at_most" else "under the least allowed"
                measured, allowed = told_apart(actual, limit, rule.unit)
                found.append(f"{rule.name.lower()} is {measured}, {side}, {allowed}")
        return found

    def view(self, checks: pd.DataFrame) -> pd.DataFrame:
        """Every portfolio's checks with what each rule is: `CheckView`'s columns, after `portfolio_id`."""
        catalogue = pd.DataFrame([{"rule_id": rule.id, "rule": rule.name, "category": rule.category, "unit": rule.unit, "detail": rule.detail} for rule in self.rules.values()])
        found = checks.merge(catalogue, on="rule_id", how="left", validate="many_to_one")
        sign = found["rule_id"].map({rule.id: 1.0 if rule.comparison == "at_most" else -1.0 for rule in self.rules.values()}).astype("float64")
        found["headroom"] = sign * (found["limit"] - found["actual"])
        return found


COMPLIANCE = dataset("compliance", "Rule checks", "one row per rule checked for a portfolio", CheckView, key=("rule_id",))
"""The dataset every model's `compliance` panel reads."""
