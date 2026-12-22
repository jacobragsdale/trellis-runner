"""The liquidator's workspace: what must go and in what order, what it costs, and the risk that leaves with it."""

from pydantic import BaseModel

from trellis_studio.compliance import COMPLIANCE
from trellis_studio.models.taxable_liquidation.analysis import PARTS, AccountView, CostView, ProposalView, ShockView, SliceView
from trellis_studio.models.taxable_liquidation.tables import URGENCIES
from trellis_studio.quant.ratings import RATINGS
from trellis_studio.taxable_views import SECTOR_ORDER
from trellis_studio.views import builders as b
from trellis_studio.views.spec import BlotterColumn, BlotterSpec, ComplianceBadge, DatasetSpec, DiffSpec, ParamGroupSpec, ParamPreset, SweepSpec, ViewSpec, ViewTabSpec

DATASETS: tuple[DatasetSpec, ...] = (
    b.dataset("accounts", "Accounts", "one row per account", AccountView, key=()),
    b.dataset("proposals", "Exit orders", "one row per bond sold for an account", ProposalView, key=("proposal_id",)),
    b.dataset("exit_schedule", "Exit schedule", "one row per bond and day it is sold on", SliceView, key=("bond_id", "day")),
    b.dataset("exit_costs", "Exit costs", "one row per part of an exit's cost", CostView, key=("bond_id", "part")),
    b.dataset("risk_shock", "Risk by day", "one row per account and day", ShockView, key=("day",)),
    COMPLIANCE,
)
PANELS = b.Panels(
    DATASETS,
    short={
        "prior_rating": "Was",
        "held_usd": "Held",
        "face_usd": "To sell",
        "first_day_usd": "Today",
        "last_day": "Last day",
        "volume_days": "ADV days",
        "impact_usd": "Impact",
        "cost_pct": "Cost",
        "cost_usd": "Cost in $",
        "exit_usd": "To sell",
        "exit_weight": "Share",
        "proceeds_usd": "Proceeds",
        "average_day": "Avg. day",
        "worst_dts_drop": "Worst day",
    },
)
SOLD = "exit_usd"
BY_URGENCY = {"urgency": URGENCIES}
URGENCY_BADGE = b.badges({"Restricted": "negative", "Fallen angel": "negative", "Watchlist": "warning", "Over issuer cap": "info"})


