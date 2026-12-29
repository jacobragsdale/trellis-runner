"""Shape the saved proposals and apply the model's filters for paper-order validation."""

from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from typing import cast

import numpy as np
import pandas as pd
from fi_core.views.spec import RuleStatus, Side

from trellis_worker.registry import StudioModel
from trellis_worker.results import rollups
from trellis_worker.results.cache import Cache
from trellis_worker.results.rollups import plain
from trellis_worker.results.schemas import OrderState, OrderStatus, Proposal, ProposalPage
from trellis_worker.results.snapshots import Snapshots

TICKS = 10_000
"""Ticks in a point of price. Prices are compared, and kept, as whole ticks."""
_SEARCH, _TICKS = "__search", "__ticks"
_ORDER_ID, _ORDERED, _STATUS = "active_order_id", "ordered_face_usd", "order_status"

type Key = tuple[str, str]
"""A proposal of a run: its portfolio, and its own id."""


@dataclass(frozen=True)
class ProposalFilter:
    portfolio_id: str | None = None
    side: Side | None = None
    search: str | None = None
    order_state: OrderState = "all"


@dataclass(frozen=True)
class Ordered:
    """What has been ordered of a proposal."""

    status: OrderStatus
    order_id: int | None
    face_usd: int | None


@dataclass(frozen=True)
class Blotter:
    """The proposals of one finished run."""

    model: StudioModel
    rows: pd.DataFrame
    """Every column of the spec's blotter dataset, text as plain text, with the price in ticks and the text to search."""
    standing: dict[tuple[str, str], RuleStatus]
    """How each portfolio stands on each rule."""

    def matching(self, wanted: ProposalFilter, orders: dict[Key, Ordered]) -> pd.DataFrame:
        """The rows that pass a filter, each with its order's id, face and status."""
        rows, keep = self.rows, np.ones(len(self.rows), dtype=bool)
        if wanted.portfolio_id is not None:
            keep &= (rows["portfolio_id"] == wanted.portfolio_id).to_numpy()
        if wanted.side is not None:
            keep &= (rows["side"] == wanted.side).to_numpy()
        if wanted.search is not None:
            keep &= rows[_SEARCH].str.contains(wanted.search.casefold(), regex=False).to_numpy()
        found = rows[keep]
        ordered = [orders.get(key) for key in keys_of(found)]
        found = found.assign(
            **{
                _ORDER_ID: pd.Series([None if one is None else one.order_id for one in ordered], index=found.index, dtype="Int64"),
                _ORDERED: pd.Series([None if one is None else one.face_usd for one in ordered], index=found.index, dtype="Int64"),
                _STATUS: pd.Series([None if one is None else one.status for one in ordered], index=found.index, dtype="object"),
            }
        )
        if wanted.order_state == "all":
            return found
        active = found[_ORDER_ID].notna()
        return found[active if wanted.order_state == "ordered" else ~active]

    def page(self, found: pd.DataFrame, *, limit: int, offset: int) -> ProposalPage:
        face, buys = found["face_usd"], found["side"] == "Buy"
        buy, sell = int(face[buys].sum()), int(face[~buys].sum())
        return ProposalPage(
            items=[self._proposal(row) for row in found.iloc[offset : offset + limit].to_dict("records")],
            total_count=len(self.rows),
            filtered_count=len(found),
            limit=limit,
            offset=offset,
            buy_face_usd=buy,
            sell_face_usd=sell,
            gross_face_usd=buy + sell,
            est_cost_usd=float(found["cost_usd"].sum()),
            est_net_usd=float(found["net_money_usd"].where(~buys, -found["net_money_usd"]).sum()),
        )

    def _proposal(self, row: Mapping[Hashable, object]) -> Proposal:
        spec = self.model.spec.blotter
        text = {name: str(row[name]) for name in ("portfolio_id", "proposal_id", "bond_id")}
        standing = {badge.rule_id: self.standing.get((text["portfolio_id"], badge.rule_id)) for badge in spec.compliance_badges}
        return Proposal(
            **text,
            issuer_name=None if row.get("issuer_name") is None else str(row["issuer_name"]),
            side=cast("Side", row["side"]),
            face_usd=_whole(row["face_usd"]),
            limit_price=_whole(row[_TICKS]) / TICKS,
            net_money_usd=rollups.finite(row["net_money_usd"]) or 0.0,
            cost_usd=rollups.finite(row["cost_usd"]) or 0.0,
            extra={extra.column: plain(row[extra.column]) for extra in spec.extra_columns},
            compliance={rule: status for rule, status in standing.items() if status is not None},
            active_order_id=_whole_or_none(row[_ORDER_ID]),
            ordered_face_usd=_whole_or_none(row[_ORDERED]),
            order_status=cast("OrderStatus | None", plain(row[_STATUS])),
        )


class Blotters:
    """The blotter of each run in use."""

    def __init__(self, snapshots: Snapshots) -> None:
        self._snapshots = snapshots
        self._found: Cache[str, Blotter] = Cache(16)

    def of(self, model: StudioModel, snapshot_id: str) -> Blotter:
        return self._found.get(snapshot_id, lambda: self._read(model, snapshot_id))

    def _read(self, model: StudioModel, snapshot_id: str) -> Blotter:
        tables = self._snapshots.tables(model, snapshot_id)
        panel = rollups.compliance_panel(model.spec)
        rows = plain_text(tables[model.spec.blotter.dataset].to_pandas())
        words = [rows[name].fillna("").astype(str) for name in rows.columns if rows[name].dtype == object]
        searched = words[0].str.cat(pd.concat(words[1:], axis=1), sep="\n").str.casefold()  # always some: a proposal has ids
        rows = rows.assign(**{_TICKS: (rows["limit_price"].astype("float64") * TICKS).round().astype("int64"), _SEARCH: searched})
        checks = pd.DataFrame() if panel is None else tables[panel.dataset].to_pandas()
        standing: dict[tuple[str, str], RuleStatus] = {}
        if panel is not None and "rule_id" in checks.columns:
            columns = (checks[name].astype(str) for name in ("portfolio_id", "rule_id", panel.status_column))
            standing = {(portfolio, rule): cast("RuleStatus", status) for portfolio, rule, status in zip(*columns, strict=True)}
        return Blotter(model, rows, standing)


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


def _whole_or_none(value: object) -> int | None:
    return None if value is None or value is pd.NA else _whole(value)
