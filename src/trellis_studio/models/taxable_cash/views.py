"""The cash investor's workspace: what the cash earns, and how it leaves the account against its benchmark."""

from pydantic import BaseModel

from trellis_studio.compliance import COMPLIANCE
from trellis_studio.models.taxable_cash.analysis import PARTS, AccountView, ProposalView, ReturnView
from trellis_studio.quant.ratings import RATINGS
from trellis_studio.taxable_views import KRD_PROFILE, SECTOR_ORDER, SECTOR_PROFILE, SLEEVE_ORDER, krd_panel, sector_panel
from trellis_studio.views import builders as b
from trellis_studio.views.spec import BlotterColumn, BlotterSpec, ComplianceBadge, DatasetSpec, DiffSpec, ParamGroupSpec, ParamPreset, SweepSpec, ViewSpec, ViewTabSpec

DATASETS: tuple[DatasetSpec, ...] = (
    b.dataset("accounts", "Accounts", "one row per account", AccountView, key=()),
    b.dataset("proposals", "Proposed purchases", "one row per bond bought for an account", ProposalView, key=("proposal_id",)),
    b.dataset("return_parts", "Expected return", "one row per part of a purchase's yearly return", ReturnView, key=("bond_id", "part")),
    KRD_PROFILE,
    SECTOR_PROFILE,
    COMPLIANCE,
)
PANELS = b.Panels(DATASETS, short={"ytm": "Yield", "benchmark_name": "Benchmark", "invested_usd": "Invested", "purchase_yield": "Yield", "purchase_oas": "OAS"})
INVESTED, ACCOUNT = "invested_usd", "account_usd"


def view_spec(params: type[BaseModel]) -> ViewSpec:
    return ViewSpec(
        model_id="taxable_cash",
        title="Taxable SMA — Core Cash Investment",
        short_title="Core Cash",
        mandate="taxable_sma",
        direction="buy_only",
        summary="Puts an account's cash into Treasuries, agencies and corporates for yield and roll-down, while the whole account tracks its benchmark.",
        methodology=(
            "Each bond is valued at its expected return over a year on an unchanged curve: yield, plus roll-down, less expected default and downgrade loss, less the cost of "
            "buying. An integer program buys whole lots that earn the most, and pays a charge for each year of gap to the benchmark at the 2, 5, 10, 20 and 30-year points. "
            "Duration, credit risk, issuers and sectors are kept inside bands around the benchmark, counting what the account already holds."
        ),
        tags=("Taxable", "Core", "Carry and roll", "Key-rate matched"),
        portfolio_noun="account",
        presets=(
            ParamPreset(id="default", label="Balanced core", description="Yield and roll-down, with a close hold on the benchmark's curve.", params={}),
            ParamPreset(
                id="curve_tight",
                label="Track the curve",
                description="Closes key-rate gaps first, and takes less credit risk.",
                params={"krd_penalty_bps": 80.0, "duration_band": 0.2, "max_dts_ratio": 1.2},
            ),
            ParamPreset(
                id="carry",
                label="Reach for carry",
                description="Lets the curve drift for more spread and roll-down.",
                params={"krd_penalty_bps": 3.0, "duration_band": 0.75, "max_dts_ratio": 2.0, "sector_band_pct": 0.12, "min_rating": "BBB-"},
            ),
            ParamPreset(
                id="high_quality",
                label="High quality",
                description="AA- and better inside a narrow duration band.",
                params={"min_rating": "AA-", "max_dts_ratio": 1.1, "duration_band": 0.2},
            ),
        ),
        params_ui=_params(params),
        kpis=(
            b.kpi("invested_usd", "Cash invested", b.USD_MILLIONS, "up"),
            b.kpi(
                "expected_return",
                "12-month return",
                b.yields(2),
                "up",
                weight=INVESTED,
                help="Expected over a year. Yield and roll-down, less expected credit loss and buying cost.",
            ),
            b.kpi("purchase_oas", "Spread bought", b.bps(0), "up", weight=INVESTED),
            b.kpi(
                "tracking_error",
                "Curve tracking error",
                b.bps(1),
                "down",
                weight=ACCOUNT,
                reference=b.before("tracking_error_before"),
                help="Yearly volatility from key-rate gaps.",
            ),
            b.kpi("duration_gap", "Duration gap", b.years(2, signed=True), "target_zero", weight=ACCOUNT, reference=b.limit_param("duration_band", "Band")),
            b.kpi(
                "dts_ratio", "Credit risk ratio", b.ratio(2), weight=ACCOUNT, reference=b.limit_param("max_dts_ratio", "Cap"), help="Duration times spread, over the benchmark's."
            ),
        ),
        datasets=DATASETS,
        views=_tabs(),
        sweep=SweepSpec(
            default_param="krd_penalty_bps",
            x=b.axis("tracking_error", "Curve tracking error", b.bps(1), "down", weight=ACCOUNT),
            y=b.axis("expected_return", "Expected return", b.yields(2), "up", weight=INVESTED),
            frontier="min_x_max_y",
            reading="Each point trades curve risk for carry. Left of the bend, tracking tighter costs return quickly.",
            table_metrics=(
                b.axis("expected_return", "Expected return", b.yields(2), "up", weight=INVESTED),
                b.axis("tracking_error", "Tracking error", b.bps(1), "down", weight=ACCOUNT),
                b.axis("purchase_oas", "Spread bought", b.bps(0), "up", weight=INVESTED),
                b.axis("dts_ratio", "Credit risk", b.ratio(2), weight=ACCOUNT),
                b.axis("positions_bought", "Purchases", b.INTEGER),
            ),
        ),
        diff=DiffSpec(
            headline_metrics=(
                b.axis("expected_return", "Expected return", b.yields(2), "up", weight=INVESTED),
                b.axis("purchase_oas", "Spread bought", b.bps(1), "up", weight=INVESTED),
                b.axis("tracking_error", "Tracking error", b.bps(1), "down", weight=ACCOUNT),
                b.axis("invested_usd", "Invested", b.USD_MILLIONS, "up"),
            ),
            breakdown_title="Purchases by sector",
            breakdown_dataset="proposals",
            dimension_column="sector",
            metric_column="net_money_usd",
            metric_label="Purchases",
            before_after_layout=PANELS.labelled("proposals", b.bars("sector", b.total("net_money_usd", fmt=b.DOLLARS_M), orders=SECTOR_ORDER)),
            trade_diff_columns=("issuer_name", "rating", "face_usd", "limit_price", "expected_return"),
        ),
        blotter=BlotterSpec(
            allowed_sides=("Buy",),
            lot_increment_usd=5_000,
            min_trade_usd=5_000,
            price_tolerance_pts=0.25,
            extra_columns=(
                BlotterColumn(column="expected_return", label="Return, 12m", good="up"),
                BlotterColumn(column="oas", label="OAS", good="up"),
                BlotterColumn(column="effective_duration", label="Duration"),
                BlotterColumn(column="weight", label="Weight"),
            ),
            compliance_badges=(
                ComplianceBadge(rule_id="duration_gap", label="Duration"),
                ComplianceBadge(rule_id="issuer_cap", label="Issuer cap"),
                ComplianceBadge(rule_id="exclusions", label="Exclusions"),
            ),
            submit_label="Send purchases",
            guardrail_notes=(
                "A changed size moves the account off its key-rate targets: solve again after a large edit.",
                "Offers are good for the inventory shown; a block may be gone.",
            ),
        ),
    )


