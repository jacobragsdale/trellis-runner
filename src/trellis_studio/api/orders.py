"""Paper orders. A batch is checked whole against the model's own guardrails, its spec's `blotter`, and is either all
recorded or not at all. The audit keeps the checks of every order, and those of each ticket that had a batch refused.

Prices are compared as whole 1/10,000 point ticks and cash is added in whole cents, so no rounding decides an order.

PORT: nothing leaves this process. To route orders, send a recorded batch on from `submit`, by `batch_id`, and have the
venue's answers move each order's status on. PORT: there is no sign-in either: record who submitted and cancelled, and
check that they may, once the API knows who is asking."""

import hashlib
import json
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Self, cast

from pydantic import BaseModel

from trellis_studio.api import problems, records
from trellis_studio.api.blotter import TICKS, Blotter, Key, ProposalFilter, keys_of, orders_of
from trellis_studio.api.db import Database, now
from trellis_studio.api.problems import FieldProblem, RefusedError, pointer
from trellis_studio.api.schemas import BatchReceipt, CancelReceipt, FilterOrderRequest, Order, OrderPage, OrderRequest, OrderStatus, Ticket
from trellis_studio.views import BlotterSpec
from trellis_studio.views.spec import Side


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

    invalid: list[FieldProblem]
    taken: list[FieldProblem]
    audit: list[tuple[str, str, list[Check]]]

    @classmethod
    def none(cls) -> Self:
        return cls([], [], [])

    def error(self, tickets: int) -> RefusedError | None:
        for found, make in ((self.invalid, problems.invalid), (self.taken, problems.conflict)):
            if found:
                return make(f"{found[0].detail} None of the {tickets} tickets was ordered." if tickets > 1 else found[0].detail, found)
        return None


# submitting


def submit(db: Database, blotter: Blotter, request: OrderRequest) -> BatchReceipt:
    """Order each ticket, or none."""
    offers = _offers(blotter)
    rails = Guardrails(blotter.model.spec.blotter)
    refusals, placed, seen = _Refusals.none(), list[Placed](), set[Key]()
    for place, ticket in enumerate(request.tickets):
        key = (ticket.portfolio_id, ticket.proposal_id)
        offer = offers.get(key)
        if offer is None or key in seen:
            why = "is in this batch twice" if key in seen else "is not proposed for an accepted portfolio of this run"
            refusals.invalid.append(FieldProblem(detail=f"{ticket.proposal_id} {why}.", pointer=pointer("tickets", place, "proposal_id")))
            continue
        seen.add(key)
        placed.append(_checked(rails, offer, ticket, place, refusals))
    digest = _digest(request)
    try:
        with db.write() as connection:
            if (made := _made_before(connection, request.idempotency_key, digest)) is not None:
                return made
            _orderable(records.run_row(connection, request.run_id))
            ordered = orders_of(connection, request.run_id)
            for place, one in enumerate(request.tickets):
                if (held := ordered.get((one.portfolio_id, one.proposal_id))) is not None and held.status == "Active":
                    refusals.taken.append(FieldProblem(detail=f"{one.proposal_id} already has an active order, {held.order_id}.", pointer=pointer("tickets", place, "proposal_id")))
            if (error := refusals.error(len(request.tickets))) is not None:
                raise error
            return _record(connection, request.run_id, placed, request.idempotency_key, digest)
    except RefusedError:
        _audit_refusal(db, request.run_id, refusals)
        raise


def submit_filtered(db: Database, blotter: Blotter, request: FilterOrderRequest) -> BatchReceipt:
    """Order every matching proposal with no active order, or none. Which those are is settled inside the transaction, so an
    order placed a moment before is not placed twice."""
    offers, rails, digest, refusals = _offers(blotter), Guardrails(blotter.model.spec.blotter), _digest(request), _Refusals.none()
    wanted = ProposalFilter(portfolio_id=request.portfolio_id, side=request.side, search=request.search, order_state="unordered")
    try:
        with db.write() as connection:
            if (made := _made_before(connection, request.idempotency_key, digest)) is not None:
                return made
            _orderable(records.run_row(connection, request.run_id))
            keys = keys_of(blotter.matching(wanted, orders_of(connection, request.run_id)))
            if request.expected_count is not None and request.expected_count != len(keys):
                raise problems.conflict(f"{len(keys):,} proposals match and have no order, not the {request.expected_count:,} expected. Look again before ordering them.")
            if not keys:
                raise problems.invalid("No proposal without an active order matches, so there is nothing to order.")
            placed = [_whole_order(rails, offers[key], refusals) for key in keys]
            if (error := refusals.error(len(placed))) is not None:
                raise error
            return _record(connection, request.run_id, placed, request.idempotency_key, digest)
    except RefusedError:
        _audit_refusal(db, request.run_id, refusals)
        raise


