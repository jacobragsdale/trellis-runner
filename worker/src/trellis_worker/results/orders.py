"""Validate and price paper tickets in the model Job. No order leaves the simulation."""

from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any, cast

import pandas as pd
from fi_core.views import BlotterSpec
from fi_core.views.spec import Side

from trellis_worker.registry import RegisteredModel
from trellis_worker.results import problems
from trellis_worker.results.blotter import TICKS, Key, keys_of
from trellis_worker.results.problems import FieldProblem, RefusedError, pointer
from trellis_worker.results.schemas import FilterOrderRequest, OrderRequest, Ticket


@dataclass(frozen=True)
class Offer:
    """A proposal as an order is held against it."""

    portfolio_id: str
    proposal_id: str
    bond_id: str
    issuer_name: str | None
    side: Side
    face_usd: int
    ticks: int
    net_cents: int
    """What the whole of it pays or raises, with accrued interest."""

    def cash_cents(self, face_usd: int, ticks: int) -> int:
        """What an order of part of it raises, or pays, which is negative: its share of the proposal's money, moved by how far
        its price is from the proposal's."""
        share = Decimal(self.net_cents) * face_usd / self.face_usd
        moved = Decimal(face_usd) * (ticks - self.ticks) / TICKS  # a point is a cent in the dollar
        cents = int((share + moved).to_integral_value())
        return cents if self.side == "Sell" else -cents


@dataclass(frozen=True)
class Check:
    """One guardrail, on one ticket."""

    rule: str
    passed: bool
    actual: str
    limit: str
    detail: str
    field: str
    """The ticket's field at fault when it fails."""


@dataclass(frozen=True)
class Placed:
    """A ticket held against its proposal: what was checked, and what it comes to."""

    offer: Offer
    face_usd: int
    ticks: int
    checks: list[Check]

    @property
    def cash_cents(self) -> int:
        return self.offer.cash_cents(self.face_usd, self.ticks)


class Guardrails:
    """A model's order rules, from its spec."""

    def __init__(self, spec: BlotterSpec) -> None:
        self.sides = spec.allowed_sides
        self.lot, self.least = spec.lot_increment_usd, spec.min_trade_usd
        self.tolerance = int(Decimal(str(spec.price_tolerance_pts)) * TICKS)

    def check(self, offer: Offer, face: int, ticks: int, side: Side) -> list[Check]:
        least = min(self.least, offer.face_usd)
        sides = " or ".join(self.sides)
        wrong_side = f"The proposal is to {offer.side.lower()}." if side != offer.side else f"The model's orders are to {sides.lower()} only."
        low, high = offer.ticks - self.tolerance, offer.ticks + self.tolerance
        return [
            Check("side", side == offer.side and side in self.sides, side, offer.side if offer.side in self.sides else sides, wrong_side, "side"),
            Check("lot", face % self.lot == 0, f"{face}", f"{self.lot}", f"Order in multiples of ${self.lot:,}.", "face_usd"),
            Check("least", face >= least, f"{face}", f"{least}", f"Order at least ${least:,}.", "face_usd"),
            Check("proposed", face <= offer.face_usd, f"{face}", f"{offer.face_usd}", f"No more than the ${offer.face_usd:,} proposed can be ordered.", "face_usd"),
            Check("price", low <= ticks <= high, _price(ticks), f"{_price(low)} to {_price(high)}", f"The limit must be from {_price(low)} to {_price(high)}.", "limit_price"),
        ]


def _price(ticks: int) -> str:
    return f"{ticks / TICKS:.4f}"


@dataclass
class _Refusals:
    """What is wrong with a batch: every ticket at fault, not only the first."""

    invalid: list[FieldProblem] = field(default_factory=list)
    taken: list[FieldProblem] = field(default_factory=list)

    def error(self, tickets: int) -> RefusedError | None:
        for found, make in ((self.invalid, problems.invalid), (self.taken, problems.conflict)):
            if found:
                return make(f"{found[0].detail} None of the {tickets} tickets was ordered." if tickets > 1 else found[0].detail, found)
        return None


