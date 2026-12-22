"""What the two insurance models' views share: the capital and asset-liability rows, and the panels that draw them."""

from typing import Literal

import pandas as pd

from trellis_studio.datasets.fields import Factor, Usd
from trellis_studio.insurance import AlmPoint, RbcLine
from trellis_studio.quant.ratings import C1_FACTOR, NAIC, naic_bucket
from trellis_studio.rows import choices
from trellis_studio.views import builders as b
from trellis_studio.views.spec import ChartPanelSpec, DatasetSpec

Designation = Literal["NAIC 1", "NAIC 2", "NAIC 3", "NAIC 4", "NAIC 5", "NAIC 6"]
DESIGNATIONS: tuple[str, ...] = choices(Designation)
NAIC_ORDER = {"naic": NAIC}
DESIGNATION_ORDER = {"designation": DESIGNATIONS}


class RbcView(RbcLine):
    designation: Designation
    c1_factor: Factor
    """The category's charge per dollar of book value."""
    c1_change_usd: Usd


class AlmView(AlmPoint):
    gap_before_usd: Usd
    gap_after_usd: Usd
    """The assets' dollar duration after the trades, less the policies'."""


RBC: DatasetSpec = b.dataset("rbc_breakdown", "C-1 capital by category", "one row per NAIC category an account holds", RbcView, key=("naic",))
ALM: DatasetSpec = b.dataset("alm_profile", "Assets against policies", "one row per key rate of an account", AlmView, key=("tenor",))


def designations(naic: pd.Series) -> pd.Series:
    return pd.Series([f"NAIC {naic_bucket(str(category))}" for category in naic], index=naic.index, dtype="str")


def rbc_view(lines: pd.DataFrame) -> pd.DataFrame:
    return lines.assign(designation=designations(lines["naic"]), c1_factor=lines["naic"].astype(str).map(C1_FACTOR), c1_change_usd=lines["c1_after_usd"] - lines["c1_before_usd"])


def alm_view(points: pd.DataFrame) -> pd.DataFrame:
    return points.assign(gap_before_usd=points["before_usd"] - points["liability_usd"], gap_after_usd=points["after_usd"] - points["liability_usd"])


def rbc_panel(panels: b.Panels, *, span: int = 6, title: str = "C-1 capital by category") -> ChartPanelSpec:
    before, after = b.total("c1_before_usd", "Before", fmt=b.DOLLARS_M), b.total("c1_after_usd", "After", fmt=b.DOLLARS_M)
    return panels.chart(
        "capital",
        title,
        "rbc_breakdown",
        b.bars("naic", (before, after), orders=NAIC_ORDER),
        subtitle="Capital climbs steeply below 2.B: a little BB uses as much as a lot of BBB.",
        span=span,
        layout_label="Capital",
        variants={
            "Book value": b.bars("naic", (b.total("book_before_usd", "Before", fmt=b.DOLLARS_M), b.total("book_after_usd", "After", fmt=b.DOLLARS_M)), orders=NAIC_ORDER),
            "Change": b.waterfall("naic", b.total("c1_change_usd", fmt=b.DOLLARS_K), orders=NAIC_ORDER, rising="loss"),
        },
    )


def alm_panel(panels: b.Panels, *, span: int = 6) -> ChartPanelSpec:
    tenors = {"tenor": "tenor"}
    before, after = b.total("before_usd", "Assets before", fmt=b.DOLLARS_K), b.total("after_usd", "Assets after", fmt=b.DOLLARS_K)
    return panels.chart(
        "alm",
        "Assets against policies",
        "alm_profile",
        b.bars("tenor", (b.total("liability_usd", "Policies", fmt=b.DOLLARS_K), before, after), orders=tenors),
        subtitle="Dollars per basis point. Where assets fall short of policies, falling rates cost surplus.",
        span=span,
        layout_label="Dollar duration",
        variants={"Gap by insurer": b.heatmap("tenor", "portfolio_id", b.total("gap_after_usd", "Gap after", fmt=b.DOLLARS_K), orders=tenors)},
    )
