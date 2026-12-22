"""The rebalancer's workspace: what the trades add, how they fix the fit, and what the account holds after."""

from pydantic import BaseModel

from trellis_studio.compliance import COMPLIANCE
from trellis_studio.models.taxable_rebalance.analysis import BRIDGE, CHANGES, AccountView, BridgeView, PositionView, ProposalView
from trellis_studio.quant.ratings import RATINGS
from trellis_studio.taxable_views import KRD_PROFILE, SECTOR_ORDER, SECTOR_PROFILE, SLEEVE_ORDER, krd_panel, sector_panel
from trellis_studio.views import builders as b
from trellis_studio.views.spec import BlotterColumn, BlotterSpec, ComplianceBadge, DatasetSpec, DiffSpec, ParamGroupSpec, ParamPreset, SweepSpec, Tone, ViewSpec, ViewTabSpec

DATASETS: tuple[DatasetSpec, ...] = (
    b.dataset("accounts", "Accounts", "one row per account", AccountView, key=()),
    b.dataset("proposals", "Proposed trades", "one row per bond traded for an account", ProposalView, key=("proposal_id",)),
    b.dataset("positions_after", "Positions", "one row per bond held before or after", PositionView, key=("bond_id",)),
    b.dataset("return_bridge", "Return bridge", "one row per step of an account's change in return", BridgeView, key=("step",)),
    KRD_PROFILE,
    SECTOR_PROFILE,
    COMPLIANCE,
)
PANELS = b.Panels(
    DATASETS,
    short={
        "ytm": "Yield",
        "benchmark_name": "Benchmark",
        "return_before": "Return was",
        "return_after": "Return",
        "net_gain_bps": "Gained",
        "turnover_pct": "Turnover",
        "cost_bps": "Cost",
        "before_usd": "Before",
        "after_usd": "After",
        "change_usd": "Traded",
        "weight_before": "Was",
        "weight_after": "Weight",
    },
)
WEIGHT = "account_usd"
CHANGE_TONES: dict[str, Tone] = {"Bought": "positive", "Added to": "positive", "Kept": "neutral", "Trimmed": "warning", "Sold out": "negative"}


