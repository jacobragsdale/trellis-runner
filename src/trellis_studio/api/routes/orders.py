"""Paper orders of a run's proposals."""

from http import HTTPStatus

from fastapi import APIRouter

from trellis_studio.api import orders
from trellis_studio.api.problems import answers
from trellis_studio.api.schemas import BatchReceipt, CancelReceipt, CancelRequest, FilterOrderRequest, Identifier, OrderPage, OrderRequest, OrderStatus, RecordId
from trellis_studio.api.studio import CurrentStudio, Limit, Offset, Search
from trellis_studio.views.spec import Side

router = APIRouter(prefix="/orders", tags=["orders"])
REFUSABLE = answers(HTTPStatus.NOT_FOUND, HTTPStatus.CONFLICT)


@router.get("")
def list_orders(
    studio: CurrentStudio,
    *,
    run_id: RecordId | None = None,
    model_id: Identifier | None = None,
    status: OrderStatus | None = None,
    side: Side | None = None,
    search: Search = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> OrderPage:
    """Orders, newest first, with the counts and cash of those that match."""
    given = {"orders.run_id": run_id, "runs.model_id": model_id, "orders.side": side}
    return orders.listed(studio.db, {name: value for name, value in given.items() if value is not None}, search=search, status=status, limit=limit, offset=offset)


@router.post("", status_code=HTTPStatus.CREATED, responses=REFUSABLE)
def create_orders(request: OrderRequest, studio: CurrentStudio) -> BatchReceipt:
    """Order up to a thousand proposals of a run, all or none. A 422 names every ticket at fault, and why."""
    _, blotter = studio.blotter(request.run_id)
    return orders.submit(studio.db, blotter, request)


@router.post("/from-filter", status_code=HTTPStatus.CREATED, responses=REFUSABLE)
def create_orders_from_filter(request: FilterOrderRequest, studio: CurrentStudio) -> BatchReceipt:
    """Order every proposal that matches and has no active order, however many, each at its full face and own price."""
    _, blotter = studio.blotter(request.run_id)
    return orders.submit_filtered(studio.db, blotter, request)


@router.post("/cancel-batch", responses=REFUSABLE)
def cancel_orders(request: CancelRequest, studio: CurrentStudio) -> CancelReceipt:
    """Cancel every order given, or none."""
    return orders.cancel(studio.db, request.order_ids)


@router.post("/{order_id}/cancel", responses=REFUSABLE)
def cancel_order(order_id: RecordId, studio: CurrentStudio) -> CancelReceipt:
    """Cancel an active order, so its proposal can be ordered again."""
    return orders.cancel(studio.db, [order_id])
