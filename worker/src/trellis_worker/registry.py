"""The models the environment offers: each one's identity, views, presets and description, and the Arrow tables its
views draw, from any of its saved runs.

A model joins by being an entry point in the `trellis.models` group whose `model.py` also has `describe_views` and
`build_analysis_datasets`. Nothing here names a model.

    from trellis_worker import registry

    registry.catalog()                                   # what there is to run, for a menu
    registry.view_spec("muni_ladder")                    # how to draw it
    registry.extract_analysis_datasets("muni_ladder", trellis.open_run(run_id))"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache, cached_property, lru_cache
from importlib import import_module
from pathlib import Path
from typing import Protocol, cast

import pyarrow as pa
import trellis
from fi_core.views import ParamPreset, ViewSpec
from fi_core.views.spec import Direction, Mandate
from pydantic import BaseModel, ConfigDict
from trellis import models

from trellis_worker.analysis import Resource, SavedRun

MANDATES: tuple[Mandate, ...] = ("muni_sma", "taxable_sma", "institutional", "insurance")
DIRECTIONS: tuple[Direction, ...] = ("buy_only", "mixed", "sell_only")


class ModelModule(Protocol):
    """A model's `model.py`, with the two functions this package asks for beyond Trellis' own."""

    __name__: str
    describe_views: Callable[[], ViewSpec]
    build_analysis_datasets: Callable[[SavedRun], dict[str, pa.Table]]


class ModelSummary(BaseModel):
    """What a menu of models shows, as JSON."""

    model_config = ConfigDict(frozen=True)

    model_id: str
    title: str
    short_title: str
    mandate: Mandate
    direction: Direction
    summary: str
    description: str
    owner: str
    contact: str
    tags: tuple[str, ...]
    uses_plan: bool
    uses_state: bool
    portfolio_noun: str
    recommended_workers: int
    presets: tuple[ParamPreset, ...]
    datasets: tuple[str, ...]
    """The names of the analysis tables, in the order of its spec."""
    has_fixture: bool


@dataclass(frozen=True)
class RegisteredModel:
    """One model, loaded."""

    model_id: str
    trellis: models.LoadedModel
    module: ModelModule

    @cached_property
    def spec(self) -> ViewSpec:
        return self.module.describe_views()

    @property
    def fixture(self) -> Path | None:
        """The committed data it runs on with no source, or None."""
        folder = self.trellis.directory / "tests" / "fixture"
        return folder if (folder / "fixture.json").is_file() else None

    @cached_property
    def days(self) -> dict[str, tuple[Path, ...]]:
        """The dates it has synthetic data for, oldest first, and the folders that hold each. A folder in `tests/days` holds
        only what differs from the fixture that day, so the fixture stands behind it."""
        fixture = self.fixture
        if fixture is None:
            return {}
        found = {_dated(folder): (folder, fixture) for folder in (self.trellis.directory / "tests" / "days").glob("*") if (folder / "fixture.json").is_file()}
        return dict(sorted((found | {_dated(fixture): (fixture,)}).items()))

    @property
    def summary(self) -> ModelSummary:
        spec, meta = self.spec, self.trellis.meta
        owner = None if meta is None else meta.owner
        return ModelSummary(
            model_id=self.model_id,
            title=spec.title,
            short_title=spec.short_title,
            mandate=spec.mandate,
            direction=spec.direction,
            summary=spec.summary,
            description="" if meta is None else str(meta.description or ""),
            owner=owner.team if isinstance(owner, trellis.Owner) else str(owner or ""),
            contact=str(owner.primary or "") if isinstance(owner, trellis.Owner) else "",
            tags=spec.tags,
            uses_plan=spec.uses_plan,
            uses_state=spec.uses_state,
            portfolio_noun=spec.portfolio_noun,
            recommended_workers=spec.recommended_workers,
            presets=spec.presets,
            datasets=tuple(dataset.name for dataset in spec.datasets),
            has_fixture=self.fixture is not None,
        )

    def resources(self, run: SavedRun, state: object) -> tuple[Resource, ...]:
        """What `state` holds, named: what the `describe_state` of a stateful model's `model.py` says, if it has one."""
        describe_state = cast("Callable[[SavedRun, object], tuple[Resource, ...]] | None", getattr(self.module, "describe_state", None))
        return () if describe_state is None else describe_state(run, state)

    def params(self, preset_id: str = "default") -> trellis.Params:
        """The model's params as a preset sets them."""
        preset = next((preset for preset in self.spec.presets if preset.id == preset_id), None)
        if preset is None:
            msg = f"{self.model_id} has no preset {preset_id!r}: it has {[preset.id for preset in self.spec.presets]}"
            raise LookupError(msg)
        return self.trellis.params(**preset.params)


def _dated(folder: Path) -> str:
    return str(json.loads((folder / "fixture.json").read_text(encoding="utf-8"))["as_of_date"])


@lru_cache(maxsize=1)
def discover() -> dict[str, RegisteredModel]:
    """Every installed model that describes its views, by id, in the order a menu lists them: by mandate, then buying
    before selling."""
    found = [_loaded(name) for name in models.installed()]
    ordered = sorted(
        (model for model in found if model is not None), key=lambda model: (MANDATES.index(model.spec.mandate), DIRECTIONS.index(model.spec.direction), model.model_id)
    )
    return {model.model_id: model for model in ordered}


@cache
def _loaded(name: str) -> RegisteredModel | None:
    loaded = models.load(name)
    module = import_module(loaded.module)
    if not (callable(getattr(module, "describe_views", None)) and callable(getattr(module, "build_analysis_datasets", None))):
        return None
    return RegisteredModel(name, loaded, cast("ModelModule", module))


def find(model_id: str) -> RegisteredModel:
    """The one model, without importing any other, which may bring in a solver this one never uses."""
    found = _loaded(model_id) if model_id in models.installed() else None
    if found is None:
        msg = f"no model {model_id!r}: there are {', '.join(discover()) or 'none installed'}"
        raise LookupError(msg)
    return found


def model_ids() -> tuple[str, ...]:
    return tuple(discover())


def catalog() -> tuple[ModelSummary, ...]:
    return tuple(model.summary for model in discover().values())


def describe(model_id: str) -> dict[str, object]:
    """`trellis.describe`: the params' JSON schema, and every dataset, result table and metric."""
    return trellis.describe(find(model_id).trellis)


def view_spec(model_id: str) -> ViewSpec:
    return find(model_id).spec


def presets(model_id: str) -> tuple[ParamPreset, ...]:
    return find(model_id).spec.presets


def extract_analysis_datasets(model_id: str, opened_run: trellis.OpenedRun) -> dict[str, pa.Table]:
    """Each table the model's views draw, by the name its spec gives it, from one of the model's saved runs. Every
    column carries its `basis.format` metadata, and repeated text is dictionary-encoded, so a table can go to the browser
    as Arrow IPC as it is."""
    model = find(model_id)
    if opened_run.info.model.module != model.trellis.module:
        msg = f"run {opened_run.info.run_id} is of {opened_run.info.model.name}, not {model_id}"
        raise ValueError(msg)
    if opened_run.info.state != "solved":
        msg = f"run {opened_run.info.run_id} was loaded and never solved: it has no results to analyse"
        raise ValueError(msg)
    return model.module.build_analysis_datasets(opened_run)
