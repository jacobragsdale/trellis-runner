"""An app the API's tests share, empty when the session starts, and one seeded as a new user finds it. A test that orders
or counts makes a run of its own, so no test sees another's."""

from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from api_client import Api
from fastapi.testclient import TestClient

from trellis_studio.api import create_app


@pytest.fixture(scope="session")
def api(tmp_path_factory: pytest.TempPathFactory) -> Generator[Api]:
    with TestClient(create_app(tmp_path_factory.mktemp("state"), seed=False)) as client:
        yield Api(client)


@pytest.fixture(scope="session")
def run_of(api: Api) -> Callable[..., dict[str, Any]]:
    """A model's run with one of its presets, made the first time a test asks. Read it, and order nothing of it."""
    runs: dict[tuple[str, str], dict[str, Any]] = {}

    def once(model_id: str, preset_id: str = "default") -> dict[str, Any]:
        if (model_id, preset_id) not in runs:
            some = {"portfolios": [f"MUNI-{number:04d}" for number in range(1, 41)]} if model_id == "muni_ladder" else {}
            runs[model_id, preset_id] = api.run(model_id, preset_id=preset_id, **some)
        return runs[model_id, preset_id]

    return once


@pytest.fixture(scope="session")
def seeded_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("seeded")


@pytest.fixture(scope="session")
def seeded(seeded_dir: Path) -> Generator[Api]:
    """The app as it first opens: every model run, the thousand-portfolio one with its whole book. About twenty seconds."""
    with TestClient(create_app(seeded_dir)) as client:
        yield Api(client)
