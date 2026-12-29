"""`taxable_universe`: every taxable bond a desk may trade, with its price, risk, spread and capital charge."""

from datetime import date
from typing import Literal

from trellis import Id, Row

from trellis_examples.datasets.fields import Dts, Factor, Name, Points, Price, Spread, Usd, Years, Yield
from trellis_examples.datasets.source import warehouse
from trellis_examples.quant.ratings import Naic, Rating
from trellis_examples.rows import choices

Sector = Literal["Treasury", "STRIPS", "Agency", "Agency MBS", "Financials", "Technology", "Industrials", "Energy", "Utilities", "Healthcare", "Consumer"]
Sleeve = Literal["Treasury", "Agency", "MBS", "IG", "HY"]
CreditStatus = Literal["Clear", "Watchlist", "Fallen angel", "Restricted"]
SECTORS: tuple[str, ...] = choices(Sector)
SLEEVES: tuple[str, ...] = choices(Sleeve)


class TaxableBond(Row):
    bond_id: Id
    issuer_id: Id
    issuer_name: Name
    sector: Sector
    sleeve: Sleeve
    rating: Rating
    prior_rating: Rating
    """The rating a year ago. A fall from investment grade to high yield makes a fallen angel."""
    naic: Naic
    """The NAIC designation category, 1.A to 6."""
    c1_factor: Factor
    """The life RBC C-1 charge per dollar of book value, before tax. Bonds the US government backs in full carry none."""
    credit_status: CreditStatus
    coupon: Yield
    maturity_date: date
    years: Years
    """Time to maturity."""
    price: Price
    """The clean price, per 100 face."""
    accrued: Points
    ytm: Yield
    oas: Spread
    effective_duration: Years
    krd_2y: Years
    krd_5y: Years
    krd_10y: Years
    krd_20y: Years
    krd_30y: Years
    spread_duration: Years
    dts: Dts
    """Spread duration times spread, in basis-point-years: five years at 120 bp is 600."""
    roll_down_12m: Yield
    """The price gained over a year from ageing down an unchanged curve."""
    expected_loss_12m: Yield
    """A year's expected loss to default and downgrade."""
    bid_ask_bps: Spread
    """What crossing half the bid-ask spread costs, as a fraction of price."""
    adv_usd: Usd
    """The face that trades on an average day."""
    inventory_usd: Usd
    """The face dealers show for sale."""


TAXABLE_UNIVERSE = warehouse("taxable_universe", TaxableBond, key=("bond_id",))
