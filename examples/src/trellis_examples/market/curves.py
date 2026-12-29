"""The synthetic market's date and its curves, as zero rates by year."""

from datetime import date

from trellis_examples.quant.curves import Curve

AS_OF = date(2026, 10, 16)

# PORT: replace both curves with the desk's marks for the as-of date.
TREASURY = Curve((0.25, 1, 2, 3, 5, 7, 10, 15, 20, 25, 30), (0.0385, 0.0366, 0.0358, 0.0360, 0.0374, 0.0392, 0.0416, 0.0448, 0.0470, 0.0474, 0.0472))
MUNI = Curve((0.5, 1, 2, 3, 5, 7, 10, 12, 15, 20, 30), (0.0238, 0.0236, 0.0234, 0.0237, 0.0248, 0.0268, 0.0306, 0.0331, 0.0362, 0.0402, 0.0436))
