"""What the tests share: a model's fixture to change and solve, and one portfolio's decision to read."""

import importlib
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from types import ModuleType
from typing import Any

import pandas as pd
import trellis
import trellis.testing
from trellis.contract import declared

from trellis_studio.views import ViewSpec

MODELS = ("muni_ladder", "muni_tlh", "muni_liquidity", "taxable_cash", "taxable_rebalance", "taxable_liquidation", "inst_allocator", "inst_ldi", "ins_new_money", "ins_alm_rebal")

NOBODY: dict[str, dict[str, Any]] = {
    "muni_ladder": {"min_tey_pct": 0.12},
    "muni_tlh": {"min_tax_alpha_usd": 250_000.0},
    "muni_liquidity": {"max_cost_pct": 0.0, "min_sale_usd": 250_000, "min_remaining_lot_usd": 250_000},
    "taxable_cash": {"min_invested_pct": 1.0, "max_issuer_pct": 1e-4},
    "taxable_rebalance": {"max_issuer_pct": 1e-4, "max_turnover_pct": 1e-4},
    "taxable_liquidation": {"max_cost_pct": 1e-4},
    "inst_allocator": {"max_issuer_pct": 1e-4, "max_turnover_pct": 1e-4},
    "inst_ldi": {"max_issuer_pct": 1e-4, "max_turnover_pct": 1e-4},
    "ins_new_money": {"min_spread_bps": 400.0},
    "ins_alm_rebal": {"max_issuer_pct": 1e-4, "max_turnover_pct": 1e-4},
}
"""Params each model accepts, and under which it can accept no portfolio."""


@dataclass(frozen=True)
class Decision:
    """What a model decided for one portfolio. `tables` holds its rows even where it was rejected."""

    accepted: bool
    reasons: list[str]
    tables: Mapping[str, pd.DataFrame]
    metrics: dict[str, float]

    @property
    def proposals(self) -> pd.DataFrame:
        return self.tables["proposals"]

    @property
    def why(self) -> str:
        return "; ".join(self.reasons)

    def status(self, rule_id: str) -> str:
        checks = self.tables["compliance"].set_index("rule_id")
        return str(checks["status"].loc[rule_id])


def module(model_id: str) -> ModuleType:
    return importlib.import_module(f"trellis_studio.models.{model_id}.model")


def fixture_folder(model_id: str) -> Path:
    return Path(str(module(model_id).__file__)).parent / "tests" / "fixture"


@cache
def fixture(model_id: str) -> trellis.Datasets:
    """The model's committed fixture, loaded once a session. Copy a frame before changing it."""
    return trellis.load(module(model_id), data=fixture_folder(model_id), env_file=None)


def frames(model_id: str, *portfolio_ids: str) -> dict[str, pd.DataFrame]:
    """The fixture's frames by the name the model gives each, with the rows of `portfolio_ids`, or of all."""
    found: dict[str, pd.DataFrame] = {}
    for name in declared(module(model_id).Data):
        frame = getattr(fixture(model_id), name)
        assert isinstance(frame, pd.DataFrame)
        if portfolio_ids and "portfolio_id" in frame.columns:
            frame = frame[frame["portfolio_id"].isin(portfolio_ids)]
        found[name] = frame.reset_index(drop=True).copy()
    return found


def decide(model_id: str, portfolio_id: str, changed: Mapping[str, pd.DataFrame] | None = None, **params: object) -> Decision:
    """The model's decision for one portfolio of its fixture, with some frames `changed` and some params set."""
    return decide_all(model_id, [portfolio_id], changed, **params)[portfolio_id]


def decide_all(model_id: str, portfolio_ids: list[str], changed: Mapping[str, pd.DataFrame] | None = None, **params: object) -> dict[str, Decision]:
    model = module(model_id)
    run = solve(model_id, portfolio_ids, changed, **params)
    accepted = set(run.status.loc[run.status["status"] == "accepted", "portfolio_id"])
    metrics = run.metrics.groupby("portfolio_id")
    return {
        portfolio: Decision(
            accepted=portfolio in accepted,
            reasons=[str(reason) for reason in run.reasons.loc[run.reasons["portfolio_id"] == portfolio, "reason"]],
            tables={name: own(run.all[name], portfolio) for name in model.Results.declared()},
            metrics=dict(zip(metrics.get_group(portfolio)["metric"], metrics.get_group(portfolio)["value"], strict=True)) if portfolio in metrics.groups else {},
        )
        for portfolio in portfolio_ids
    }


def own(rows: pd.DataFrame, portfolio_id: str) -> pd.DataFrame:
    """One portfolio's rows of a table."""
    return rows[rows["portfolio_id"] == portfolio_id].reset_index(drop=True)


def solve(model_id: str, portfolio_ids: list[str], changed: Mapping[str, pd.DataFrame] | None = None, **params: object) -> trellis.Run:
    model = module(model_id)
    return trellis.solve(model, fixture_of(model_id, portfolio_ids, changed), model.Params(**params), workers=1)


def fixture_of(model_id: str, portfolio_ids: list[str], changed: Mapping[str, pd.DataFrame] | None = None) -> trellis.Datasets:
    """The fixture's rows of some portfolios, with some frames `changed`."""
    as_of_date = fixture(model_id).as_of_date
    assert as_of_date is not None
    return trellis.testing.data(module(model_id).Data, frames(model_id, *portfolio_ids) | dict(changed or {}), portfolio_ids=portfolio_ids, as_of_date=as_of_date)


def saved_id(run: trellis.Run) -> str:
    assert run.run_id is not None, "the run was not saved"
    return run.run_id


def spec_of(model_id: str) -> ViewSpec:
    spec = module(model_id).describe_views()
    assert isinstance(spec, ViewSpec)
    return spec


def preset(model_id: str, preset_id: str) -> dict[str, Any]:
    """The params a preset changes."""
    return next(dict(found.params) for found in spec_of(model_id).presets if found.id == preset_id)
