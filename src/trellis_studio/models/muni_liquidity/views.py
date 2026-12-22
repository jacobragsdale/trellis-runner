"""The liquidator's workspace: what the cash costs, which lots pay for it, and the ladder that is left."""

from pydantic import BaseModel

from trellis_studio.compliance import COMPLIANCE
from trellis_studio.models.muni_liquidity.analysis import STEPS, AccountView, CostView, LotView, ProposalView, RungView
from trellis_studio.models.muni_liquidity.tables import OUTCOMES
from trellis_studio.quant.ratings import RATINGS
from trellis_studio.views import builders as b
from trellis_studio.views.spec import BlotterColumn, BlotterSpec, ComplianceBadge, DatasetSpec, DiffSpec, ParamGroupSpec, ParamPreset, SweepSpec, Tone, ViewSpec, ViewTabSpec

DATASETS: tuple[DatasetSpec, ...] = (
    b.dataset("accounts", "Withdrawals", "one row per client withdrawing", AccountView, key=()),
    b.dataset("proposals", "Proposed sales", "one row per lot sold", ProposalView, key=("proposal_id",)),
    b.dataset("lot_liquidation", "Tax lots", "one row per lot, sold or kept", LotView, key=("lot_id",)),
    b.dataset("rung_impact", "Ladder before and after", "one row per rung of a client's ladder", RungView, key=("rung",)),
    b.dataset("cost_bridge", "Cost bridge", "one row per part of a withdrawal's cost", CostView, key=("step",)),
    COMPLIANCE,
)
PANELS = b.Panels(
    DATASETS,
    short={
        "withdrawal_usd": "Asked",
        "raised_usd": "Raised",
        "overshoot_usd": "Over",
        "tax_usd": "Tax",
        "trading_cost_usd": "Spread",
        "total_cost_bps": "Cost",
        "tax_avoided_usd": "Tax avoided",
        "short_gain_usd": "Short gains",
        "long_gain_usd": "Long gains",
        "rung_drift_pct": "Drift",
        "duration_change": "Duration",
        "face_before_usd": "Held",
        "face_sold_usd": "Sold",
        "face_left_usd": "Left",
        "gain_usd": "Gain",
        "gain_pct": "Gain %",
    },
)
WEIGHT = "raised_usd"
OUTCOME_TONES: dict[str, Tone] = {"Sold in full": "negative", "Sold in part": "warning", "Kept": "neutral"}


