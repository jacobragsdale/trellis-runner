"""What can be run: each model's portfolios and the date of its data, and whether a set of params is one it takes. Every
model comes from the registry, by id; nothing here, or anywhere in this package, names one."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import cast

import trellis
from pydantic import JsonValue, ValidationError
from trellis.contract import LISTING

from trellis_worker import registry
from trellis_worker.registry import StudioModel
from trellis_worker.results import problems
from trellis_worker.results.cache import Cache
from trellis_worker.results.rollups import plain
from trellis_worker.results.schemas import ParamProblem, Portfolio


class ParamsError(ValueError):
    """Params the model does not take, field by field."""

    def __init__(self, model_id: str, found: list[ParamProblem]) -> None:
        self.problems = found
        super().__init__(f"{model_id} does not take these params: " + "; ".join(f"{problem.field}: {problem.message}" if problem.field else problem.message for problem in found))


@dataclass(frozen=True)
class Book:
    """The portfolios a model can be run on, and the date of its data."""

    as_of_date: date
    portfolios: tuple[Portfolio, ...]

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(portfolio.portfolio_id for portfolio in self.portfolios)


class Books:
    """Each model's book, read once."""

    def __init__(self) -> None:
        self._books: Cache[str, Book] = Cache(64)

    def of(self, model: StudioModel) -> Book:
        return self._books.get(model.model_id, lambda: _read_book(model))


def _read_book(model: StudioModel) -> Book:
    # PORT: a fixture is one day's data. With a warehouse, read the listing for the date asked for, and cache it by date.
    if model.fixture is None:
        raise problems.conflict(f"{model.model_id} has no data to run on here: its folder has no fixture.")
    data = trellis.load(model.trellis, data=model.fixture, env_file=None)
    if data.as_of_date is None:
        msg = f"{model.model_id}'s data has no date"
        raise ValueError(msg)
    listing = getattr(data, LISTING)
    names = [str(name) for name in listing.columns if name != "portfolio_id"]
    rows = zip(listing["portfolio_id"].astype(str), listing[names].itertuples(index=False, name=None), strict=True)
    return Book(
        data.as_of_date, tuple(Portfolio(portfolio_id=portfolio, attributes={name: plain(value) for name, value in zip(names, values, strict=True)}) for portfolio, values in rows)
    )


def find(model_id: str) -> StudioModel:
    try:
        return registry.find(model_id)
    except LookupError as error:
        raise problems.not_found(f"There is no model {model_id!r}.") from error


def matches(portfolio: Portfolio, search: str) -> bool:
    text = search.casefold()
    return text in portfolio.portfolio_id.casefold() or any(text in value.casefold() for value in portfolio.attributes.values() if isinstance(value, str))


# params


def normalized(model: StudioModel, params: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """Every param as a run would use it, defaults included; or a `ParamsError`. Strict, as Trellis is: `"0.05"` is not a
    number, and an unknown key is refused."""
    try:
        text = json.dumps(dict(params), allow_nan=False)
    except ValueError as error:
        raise ParamsError(model.model_id, [ParamProblem(field="", message="A param is not a finite number.")]) from error
    try:
        return _dumped(model.trellis.params.model_validate_json(text))
    except ValidationError as error:
        raise ParamsError(model.model_id, [ParamProblem(field=".".join(str(part) for part in item["loc"]), message=item["msg"]) for item in error.errors()]) from error


def _dumped(params: trellis.Params) -> dict[str, JsonValue]:
    return cast("dict[str, JsonValue]", params.model_dump(mode="json"))


def preset_params(model: StudioModel, preset_id: str | None) -> dict[str, JsonValue]:
    """The whole params of a preset, or the model's defaults."""
    if preset_id is None:
        return normalized(model, {})
    if all(preset.id != preset_id for preset in model.spec.presets):
        raise problems.invalid(
            f"{model.model_id} has no preset {preset_id!r}: it has {', '.join(preset.id for preset in model.spec.presets)}.",
            [problems.FieldProblem(detail="No such preset.", pointer=problems.pointer("preset_id"))],
        )
    return _dumped(model.params(preset_id))


def overlaid(base: Mapping[str, JsonValue], changes: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """`base` with `changes`, each by a field's name or its dotted path; a mapping given for a group changes the fields it
    names. A name the model lacks is kept, for `normalized` to refuse."""
    found = dict(base)
    for name, value in changes.items():
        first, _, rest = name.partition(".")
        held = found.get(first)
        if rest:
            found[first] = overlaid(held if isinstance(held, dict) else {}, {rest: value})
        elif isinstance(held, dict) and isinstance(value, dict):
            found[first] = overlaid(held, value)
        else:
            found[first] = value
    return found


def preset_of(model: StudioModel, params: Mapping[str, JsonValue]) -> str | None:
    """The preset these whole params are, if they are one."""
    return next((preset.id for preset in model.spec.presets if _dumped(model.params(preset.id)) == params), None)
