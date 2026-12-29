"""The commands a desk types, as a separate process runs them."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import MODELS

ROOT = Path(__file__).resolve().parents[2]
TRELLIS = Path(sys.executable).with_name("trellis")


def trellis_cli(*args: str, snapshots: Path | None = None) -> str:
    environ = {name: value for name, value in os.environ.items() if not name.startswith(("FI_", "TRELLIS_"))}
    options = [] if snapshots is None else ["--snapshots", str(snapshots)]
    done = subprocess.run([str(TRELLIS), *args, *options], cwd=ROOT, env=environ, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr[-2_000:]
    return done.stdout


def test_list_names_every_model() -> None:
    listed = trellis_cli("list")
    assert all(model_id in listed for model_id in MODELS)


@pytest.mark.slow
def test_run_solves_the_whole_muni_book_from_its_fixture(tmp_path: Path) -> None:
    printed = trellis_cli("run", "muni_ladder", "--fixture", "--workers", "4", snapshots=tmp_path)
    assert "MUNI-1000" in printed or "1,000" in printed or "1000" in printed
    [saved] = [folder for folder in tmp_path.iterdir() if folder.is_dir()]
    assert (saved / "results" / "proposals.parquet").is_file()


def test_plan_shows_the_allocators_waves() -> None:
    planned = trellis_cli("plan", "inst_allocator", "--fixture")
    assert planned.index("PENSION") < planned.index("CORE-PLUS") < planned.index("SHORT-DUR")
    assert "wave-2" in planned