def view_spec(params: type[BaseModel]) -> ViewSpec:
    return ViewSpec(
        model_id="muni_liquidity",
        title="Muni SMA — Client Withdrawal",
        short_title="Muni Withdrawal",
        mandate="muni_sma",
        direction="sell_only",
        summary="Raises the cash a client is withdrawing from its muni lots, at the least tax, trading cost and harm to the ladder.",
        methodology=(
            "An integer program chooses how much of each tax lot to sell. It nets short- and long-term gains the way the tax return does, with the year's gains so far and "
            "losses carried in, counts part of what a loss left over will save later, adds the bid-ask spread, and charges for bending the ladder. Sales are whole $5,000 "
            "pieces, raise the target and no more than one piece over it, and either clear a lot or leave a round one."
        ),
        tags=("Municipal", "Withdrawal", "Tax lots", "No dust"),
        portfolio_noun="client",
        presets=(
            ParamPreset(id="default", label="Balanced", description="Weighs tax against keeping the ladder's shape.", params={}),
            ParamPreset(
                id="lowest_tax",
                label="Lowest tax",
                description="Ignores the ladder's shape and sells whatever is taxed least.",
                params={"rung_drift_penalty_bps": 0.0, "max_rung_drift_pct": 0.6},
            ),
            ParamPreset(
                id="keep_ladder",
                label="Keep the ladder",
                description="Sells evenly across rungs, and pays more tax to do it.",
                params={"rung_drift_penalty_bps": 300.0, "max_rung_drift_pct": 0.1},
            ),
            ParamPreset(
                id="cost_review",
                label="Cost review",
                description="Rejects any withdrawal that costs over 0.3% of the cash raised, so a person sees it first.",
                params={"max_cost_pct": 0.003},
                expects_rejections=True,
            ),
        ),
        params_ui=_params(params),
        kpis=(
            b.kpi("raised_usd", "Cash raised", b.USD_MILLIONS, reference=b.limit_metric("needed_usd", "Needed", "at_least")),
            b.kpi("tax_usd", "Tax on the sales", b.USD_THOUSANDS, "down", help="Negative where losses save more tax than the gains owe."),
            b.kpi("tax_avoided_usd", "Tax avoided", b.USD_THOUSANDS, "up", help="Beside selling the same share of every lot."),
            b.kpi("total_cost_bps", "Total cost", b.bps(1), "down", weight=WEIGHT, reference=b.limit_param("max_cost_pct", "Soft cap")),
            b.kpi("rung_drift_pct", "Ladder drift", b.percent(1), "down", weight=WEIGHT, reference=b.limit_param("max_rung_drift_pct", "Soft cap")),
            b.kpi("overshoot_usd", "Raised beyond target", b.USD, "target_zero"),
        ),
        datasets=DATASETS,
        views=_tabs(),
        sweep=SweepSpec(
            default_param="rung_drift_penalty_bps",
            x=b.axis("rung_drift_pct", "Ladder drift", b.percent(1), "down", weight=WEIGHT),
            y=b.axis("total_cost_bps", "Total cost", b.bps(1), "down", weight=WEIGHT),
            frontier="min_x_min_y",
            reading="Selling the lots taxed least bends the ladder. The curve shows what keeping its shape costs in tax and spread.",
            table_metrics=(
                b.axis("rung_drift_pct", "Ladder drift", b.percent(1), "down", weight=WEIGHT),
                b.axis("total_cost_bps", "Total cost", b.bps(1), "down", weight=WEIGHT),
                b.axis("tax_usd", "Tax", b.USD_THOUSANDS, "down"),
                b.axis("trading_cost_usd", "Trading cost", b.USD_THOUSANDS, "down"),
                b.axis("lots_sold", "Lots sold", b.INTEGER),
            ),
        ),
        diff=DiffSpec(
            headline_metrics=(
                b.axis("tax_usd", "Tax", b.USD_THOUSANDS, "down"),
                b.axis("trading_cost_usd", "Trading cost", b.USD_THOUSANDS, "down"),
                b.axis("rung_drift_pct", "Ladder drift", b.percent(1), "down", weight=WEIGHT),
                b.axis("raised_usd", "Raised", b.USD_MILLIONS),
            ),
            breakdown_title="What each rung gives up",
            breakdown_dataset="rung_impact",
            dimension_column="rung",
            metric_column="sold_usd",
            metric_label="Sold",
            before_after_layout=PANELS.labelled("rung_impact", b.bars("rung", (b.total("before_usd", "Before", fmt=b.DOLLARS_M), b.total("after_usd", "After", fmt=b.DOLLARS_M)))),
            trade_key=("portfolio_id", "lot_id", "side"),
            trade_diff_columns=("issuer_name", "face_usd", "limit_price", "realized_gain_usd", "term"),
        ),
        blotter=BlotterSpec(
            allowed_sides=("Sell",),
            lot_increment_usd=5_000,
            min_trade_usd=5_000,
            price_tolerance_pts=0.25,
            extra_columns=(
                BlotterColumn(column="lot_id", label="Lot"),
                BlotterColumn(column="term", label="Term"),
                BlotterColumn(column="realized_gain_usd", label="Realized gain", good="down"),
                BlotterColumn(column="effective_duration", label="Duration"),
            ),
            compliance_badges=(
                ComplianceBadge(rule_id="cash_raised", label="Cash met"),
                ComplianceBadge(rule_id="no_dust", label="No dust"),
                ComplianceBadge(rule_id="min_sale", label="Sale size"),
            ),
            submit_label="Send withdrawal sales",
            guardrail_notes=(
                "Name the tax lot on the order: the custodian's default, first in first out, would realize other gains.",
                "A smaller fill may leave a lot under a round size, or the client short of cash.",
            ),
        ),
    )