def view_spec(params: type[BaseModel]) -> ViewSpec:
    return ViewSpec(
        model_id="taxable_liquidation",
        title="Taxable SMA — Fallen-Angel & Watchlist Liquidation",
        short_title="Credit Exits",
        mandate="taxable_sma",
        direction="sell_only",
        summary="Sells restricted issuers, fallen angels, watchlist names and issuer excess over days, most urgent first, without giving the price away.",
        methodology=(
            "Each bond's exit is cut into daily pieces by an integer program. A piece pays half the bid-ask spread and an impact that grows with the square root of its share of "
            "the day's volume and with the bond's duration times spread; each day a dollar is still held costs a charge set by its urgency. Restricted issuers, fallen angels and "
            "watchlist names have their own deadlines, and caps on volume, daily sales and the daily fall in credit risk spread the shock."
        ),
        tags=("Taxable", "Credit exits", "Market impact", "Sell-only"),
        portfolio_noun="account",
        presets=(
            ParamPreset(id="default", label="Orderly exit", description="Restricted issuers out in three days, fallen angels in six, the rest in ten.", params={}),
            ParamPreset(
                id="fast_exit",
                label="Exit now",
                description="Everything out within a few days, which the caps on volume do not allow for the largest positions.",
                params={
                    "restricted_days": 1,
                    "fallen_angel_days": 2,
                    "watchlist_days": 3,
                    "urgency_bps": 25.0,
                    "max_adv_pct": 0.35,
                    "max_daily_pct": 0.12,
                    "max_dts_drop_pct": 0.5,
                },
                expects_rejections=True,
            ),
            ParamPreset(
                id="low_impact",
                label="Patient",
                description="Takes up to three weeks in small pieces, to give away as little price as it can.",
                params={"restricted_days": 8, "fallen_angel_days": 12, "watchlist_days": 15, "urgency_bps": 1.0, "max_adv_pct": 0.1},
            ),
            ParamPreset(
                id="forced_only", label="Forced exits only", description="Keeps watchlist names, and sells only what the guidelines forbid.", params={"sell_watchlist": False}
            ),
        ),
        params_ui=_params(params),
        kpis=(
            b.kpi("exit_usd", "To sell", b.USD_MILLIONS),
            b.kpi("first_day_usd", "Sold today", b.USD_MILLIONS, help="The first day of the schedule, which is what goes to the desk now."),
            b.kpi("cost_pct", "Cost of the exits", b.bps(0), "down", weight=SOLD, reference=b.limit_param("max_cost_pct", "Cap"), help="The bid-ask spread and the market impact."),
            b.kpi("average_day", "Average day sold", b.number(1), "down", weight=SOLD),
            b.kpi(
                "worst_dts_drop",
                "Largest daily risk cut",
                b.percent(1),
                "down",
                rollup="max",
                reference=b.limit_param("max_dts_drop_pct", "Cap"),
                help="The most of an account's credit risk that leaves in one day.",
            ),
            b.kpi("dts_after", "Credit risk after", b.number(0), weight="account_usd", reference=b.before("dts_before"), help="Duration times spread, in basis points."),
        ),
        datasets=DATASETS,
        views=_tabs(),
        sweep=SweepSpec(
            default_param="urgency_bps",
            x=b.axis("average_day", "Average day sold", b.number(1), "down", weight=SOLD),
            y=b.axis("cost_pct", "Cost of the exits", b.bps(1), "down", weight=SOLD),
            frontier="min_x_min_y",
            reading="Faster is dearer. Pick the point where a day sooner starts to cost more than the risk of holding.",
            table_metrics=(
                b.axis("cost_pct", "Cost", b.bps(1), "down", weight=SOLD),
                b.axis("average_day", "Average day", b.number(1), "down", weight=SOLD),
                b.axis("impact_usd", "Market impact", b.USD_THOUSANDS, "down"),
                b.axis("worst_dts_drop", "Worst day's credit risk", b.percent(1), "down", rollup="max"),
                b.axis("last_day", "Last day", b.INTEGER, "down", rollup="max"),
            ),
        ),
        diff=DiffSpec(
            headline_metrics=(
                b.axis("exit_usd", "Sold", b.USD_MILLIONS),
                b.axis("cost_pct", "Cost", b.bps(1), "down", weight=SOLD),
                b.axis("average_day", "Average day", b.number(1), "down", weight=SOLD),
                b.axis("dts_after", "Credit risk after", b.number(0), weight="account_usd"),
            ),
            breakdown_title="Sales by day",
            breakdown_dataset="exit_schedule",
            dimension_column="day",
            metric_column="proceeds_usd",
            metric_label="Proceeds",
            before_after_layout=PANELS.labelled("exit_schedule", b.bars("day", b.total("proceeds_usd", fmt=b.DOLLARS_M))),
            trade_diff_columns=("issuer_name", "urgency", "face_usd", "first_day_usd", "last_day", "impact_usd"),
        ),
        blotter=BlotterSpec(
            allowed_sides=("Sell",),
            lot_increment_usd=5_000,
            min_trade_usd=5_000,
            price_tolerance_pts=1.0,
            extra_columns=(
                BlotterColumn(column="urgency", label="Urgency"),
                BlotterColumn(column="first_day_usd", label="Sell today"),
                BlotterColumn(column="last_day", label="Done by day"),
                BlotterColumn(column="cost_pct", label="Cost", good="down"),
            ),
            compliance_badges=(
                ComplianceBadge(rule_id="restricted_left", label="Restricted out"),
                ComplianceBadge(rule_id="participation", label="Volume cap"),
                ComplianceBadge(rule_id="dts_drop", label="Risk shed"),
            ),
            submit_label="Send exits",
            guardrail_notes=("An order is the whole exit: work only the first day's size today.", "Solve again each morning. Fills, volumes and the watchlist will have moved."),
        ),
    )