def view_spec(params: type[BaseModel]) -> ViewSpec:
    return ViewSpec(
        model_id="taxable_rebalance",
        title="Taxable SMA — Core Rebalance & Roll-Down",
        short_title="Core Rebalance",
        mandate="taxable_sma",
        direction="mixed",
        summary="Brings a drifted account back to its benchmark's curve and credit risk, and picks up yield and roll-down net of what the trades cost.",
        methodology=(
            "Sales and purchases are chosen together by an integer program. Each dollar moved earns the difference in a year's yield, roll-down and expected credit loss, and pays "
            "half the bid-ask spread on both sides. Gaps to the benchmark at five key rates carry a charge, and duration, credit risk, issuers and sectors stay in bands. The "
            "turnover cap sets how far the account can go in one rebalance."
        ),
        tags=("Taxable", "Core", "Roll-down", "Turnover cap"),
        portfolio_noun="account",
        presets=(
            ParamPreset(id="default", label="Standard rebalance", description="Up to 20% turnover, weighing return against curve fit.", params={}),
            ParamPreset(
                id="low_turnover",
                label="Low turnover",
                description="Sells at most 5%, which is too little to bring the most drifted accounts back inside their limits.",
                params={"max_turnover_pct": 0.05},
                expects_rejections=True,
            ),
            ParamPreset(
                id="roll_down",
                label="Harvest roll-down",
                description="Lets key rates drift to own the steep part of the curve.",
                params={"krd_penalty_bps": 4.0, "duration_band": 0.5, "max_turnover_pct": 0.3},
            ),
            ParamPreset(
                id="index_like",
                label="Index-like",
                description="Closes every curve gap and keeps credit risk near the benchmark's.",
                params={"krd_penalty_bps": 100.0, "max_dts_ratio": 1.15, "max_turnover_pct": 0.35},
            ),
        ),
        params_ui=_params(params),
        kpis=(
            b.kpi(
                "net_gain_bps", "Net return gained", b.bps(1, signed=True), "up", weight=WEIGHT, help="A year's change in yield, roll-down and expected loss, less trading cost."
            ),
            b.kpi("return_after", "12-month return", b.yields(2), "up", weight=WEIGHT, reference=b.before("return_before"), help="Expected over a year on an unchanged curve."),
            b.kpi("tracking_error", "Curve tracking error", b.bps(1), "down", weight=WEIGHT, reference=b.before("tracking_error_before")),
            b.kpi("turnover_pct", "Turnover", b.percent(1), "down", weight=WEIGHT, reference=b.limit_param("max_turnover_pct", "Cap")),
            b.kpi(
                "dts_ratio", "Credit risk ratio", b.ratio(2), weight=WEIGHT, reference=b.limit_param("max_dts_ratio", "Cap"), help="Duration times spread, over the benchmark's."
            ),
            b.kpi("cost_usd", "Trading cost", b.USD_THOUSANDS, "down"),
        ),
        datasets=DATASETS,
        views=_tabs(),
        sweep=SweepSpec(
            default_param="max_turnover_pct",
            x=b.axis("turnover_pct", "Turnover", b.percent(1), "down", weight=WEIGHT),
            y=b.axis("improvement_bps", "Improvement", b.bps(1), "up", weight=WEIGHT),
            frontier="min_x_max_y",
            reading="The first trades fix the worst gaps. Where the curve flattens, more turnover buys little.",
            table_metrics=(
                b.axis("improvement_bps", "Improvement", b.bps(1), "up", weight=WEIGHT),
                b.axis("turnover_pct", "Turnover", b.percent(1), "down", weight=WEIGHT),
                b.axis("net_gain_bps", "Return gained", b.bps(1, signed=True), "up", weight=WEIGHT),
                b.axis("tracking_error", "Tracking error", b.bps(1), "down", weight=WEIGHT),
                b.axis("cost_usd", "Trading cost", b.USD_THOUSANDS, "down"),
            ),
        ),
        diff=DiffSpec(
            headline_metrics=(
                b.axis("net_gain_bps", "Return gained", b.bps(1, signed=True), "up", weight=WEIGHT),
                b.axis("tracking_error", "Tracking error", b.bps(1), "down", weight=WEIGHT),
                b.axis("turnover_pct", "Turnover", b.percent(1), "down", weight=WEIGHT),
                b.axis("dts_ratio", "Credit risk", b.ratio(2), weight=WEIGHT),
            ),
            breakdown_title="Curve gap by key rate",
            breakdown_dataset="krd_profile",
            dimension_column="tenor",
            metric_column="gap_after",
            metric_label="Gap to benchmark",
            metric_rollup="mean",
            before_after_layout=PANELS.labelled("krd_profile", b.bars("tenor", b.average("gap_after", fmt=b.TWO_DP), orders={"tenor": "tenor"})),
            trade_diff_columns=("issuer_name", "face_usd", "limit_price", "weight_change", "expected_return"),
        ),
        blotter=BlotterSpec(
            allowed_sides=("Buy", "Sell"),
            lot_increment_usd=5_000,
            min_trade_usd=5_000,
            price_tolerance_pts=0.25,
            extra_columns=(
                BlotterColumn(column="weight_change", label="Weight change"),
                BlotterColumn(column="expected_return", label="Return, 12m", good="up"),
                BlotterColumn(column="oas", label="OAS"),
                BlotterColumn(column="effective_duration", label="Duration"),
            ),
            compliance_badges=(
                ComplianceBadge(rule_id="duration_gap", label="Duration"),
                ComplianceBadge(rule_id="turnover", label="Turnover"),
                ComplianceBadge(rule_id="dts_ratio", label="Credit risk"),
            ),
            submit_label="Send rebalance",
            guardrail_notes=("The purchases are paid for by the sales: send the sales first, or as a program.", "Dropping one side leaves the account off its duration target."),
        ),
    )