def _params(params: type[BaseModel]) -> tuple[ParamGroupSpec, ...]:
    return (
        ParamGroupSpec(
            id="tracking",
            title="Curve",
            fields=(
                b.param(params, "krd_penalty_bps", "Charge for a key-rate gap", fmt=b.number(0), step=1, sweep=(0.0, 5.0, 15.0, 40.0, 120.0)),
                b.param(params, "duration_band", "Duration band", fmt=b.years(2), step=0.05, low=0.05, sweep=(0.1, 0.25, 0.5, 1.0)),
            ),
        ),
        ParamGroupSpec(
            id="credit",
            title="Credit and concentration",
            fields=(
                b.param(params, "min_rating", "Lowest rating", options={rating: rating for rating in RATINGS}),
                b.param(params, "max_dts_ratio", "Credit risk cap", fmt=b.ratio(2), step=0.05, sweep=(1.0, 1.25, 1.5, 2.0)),
                b.param(params, "max_issuer_pct", "Issuer cap", fmt=b.percent(1), step=0.005, low=0.005, sweep=(0.03, 0.045, 0.06, 0.1)),
                b.param(params, "sector_band_pct", "Sector overweight", fmt=b.percent(0), step=0.01, sweep=(0.02, 0.05, 0.08, 0.15)),
            ),
        ),
        ParamGroupSpec(
            id="trading",
            title="Trading",
            fields=(
                b.param(params, "min_lot_usd", "Smallest lot", fmt=b.USD, step=5_000, sweep=(5_000, 25_000, 50_000, 100_000)),
                b.param(params, "min_invested_pct", "Least invested", fmt=b.percent(0), step=0.01),
            ),
        ),
    )