def _params(params: type[BaseModel]) -> tuple[ParamGroupSpec, ...]:
    return (
        ParamGroupSpec(
            id="deadlines",
            title="What goes, and by when",
            fields=(
                b.param(params, "restricted_days", "Restricted issuers, days", fmt=b.INTEGER, step=1, sweep=(1, 2, 3, 5, 8)),
                b.param(params, "fallen_angel_days", "Fallen angels, days", fmt=b.INTEGER, step=1, sweep=(3, 6, 9, 12)),
                b.param(params, "watchlist_days", "Watchlist and excess, days", fmt=b.INTEGER, step=1, sweep=(5, 10, 15)),
                b.param(params, "sell_watchlist", "Sell watchlist names"),
                b.param(params, "max_issuer_pct", "Issuer cap", fmt=b.percent(1), step=0.005, low=0.005, sweep=(0.03, 0.04, 0.05, 0.08)),
            ),
        ),
        ParamGroupSpec(
            id="pace",
            title="Pace",
            fields=(
                b.param(params, "urgency_bps", "Charge for a day's delay", fmt=b.number(0), step=1, sweep=(0.0, 3.0, 6.0, 15.0, 40.0)),
                b.param(params, "max_adv_pct", "Share of daily volume", fmt=b.percent(0), step=0.01, low=0.01, sweep=(0.15, 0.2, 0.3, 0.5)),
                b.param(params, "max_daily_pct", "Share of account sold in a day", fmt=b.percent(0), step=0.01, low=0.01),
                b.param(params, "max_dts_drop_pct", "Credit risk shed in a day", fmt=b.percent(0), step=0.01, low=0.01, sweep=(0.1, 0.15, 0.25, 0.5)),
            ),
        ),
        ParamGroupSpec(
            id="cost",
            title="Cost",
            fields=(
                b.param(params, "impact_bps", "Impact of a day's volume", fmt=b.number(0), step=5, sweep=(60.0, 120.0, 240.0)),
                b.param(params, "max_cost_pct", "Most the exits may cost", fmt=b.percent(1), step=0.001, low=0.001),
                b.param(params, "min_piece_usd", "Smallest piece", fmt=b.USD, step=5_000),
            ),
        ),
    )


