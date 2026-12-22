"""A small builder over `scipy.optimize.milp`, so a model states its variables, limits and penalties by name and never
handles a constraint matrix.

    program = Program()
    lots = program.lots(cost=-yields * lot, least=5, most=sizes)   # 0, or a whole number of lots from 5
    program.at_most([(lots, prices * lot)], cash)
    program.near([(lots, durations * lot)], target, penalty=2.0)   # soft: each unit away costs 2
    solution = program.solve()
    face = solution[lots] * lot

With many bonds to choose from, `solve(shortlist=12)` first solves without whole lots, then decides the lots among the
bonds that used and the twelve that came closest: a tenth of the work, for an answer within a basis point or so.

A solve stops at a relative gap or a count of nodes, never at a time, so the same inputs give the same answer on any
machine. Pass amounts of a similar size, such as millions of dollars, since the solver's tolerances are absolute."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import Bounds, LinearConstraint, linprog, milp
from scipy.sparse import csr_array, vstack

type Floats = NDArray[np.float64]
type Block = NDArray[np.int64]
"""The places of a group of variables, which `Solution` is indexed by."""
type Terms = Sequence[tuple[Block, Floats | float]]

CONTINUOUS, INTEGER, SEMI_INTEGER = 0, 1, 3


@dataclass(frozen=True)
class _Matrix:
    """The whole problem, as the solver takes it."""

    cost: Floats
    low: Floats
    high: Floats
    kind: NDArray[np.int64]
    terms: csr_array
    least: Floats
    most: Floats


@dataclass(frozen=True)
class Solution:
    values: Floats
    objective: float

    def __getitem__(self, block: Block) -> Floats:
        return self.values[block]


class Program:
    """Minimizes the total cost of its variables within its limits."""

    def __init__(self) -> None:
        self._cost: list[Floats] = []
        self._low: list[Floats] = []
        self._high: list[Floats] = []
        self._kind: list[Floats] = []
        self._size = 0
        self._rows: list[tuple[Block, Floats]] = []
        self._limits: list[tuple[float, float]] = []

    # variables

    def amounts(self, count: int, *, cost: Floats | float = 0.0, low: Floats | float = 0.0, high: Floats | float = np.inf) -> Block:
        return self._add(count, cost, low, high, CONTINUOUS)

    def switches(self, count: int, *, cost: Floats | float = 0.0) -> Block:
        """Each 0 or 1."""
        return self._add(count, cost, 0.0, 1.0, INTEGER)

    def lots(self, count: int, *, cost: Floats | float = 0.0, least: Floats | float = 1.0, most: Floats | float) -> Block:
        """Each 0, or a whole number from `least` to `most`. One whose `most` is under its `least` stays 0."""
        low, high = _full(count, least), np.floor(_full(count, most) + 1e-9)
        closed = high < np.maximum(low, 1.0)
        return self._add(count, cost, np.where(closed, 0.0, np.maximum(low, 1.0)), np.where(closed, 0.0, high), SEMI_INTEGER)

    def _add(self, count: int, cost: Floats | float, low: Floats | float, high: Floats | float, kind: int) -> Block:
        block = np.arange(self._size, self._size + count, dtype=np.int64)
        self._size += count
        for parts, value in ((self._cost, cost), (self._low, low), (self._high, high), (self._kind, float(kind))):
            parts.append(_full(count, value))
        return block

    # limits

    def between(self, terms: Terms, low: float, high: float) -> None:
        places = np.concatenate([block for block, _ in terms]) if terms else np.empty(0, dtype=np.int64)
        values = np.concatenate([_full(len(block), value) for block, value in terms]) if terms else np.empty(0)
        self._rows.append((places, values))
        self._limits.append((low, high))

    def at_most(self, terms: Terms, limit: float) -> None:
        self.between(terms, -np.inf, limit)

    def at_least(self, terms: Terms, limit: float) -> None:
        self.between(terms, limit, np.inf)

    def equal(self, terms: Terms, value: float) -> None:
        self.between(terms, value, value)

    # soft limits

    def near(self, terms: Terms, target: float, penalty: float) -> Block:
        """Costs `penalty` for each unit `terms` is from `target`. Returns the shortfall and the excess."""
        gap = self.amounts(2, cost=penalty)
        self.equal([*terms, (gap[:1], 1.0), (gap[1:], -1.0)], target)
        return gap

    def under(self, terms: Terms, limit: float, penalty: float) -> Block:
        """Costs `penalty` for each unit `terms` is over `limit`."""
        excess = self.amounts(1, cost=penalty)
        self.at_most([*terms, (excess, -1.0)], limit)
        return excess

    def solve(self, *, gap: float = 1e-3, nodes: int = 400, shortlist: int | None = None) -> Solution | None:
        """The best variables found, or None where nothing meets the limits."""
        problem = self._matrix()
        low, high = problem.low, problem.high
        is_lot = problem.kind == SEMI_INTEGER
        if shortlist is not None and int(is_lot.sum()) > shortlist:
            high = np.where(is_lot & ~_worth_deciding(problem, shortlist), 0.0, high)
            low = np.where(is_lot & (high <= 0), 0.0, low)
        found = milp(
            problem.cost,
            integrality=problem.kind,
            bounds=Bounds(low, high),
            constraints=LinearConstraint(problem.terms, problem.least, problem.most),
            options={"mip_rel_gap": gap, "node_limit": nodes, "presolve": True},
        )
        if found.x is None:
            return None
        solved = np.asarray(found.x, dtype=np.float64)
        return Solution(np.where(problem.kind > CONTINUOUS, np.round(solved), solved), float(found.fun))

    def _matrix(self) -> _Matrix:
        cost, low, high, kind = (np.concatenate(parts) if parts else np.empty(0) for parts in (self._cost, self._low, self._high, self._kind))
        starts = np.cumsum([0, *(len(places) for places, _ in self._rows)])
        places = np.concatenate([places for places, _ in self._rows]) if self._rows else np.empty(0, dtype=np.int64)
        values = np.concatenate([values for _, values in self._rows]) if self._rows else np.empty(0)
        limits = np.array(self._limits, dtype=np.float64).reshape(-1, 2)
        return _Matrix(
            cost=cost,
            low=low,
            high=high,
            kind=kind.astype(np.int64),
            terms=csr_array((values, places, starts), shape=(len(self._rows), self._size)),
            least=limits[:, 0],
            most=limits[:, 1],
        )


def _worth_deciding(problem: _Matrix, more: int) -> NDArray[np.bool_]:
    """The lots the relaxed problem uses, and the `more` whose reduced cost is least: those nearest to being used."""
    is_lot = problem.kind == SEMI_INTEGER
    over, under = np.isfinite(problem.most), np.isfinite(problem.least)
    ends = np.column_stack([np.where(is_lot, 0.0, problem.low), problem.high])
    rows = csr_array(vstack([problem.terms[over], -problem.terms[under]]))
    limits = np.concatenate([problem.most[over], -problem.least[under]])
    found = linprog(problem.cost, A_ub=rows, b_ub=limits, bounds=ends, method="highs")  # ty: ignore[no-matching-overload] -- its stubs leave out sparse matrices
    if found.x is None:
        return is_lot
    reduced = np.where(is_lot & (problem.high > 0), found.lower.marginals, np.inf)
    used = is_lot & (found.x > 1e-9)
    reduced[used] = -np.inf
    nearest = np.argsort(reduced, kind="stable")[: int(used.sum()) + more]
    keep = np.zeros(len(problem.cost), dtype=bool)
    keep[nearest] = True
    return keep & np.isfinite(np.where(used, 0.0, reduced))


def _full(count: int, value: Floats | float) -> Floats:
    return np.broadcast_to(np.asarray(value, dtype=np.float64), (count,)).copy()
