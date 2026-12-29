"""`LeanTable`: a result table that builds its empty frame once.

`trellis.Results` makes an empty frame of every table for every decision, even of the tables the decision gives. For one
portfolio that is nothing; for a thousand it is a second or more. Validation is trellis's own, unchanged."""

from functools import cached_property
from typing import override

import pandas as pd
from trellis import Table


class LeanTable(Table):
    """A `trellis.Table`, whose empty frame is copied from one made the first time."""

    @cached_property
    def _empty(self) -> pd.DataFrame:
        return super().empty()

    @override
    def empty(self) -> pd.DataFrame:
        return self._empty.copy(deep=False)