# submitting


def _checked(rails: Guardrails, offer: Offer, ticket: Ticket, place: int, refusals: _Refusals) -> Placed:
    ticks = int(ticket.limit_price * TICKS)
    checks = rails.check(offer, ticket.face_usd, ticks, ticket.side or offer.side)
    failed = [check for check in checks if not check.passed]
    refusals.invalid += [FieldProblem(detail=f"{offer.proposal_id}: {check.detail}", pointer=pointer("tickets", place, check.field)) for check in failed]
    return Placed(offer, ticket.face_usd, ticks, checks)


def _offers(rows: pd.DataFrame) -> dict[Key, Offer]:
    issuers = cast("Iterable[str | None]", rows["issuer_name"] if "issuer_name" in rows.columns else [None] * len(rows))
    columns = zip(keys_of(rows), rows["bond_id"].astype(str), issuers, rows["side"], rows["face_usd"], rows["__ticks"], rows["net_money_usd"], strict=True)
    return {key: Offer(*key, bond, issuer, cast("Side", side), round(face), int(ticks), round(net * 100)) for key, bond, issuer, side, face, ticks, net in columns}


def _matching(rows: pd.DataFrame, query: FilterOrderRequest) -> pd.DataFrame:
    if query.portfolio_id is not None:
        rows = rows[rows["portfolio_id"] == query.portfolio_id]
    if query.side is not None:
        rows = rows[rows["side"] == query.side]
    if query.search is not None:
        rows = rows[rows["__search"].str.contains(query.search.strip().casefold(), regex=False)]
    return rows


def decide(model: RegisteredModel, rows: pd.DataFrame, raw: dict[str, Any], occupied: set[Key], *, filtered: bool) -> list[dict[str, Any]]:
    """Make a paper batch on the version of the order book supplied by the runner."""
    rails = Guardrails(model.spec.blotter)
    placed: list[Placed] = []
    if filtered:
        query = FilterOrderRequest.model_validate(raw)
        for key, offer in _offers(_matching(rows, query)).items():
            if key in occupied:
                continue
            checks = rails.check(offer, offer.face_usd, offer.ticks, offer.side)
            if any(not one.passed for one in checks):
                raise problems.invalid("A filtered proposal fails the model's order policy.")
            placed.append(Placed(offer, offer.face_usd, offer.ticks, checks))
        if not placed or (query.expected_count is not None and len(placed) != query.expected_count):
            raise problems.conflict("The set of available proposals changed. Refresh the blotter.")
    else:
        batch = OrderRequest.model_validate(raw)
        offers = _offers(rows)
        refused = _Refusals()
        seen: set[Key] = set()
        for i, ticket in enumerate(batch.tickets):
            key = ticket.portfolio_id, ticket.proposal_id
            if key in seen or key not in offers:
                refused.invalid.append(FieldProblem(detail="Duplicate or unknown proposal.", pointer=pointer("tickets", i, "proposal_id")))
                continue
            if key in occupied:
                refused.taken.append(FieldProblem(detail="This proposal already has an active order.", pointer=pointer("tickets", i, "proposal_id")))
            seen.add(key)
            placed.append(_checked(rails, offers[key], ticket, i, refused))
        if error := refused.error(len(batch.tickets)):
            raise error
    return [
        {
            "portfolio_id": item.offer.portfolio_id,
            "proposal_id": item.offer.proposal_id,
            "bond_id": item.offer.bond_id,
            "issuer_name": item.offer.issuer_name,
            "side": item.offer.side,
            "face_usd": item.face_usd,
            "proposed_face_usd": item.offer.face_usd,
            "limit_price": item.ticks / TICKS,
            "proposed_price": item.offer.ticks / TICKS,
            "est_net_usd": item.cash_cents / 100,
            "cents": item.cash_cents,
            "checks": [asdict(check) for check in item.checks],
        }
        for item in placed
    ]