def _tabs() -> tuple[ViewTabSpec, ...]:
    by_rating = {"rating": RATINGS}
    earns = b.tab(
        "carry",
        "Carry and roll",
        "What the cash is expected to earn over a year, and from what.",
        PANELS.chart(
            "return_bridge",
            "Where the return comes from",
            "return_parts",
            b.waterfall("part", b.total("amount_usd", fmt=b.DOLLARS_K), orders={"part": PARTS}),
            subtitle="A year on an unchanged curve, in dollars.",
            span=5,
        ),
        PANELS.chart(
            "yield_map",
            "Return against duration",
            "proposals",
            b.dots(
                "effective_duration",
                "expected_return",
                id="bond_id",
                series="sleeve",
                orders=SLEEVE_ORDER,
                size="net_money_usd",
                tooltip=("issuer_name", "rating", "oas", "roll_down"),
            ),
            subtitle="High for its duration is a bond the curve pays to own.",
            span=7,
            cross_filter_column="bond_id",
            layout_label="Return",
            variants={
                "Spread": b.dots("effective_duration", "oas", id="bond_id", series="sleeve", orders=SLEEVE_ORDER, size="net_money_usd", tooltip=("issuer_name", "rating", "ytm")),
                "Roll-down": b.dots("effective_duration", "roll_down", id="bond_id", series="sleeve", orders=SLEEVE_ORDER, size="net_money_usd", tooltip=("issuer_name", "ytm")),
            },
        ),
        PANELS.grid(
            "trades",
            "Proposed purchases",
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
                    "ytm",
                    "oas",
                    "roll_down",
                    "expected_return",
                    "effective_duration",
                    "weight",
                ),
                pinned=("portfolio_id",),
                sort=("portfolio_id", "-net_money_usd"),
                cells={"side": b.SIDE, "expected_return": b.HEAT, "weight": b.BAR},
                totals=("face_usd", "net_money_usd"),
                orders=by_rating,
                dollars=b.DOLLARS_K,
            ),
            brief=("portfolio_id", "bond_id", "issuer_name", "rating", "face_usd", "limit_price", "ytm", "oas", "expected_return", "effective_duration"),
            span=12,
            height="lg",
            row_key="proposal_id",
            cross_filter_column="bond_id",
        ),
    )
    fit = b.tab(
        "benchmark",
        "Benchmark fit",
        "How the purchases move the account toward its benchmark.",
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
                    "invested_usd",
                    "purchase_yield",
                    "purchase_oas",
                    "expected_return",
                    "tracking_error_before",
                    "tracking_error",
                    "duration_gap",
                    "dts_ratio",
                ),
                pinned=("portfolio_id",),
                cells={"tracking_error": b.HEAT, "duration_gap": b.DIVERGING},
                totals=("account_usd", "invested_usd"),
                dollars=b.DOLLARS_M,
                widths={"benchmark_name": 332},
            ),
            brief=("portfolio_id", "benchmark_name", "account_usd", "invested_usd", "expected_return", "tracking_error_before", "tracking_error", "duration_gap"),
            span=12,
            row_key="portfolio_id",
            cross_filter_column="portfolio_id",
        ),
    )
    rules = b.tab(
        "rules",
        "Mix and rules",
        "What was bought, by sleeve and rating, and every check.",
        PANELS.pivot(
            "mix",
            "Purchases by sleeve and sector",
            "proposals",
            b.pivot(
                ("sleeve", "sector"),
                (
                    b.total("net_money_usd", "Net", fmt=b.DOLLARS_K),
                    b.average("ytm", "net_money_usd", "Yield", fmt=b.PCT),
                    b.average("oas", "net_money_usd", fmt=b.BP),
                    b.average("effective_duration", "net_money_usd", "Duration", fmt=b.TWO_DP),
                ),
                orders=SLEEVE_ORDER | SECTOR_ORDER,
                expand_depth=1,
                tree=166,
            ),
            span=7,
            layout_label="By sector",
            variants={
                "By rating": b.pivot(
                    ("sleeve", "rating"), (b.total("net_money_usd", fmt=b.DOLLARS_K), b.average("oas", "net_money_usd", fmt=b.BP)), orders=SLEEVE_ORDER | by_rating, expand_depth=1
                )
            },
        ),
        PANELS.chart(
            "mix_donut",
            "Share of purchases",
            "proposals",
            b.donut("sleeve", b.total("net_money_usd", fmt=b.DOLLARS_K), orders=SLEEVE_ORDER),
            span=5,
            layout_label="Sleeve",
            variants={"Rating": b.donut("rating", b.total("net_money_usd", fmt=b.DOLLARS_K), orders=by_rating)},
        ),
        PANELS.compliance(),
    )
    return earns, fit, rules