def _params(params: type[BaseModel]) -> tuple[ParamGroupSpec, ...]:
    return (
        ParamGroupSpec(
            id="objective",
            title="Tax against shape",
            fields=(
                b.param(params, "rung_drift_penalty_bps", "Charge for bending the ladder", fmt=b.number(0), step=10, sweep=(0.0, 25.0, 60.0, 150.0, 400.0)),
                b.param(params, "max_rung_drift_pct", "Warn when drift passes", fmt=b.percent(0), step=0.05),
                b.param(params, "carryforward_value", "Value of a loss carried forward", fmt=b.percent(0), step=0.05),
                b.param(params, "max_cost_pct", "Review when cost passes", fmt=b.percent(1), step=0.001),
            ),
        ),
        ParamGroupSpec(
            id="lots",
            title="Lots and cash",
            fields=(
                b.param(params, "min_remaining_lot_usd", "Smallest lot left", fmt=b.USD, step=5_000, sweep=(5_000, 25_000, 50_000, 100_000)),
                b.param(params, "min_sale_usd", "Smallest sale", fmt=b.USD, step=5_000, sweep=(5_000, 10_000, 25_000, 50_000)),
                b.param(params, "max_overshoot_usd", "Most raised beyond target", fmt=b.USD, step=500),
                b.param(params, "cash_reserve_usd", "Cash kept", fmt=b.USD, step=1_000),
            ),
        ),
    )


