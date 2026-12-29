"""The tables the general-account rebalancer's views draw, from a saved run."""

from typing import Literal

import pandas as pd
import pyarrow as pa
from trellis import Row

from trellis_examples.compliance import CheckView
from trellis_examples.datasets.fields import Name, Usd, Weight, Years, Yield
from trellis_examples.datasets.taxables import Sector
from trellis_examples.insurance_views import AlmView, Designation, RbcView, alm_view, designations, rbc_view
from trellis_examples.models.ins_alm_rebal.tables import RESERVES, RULES, Metrics, RebalanceTrade, Reserve, StatutoryImpact
from trellis_examples.rows import choices
from trellis_examples.taxable import BondView, with_bonds
from trellis_worker.analysis import SavedRun, tables, wide_metrics

IncomePart = Literal["Yield bought", "Yield sold", "IMR release"]
PARTS: tuple[str, ...] = choices(IncomePart)


class ProposalView(RebalanceTrade, BondView):
    company_name: Name
    designation: Designation


class ImpactView(StatutoryImpact):
    company_name: Name
    issuer_name: Name
    sector: Sector


class IncomeView(Row):
    """One part of the change in an insurer's yearly statutory income."""

    company_name: Name
    part: IncomePart
    amount_usd: Usd


class BudgetView(Row):
    """What an insurer has realized in one reserve, against its budget."""

    company_name: Name
    reserve: Reserve
    loss_usd: Usd
    budget_usd: Usd
    left_usd: Usd


class InsurerView(Row):
    company_name: Name
    book_usd: Usd
    book_yield_before: Yield
    book_yield: Yield
    income_change_usd: Usd
    net_benefit_usd: Usd
    imr_change_usd: Usd
    avr_change_usd: Usd
    imr_budget_used: Weight
    avr_budget_used: Weight
    imr_to_surplus: Weight
    c1_budget_used: Weight
    duration_gap_before: Years
    duration_gap: Years
    surplus_at_risk_before: Weight
    surplus_at_risk: Weight
    naic2_pct: Weight
    turnover_pct: Weight


def build_analysis_datasets(run: SavedRun) -> dict[str, pa.Table]:
    universe = run.inputs["taxable_universe"]
    accounts = run.inputs["alm_accounts"]
    names = accounts[["portfolio_id", "company_name"]]
    insurers = wide_metrics(run, Metrics).merge(accounts, on="portfolio_id")
    trades = with_bonds(run.tables["proposals"].drop(columns="naic"), universe).merge(names, on="portfolio_id")
    impact = with_bonds(run.tables["statutory_impact"], universe, ("issuer_name", "sector")).merge(names, on="portfolio_id")
    return tables(
        {
            "insurers": (InsurerView, insurers),
            "proposals": (ProposalView, trades.assign(designation=designations(trades["naic"]))),
            "statutory_impact": (ImpactView, impact),
            "income_bridge": (IncomeView, _income(trades, impact, names)),
            "reserve_budgets": (BudgetView, _budgets(insurers)),
            "rbc_breakdown": (RbcView, rbc_view(run.tables["rbc_breakdown"])),
            "alm_profile": (AlmView, alm_view(run.tables["alm_profile"])),
            "compliance": (CheckView, RULES.view(run.tables["compliance"])),
        }
    )


def _income(trades: pd.DataFrame, impact: pd.DataFrame, names: pd.DataFrame) -> pd.DataFrame:
    """The change in each insurer's income as what was bought, what was sold, and what the IMR returns."""
    buys = trades[trades["side"].astype(str) == "Buy"].groupby("portfolio_id", observed=True)["income_change_usd"].sum()
    released = impact.groupby("portfolio_id", observed=True)["yearly_release_usd"].sum()
    sells = trades[trades["side"].astype(str) == "Sell"].groupby("portfolio_id", observed=True)["income_change_usd"].sum().sub(released, fill_value=0.0)
    known = names[names["portfolio_id"].isin(trades["portfolio_id"])]
    parts = zip(PARTS, (buys, sells, released), strict=True)
    return pd.concat([known.assign(part=part, amount_usd=known["portfolio_id"].map(amount).fillna(0.0).astype("float64")) for part, amount in parts], ignore_index=True)


def _budgets(insurers: pd.DataFrame) -> pd.DataFrame:
    parts = []
    for reserve, change, used in zip(RESERVES, ("imr_change_usd", "avr_change_usd"), ("imr_loss_budget_usd", "avr_loss_budget_usd"), strict=True):
        loss = (-insurers[change]).clip(lower=0.0)
        parts.append(insurers[["portfolio_id", "company_name"]].assign(reserve=reserve, loss_usd=loss, budget_usd=insurers[used], left_usd=insurers[used] - loss))
    return pd.concat(parts, ignore_index=True)
