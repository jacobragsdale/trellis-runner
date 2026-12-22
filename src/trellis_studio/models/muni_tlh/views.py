"""The harvester's workspace: what the harvest is worth, which lots it takes, and what replaces them."""

from pydantic import BaseModel

from trellis_studio.compliance import COMPLIANCE
from trellis_studio.models.muni_tlh.analysis import BRIDGE, AccountView, BridgeView, LotView, PairView, ProposalView
from trellis_studio.models.muni_tlh.tables import ACTIONS
from trellis_studio.quant.ratings import RATINGS
from trellis_studio.views import builders as b
from trellis_studio.views.spec import BlotterColumn, BlotterSpec, ComplianceBadge, DatasetSpec, DiffSpec, ParamGroupSpec, ParamPreset, SweepSpec, Tone, ViewSpec, ViewTabSpec

DATASETS: tuple[DatasetSpec, ...] = (
    b.dataset("accounts", "Accounts", "one row per account harvested", AccountView, key=()),
    b.dataset("proposals", "Proposed trades", "one row per sale or replacement purchase", ProposalView, key=("proposal_id",)),
    b.dataset("harvest_pairs", "Harvest pairs", "one row per lot sold, beside what replaces it", PairView, key=("pair_id",)),
    b.dataset("tax_lots_impact", "Tax lots", "one row per lot held before the harvest", LotView, key=("lot_id",)),
    b.dataset("alpha_bridge", "Tax alpha bridge", "one row per part of an account's tax alpha", BridgeView, key=("step",)),
    COMPLIANCE,
)
PANELS = b.Panels(
    DATASETS,
    short={
        "home_state": "State",
        "alpha_bps": "Of assets",
        "tax_saved_usd": "Saved",
        "short_loss_usd": "Short",
        "long_loss_usd": "Long",
        "harvested_pct": "Captured",
        "turnover_pct": "Sold",
        "tax_alpha_usd": "Alpha",
        "duration_change": "Duration",
        "sold_issuer": "Sold",
        "sold_state": "Sold in",
        "sold_rating": "Sold rated",
        "bought_issuer": "Bought",
        "bought_state": "Bought in",
        "bought_rating": "Bought rated",
        "loss_usd": "Loss",
        "tax_benefit_usd": "Tax saved",
        "net_benefit_usd": "Net gain",
        "ytw_change": "Yield",
        "acquired_date": "Acquired",
        "market_value_usd": "Value",
        "unrealized_usd": "Gain",
        "unrealized_pct": "Gain %",
    },
)
WEIGHT = "account_usd"
ACTION_TONES: dict[str, Tone] = {
    "Harvested": "positive",
    "Held at a gain": "neutral",
    "Loss too small": "neutral",
    "Wash sale": "negative",
    "No replacement": "warning",
    "Not worth it": "info",
}


