"""The ladder builder on its whole book: 1,000 client accounts in one run, saved, replayed and swept."""

from collections.abc import Callable
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pytest
import trellis
from helpers import frames, module, preset

pytestmark = pytest.mark.slow

type Saved = Callable[[str], trellis.OpenedRun]
CLIENTS = [f"MUNI-{number:04d}" for number in range(1, 1_001)]
model = module("muni_ladder")


def test_the_book_is_a_thousand_different_clients() -> None:
    clients = frames("muni_ladder")["portfolios"]
    assert clients["portfolio_id"].tolist() == CLIENTS
    assert not clients.drop(columns="portfolio_id").duplicated().any()
    assert set(clients["mandate"].astype(str)) == {"CA", "NY", "NJ", "MA", "IL", "VA", "CO", "WA", "TX", "FL", "National"}
    assert clients["cash_usd"].between(250_000, 5_000_000).all()
    assert clients["amt_sensitive"].nunique() == 2
    assert len(clients[["first_rung", "last_rung"]].drop_duplicates()) >= 4


def test_every_client_is_accepted_in_one_run(saved: Saved) -> None:
    run = saved("muni_ladder")
    assert run.portfolios["portfolio_id"].tolist() == CLIENTS
    assert set(run.portfolios["status"]) == {"accepted"}
    proposals = run.tables["proposals"]
    assert 6_000 <= len(proposals) <= 10_000
    assert set(proposals["portfolio_id"]) == set(CLIENTS)
    assert set(run.tables["compliance"]["status"].astype(str)) <= {"pass", "warn"}


def test_the_analysis_covers_the_whole_book(saved: Saved, analysed: Callable[[str], dict[str, pa.Table]]) -> None:
    tables = analysed("muni_ladder")
    assert tables["proposals"].num_rows == len(saved("muni_ladder").tables["proposals"])
    assert tables["clients"].num_rows == 1_000
    assert tables["compliance"].num_rows == 7_000


def test_the_book_replays_to_the_same_trades(saved: Saved, snapshots: Path) -> None:
    run = saved("muni_ladder")
    again = trellis.replay(model, run.info.run_id, snapshots=snapshots, env_file=None, workers=4)
    assert set(again.status["status"]) == {"accepted"}
    for name in ("proposals", "ladder_rungs", "compliance"):
        pd.testing.assert_frame_equal(again.tables[name], run.tables[name], check_dtype=False, check_categorical=False)


def test_the_book_sweeps_five_points(saved: Saved, snapshots: Path) -> None:
    field = model.describe_views().param_fields()["max_state_pct"]
    values = field.default_sweep_values if len(field.default_sweep_values) == 5 else (0.25, 0.3, 0.35, 0.45, 0.6)
    swept = trellis.sweep(model, saved("muni_ladder").info.run_id, grid={"max_state_pct": values}, snapshots=snapshots, env_file=None, workers=4)
    assert len(swept) == 5_000
    swept["cap"] = swept["variant"].str.removeprefix("max_state_pct=").astype("float64")
    counts = swept.groupby("cap")["accepted"].sum()
    # rungs are filled one at a time, so a few of the smallest accounts can miss a ladder that exists
    assert counts.min() >= 990
    assert counts.iloc[-1] == 1_000
    # the looser the cap on one state, the more a client's yield can gain from its own
    always = swept[swept.groupby("portfolio_id")["accepted"].transform("all")]
    assert always.groupby("cap")["tey"].mean().is_monotonic_increasing


@pytest.mark.parametrize("preset_id", ["strict_yield", "institutional_lots"])
def test_a_tighter_preset_rejects_part_of_the_book_and_says_why(preset_id: str, saved: Saved, snapshots: Path) -> None:
    params = model.Params(**preset("muni_ladder", preset_id))
    run = trellis.replay(model, saved("muni_ladder").info.run_id, params=params, snapshots=snapshots, env_file=None, workers=4)
    rejected = run.status.loc[run.status["status"] == "rejected", "portfolio_id"]
    assert 100 <= len(rejected) <= 600
    assert set(run.reasons["portfolio_id"]) == set(rejected)
    assert not run.reasons["reason"].str.contains("Error").any()
    assert not set(run.tables["proposals"]["portfolio_id"]) & set(rejected)
