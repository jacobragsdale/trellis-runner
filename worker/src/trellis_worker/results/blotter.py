"""Shape the saved proposals and apply the model's filters for paper-order validation."""

from collections.abc import Iterator, Mapping
from itertools import repeat
from typing import cast

import numpy as np
import pandas as pd
import pyarrow as pa
from fi_core.views.spec import RuleStatus
from pydantic import JsonValue, TypeAdapter

from trellis_worker.registry import RegisteredModel
from trellis_worker.results import rollups
from trellis_worker.results.schemas import Proposal

TICKS = 10_000
"""Ticks in a point of price. Prices are compared, and kept, as whole ticks."""
BLOCK = 4_096
"""How many proposals are made into Python records at once."""
type Key = tuple[str, str]
_PROPOSALS = TypeAdapter(list[Proposal])


def proposal_rows(table: pa.Table) -> pd.DataFrame:
    """Normalize prices to ticks and prepare the same search string for reads and order checks."""
    rows = plain_text(table.to_pandas())
    words = [_words(rows[name]) for name in rows.columns if rows[name].dtype == object]
    search = pd.Series(["\n".join(found).casefold() for found in zip(*words, strict=True)], index=rows.index, dtype=object)
    return rows.assign(__ticks=(rows["limit_price"].astype("float64") * TICKS).round().astype("int64"), __search=search)


def _words(values: pd.Series) -> list[str]:
    return ["" if missing else str(value) for value, missing in zip(values.tolist(), values.isna().tolist(), strict=True)]


def proposals(model: RegisteredModel, tables: Mapping[str, pa.Table], rows: pd.DataFrame) -> Iterator[dict[str, JsonValue]]:
    panel = rollups.compliance_panel(model.spec)
    standing: dict[tuple[str, str], RuleStatus] = {}
    if panel is not None:
        checks = tables[panel.dataset].to_pandas()
        columns = (checks[name].astype(str).tolist() for name in ("portfolio_id", "rule_id", panel.status_column))
        standing = {(portfolio, rule): cast("RuleStatus", status) for portfolio, rule, status in zip(*columns, strict=True)}
    # Keep only one block of Python records in memory.
    for start in range(0, len(rows), BLOCK):
        block = rows.iloc[start : start + BLOCK]
        found = _PROPOSALS.validate_python(_proposals(model, standing, block))
        dumped = cast("list[dict[str, JsonValue]]", _PROPOSALS.dump_python(found, mode="json"))
        for proposal, row, search in zip(found, dumped, block["__search"].tolist(), strict=True):
            row["_search"] = search
            row["_net"] = proposal.net_money_usd * (1 if proposal.side == "Sell" else -1)
            row["_buy"] = proposal.face_usd if proposal.side == "Buy" else 0
            row["_sell"] = proposal.face_usd if proposal.side == "Sell" else 0
            yield row


def _proposals(model: RegisteredModel, standing: Mapping[tuple[str, str], RuleStatus], rows: pd.DataFrame) -> list[dict[str, object]]:
    """Each row as `Proposal`'s fields, read a column at a time: a row's own cells cost a type check each to take out."""
    spec = model.spec.blotter
    portfolios = rows["portfolio_id"].astype(str).tolist()
    badges = [badge.rule_id for badge in spec.compliance_badges]
    names = [extra.column for extra in spec.extra_columns]
    extras = zip(*(rollups.plains(rows[name]) for name in names), strict=True) if names else repeat((), len(rows))
    columns = {
        "portfolio_id": portfolios,
        "proposal_id": rows["proposal_id"].astype(str).tolist(),
        "bond_id": rows["bond_id"].astype(str).tolist(),
        "issuer_name": [None if name is None else str(name) for name in rows["issuer_name"].tolist()] if "issuer_name" in rows else repeat(None, len(rows)),
        "side": rows["side"].tolist(),
        "face_usd": [round(face) for face in _finite(rows["face_usd"])],
        "limit_price": (rows["__ticks"] / TICKS).tolist(),
        "net_money_usd": _finite(rows["net_money_usd"]),
        "cost_usd": _finite(rows["cost_usd"]),
        "extra": (dict(zip(names, values, strict=True)) for values in extras),
        "compliance": ({rule: status for rule in badges if (status := standing.get((portfolio, rule))) is not None} for portfolio in portfolios),
    }
    unordered = {"active_order_id": None, "ordered_face_usd": None, "order_status": None}
    return [dict(zip(columns, values, strict=True)) | unordered for values in zip(*columns.values(), strict=True)]


def _finite(values: pd.Series) -> list[float]:
    """A column of numbers, with 0 for one JSON cannot hold."""
    found = values.to_numpy(dtype="float64", na_value=np.nan)
    return cast("list[float]", np.where(np.isfinite(found), found, 0.0).tolist())


def plain_text(frame: pd.DataFrame) -> pd.DataFrame:
    """`frame` with its dictionary columns as text, which compares and joins without regard to their codes."""
    changed = {
        str(name): frame[name].astype(object).where(frame[name].notna(), None) for name in frame.columns if isinstance(frame[name].dtype, pd.CategoricalDtype | pd.StringDtype)
    }
    return frame.assign(**changed)


def keys_of(rows: pd.DataFrame) -> list[Key]:
    return list(zip(rows["portfolio_id"].astype(str), rows["proposal_id"].astype(str), strict=True))
