"""`Trade`: the columns every model's `proposals` begins with, so one blotter reads them all; and the order file every
model sends."""

import pandas as pd
import trellis
from trellis import Id, Row

from trellis_examples.datasets.fields import Price, Side, Usd


class Trade(Row):
    """A proposed trade. What describes the bond, such as its issuer, is in the universe, not repeated here."""

    proposal_id: Id
    """Names the trade in every portfolio of the run."""
    side: Side
    bond_id: Id
    face_usd: Usd
    limit_price: Price
    """The clean price the trade was sized at: the offer for a buy, and the bid for a sell."""
    net_money_usd: Usd
    """The cash the trade pays, or raises, with accrued interest."""
    cost_usd: Usd
    """What crossing the bid-ask spread costs, in the price already."""


def orders(run: trellis.Run) -> pd.DataFrame:
    """Every accepted portfolio's proposals, with the run's id and date, for an order staging area."""
    columns = ["portfolio_id", *Trade.model_fields]
    return run.tables["proposals"][columns].assign(run_id=run.run_id, as_of_date=run.data.as_of_date)
