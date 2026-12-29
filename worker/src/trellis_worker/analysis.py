"""What a model's `build_analysis_datasets` is given and returns: a saved run in, and Arrow tables out, each with its row
model's titles, descriptions and `basis.format` metadata, and its repeated text dictionary-encoded.

Pure: it reads a run already opened, so a model may import it."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Protocol

import pandas as pd
import pyarrow as pa
from trellis import Metrics, Row
from trellis.frames import arrow_schema, stacked_schema

SLACK = 1e-6

UNIQUE_TEXT = frozenset({"proposal_id", "lot_id", "pair_id"})
"""Columns whose text hardly repeats, so a dictionary would only add to them."""


class SavedTables(Protocol):
    def __getitem__(self, key: str, /) -> pd.DataFrame: ...


class SavedRun(Protocol):
    """The part of `trellis.OpenedRun` that analysis reads."""

    @property
    def inputs(self) -> SavedTables: ...
    @property
    def tables(self) -> SavedTables: ...
    @property
    def metrics(self) -> pd.DataFrame: ...
    @property
    def portfolios(self) -> pd.DataFrame: ...
    @property
    def reasons(self) -> pd.DataFrame: ...


@dataclass(frozen=True)
class Resource:
    """One thing the portfolios of a stateful run share, and how much of it a state holds."""

    id: str
    label: str
    amount: float
    unit: str


def analysis_schema(row: type[Row], *, per_portfolio: bool = True) -> pa.Schema:
    """`row`'s Arrow schema, after `portfolio_id` where its rows are a portfolio's, with every text column but the unique
    ones a dictionary."""
    schema = stacked_schema(row) if per_portfolio else arrow_schema(row)
    for place, field in enumerate(schema):
        if pa.types.is_string(field.type) and field.name not in UNIQUE_TEXT:
            schema = schema.set(place, field.with_type(pa.dictionary(pa.int32(), pa.string())))
    return schema


def arrow(row: type[Row], frame: pd.DataFrame, *, per_portfolio: bool = True) -> pa.Table:
    """`frame`, whose columns include `row`'s, and `portfolio_id` where its rows are a portfolio's, as the table a view
    reads."""
    schema = analysis_schema(row, per_portfolio=per_portfolio)
    if missing := [name for name in schema.names if name not in frame.columns]:
        msg = f"a frame for {row.__name__} lacks {missing}"
        raise ValueError(msg)
    columns = [_column(frame[field.name], field) for field in schema]
    return pa.Table.from_arrays(columns, schema=schema)


def _column(values: pd.Series, field: pa.Field) -> pa.Array:
    if values.isna().all():
        return pa.nulls(len(values), field.type)
    if pa.types.is_dictionary(field.type):
        # through text: a categorical's own dictionary may order, or index, its values otherwise
        return pa.array(values.astype("str").where(values.notna(), None), type=pa.string()).dictionary_encode().cast(field.type)
    return pa.array(values, type=field.type, from_pandas=True)


def wide_metrics(run: SavedRun, metrics: type[Metrics], row: type[Row] | None = None) -> pd.DataFrame:
    """A row per accepted portfolio and a column per metric of the model's `metrics`, or per one `row` also has. A run
    that accepted no portfolio has the same columns, and no rows."""
    names = [name for name in metrics.model_fields if row is None or name in row.model_fields]
    accepted = run.portfolios.loc[run.portfolios["status"] == "accepted", "portfolio_id"]
    found = run.metrics[run.metrics["portfolio_id"].isin(accepted) & run.metrics["metric"].isin(names)]
    wide = found.pivot(index="portfolio_id", columns="metric", values="value").rename_axis(columns=None)  # noqa: PD010 -- `pivot` refuses a repeated metric, which `pivot_table` averages
    return wide.reindex(columns=names).astype("float64").reset_index()


def first_reasons(run: SavedRun) -> dict[str, str]:
    """The first reason each rejected portfolio was given."""
    found = run.reasons.drop_duplicates("portfolio_id")
    return dict(zip(found["portfolio_id"].astype(str), found["reason"].astype(str), strict=True))


def tables(rows: Mapping[str, tuple[type[Row], pd.DataFrame]], *, run_wide: Collection[str] = ()) -> dict[str, pa.Table]:
    """Each named frame as Arrow. The rows of a `run_wide` one belong to the run, not to a portfolio."""
    return {name: arrow(row, frame, per_portfolio=name not in run_wide) for name, (row, frame) in rows.items()}