def _tabs() -> tuple[ViewTabSpec, ...]:
    outcomes = {"outcome": OUTCOMES}
    cost = b.tab(
        "cost",
        "Cost of the cash",
        "What each withdrawal costs, and what choosing the lots saves.",
        PANELS.chart(
            "cost_bridge",
            "From a pro-rata sale to this one",
            "cost_bridge",
            b.waterfall("step", b.total("amount_usd", fmt=b.DOLLARS_K), orders={"step": tuple(STEPS)}, rising="loss"),
            subtitle="Tax had every lot been cut alike, less what choosing lots avoids, plus the spread paid.",
            span=5,
        ),
        PANELS.chart(
            "lots",
            "Every lot: gain by time held",
            "lot_liquidation",
            b.dots("held_days", "gain_pct", id="lot_id", series="outcome", size="face_before_usd", tooltip=("issuer_name", "bond_id", "gain_usd", "share_sold")),
            subtitle="Lots at a loss, low on the chart, go first. Short-term gains, high and left, go last.",
            span=7,
            layout_label="By time held",
            variants={
                "By duration": b.dots("effective_duration", "gain_pct", id="lot_id", series="outcome", size="face_before_usd", tooltip=("issuer_name", "held_days", "share_sold"))
            },
        ),
        PANELS.grid(
            "accounts",
            "Withdrawals",
            "accounts",
            b.table(
                (
                    "portfolio_id",
                    "withdrawal_usd",
                    "raised_usd",
                    "overshoot_usd",
                    "tax_usd",
                    "trading_cost_usd",
                    "total_cost_bps",
                    "tax_avoided_usd",
                    "short_gain_usd",
                    "long_gain_usd",
                    "rung_drift_pct",
                    "duration_change",
                ),
                pinned=("portfolio_id",),
                sort=("-withdrawal_usd",),
                cells={"total_cost_bps": b.HEAT, "tax_avoided_usd": b.BAR},
                totals=("withdrawal_usd", "raised_usd", "tax_usd", "trading_cost_usd", "tax_avoided_usd"),
                dollars=b.DOLLARS_K,
                formats={"tax_usd": b.DOLLARS_K1, "trading_cost_usd": b.DOLLARS_K1},
            ),
            brief=(
                "portfolio_id",
                "withdrawal_usd",
                "raised_usd",
                "tax_usd",
                "trading_cost_usd",
                "total_cost_bps",
                "tax_avoided_usd",
                "short_gain_usd",
                "long_gain_usd",
                "rung_drift_pct",
            ),
            span=12,
            row_key="portfolio_id",
            cross_filter_column="portfolio_id",
        ),
    )
    ladder = b.tab(
        "ladder",
        "The ladder left",
        "How the sales change the shape of what the client keeps.",
        PANELS.chart(
            "rungs",
            "Rungs before and after",
            "rung_impact",
            b.bars("rung", (b.total("before_usd", "Before", fmt=b.DOLLARS_M), b.total("after_usd", "After", fmt=b.DOLLARS_M))),
            subtitle="An even sale shrinks every rung alike.",
            span=7,
            cross_filter_column="rung",
            layout_label="Dollars",
            variants={"Sold by client": b.heatmap("rung", "portfolio_id", b.total("sold_usd", fmt=b.DOLLARS_K), where=b.some("sold_usd"))},
        ),
        PANELS.chart(
            "sold_states",
            "Sales by state",
            "proposals",
            b.donut("state", b.total("net_money_usd", fmt=b.DOLLARS_K), sort=b.by_measure()),
            span=5,
            layout_label="State",
            variants={
                "Rating": b.donut("rating", b.total("net_money_usd", fmt=b.DOLLARS_K), orders={"rating": RATINGS}),
                "Sector": b.donut("sector", b.total("net_money_usd", fmt=b.DOLLARS_K), sort=b.by_measure()),
            },
        ),
        PANELS.pivot(
            "rung_pivot",
            "Rung weights by client",
            "rung_impact",
            b.pivot(
                ("portfolio_id", "rung"),
                (
                    b.total("before_usd", fmt=b.DOLLARS_K),
                    b.total("sold_usd", fmt=b.DOLLARS_K),
                    b.total("before_usd", "Share before", show_as="percent_of_parent"),
                    b.total("after_usd", "Share after", show_as="percent_of_parent"),
                ),
            ),
            span=12,
            cross_filter_column="portfolio_id",
        ),
    )
    lots = b.tab(
        "lots_rules",
        "Lots and rules",
        "Each lot's fate, the orders, and the checks.",
        PANELS.pivot(
            "outcomes",
            "Lots by outcome",
            "lot_liquidation",
            b.pivot(
                ("outcome", "term"),
                (b.rows("Lots"), b.total("face_sold_usd", "Sold", fmt=b.DOLLARS_K), b.total("gain_usd", "Gain", fmt=b.DOLLARS_K)),
                orders=outcomes,
                expand_depth=1,
                tree=166,
            ),
            span=6,
            cross_filter_column="outcome",
        ),
        PANELS.chart(
            "outcome_bars",
            "Face sold and kept",
            "lot_liquidation",
            b.bars(
                "outcome", (b.total("face_sold_usd", "Sold", fmt=b.DOLLARS_M), b.total("face_left_usd", "Kept", fmt=b.DOLLARS_M)), stacked=True, horizontal=True, orders=outcomes
            ),
            subtitle="A lot is sold whole or not at all unless what is left stays a round size.",
            span=6,
            cross_filter_column="outcome",
        ),
        PANELS.grid(
            "lot_grid",
            "Tax lots",
            "lot_liquidation",
            b.table(
                ("lot_id", "issuer_name", "state", "rating", "term", "held_days", "face_before_usd", "face_sold_usd", "face_left_usd", "gain_usd", "gain_pct", "outcome"),
                pinned=("lot_id",),
                sort=("outcome", "gain_pct"),
                cells={"gain_pct": b.DIVERGING, "outcome": b.badges(OUTCOME_TONES)},
                orders=outcomes | {"rating": RATINGS},
                dollars=b.DOLLARS_K,
                widths={"issuer_name": 332, "outcome": 150},
            ),
            brief=("lot_id", "issuer_name", "term", "held_days", "face_before_usd", "face_sold_usd", "gain_pct", "outcome"),
            span=12,
            height="lg",
            row_key="lot_id",
        ),
        PANELS.compliance(),
    )
    return cost, ladder, lots
