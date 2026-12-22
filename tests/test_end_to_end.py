"""Every model runs, saves, reopens, replays, sweeps and regresses, as `trellis` and an app over it do."""

from pathlib import Path

import pandas as pd
import pytest
import trellis
from helpers import MODELS, module, saved_id, spec_of

from trellis_studio import registry

ROOT = Path(__file__).resolve().parents[1]
FEW = {"muni_ladder": [f"MUNI-{number:04d}" for number in range(1, 26)]}
"""The ladder's whole book is in `test_thousand_portfolios.py`."""


@pytest.fixture(autouse=True)
def _local_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The committed environments file, in which the fixtures stand in for the warehouse."""
    monkeypatch.setenv("FI_ENVIRONMENTS", str(ROOT / "environments.toml"))
    monkeypatch.setenv("FI_ENVIRONMENT", "local")


@pytest.mark.parametrize("model_id", MODELS)
def test_a_model_runs_reopens_replays_sweeps_and_regresses(model_id: str, tmp_path: Path) -> None:
    model = module(model_id)
    # an original run, whose data comes from the environment, since `regress` replays no other
    run = trellis.run(model, portfolios=FEW.get(model_id), as_of="2026-10-16", snapshots=tmp_path, env_file=None, workers=1)
    run_id = saved_id(run)
    assert set(run.status["status"]) == {"accepted"}

    opened = trellis.open_run(run_id, snapshots=tmp_path, env_file=None)
    for name in model.Results.declared():
        pd.testing.assert_frame_equal(opened.tables[name], run.tables[name], check_dtype=False, check_categorical=False)
    assert registry.extract_analysis_datasets(model_id, opened)["proposals"].num_rows == len(run.tables["proposals"])

    again = trellis.replay(model, run_id, snapshots=tmp_path, env_file=None, workers=1)
    for name in model.Results.declared():
        pd.testing.assert_frame_equal(again.tables[name], run.tables[name])

    spec = spec_of(model_id)
    field = spec.param_fields()[spec.sweep.default_param]
    swept = trellis.sweep(model, run_id, grid={field.name: field.default_sweep_values}, snapshots=tmp_path, env_file=None, workers=1)
    assert len(swept) == len(field.default_sweep_values) * len(run.status)
    assert {spec.sweep.x.metric, spec.sweep.y.metric} <= set(swept.columns)
    x = swept.groupby(swept.columns[0])[spec.sweep.x.metric].mean()
    assert x.max() > x.min(), "a sweep whose points all fall together draws no frontier"

    changed = trellis.regress(model, snapshots=tmp_path, env_file=None, workers=1)
    assert changed.empty
