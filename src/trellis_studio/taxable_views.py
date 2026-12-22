"""What the taxable models' views share: the rows of a key-rate and a sector profile, and the panels that draw them."""

import pandas as pd

from trellis_studio.datasets.fields import Weight, Years
from trellis_studio.datasets.taxables import SECTORS
from trellis_studio.taxable import KrdPoint, SectorWeight
from trellis_studio.views import builders as b
from trellis_studio.views.spec import ChartPanelSpec, DatasetSpec

RATING_GROUPS = ("Treasury", "Agency", "MBS", "IG", "HY")
SLEEVE_ORDER = {"sleeve": RATING_GROUPS}
SECTOR_ORDER = {"sector": SECTORS}
CREDIT_TONES = {"Clear": "positive", "Watchlist": "warning", "Fallen angel": "negative", "Restricted": "negative"}


class KrdView(KrdPoint):
    gap_before: Years
    gap_after: Years
    """The exposure after the trades, less the target's."""


class SectorView(SectorWeight):
    active_before: Weight
    active_after: Weight
    """The sector's weight after the trades, less the target's."""


KRD_PROFILE: DatasetSpec = b.dataset("krd_profile", "Key-rate durations", "one row per key rate of a portfolio", KrdView, key=("tenor",))
SECTOR_PROFILE: DatasetSpec = b.dataset("sector_allocation", "Sector weights", "one row per sector of a portfolio", SectorView, key=("sector",))


def krd_view(profile: pd.DataFrame) -> pd.DataFrame:
    return profile.assign(gap_before=profile["before"] - profile["target"], gap_after=profile["after"] - profile["target"])


def sector_view(weights: pd.DataFrame) -> pd.DataFrame:
    return weights.assign(active_before=weights["before"] - weights["target"], active_after=weights["after"] - weights["target"])


def krd_panel(panels: b.Panels, *, target: str = "Benchmark", span: int = 7, title: str = "Curve exposure by key rate") -> ChartPanelSpec:
    """A portfolio's key-rate durations before and after, beside its target's. Many portfolios show their average."""
    before, after = b.average("before", title="Before", fmt=b.TWO_DP), b.average("after", title="After", fmt=b.TWO_DP)
    return panels.chart(
        "krd",
        title,
        "krd_profile",
        b.bars("tenor", (b.average("target", title=target, fmt=b.TWO_DP), before, after), orders={"tenor": "tenor"}),
        subtitle="After should sit on the target at every point, so a twist of the curve moves both alike.",
        span=span,
        layout_label="Durations",
        variants={
            "Gaps": b.bars(
                "tenor", (b.average("gap_before", title="Gap before", fmt=b.TWO_DP), b.average("gap_after", title="Gap after", fmt=b.TWO_DP)), orders={"tenor": "tenor"}
            ),
            "Gap by portfolio": b.heatmap("tenor", "portfolio_id", b.total("gap_after", "Gap after", fmt=b.TWO_DP), orders={"tenor": "tenor"}),
        },
    )


def sector_panel(panels: b.Panels, *, span: int = 5) -> ChartPanelSpec:
    active = (b.average("active_before", title="Active before", fmt=b.PCT1), b.average("active_after", title="Active after", fmt=b.PCT1))
    return panels.chart(
        "sectors",
        "Sector weights against benchmark",
        "sector_allocation",
        b.bars("sector", active, horizontal=True, orders=SECTOR_ORDER),
        subtitle="Right of zero is an overweight.",
        span=span,
        layout_label="Active weights",
        variants={
            "Weights": b.bars(
                "sector",
                (b.average("target", title="Benchmark", fmt=b.PCT1), b.average("before", title="Before", fmt=b.PCT1), b.average("after", title="After", fmt=b.PCT1)),
                horizontal=True,
                orders=SECTOR_ORDER,
            ),
            "By portfolio": b.heatmap("portfolio_id", "sector", b.total("active_after", "Active after", fmt=b.PCT1), orders=SECTOR_ORDER),
        },
    )
