"""The rows of a taxed muni account: who the client is to the tax authorities, and the lots it holds."""

from datetime import date
from typing import Annotated

from pydantic import Field
from trellis import Id, Row

from trellis_examples.datasets.fields import Price, Usd, Yield
from trellis_examples.datasets.munis import State


class TaxedClient(Row):
    """A client account, with its tax rates and the gains it has already realized this year."""

    portfolio_id: Id
    home_state: State
    federal_rate: Annotated[Yield, Field(ge=0, le=0.5)]
    niit_rate: Annotated[Yield, Field(ge=0, le=0.1)]
    state_rate: Annotated[Yield, Field(ge=0, le=0.2)]
    short_gains_ytd_usd: Usd
    """Short-term gains realized so far this year, net of losses."""
    long_gains_ytd_usd: Usd
    loss_carryforward_usd: Annotated[Usd, Field(ge=0)]
    """Losses carried in from earlier years."""


class TaxLot(Row):
    """One purchase of a muni that a client still holds."""

    portfolio_id: Id
    lot_id: Id
    bond_id: Id
    face_usd: Annotated[Usd, Field(gt=0)]
    basis_price: Price
    """The tax basis per 100 face, after premium amortization."""
    acquired_date: date
