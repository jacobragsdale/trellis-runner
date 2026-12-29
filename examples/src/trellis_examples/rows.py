"""Reading values out of a frame one row at a time with their types, and the values of a `Literal`."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import SupportsFloat, cast, get_args

import pandas as pd


@dataclass(frozen=True, slots=True)
class Record:
    """One row of a frame. Its columns were checked against their `Row` when they were loaded."""

    values: Mapping[str, object]

    def number(self, name: str) -> float:
        return float(cast("SupportsFloat", self.values[name]))

    def whole(self, name: str) -> int:
        return int(self.number(name))

    def text(self, name: str) -> str:
        return str(self.values[name])

    def text_or_none(self, name: str) -> str | None:
        value = self.values[name]
        return None if value is None or value != value else str(value)  # noqa: PLR0124 -- NaN alone is not itself

    def flag(self, name: str) -> bool:
        return bool(self.values[name])


def records(frame: pd.DataFrame) -> Iterator[Record]:
    """Each row of `frame`, in order."""
    names = [str(name) for name in frame.columns]
    for values in frame.itertuples(index=False, name=None):
        yield Record(dict(zip(names, values, strict=True)))


def only(frame: pd.DataFrame) -> Record:
    """The one row of `frame`, such as a portfolio's own in the listing."""
    [row] = records(frame)
    return row


def choices(literal: object) -> tuple[str, ...]:
    """The values of a `Literal`, or of an alias of one, in the order it lists them."""
    return tuple(str(value) for value in get_args(getattr(literal, "__value__", literal)))
