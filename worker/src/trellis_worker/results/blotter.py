"""Shape the saved proposals and apply the model's filters for paper-order validation."""

from collections.abc import Hashable, Iterator, Mapping
from typing import cast

import pandas as pd
import pyarrow as pa
from fi_core.views.spec import RuleStatus, Side
from pydantic import JsonValue

from trellis_worker.registry import RegisteredModel
from trellis_worker.results import rollups
from trellis_worker.results.rollups import plain
from trellis_worker.results.schemas import Proposal

TICKS = 10_000
"""Ticks in a point of price. Prices are compared, and kept, as whole ticks."""
type Key = tuple[str, str]


def proposal_rows(table: pa.Table) -> pd.DataFrame:
    """Normalize prices to ticks and prepare the same search string for reads and order checks."""
    rows = plain_text(table.to_pandas())
    words = [rows[name].fillna("").astype(str) for name in rows.columns if rows[name].dtype == object]
    search = words[0].str.cat(pd.concat(words[1:], axis=1), sep="\n").str.casefold()
    return rows.assign(__ticks=(rows["limit_price"].astype("float64") * TICKS).round().astype("int64"), __search=search)


def proposals(model: RegisteredModel, tables: Mapping[str, pa.Table], rows: pd.DataFrame) -> Iterator[dict[str, JsonValue]]:
    panel = rollups.compliance_panel(model.spec)
    standing: dict[tuple[str, str], RuleStatus] = {}
    if panel is not None:
        checks = tables[panel.dataset].to_pandas()
        columns = (checks[name].astype(str) for name in ("portfolio_id", "rule_id", panel.status_column))
        standing = {(portfolio, rule): cast("RuleStatus", status) for portfolio, rule, status in zip(*columns, strict=True)}
    # Keep only one block of Python records in memory.
    for start in range(0, len(rows), 512):
        for record in rows.iloc[start : start + 512].to_dict("records"):
            proposal = _proposal(model, standing, record)
            row = cast("dict[str, JsonValue]", proposal.model_dump(mode="json"))
            row["_search"] = str(record["__search"])
            row["_net"] = proposal.net_money_usd * (1 if proposal.side == "Sell" else -1)
            row["_buy"] = proposal.face_usd if proposal.side == "Buy" else 0
            row["_sell"] = proposal.face_usd if proposal.side == "Sell" else 0
            yield row


def _proposal(model: RegisteredModel, standing: dict[tuple[str, str], RuleStatus], row: Mapping[Hashable, object]) -> Proposal:
    spec = model.spec.blotter
    text = {name: str(row[name]) for name in ("portfolio_id", "proposal_id", "bond_id")}
    badges = {badge.rule_id: standing.get((text["portfolio_id"], badge.rule_id)) for badge in spec.compliance_badges}
    return Proposal(
        **text,
        issuer_name=None if row.get("issuer_name") is None else str(row["issuer_name"]),
        side=cast("Side", row["side"]),
        face_usd=_whole(row["face_usd"]),
        limit_price=_whole(row["__ticks"]) / TICKS,
        net_money_usd=rollups.finite(row["net_money_usd"]) or 0.0,
        cost_usd=rollups.finite(row["cost_usd"]) or 0.0,
        extra={extra.column: plain(row[extra.column]) for extra in spec.extra_columns},
        compliance={rule: status for rule, status in badges.items() if status is not None},
        active_order_id=None,
        ordered_face_usd=None,
        order_status=None,
    )


def plain_text(frame: pd.DataFrame) -> pd.DataFrame:
    """`frame` with its dictionary columns as text, which compares and joins without regard to their codes."""
    changed = {
        str(name): frame[name].astype(object).where(frame[name].notna(), None) for name in frame.columns if isinstance(frame[name].dtype, pd.CategoricalDtype | pd.StringDtype)
    }
    return frame.assign(**changed)


def keys_of(rows: pd.DataFrame) -> list[Key]:
    return list(zip(rows["portfolio_id"].astype(str), rows["proposal_id"].astype(str), strict=True))


def _whole(value: object) -> int:
    return round(rollups.finite(value) or 0.0)