def _whole_order(rails: Guardrails, offer: Offer, refusals: _Refusals) -> Placed:
    """A proposal ordered as it is, which only a model that breaks its own spec's guardrails can have refused."""
    checks = rails.check(offer, offer.face_usd, offer.ticks, offer.side)
    failed = [check for check in checks if not check.passed]
    refusals.invalid += [FieldProblem(detail=f"{offer.proposal_id}: {check.detail}") for check in failed]
    refusals.audit += [(offer.portfolio_id, offer.proposal_id, checks)] if failed else []
    return Placed(offer, offer.face_usd, offer.ticks, checks)


def _checked(rails: Guardrails, offer: Offer, ticket: Ticket, place: int, refusals: _Refusals) -> Placed:
    ticks = int(ticket.limit_price * TICKS)
    checks = rails.check(offer, ticket.face_usd, ticks, ticket.side or offer.side)
    failed = [check for check in checks if not check.passed]
    refusals.invalid += [FieldProblem(detail=f"{offer.proposal_id}: {check.detail}", pointer=pointer("tickets", place, check.field)) for check in failed]
    refusals.audit += [(offer.portfolio_id, offer.proposal_id, checks)] if failed else []
    return Placed(offer, ticket.face_usd, ticks, checks)


def _offers(blotter: Blotter) -> dict[Key, Offer]:
    rows = blotter.rows
    issuers = cast("Iterable[str | None]", rows["issuer_name"] if "issuer_name" in rows.columns else [None] * len(rows))
    columns = zip(keys_of(rows), rows["bond_id"].astype(str), issuers, rows["side"], rows["face_usd"], rows["__ticks"], rows["net_money_usd"], strict=True)
    return {key: Offer(*key, bond, issuer, cast("Side", side), round(face), int(ticks), round(net * 100)) for key, bond, issuer, side, face, ticks, net in columns}


def _orderable(run: sqlite3.Row) -> None:
    if run["status"] not in records.ORDERABLE:
        raise problems.conflict(f"{records.run_code(run['id'])} is {run['status'].lower()}: only a run that accepted a portfolio can supply orders.")


def _digest(request: BaseModel) -> str:
    """What was asked, less the key it was asked by."""
    return hashlib.sha256(json.dumps(request.model_dump(mode="json", exclude={"idempotency_key"}), sort_keys=True).encode()).hexdigest()


def _made_before(connection: sqlite3.Connection, key: str | None, digest: str) -> BatchReceipt | None:
    """The batch this key already made. The same key on other tickets is a mistake, not a retry."""
    if key is None:
        return None
    batch = connection.execute("SELECT * FROM order_batches WHERE idempotency_key = ?", (key,)).fetchone()
    if batch is None:
        return None
    if batch["request_hash"] != digest:
        raise problems.conflict(
            f"The idempotency key {key!r} was used for another batch, {batch['id']}.",
            [FieldProblem(detail="Give this batch a key of its own.", pointer=pointer("idempotency_key"))],
        )
    return _receipt(connection, batch, replay=True)


