"""`TradeProgram`: a `Program` that buys and sells whole lots around what a portfolio already holds, so a model states
its limits on the portfolio after the trades and leaves the bookkeeping here."""

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from trellis_examples.quant.program import Program, Terms

type Floats = NDArray[np.float64]
type Lots = NDArray[np.int64]


@dataclass(frozen=True)
class Trades:
    """The lots bought and sold of each bond."""

    bought: Lots
    sold: Lots


class TradeProgram(Program):
    """`value` is what a lot of each bond is worth, in the program's unit of money, and `held` the lots held now. A buy
    is at least `least_buy` lots and at most `most_buy`; a sale clears the position, or is at least `least_sell` lots and
    leaves at least `least_left`. The two costs are per lot, and are what the program minimizes."""

    def __init__(
        self,
        *,
        value: Floats,
        held: Lots,
        most_buy: Floats,
        buy_cost: Floats,
        sell_cost: Floats,
        sellable: NDArray[np.bool_],
        least_buy: float = 1.0,
        least_sell: float = 1.0,
        least_left: float = 1.0,
    ) -> None:
        super().__init__()
        self.value = value
        self.held = held
        self._can_buy = np.flatnonzero(most_buy >= max(least_buy, 1.0))
        self._can_sell = np.flatnonzero(sellable & (held > 0))
        count = len(self._can_sell)
        self._buy = self.lots(len(self._can_buy), cost=buy_cost[self._can_buy], least=least_buy, most=most_buy[self._can_buy])
        whole = held[self._can_sell].astype(np.float64)
        self._whole = self.switches(count, cost=sell_cost[self._can_sell] * whole)
        self._part = self.lots(count, cost=sell_cost[self._can_sell], least=least_sell, most=whole - math.ceil(least_left))
        in_part = self.switches(count)
        for place in range(count):
            self.at_most([(self._part[place : place + 1], 1.0), (in_part[place : place + 1], -float(whole[place]))], 0.0)
            self.at_most([(self._whole[place : place + 1], 1.0), (in_part[place : place + 1], 1.0)], 1.0)

    # what the trades do to the portfolio

    def after(self, per_dollar: Floats) -> tuple[Terms, float]:
        """The portfolio's total of an attribute, dollars times `per_dollar`, after the trades: its terms, and its
        amount before them."""
        held = self.held * self.value
        return [*self.buying(per_dollar), *self.selling(-per_dollar)], float(held @ per_dollar)

    def buying(self, per_dollar: Floats) -> Terms:
        amount = self.value * per_dollar
        return [(self._buy, amount[self._can_buy])]

    def selling(self, per_dollar: Floats) -> Terms:
        amount = (self.value * per_dollar)[self._can_sell]
        return [(self._whole, amount * self.held[self._can_sell]), (self._part, amount)]

    def keep(self, per_dollar: Floats, *, low: float = -math.inf, high: float = math.inf, penalty: float | None = None) -> None:
        """Holds the total after the trades between `low` and `high`: strictly, or at `penalty` a unit outside, which
        finds the nearest portfolio where none is inside, for the rule check to report."""
        terms, base = self.after(per_dollar)
        if penalty is None:
            self.between(terms, low - base, high - base)
            return
        if math.isfinite(high):
            self.under(terms, high - base, penalty)
        if math.isfinite(low):
            self.under([(block, -np.asarray(amount)) for block, amount in terms], base - low, penalty)

    def aim(self, per_dollar: Floats, target: float, penalty: float) -> None:
        """Costs `penalty` for each unit the total after the trades is from `target`."""
        terms, base = self.after(per_dollar)
        self.near(terms, target - base, penalty)

    def trades(self, *, gap: float = 1e-3, nodes: int = 200, shortlist: int | None = 12) -> Trades | None:
        """The best trades found, with a bond both bought and sold netted; None where no trades meet the limits."""
        solution = self.solve(gap=gap, nodes=nodes, shortlist=shortlist)
        if solution is None:
            return None
        change = np.zeros(len(self.held))
        change[self._can_buy] += solution[self._buy]
        change[self._can_sell] -= solution[self._whole] * self.held[self._can_sell] + solution[self._part]
        lots = np.round(change).astype(np.int64)
        return Trades(bought=np.maximum(lots, 0), sold=np.maximum(-lots, 0))