def view_spec(params: type[BaseModel]) -> ViewSpec:
    return ViewSpec(
        model_id="muni_tlh",
        title="Muni SMA — Tax-Loss Harvester",
        short_title="Muni TLH",
        mandate="muni_sma",
        direction="mixed",
        summary="Sells muni lots at a loss and swaps each into a bond that is not substantially identical, so the client banks the loss and keeps its exposure.",
        methodology=(
            "Lots far enough under their tax basis are matched with replacements of like duration, state and rating. An integer program picks the pairs that save the most "
            "tax after both trades' spread: losses offset short-term gains first, then long-term gains, then $3,000 of other income, and the rest carries forward at a "
            "discount. The wash-sale rule applies both ways over 30 days: a lot bought recently is not sold at a loss, and nothing like a bond sold at a loss is bought."
        ),
        tags=("Municipal", "Tax alpha", "Wash-sale guard", "Tax lots"),
        portfolio_noun="client",
        presets=(
            ParamPreset(id="default", label="Standard harvest", description="Takes losses over 1.5% and $1,000, with close replacements.", params={}),
            ParamPreset(
                id="year_end",
                label="Year-end sweep",
                description="Takes smaller losses and trades more of the account, as the tax year closes.",
                params={"min_loss_pct": 0.0075, "min_loss_usd": 500.0, "max_turnover_pct": 0.65, "max_duration_gap": 1.5},
            ),
            ParamPreset(
                id="high_conviction",
                label="Large losses only",
                description="Trades only for losses over 4% that save at least $15,000, so many accounts are left alone.",
                params={"min_loss_pct": 0.04, "min_loss_usd": 5_000.0, "min_tax_alpha_usd": 15_000.0},
                expects_rejections=True,
            ),
        ),
        params_ui=_params(params),
        kpis=(
            b.kpi("tax_alpha_usd", "Tax alpha", b.USD_THOUSANDS, "up", help="Tax saved and losses carried forward, less trading cost."),
            b.kpi("alpha_bps", "Alpha on assets", b.bps(1), "up", weight=WEIGHT),
            b.kpi("short_loss_usd", "Short-term losses", b.USD_THOUSANDS, help="These offset gains taxed at the highest rate."),
            b.kpi("long_loss_usd", "Long-term losses", b.USD_THOUSANDS),
            b.kpi("harvested_pct", "Losses captured", b.percent(0), "up", weight=WEIGHT, help="The share of harvestable losses taken."),
            b.kpi("turnover_pct", "Account sold", b.percent(1), "down", weight=WEIGHT, reference=b.limit_param("max_turnover_pct", "Cap")),
            b.kpi("duration_change", "Duration change", b.years(2, signed=True), "target_zero", weight=WEIGHT),
        ),
        datasets=DATASETS,
        views=_tabs(),
        sweep=SweepSpec(
            default_param="max_turnover_pct",
            x=b.axis("turnover_pct", "Account sold", b.percent(1), "down", weight=WEIGHT),
            y=b.axis("tax_alpha_usd", "Tax alpha", b.USD_THOUSANDS, "up"),
            frontier="min_x_max_y",
            reading="The first lots sold save the most. The curve flattens where further losses can only be carried forward.",
            table_metrics=(
                b.axis("tax_alpha_usd", "Tax alpha", b.USD_THOUSANDS, "up"),
                b.axis("turnover_pct", "Account sold", b.percent(1), "down", weight=WEIGHT),
                b.axis("harvested_pct", "Losses captured", b.percent(0), "up", weight=WEIGHT),
                b.axis("cost_usd", "Trading cost", b.USD_THOUSANDS, "down"),
                b.axis("pairs", "Pairs", b.INTEGER),
            ),
        ),
        diff=DiffSpec(
            headline_metrics=(
                b.axis("tax_alpha_usd", "Tax alpha", b.USD_THOUSANDS, "up"),
                b.axis("short_loss_usd", "Short-term losses", b.USD_THOUSANDS),
                b.axis("long_loss_usd", "Long-term losses", b.USD_THOUSANDS),
                b.axis("cost_usd", "Trading cost", b.USD_THOUSANDS, "down"),
            ),
            breakdown_title="Lots by what became of them",
            breakdown_dataset="tax_lots_impact",
            dimension_column="action",
            metric_column="unrealized_usd",
            metric_label="Unrealized gain or loss",
            before_after_layout=PANELS.labelled("tax_lots_impact", b.bars("action", b.total("unrealized_usd", fmt=b.DOLLARS_K), horizontal=True, orders={"action": ACTIONS})),
            trade_key=("portfolio_id", "pair_id", "side"),
            trade_diff_columns=("bond_id", "issuer_name", "face_usd", "limit_price", "realized_gain_usd"),
        ),
        blotter=BlotterSpec(
            allowed_sides=("Buy", "Sell"),
            lot_increment_usd=5_000,
            min_trade_usd=5_000,
            price_tolerance_pts=0.25,
            extra_columns=(
                BlotterColumn(column="pair_id", label="Pair"),
                BlotterColumn(column="realized_gain_usd", label="Realized gain", good="down"),
                BlotterColumn(column="effective_duration", label="Duration"),
                BlotterColumn(column="rating", label="Rating"),
            ),
            compliance_badges=(
                ComplianceBadge(rule_id="wash_sale_back", label="Wash sale: lookback"),
                ComplianceBadge(rule_id="wash_sale_forward", label="Wash sale: replacement"),
                ComplianceBadge(rule_id="de_minimis", label="De minimis"),
            ),
            submit_label="Send harvest pairs",
            guardrail_notes=(
                "Send both sides of a pair together: a sale alone leaves the client out of the market.",
                "No account of the household, a spouse's or an IRA included, may buy a bond like the one sold for 30 days.",
            ),
        ),
    )


