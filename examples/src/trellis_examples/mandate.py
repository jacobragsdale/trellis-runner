"""`Limits`: how far a portfolio may stray from its benchmark, as constraints on a `TradeProgram` and as the rule checks
of what came out. The cash, rebalance and allocator models share it."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from trellis_examples.compliance import Rule
from trellis_examples.quant.trading import TradeProgram
from trellis_examples.taxable import Bonds, Exposure, Floats

BREACH = 2.0
"""What a dollar outside a dollar limit costs the program, and a year of duration outside the band: far more than any
return, so a limit is broken only where nothing meets it, and the rule check then says by how much."""
MARGIN = 2e-4
"""How far inside each limit the program aims, as a share of the portfolio, so its own tolerance never shows as a breach."""

DURATION_GAP = Rule("duration_gap", "Duration from benchmark", "Curve", "yrs", "at_most", "How far the portfolio's duration is from its benchmark's, either way.")
DTS_RATIO = Rule("dts_ratio", "Credit risk to benchmark", "Credit", "x", "at_most", "The portfolio's duration times spread, as a multiple of its benchmark's.")
ISSUER_CAP = Rule("issuer_cap", "Largest issuer", "Concentration", "%", "at_most", "The largest issuer's share, leaving out the government and its agencies.")
SECTOR_BAND = Rule("sector_band", "Widest sector overweight", "Concentration", "%", "at_most", "The most any credit sector is over its benchmark weight.")


@dataclass(frozen=True)
class Limits:
    benchmark: Exposure
    total: float
    """The portfolio's worth, with its cash, in the program's money."""
    krd_penalty: float
    """The yearly return a year of gap at one key rate costs."""
    duration_band: float
    max_dts_ratio: float
    issuer_cap: float
    sector_band: float
    dts_penalty: float = 0.0
    """The yearly return that 100 basis-point-years of gap to the benchmark's credit risk costs."""

    def apply(self, program: TradeProgram, bonds: Bonds) -> None:
        for key, target in enumerate(self.benchmark.krd):
            program.aim(bonds.krd[:, key], self.total * float(target), self.krd_penalty)
        if self.dts_penalty > 0:
            program.aim(bonds.dts / 100.0, self.total * self.benchmark.dts / 100.0, self.dts_penalty)
        middle, band = self.benchmark.duration * self.total, (self.duration_band - MARGIN * 10.0) * self.total
        program.keep(bonds.duration, low=middle - band, high=middle + band, penalty=BREACH)
        program.keep(bonds.dts / 100.0, high=(self.max_dts_ratio - MARGIN) * self.benchmark.dts * self.total / 100.0, penalty=BREACH)
        capped = ~bonds.is_government
        for issuer in np.unique(bonds.issuer[capped]):
            program.keep((bonds.issuer == issuer).astype(np.float64), high=(self.issuer_cap - MARGIN) * self.total, penalty=BREACH)
        for sector in np.unique(bonds.sector[capped]):
            program.keep((bonds.sector == sector).astype(np.float64), high=(self.benchmark.sectors[sector] + self.sector_band - MARGIN) * self.total, penalty=BREACH)

    def measured(self, bonds: Bonds, face: Floats, exposure: Exposure, total: float) -> list[tuple[str, float, float]]:
        """Each shared rule's id, what a portfolio of `face` measures, and its limit."""
        weight, capped = face * bonds.full_price / total, ~bonds.is_government
        issuers = pd.Series(weight[capped]).groupby(bonds.issuer[capped]).sum()
        over = max(exposure.sectors[sector] - self.benchmark.sectors[sector] for sector in np.unique(bonds.sector[capped]))
        return [
            ("duration_gap", abs(exposure.duration - self.benchmark.duration), self.duration_band),
            ("dts_ratio", exposure.dts / max(self.benchmark.dts, 1e-9), self.max_dts_ratio),
            ("issuer_cap", float(issuers.max()), self.issuer_cap),
            ("sector_band", float(over), self.sector_band),
        ]
