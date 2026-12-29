"""An insurer's general account under statutory accounting: bonds at amortized cost, the C-1 capital they use, and the
asset-liability gap. Both insurance models share it. Pure, since they import it."""

from dataclasses import dataclass
from typing import Annotated, Self

import numpy as np
import pandas as pd
from pydantic import Field
from trellis import Id, Row

from trellis_examples.compliance import Rule
from trellis_examples.datasets.fields import Name, Price, Usd, Yield
from trellis_examples.quant.curves import Curve
from trellis_examples.quant.keyrates import KEY_RATES, KeyRate
from trellis_examples.quant.liabilities import Liability
from trellis_examples.quant.ratings import NAIC, Naic
from trellis_examples.taxable import Bonds, Floats, Holding


class GeneralAccount(Row):
    """What the statutory statements say of an insurer, for the bonds this account holds."""

    portfolio_id: Id
    company_name: Name
    surplus_usd: Annotated[Usd, Field(gt=0)]
    """Capital and surplus."""
    crediting_rate: Yield
    """What policyholders are credited, on average."""
    c1_budget_usd: Annotated[Usd, Field(gt=0)]
    """The most C-1 capital, before tax, the account's bonds may use."""


class BookHolding(Holding):
    """A bond at its amortized cost."""

    book_price: Price
    """Amortized cost, per 100 face."""
    book_yield: Yield
    """The yield it earns on that cost, fixed when it was bought."""
    purchase_naic: Naic
    """Its NAIC designation category when it was bought."""


class PolicyCashflow(Row):
    """What the account expects to pay policyholders in one year, with new business included."""

    portfolio_id: Id
    year: Annotated[int, Field(ge=1, le=100)]
    benefit_usd: Annotated[Usd, Field(gt=0)]


@dataclass(frozen=True)
class Book:
    """An account's bonds in the universe's order."""

    face: Floats
    price: Floats
    """Amortized cost per 100 face, or the market price of a bond it does not hold."""
    yields: Floats
    purchase_naic: tuple[str, ...]

    @classmethod
    def of(cls, bonds: Bonds, holdings: pd.DataFrame) -> Self:
        place = bonds.places(holdings["bond_id"])
        price, yields, naic = bonds.price.copy(), bonds.ytm.copy(), bonds.naic.copy()
        price[place] = holdings["book_price"].to_numpy(dtype=np.float64)
        yields[place] = holdings["book_yield"].to_numpy(dtype=np.float64)
        naic[place] = holdings["purchase_naic"].astype(str).to_numpy(dtype=object)
        return cls(face=bonds.held(holdings), price=price, yields=yields, purchase_naic=tuple(naic))

    @property
    def value(self) -> Floats:
        """The book value of each bond held, in dollars."""
        return self.face * self.price / 100.0


def purchase_yield(bonds: Bonds) -> Floats:
    """The book yield a purchase locks in: the market's yield, less what paying the offer takes from it."""
    return bonds.ytm - bonds.half_spread / np.maximum(bonds.duration, 0.75)


def policy_liability(cashflows: pd.DataFrame, curve: pd.DataFrame) -> Liability:
    """What the policies are worth, and their duration, on the AA curve."""
    rates = curve.sort_values("years")
    years = cashflows["year"].to_numpy(dtype=np.float64)
    return Liability.of(years, cashflows["benefit_usd"].to_numpy(dtype=np.float64), Curve(tuple(rates["years"].astype(float)), tuple(rates["aa_rate"].astype(float))))


# what both models return


class RbcLine(Row):
    """The bonds of one NAIC designation category, at book value, and the C-1 capital they use."""

    naic: Naic
    book_before_usd: Usd
    book_after_usd: Usd
    c1_before_usd: Usd
    c1_after_usd: Usd


class AlmPoint(Row):
    """Dollar duration at one key rate: dollars per basis point."""

    tenor: KeyRate
    liability_usd: Usd
    before_usd: Usd
    after_usd: Usd


def rbc_lines(bonds: Bonds, before: Floats, after: Floats) -> pd.DataFrame:
    """A row per category the account holds before or after, from the book value of each bond."""
    lines = pd.DataFrame({"naic": bonds.naic, "book_before_usd": before, "book_after_usd": after, "c1_before_usd": before * bonds.c1, "c1_after_usd": after * bonds.c1})
    found = lines[(before > 0) | (after > 0)].groupby("naic").sum()
    return found.reindex([naic for naic in NAIC if naic in found.index]).reset_index()


def alm_points(bonds: Bonds, liability: Liability, before: Floats, after: Floats) -> pd.DataFrame:
    """The market value of each bond before and after, as dollar durations beside the policies'."""
    return pd.DataFrame({"tenor": KEY_RATES, "liability_usd": liability.value * liability.krd / 1e4, "before_usd": before @ bonds.krd / 1e4, "after_usd": after @ bonds.krd / 1e4})


DURATION_BAND = Rule("duration_gap", "Duration gap to policies", "Curve", "yrs", "at_most", "The assets' dollar duration less the policies', in years of the assets, either way.")
C1_BUDGET = Rule("c1_budget", "C-1 capital used", "Capital", "$", "at_most", "The pre-tax NAIC C-1 charge on every bond of the account, against the capital set aside for it.")