def _params(params: type[BaseModel]) -> tuple[ParamGroupSpec, ...]:
    return (
        ParamGroupSpec(
            id="harvest",
            title="What to harvest",
            fields=(
                b.param(params, "min_loss_pct", "Least loss", fmt=b.percent(2), step=0.0025, sweep=(0.005, 0.01, 0.015, 0.025, 0.04)),
                b.param(params, "min_loss_usd", "Least loss in dollars", fmt=b.USD, step=250, sweep=(500.0, 1_000.0, 2_500.0, 5_000.0)),
                b.param(params, "min_tax_alpha_usd", "Least saved per account", fmt=b.USD, step=500),
                b.param(params, "max_turnover_pct", "Most of the account sold", fmt=b.percent(0), step=0.05, low=0.05, sweep=(0.1, 0.2, 0.3, 0.45, 0.65)),
                b.param(params, "carryforward_value", "Value of a loss carried forward", fmt=b.percent(0), step=0.05),
            ),
        ),
        ParamGroupSpec(
            id="replacement",
            title="What replaces it",
            fields=(
                b.param(params, "max_duration_gap", "Duration gap per pair", fmt=b.years(2), step=0.1, sweep=(0.5, 0.75, 1.0, 1.5, 2.5)),
                b.param(params, "max_duration_drift", "Account duration drift", fmt=b.years(2), step=0.05),
                b.param(params, "max_rating_drop", "Rating notches given up", fmt=b.INTEGER, step=1, sweep=(0, 1, 2, 3)),
                b.param(params, "keep_state", "Keep the client's state"),
                b.param(params, "de_minimis_buffer_pts", "De minimis cushion", fmt=b.number(2), step=0.25),
            ),
        ),
        ParamGroupSpec(
            id="wash_sale",
            title="Wash-sale rule",
            description="When two bonds of one obligor count as substantially identical. Ask the tax desk before loosening these.",
            collapsed=True,
            fields=(
                b.param(params, "min_coupon_difference", "Coupon difference", fmt=b.percent(2), step=0.0025),
                b.param(params, "min_maturity_difference", "Maturity difference", fmt=b.years(1), step=0.5),
            ),
        ),
    )