def _params(params: type[BaseModel]) -> tuple[ParamGroupSpec, ...]:
    return (
        ParamGroupSpec(
            id="trading",
            title="Turnover and cost",
            fields=(
                b.param(params, "max_turnover_pct", "Turnover cap", fmt=b.percent(0), step=0.01, low=0.01, sweep=(0.1, 0.15, 0.2, 0.3, 0.45)),
                b.param(params, "cost_weight", "Weight on trading cost", fmt=b.ratio(2), step=0.1, sweep=(0.25, 0.5, 1.0, 2.0)),
                b.param(params, "min_trade_usd", "Smallest trade", fmt=b.USD, step=5_000, sweep=(25_000, 50_000, 100_000, 250_000)),
                b.param(params, "max_cash_pct", "Most cash left", fmt=b.percent(1), step=0.001),
                b.param(params, "min_improvement_bps", "Least improvement", fmt=b.number(0), step=1),
            ),
        ),
        ParamGroupSpec(
            id="curve",
            title="Curve",
            fields=(
                b.param(params, "krd_penalty_bps", "Charge for a key-rate gap", fmt=b.number(0), step=1, sweep=(2.0, 10.0, 20.0, 50.0, 120.0)),
                b.param(params, "duration_band", "Duration band", fmt=b.years(2), step=0.05, low=0.05, sweep=(0.1, 0.25, 0.5, 1.0)),
            ),
        ),
        ParamGroupSpec(
            id="credit",
            title="Credit and concentration",
            fields=(
                b.param(params, "max_dts_ratio", "Credit risk cap", fmt=b.ratio(2), step=0.05, sweep=(1.1, 1.3, 1.5, 2.0)),
                b.param(params, "min_dts_ratio", "Credit risk floor", fmt=b.ratio(2), step=0.05),
                b.param(params, "max_issuer_pct", "Issuer cap", fmt=b.percent(1), step=0.005, low=0.005),
                b.param(params, "sector_band_pct", "Sector overweight", fmt=b.percent(0), step=0.01, sweep=(0.02, 0.04, 0.06, 0.12)),
            ),
        ),
    )