def _record(connection: sqlite3.Connection, run_id: int, placed: Sequence[Placed], key: str | None, digest: str) -> BatchReceipt:
    at = now()
    batch = connection.execute(
        "INSERT INTO order_batches (run_id, idempotency_key, request_hash, ticket_count, gross_face_usd, est_net_cents, created_at) VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING *",
        (run_id, key, digest, len(placed), sum(one.face_usd for one in placed), sum(one.cash_cents for one in placed), at),
    ).fetchone()
    audit = []
    for one in placed:
        offer = one.offer
        order_id = connection.execute(
            """INSERT INTO orders (batch_id, run_id, portfolio_id, proposal_id, bond_id, issuer_name, side, face_usd, proposed_face_usd,
                                   limit_ticks, proposed_ticks, est_net_cents, submitted_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                batch["id"],
                run_id,
                offer.portfolio_id,
                offer.proposal_id,
                offer.bond_id,
                offer.issuer_name,
                offer.side,
                one.face_usd,
                offer.face_usd,
                one.ticks,
                offer.ticks,
                one.cash_cents,
                at,
            ),
        ).lastrowid
        audit.append((at, "submitted", run_id, order_id, offer.portfolio_id, offer.proposal_id, _dumped(one.checks)))
    _write_audit(connection, audit)
    return _receipt(connection, batch, replay=False)


def _receipt(connection: sqlite3.Connection, batch: sqlite3.Row, *, replay: bool) -> BatchReceipt:
    return BatchReceipt(
        batch_id=batch["id"],
        run_id=batch["run_id"],
        order_ids=[row["id"] for row in connection.execute("SELECT id FROM orders WHERE batch_id = ? ORDER BY id", (batch["id"],))],
        ticket_count=batch["ticket_count"],
        gross_face_usd=batch["gross_face_usd"],
        est_net_usd=batch["est_net_cents"] / 100,
        idempotent_replay=replay,
    )


def _audit_refusal(db: Database, run_id: int, refusals: _Refusals) -> None:
    """Record the checks a refused batch failed, apart from the transaction that undid it."""
    if refusals.audit:
        at = now()
        with db.write() as connection:
            _write_audit(connection, [(at, "refused", run_id, None, portfolio, proposal, _dumped(checks)) for portfolio, proposal, checks in refusals.audit])


def _write_audit(connection: sqlite3.Connection, rows: Iterable[tuple[object, ...]]) -> None:
    connection.executemany("INSERT INTO compliance_audit (at, action, run_id, order_id, portfolio_id, proposal_id, checks) VALUES (?, ?, ?, ?, ?, ?, ?)", rows)


def _dumped(checks: Sequence[Check]) -> str:
    return json.dumps([{name: value for name, value in asdict(check).items() if name in {"rule", "passed", "actual", "limit"}} for check in checks])


# cancelling


def cancel(db: Database, order_ids: Sequence[int]) -> CancelReceipt:
    """Cancel every one of `order_ids`, or none. Each proposal can then be ordered again, and the order stays on record."""
    wanted, at = list(dict.fromkeys(order_ids)), now()
    with db.write() as connection:
        found: dict[int, sqlite3.Row] = {}
        for order_id in wanted:
            row = connection.execute("SELECT id, run_id, portfolio_id, proposal_id, status FROM orders WHERE id = ?", (order_id,)).fetchone()
            if row is None:
                raise problems.not_found(f"There is no order {order_id}.")
            if row["status"] != "Active":
                raise problems.conflict(f"Order {order_id} is already cancelled." + (" None of the orders given was cancelled." if len(wanted) > 1 else ""))
            found[order_id] = row
        connection.executemany("UPDATE orders SET status = 'Cancelled', cancelled_at = ? WHERE id = ?", [(at, order_id) for order_id in wanted])
        _write_audit(connection, [(at, "cancelled", row["run_id"], order_id, row["portfolio_id"], row["proposal_id"], "[]") for order_id, row in found.items()])
    return CancelReceipt(order_ids=wanted, cancelled_count=len(wanted))


# listing


def listed(db: Database, filters: Mapping[str, object], *, search: str | None, status: OrderStatus | None, limit: int, offset: int) -> OrderPage:
    """A page of orders, newest first. `filters` are columns and the value each must have."""
    clauses, values = [f"{column} = :{column.replace('.', '_')}" for column in filters], {column.replace(".", "_"): value for column, value in filters.items()}
    if search is not None:
        columns = ("orders.portfolio_id", "orders.proposal_id", "orders.bond_id", "COALESCE(orders.issuer_name, '')")
        clauses.append("(" + " OR ".join(f"instr(casefold({column}), :search) > 0" for column in columns) + ")")
        values["search"] = search.casefold()
    source = "FROM orders JOIN runs ON runs.id = orders.run_id"
    matching = f"{source} WHERE {' AND '.join(clauses)}" if clauses else source
    with db.read() as connection:
        total = connection.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        counts = connection.execute(
            f"""SELECT COALESCE(SUM(orders.status = 'Active'), 0) AS active, COALESCE(SUM(orders.status = 'Cancelled'), 0) AS cancelled,
                COALESCE(SUM(CASE WHEN orders.status = 'Active' THEN orders.face_usd END), 0) AS face,
                COALESCE(SUM(CASE WHEN orders.status = 'Active' THEN orders.est_net_cents END), 0) AS cents
                {matching}""",
            values,
        ).fetchone()
        also = "" if status is None else f"{' AND' if clauses else ' WHERE'} orders.status = :status"
        rows = connection.execute(
            f"SELECT orders.*, runs.model_id {matching}{also} ORDER BY orders.id DESC LIMIT :limit OFFSET :offset", values | {"status": status, "limit": limit, "offset": offset}
        ).fetchall()
    return OrderPage(
        items=[_order(row) for row in rows],
        total_count=total,
        filtered_count=counts["active"] + counts["cancelled"] if status is None else counts[status.lower()],
        limit=limit,
        offset=offset,
        active_count=counts["active"],
        cancelled_count=counts["cancelled"],
        active_gross_face_usd=counts["face"],
        active_est_net_usd=counts["cents"] / 100,
    )


def _order(row: sqlite3.Row) -> Order:
    same = (
        "id",
        "batch_id",
        "run_id",
        "model_id",
        "portfolio_id",
        "proposal_id",
        "bond_id",
        "issuer_name",
        "side",
        "face_usd",
        "proposed_face_usd",
        "status",
        "submitted_at",
        "cancelled_at",
    )
    return Order(
        **{name: row[name] for name in same},
        run_code=records.run_code(row["run_id"]),
        limit_price=row["limit_ticks"] / TICKS,
        proposed_price=row["proposed_ticks"] / TICKS,
        est_net_usd=row["est_net_cents"] / 100,
    )
