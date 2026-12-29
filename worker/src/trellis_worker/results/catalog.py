"""Load a release catalog and merge model parameter overrides."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

import trellis
from pydantic import JsonValue
from trellis.contract import LISTING

from trellis_worker.registry import RegisteredModel
from trellis_worker.results import problems
from trellis_worker.results.rollups import plain
from trellis_worker.results.schemas import Portfolio


@dataclass(frozen=True)
class Book:
    """The portfolios a model can be run on, and the date of its data."""

    as_of_date: date
    portfolios: tuple[Portfolio, ...]


def read_book(model: RegisteredModel) -> Book:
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


def overlaid(base: Mapping[str, JsonValue], changes: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """`base` with `changes`, each by a field's name or its dotted path; a mapping given for a group changes the fields it
    names. A name the model lacks is kept, for Pydantic to validate."""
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
