"""`discount_curve`: the zero rates that value what a pension or an insurer owes."""

from typing import Annotated

from pydantic import Field
from trellis import Row

from trellis_examples.datasets.fields import Years, Yield
from trellis_examples.datasets.source import warehouse


class DiscountRate(Row):
    years: Annotated[Years, Field(gt=0)]
    treasury_rate: Yield
    aa_rate: Yield
    """The zero rate of AA corporate bonds, which discounts pension benefits and policy payments."""


DISCOUNT_CURVE = warehouse("discount_curve", DiscountRate, key=("years",))
