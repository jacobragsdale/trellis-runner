"""The column types rows share, so a price or a weight has one format and one range in every table.

A percentage or a spread is a fraction everywhere: 0.0525 is 5.25%, and 0.0045 is 45 bp."""

from typing import Annotated, Literal

from pydantic import Field
from trellis import Agg, Format

Usd = Annotated[float, Format("money", 0, currency="USD"), Agg("sum")]
Price = Annotated[float, Field(gt=0, le=250), Format("price", 3)]
Points = Annotated[float, Field(ge=-250, le=250), Format("number", 3)]
"""Points of price."""
Yield = Annotated[float, Field(ge=-0.5, le=1.0), Format("pct", 2)]
Weight = Annotated[float, Field(ge=-10, le=10), Format("pct", 1)]
"""A share of a whole, or a change in one."""
Spread = Annotated[float, Field(ge=-1, le=1), Format("bps", 0)]
Factor = Annotated[float, Field(ge=0, le=1), Format("pct", 3)]
"""A capital charge per dollar of book value."""
Years = Annotated[float, Format("number", 2)]
Dts = Annotated[float, Format("number", 0)]
"""Duration times spread, in basis-point-years."""
Ratio = Annotated[float, Format("number", 2)]
Count = Annotated[int, Format("number", 0)]
Name = Annotated[str, Field(min_length=1, max_length=120)]

Side = Literal["Buy", "Sell"]
Status = Literal["pass", "warn", "fail"]