def _tabs() -> tuple[ViewTabSpec, ...]:
    actions, by_rating = {"action": ACTIONS}, {"sold_rating": RATINGS, "bought_rating": RATINGS}
    harvest = b.tab(
        "harvest",
        "Harvest",
        "What the harvest is worth, and where it comes from.",
        PANELS.chart(
            "bridge",
            "From losses to tax alpha",
            "alpha_bridge",
            b.waterfall("step", b.total("amount_usd", fmt=b.DOLLARS_K), orders={"step": tuple(BRIDGE)}),
            subtitle="Tax saved now, plus what is carried forward, less the spread both trades pay.",
            span=5,
        ),
        PANELS.chart(
            "lots",
            "Every lot: gain or loss by time held",
            "tax_lots_impact",
            b.dots("held_days", "unrealized_pct", id="lot_id", series="action", size="market_value_usd", tooltip=("issuer_name", "bond_id", "unrealized_usd", "term")),
            subtitle="A lot held 365 days or less is short-term, and its loss is worth more.",
            span=7,
            layout_label="By time held",
            variants={
                "By duration": b.dots(
                    "effective_duration", "unrealized_pct", id="lot_id", series="action", size="market_value_usd", tooltip=("issuer_name", "held_days", "unrealized_usd")
                )
            },
        ),
        PANELS.chart(
            "by_account",
            "Losses taken by account",
            "harvest_pairs",
            b.bars("portfolio_id", b.total("loss_usd", fmt=b.DOLLARS_K), split_by="term", stacked=True),
            span=5,
            cross_filter_column="portfolio_id",
            layout_label="By term",
            variants={"Benefit and cost": b.bars("portfolio_id", (b.total("tax_benefit_usd", fmt=b.DOLLARS_K), b.total("cost_usd", fmt=b.DOLLARS_K)))},
        ),
        PANELS.grid(
            "accounts",
            "Accounts",
            "accounts",
            b.table(
                (
                    "portfolio_id",
                    "home_state",
                    "account_usd",
                    "tax_alpha_usd",
                    "alpha_bps",
                    "tax_saved_usd",
                    "short_loss_usd",
                    "long_loss_usd",
                    "harvested_pct",
                    "turnover_pct",
                    "duration_change",
                ),
                pinned=("portfolio_id",),
                sort=("-tax_alpha_usd",),
                cells={"tax_alpha_usd": b.BAR, "harvested_pct": b.HEAT},
                totals=("tax_alpha_usd", "tax_saved_usd", "short_loss_usd", "long_loss_usd"),
                dollars=b.DOLLARS_K,
            ),
            brief=("portfolio_id", "tax_alpha_usd", "tax_saved_usd", "alpha_bps", "harvested_pct", "turnover_pct"),
            span=7,
            row_key="portfolio_id",
            cross_filter_column="portfolio_id",
        ),
    )
    swaps = b.tab(
        "pairs",
        "Replacement pairs",
        "What is sold, what replaces it, and how alike they are.",
        PANELS.grid(
            "pair_grid",
            "Sold and bought",
            "harvest_pairs",
            b.table(
                (
                    "portfolio_id",
                    "sold_issuer",
                    "sold_state",
                    "sold_rating",
                    "bought_issuer",
                    "bought_state",
                    "bought_rating",
                    "term",
                    "loss_usd",
                    "tax_benefit_usd",
                    "cost_usd",
                    "net_benefit_usd",
                    "duration_change",
                    "ytw_change",
                ),
                pinned=("portfolio_id",),
                sort=("-net_benefit_usd",),
                cells={"net_benefit_usd": b.BAR, "ytw_change": b.DIVERGING, "duration_change": b.DIVERGING},
                totals=("loss_usd", "tax_benefit_usd", "cost_usd", "net_benefit_usd"),
                orders=by_rating,
                dollars=b.DOLLARS_K,
                widths={"sold_issuer": 250, "bought_issuer": 250, "term": 84},
            ),
            brief=("portfolio_id", "sold_issuer", "bought_issuer", "term", "loss_usd", "net_benefit_usd", "duration_change", "ytw_change"),
            span=12,
            height="lg",
            row_key="pair_id",
            cross_filter_column="portfolio_id",
        ),
        PANELS.chart(
            "swap_risk",
            "What each swap changes",
            "harvest_pairs",
            b.dots("duration_change", "ytw_change", id="pair_id", series="term", size="loss_usd", tooltip=("sold_issuer", "bought_issuer", "net_benefit_usd")),
            subtitle="Close to the centre is a like-for-like swap. Up is more yield, and right is more duration.",
            span=5,
        ),
        PANELS.pivot(
            "state_mix",
            "Trades by state",
            "proposals",
            b.pivot(("state", "rating"), (b.total("net_money_usd", "Net", fmt=b.DOLLARS_K),), split_by=("side",), orders={"rating": RATINGS}),
            span=7,
            layout_label="By state",
            variants={
                "By rating": b.pivot(
                    ("rating",),
                    (b.total("net_money_usd", "Net", fmt=b.DOLLARS_K), b.average("effective_duration", "net_money_usd", "Dur.", fmt=b.TWO_DP)),
                    split_by=("side",),
                    orders={"rating": RATINGS},
                )
            },
        ),
    )
    lots = b.tab(
        "tax_lots",
        "Tax lots and rules",
        "Why each lot was taken or left, and every wash-sale and limit check.",
        PANELS.pivot(
            "action_pivot",
            "Lots by what became of them",
            "tax_lots_impact",
            b.pivot(
                ("action", "term"),
                (b.rows("Lots"), b.total("market_value_usd", "Value", fmt=b.DOLLARS_K), b.total("unrealized_usd", "Unrealized", fmt=b.DOLLARS_K)),
                orders=actions,
                expand_depth=1,
                tree=180,
            ),
            span=6,
            cross_filter_column="action",
        ),
        PANELS.chart(
            "action_bars",
            "Gains and losses left and taken",
            "tax_lots_impact",
            b.bars("action", b.total("unrealized_usd", fmt=b.DOLLARS_K), split_by="term", stacked=True, horizontal=True, orders=actions),
            subtitle="A loss still on the book is one a rule, or its size, kept from being harvested.",
            span=6,
            cross_filter_column="action",
        ),
        PANELS.grid(
            "lot_grid",
            "Tax lots",
            "tax_lots_impact",
            b.table(
                ("lot_id", "issuer_name", "state", "rating", "acquired_date", "held_days", "term", "market_value_usd", "unrealized_usd", "unrealized_pct", "action"),
                pinned=("lot_id",),
                sort=("unrealized_usd",),
                cells={"unrealized_pct": b.DIVERGING, "action": b.badges(ACTION_TONES)},
                orders={"rating": RATINGS},
                dollars=b.DOLLARS_K,
                widths={"issuer_name": 332},
            ),
            brief=("lot_id", "issuer_name", "held_days", "term", "market_value_usd", "unrealized_usd", "unrealized_pct", "action"),
            span=12,
            height="lg",
            row_key="lot_id",
        ),
        PANELS.compliance(),
    )
    return harvest, swaps, lots