def _tabs() -> tuple[ViewTabSpec, ...]:
    by_rating, by_change = {"rating": RATINGS}, {"change": CHANGES}
    gains = b.tab(
        "return",
        "Return and roll",
        "What the trades add to a year's return, and which ones add it.",
        PANELS.chart(
            "bridge",
            "What the trades add to a year's return",
            "return_bridge",
            b.waterfall("step", b.total("amount_usd", fmt=b.DOLLARS_K), orders={"step": tuple(BRIDGE)}, where=b.without("step", "Return before")),
            subtitle="Dollars on an unchanged curve, after the cost of trading.",
            span=6,
            layout_label="The change",
            variants={"Before to after": b.waterfall("step", b.total("amount_usd", fmt=b.DOLLARS_K), orders={"step": tuple(BRIDGE)})},
        ),
        PANELS.chart(
            "roll_map",
            "Roll-down against duration",
            "proposals",
            b.dots("effective_duration", "roll_down", id="bond_id", series="side", size="net_money_usd", tooltip=("issuer_name", "sector", "expected_return", "oas")),
            subtitle="Purchases should sit above sales of like duration.",
            span=6,
            cross_filter_column="bond_id",
            layout_label="Roll-down",
            variants={
                "Total return": b.dots("effective_duration", "expected_return", id="bond_id", series="side", size="net_money_usd", tooltip=("issuer_name", "roll_down", "oas"))
            },
        ),
        PANELS.grid(
            "trades",
            "Proposed trades",
            "proposals",
            b.table(
                (
                    "portfolio_id",
                    "side",
                    "bond_id",
                    "issuer_name",
                    "sector",
                    "rating",
                    "coupon",
                    "maturity_date",
                    "face_usd",
                    "limit_price",
                    "net_money_usd",
                    "cost_usd",
                    "ytm",
                    "oas",
                    "roll_down",
                    "expected_return",
                    "weight_change",
                ),
                pinned=("portfolio_id", "side"),
                sort=("portfolio_id", "side", "-net_money_usd"),
                cells={"side": b.SIDE, "weight_change": b.DIVERGING, "expected_return": b.HEAT},
                totals=("cost_usd",),
                orders=by_rating,
                dollars=b.DOLLARS_K,
                widths={"side": 120},
            ),
            brief=("portfolio_id", "side", "bond_id", "issuer_name", "rating", "face_usd", "limit_price", "expected_return", "weight_change"),
            span=12,
            height="lg",
            row_key="proposal_id",
            cross_filter_column="bond_id",
        ),
    )
    fit = b.tab(
        "fit",
        "Benchmark fit",
        "How much of the drift the trades undo.",
        krd_panel(PANELS),
        sector_panel(PANELS),
        PANELS.grid(
            "accounts",
            "Accounts",
            "accounts",
            b.table(
                (
                    "portfolio_id",
                    "benchmark_name",
                    "account_usd",
                    "return_before",
                    "return_after",
                    "net_gain_bps",
                    "turnover_pct",
                    "cost_bps",
                    "tracking_error_before",
                    "tracking_error",
                    "duration_gap",
                    "dts_ratio_before",
                    "dts_ratio",
                ),
                pinned=("portfolio_id",),
                cells={"net_gain_bps": b.DIVERGING, "tracking_error": b.HEAT, "turnover_pct": b.BAR},
                totals=("account_usd",),
                dollars=b.DOLLARS_M,
                widths={"benchmark_name": 332},
            ),
            brief=("portfolio_id", "benchmark_name", "account_usd", "return_after", "net_gain_bps", "turnover_pct", "tracking_error_before", "tracking_error"),
            span=12,
            row_key="portfolio_id",
            cross_filter_column="portfolio_id",
        ),
    )
    positions = b.tab(
        "positions",
        "Positions and rules",
        "The account after the trades, and every check.",
        PANELS.pivot(
            "position_pivot",
            "Positions by sleeve",
            "positions_after",
            b.pivot(
                ("sleeve", "sector"),
                (b.total("before_usd", fmt=b.DOLLARS_M), b.total("after_usd", fmt=b.DOLLARS_M), b.total("change_usd", fmt=b.DOLLARS_M)),
                orders=SLEEVE_ORDER | SECTOR_ORDER,
                expand_depth=1,
                tree=166,
            ),
            span=6,
            cross_filter_column="sleeve",
            layout_label="By sector",
            variants={"By change": b.pivot(("change",), (b.rows("Positions"), b.total("change_usd", fmt=b.DOLLARS_M)), orders=by_change)},
        ),
        PANELS.chart(
            "position_changes",
            "What each sector gains and gives up",
            "positions_after",
            b.bars("sector", b.total("change_usd", fmt=b.DOLLARS_M), split_by="change", stacked=True, horizontal=True, orders=SECTOR_ORDER | by_change),
            subtitle="Left of zero is sold, and right of it is bought.",
            span=6,
        ),
        PANELS.grid(
            "position_grid",
            "Positions before and after",
            "positions_after",
            b.table(
                (
                    "portfolio_id",
                    "issuer_name",
                    "sleeve",
                    "sector",
                    "rating",
                    "change",
                    "before_usd",
                    "after_usd",
                    "change_usd",
                    "weight_before",
                    "weight_after",
                    "expected_return",
                    "effective_duration",
                ),
                pinned=("portfolio_id",),
                sort=("portfolio_id", "-after_usd"),
                cells={"change": b.badges(CHANGE_TONES), "weight_after": b.BAR, "change_usd": b.DIVERGING},
                orders=by_rating | by_change,
                dollars=b.DOLLARS_K,
            ),
            brief=("portfolio_id", "issuer_name", "rating", "change", "before_usd", "after_usd", "change_usd", "weight_after", "effective_duration"),
            span=12,
            height="lg",
        ),
        PANELS.compliance(),
    )
    return gains, fit, positions