def _tabs() -> tuple[ViewTabSpec, ...]:
    schedule = b.tab(
        "schedule",
        "Exit schedule",
        "What goes, why, and on which day.",
        PANELS.chart(
            "by_day",
            "Proceeds by day",
            "exit_schedule",
            b.bars("day", b.total("proceeds_usd", fmt=b.DOLLARS_M), split_by="urgency", stacked=True, orders=BY_URGENCY),
            subtitle="Restricted issuers go first. A long tail is a thinly traded bond.",
            span=7,
            layout_label="By urgency",
            variants={
                "By issuer": b.heatmap("day", "issuer_name", b.total("face_usd", fmt=b.DOLLARS_K)),
                "Share of volume": b.heatmap("day", "issuer_name", b.largest("participation", "Share of volume", fmt=b.PCT1)),
            },
        ),
        PANELS.chart(
            "by_urgency",
            "What must go",
            "proposals",
            b.donut("urgency", b.total("net_money_usd", fmt=b.DOLLARS_M), orders=BY_URGENCY),
            span=5,
            cross_filter_column="urgency",
            layout_label="Urgency",
            variants={"Sector": b.donut("sector", b.total("net_money_usd", fmt=b.DOLLARS_M), orders=SECTOR_ORDER)},
        ),
        PANELS.grid(
            "orders",
            "Exit orders",
            "proposals",
            b.table(
                (
                    "portfolio_id", "issuer_name", "bond_id", "urgency", "sector", "rating", "prior_rating", "coupon", "maturity_date", "held_usd", "face_usd", "first_day_usd",
                    "last_day", "volume_days", "limit_price", "net_money_usd", "cost_usd", "impact_usd", "cost_pct",
                ),
                pinned=("portfolio_id", "issuer_name"),
                sort=("urgency", "-net_money_usd"),
                cells={"urgency": URGENCY_BADGE, "volume_days": b.BAR, "cost_pct": b.HEAT},
                totals=("net_money_usd", "cost_usd", "impact_usd"),
                orders=BY_URGENCY | {"rating": RATINGS, "prior_rating": RATINGS},
                dollars=b.DOLLARS_K, widths={"urgency": 172},
            ),
            brief=("portfolio_id", "issuer_name", "bond_id", "urgency", "rating", "face_usd", "first_day_usd", "last_day", "cost_pct"),
            span=12,
            height="lg",
            row_key="proposal_id",
            cross_filter_column="bond_id",
        ),
    )  # fmt: skip
    cost = b.tab(
        "cost",
        "Cost of leaving",
        "What the exits give away, and to what.",
        PANELS.chart(
            "cost_parts",
            "Cost by urgency",
            "exit_costs",
            b.bars("urgency", b.total("amount_usd", fmt=b.DOLLARS_K), split_by="part", stacked=True, orders=BY_URGENCY | {"part": PARTS}),
            subtitle="The spread is paid whatever the pace. Impact is what a slower exit saves.",
            span=5,
            cross_filter_column="urgency",
            layout_label="By urgency",
            variants={
                "By issuer": b.bars(
                    "issuer_name", b.total("amount_usd", fmt=b.DOLLARS_K), split_by="part", stacked=True, horizontal=True, orders={"part": PARTS}, sort=b.by_measure()
                )
            },
        ),
        PANELS.chart(
            "size_map",
            "Cost against size",
            "proposals",
            b.dots(
                "volume_days",
                "cost_pct",
                id="proposal_id",
                series="urgency",
                orders=BY_URGENCY,
                size="net_money_usd",
                tooltip=("portfolio_id", "issuer_name", "rating", "last_day"),
            ),
            subtitle="Exits far to the right are many days of volume, and need the most patience.",
            span=7,
        ),
        PANELS.grid(
            "accounts",
            "Accounts",
            "accounts",
            b.table(
                ("portfolio_id", "account_usd", "exit_usd", "exit_weight", "proceeds_usd", "cost_pct", "average_day", "last_day", "exits", "worst_dts_drop"),
                pinned=("portfolio_id",),
                sort=("-exit_weight",),
                cells={"exit_weight": b.BAR, "cost_pct": b.HEAT},
                totals=("exit_usd", "proceeds_usd"),
                dollars=b.DOLLARS_M,
            ),
            span=12,
            row_key="portfolio_id",
            cross_filter_column="portfolio_id",
        ),
    )
    risk = b.tab(
        "risk",
        "Risk shock",
        "How credit risk and duration leave the account, day by day.",
        PANELS.chart(
            "glide",
            "Credit risk left",
            "risk_shock",
            b.lines("day", "dts_left", series="portfolio_id"),
            subtitle="Duration times spread, as a share of where each account began. A cliff is a shock.",
            span=6,
            layout_label="Credit risk",
            variants={
                "Spread duration": b.lines("day", "spread_duration", series="portfolio_id"),
                "Duration": b.lines("day", "duration", series="portfolio_id"),
                "Cash": b.lines("day", "cash_weight", series="portfolio_id"),
            },
        ),
        PANELS.pivot(
            "shock_pivot",
            "Still to sell, by day",
            "risk_shock",
            b.pivot(
                ("day",),
                (
                    b.total("sold_usd", "Sold", fmt=b.DOLLARS_M),
                    b.total("left_usd", "Left", fmt=b.DOLLARS_M),
                    b.average("dts_left", title="Risk left", fmt=b.PCT1),
                    b.average("cash_weight", title="Cash", fmt=b.PCT1),
                ),
            ),
            span=6,
        ),
        PANELS.compliance(),
    )
    return schedule, cost, risk
