"""`muni_universe`: every muni a desk may buy, with its price, yields, risk and tax status on the as-of date."""

from datetime import date
from typing import Annotated, Literal

from pydantic import Field
from trellis import Format, Id, Row

from trellis_examples.datasets.fields import Name, Points, Price, Usd, Years, Yield
from trellis_examples.datasets.source import warehouse
from trellis_examples.quant.ratings import Rating
from trellis_examples.rows import choices

State = Literal["CA", "NY", "NJ", "MA", "IL", "VA", "CO", "WA", "TX", "FL"]
MuniSector = Literal["GO", "Water & Sewer", "Public Power", "Transportation", "Airport", "Housing", "Lease", "Higher Education", "Healthcare"]
STATES: tuple[str, ...] = choices(State)
MUNI_SECTORS: tuple[str, ...] = choices(MuniSector)


class MuniBond(Row):
    bond_id: Id
    issuer_id: Id
    """The obligor. Two bonds of one obligor count together against an issuer cap, and may be substantially identical."""
    issuer_name: Name
    state: State
    sector: MuniSector
    security_type: Literal["GO", "Revenue"]
    rating: Rating
    amt: bool
    """A private-activity bond, whose interest is a preference item under the alternative minimum tax."""
    coupon: Yield
    maturity_date: date
    call_date: date | None
    call_price: Price | None
    price: Price
    """The clean price, per 100 face."""
    accrued: Points
    ytm: Yield
    ytw: Yield
    """The lower of the yield to the call and to maturity."""
    effective_duration: Years
    """Call-adjusted: a premium bond's runs to its call, and a discount bond's to its maturity."""
    krd_2y: Years
    krd_5y: Years
    krd_10y: Years
    krd_20y: Years
    krd_30y: Years
    de_minimis_price: Price
    """Below this, a buyer's market discount is taxed as ordinary income."""
    liquidity_score: Annotated[float, Field(ge=1, le=10), Format("number", 1)]
    """How easily the bond trades, from 1 to 10."""
    bid_ask_pts: Points
    """What crossing half the bid-ask spread costs, in points of price."""
    available_usd: Usd
    """The face dealers offer."""


MUNI_UNIVERSE = warehouse("muni_universe", MuniBond, key=("bond_id",))
