"""The hedger's workspace: how much of the liability is hedged and where on the curve, the cash it pays, and the trades."""

from pydantic import BaseModel

from trellis_studio.compliance import COMPLIANCE
from trellis_studio.models.inst_ldi.analysis import STAGES, CashflowView, GlideView, KrdView, PlanView, ProposalView
from trellis_studio.quant.ratings import RATINGS
from trellis_studio.taxable_views import SECTOR_ORDER
from trellis_studio.views import builders as b
from trellis_studio.views.spec import BlotterColumn, BlotterSpec, ComplianceBadge, DatasetSpec, DiffSpec, ParamGroupSpec, ParamPreset, SweepSpec, ViewSpec, ViewTabSpec

DATASETS: tuple[DatasetSpec, ...] = (
    b.dataset("plans", "Plans", "one row per pension plan", PlanView, key=()),
    b.dataset("proposals", "Proposed trades", "one row per bond traded for a plan", ProposalView, key=("proposal_id",)),
    b.dataset("liability_krd", "Dollar duration by key rate", "one row per key rate of a plan", KrdView, key=("tenor",)),
    b.dataset("cashflow_match", "Cash flows by year", "one row per year of a plan", CashflowView, key=("year",)),
    b.dataset("glide_path", "Glide path", "a plan's hedge ratio on the path, before and after", GlideView, key=("stage",)),
    COMPLIANCE,
)
PANELS = b.Panels(
    DATASETS,
    short={
        "liabilities_usd": "Liabilities",
        "funded_status": "Funded status",
        "matching_usd": "Matching",
        "hedge_target": "Hedge target",
        "hedge_ratio_before": "Before",
        "hedge_ratio": "After",
        "surplus_duration_gap": "Dur. gap",
        "funded_volatility_before": "Vol. before",
        "funded_volatility": "Vol. after",
        "matching_yield": "Yield",
        "credit_pct": "Credit",
        "cash_cover": "Cash cover",
        "turnover_pct": "Turnover",
        "benefit_usd": "Due",
        "after_usd": "Paid",
        "gap_usd": "Gap",
        "running_gap_usd": "Running",
        "ytm": "Yield",
        "dv01_usd": "DV01",
    },
)
OWED, MATCHING = "liabilities_usd", "matching_usd"


def view_spec(params: type[BaseModel]) -> ViewSpec:
    return ViewSpec(
        model_id="inst_ldi",
        title="Institutional — Liability-Driven Investing Hedge",
        short_title="LDI Hedge",
        mandate="institutional",
        direction="mixed",
        summary="Hedges each pension plan's liabilities as far as its funded status calls for, matching them along the curve with STRIPS, long Treasuries and high-grade credit.",
        methodology=(
            "Benefits are discounted on the AA corporate curve, which gives a plan's funded status and its liability's dollar duration at five key rates. A straight glide "
            "path turns funded status into a target hedge ratio: the assets' dollar duration over the liability's. An integer program trades whole lots to meet the target at"
            " every key rate, paying a charge for each miss, for the most yield net of cost, within caps on credit, issuers, STRIPS and turnover. Growth assets count as "
            "assets and hedge nothing."
        ),
        tags=("Institutional", "Pension", "Glide path", "Key-rate matched"),
        portfolio_noun="plan",
        presets=(
            ParamPreset(id="default", label="Glide path", description="Half hedged at 75% funded, rising to fully hedged at 105%.", params={}),
            ParamPreset(
                id="full_hedge",
                label="Hedge in full",
                description="Hedges every plan by its whole liability, which the less funded ones do not have the bonds to do.",
                params={"least_hedged": 0.9, "max_strips_pct": 0.5, "max_turnover_pct": 0.35},
                expects_rejections=True,
            ),
            ParamPreset(
                id="credit_carry",
                label="Earn more credit",
                description="More corporates, down to BBB+, for spread over the discount curve.",
                params={"max_credit_pct": 0.65, "min_rating": "BBB+", "krd_penalty_bps": 15.0},
            ),
            ParamPreset(
                id="rates_view", label="Expect higher rates", description="Hedges ten points less than the glide path says, to gain if rates rise.", params={"hedge_tilt": -0.1}
            ),
        ),
        params_ui=_params(params),
        kpis=(
            b.kpi("funded_status", "Funded status", b.percent(1), "up", weight=OWED),
            b.kpi(
                "hedge_ratio",
                "Hedge ratio",
                b.percent(1),
                "neutral",
                weight=OWED,
                reference=b.limit_metric("hedge_target", "Glide path"),
                help="The assets' dollar duration over the liability's.",
            ),
            b.kpi(
                "funded_volatility",
                "Funded volatility",
                b.percent(2),
                "down",
                weight=OWED,
                reference=b.before("funded_volatility_before"),
                help="A year's move in the funded status from rates alone.",
            ),
            b.kpi("surplus_duration_gap", "Surplus duration gap", b.years(2, signed=True), "target_zero", weight=OWED),
            b.kpi("credit_carry", "Credit carry", b.bps(0), "up", weight=MATCHING, help="Spread over Treasuries less expected loss, on the matching portfolio."),
            b.kpi("matching_yield", "Matching yield", b.yields(2), "up", weight=MATCHING, reference=b.before("matching_yield_before")),
        ),
        datasets=DATASETS,
        views=_tabs(),
        sweep=SweepSpec(
            default_param="hedge_tilt",
            x=b.axis("funded_volatility", "Funded status volatility", b.percent(2), "down", weight=OWED),
            y=b.axis("matching_yield", "Matching yield", b.yields(2), "up", weight=MATCHING),
            frontier="min_x_max_y",
            reading="Hedging more steadies the funded status. Where yield falls faster than volatility, the last points of hedge are dear.",
            table_metrics=(
                b.axis("hedge_ratio", "Hedge ratio", b.percent(1), weight=OWED),
                b.axis("funded_volatility", "Funded volatility", b.percent(2), "down", weight=OWED),
                b.axis("matching_yield", "Yield", b.yields(2), "up", weight=MATCHING),
                b.axis("credit_carry", "Carry", b.bps(0), "up", weight=MATCHING),
                b.axis("turnover_pct", "Turnover", b.percent(1), "down", weight=MATCHING),
            ),
        ),
        diff=DiffSpec(
            headline_metrics=(
                b.axis("hedge_ratio", "Hedge ratio", b.percent(1), weight=OWED),
                b.axis("funded_volatility", "Funded volatility", b.percent(2), "down", weight=OWED),
                b.axis("matching_yield", "Yield", b.yields(2), "up", weight=MATCHING),
                b.axis("credit_pct", "Credit", b.percent(1), weight=MATCHING),
            ),
            breakdown_title="Hedge by key rate",
            breakdown_dataset="liability_krd",
            dimension_column="tenor",
            metric_column="gap_after_usd",
            metric_label="Dollar duration from target",
            before_after_layout=PANELS.labelled("liability_krd", b.bars("tenor", b.total("gap_after_usd", fmt=b.DOLLARS_K), orders={"tenor": "tenor"})),
            trade_diff_columns=("issuer_name", "face_usd", "limit_price", "dv01_usd", "weight_change"),
        ),
        blotter=BlotterSpec(
            allowed_sides=("Buy", "Sell"),
            lot_increment_usd=100_000,
            min_trade_usd=100_000,
            price_tolerance_pts=1.0,
            extra_columns=(
                BlotterColumn(column="dv01_usd", label="Dollar duration"),
                BlotterColumn(column="effective_duration", label="Duration"),
                BlotterColumn(column="ytm", label="Yield", good="up"),
                BlotterColumn(column="weight_change", label="Weight change"),
            ),
            compliance_badges=(
                ComplianceBadge(rule_id="hedge_ratio", label="Hedge ratio"),
                ComplianceBadge(rule_id="credit", label="Credit"),
                ComplianceBadge(rule_id="strips", label="STRIPS"),
            ),
            submit_label="Send hedge",
            guardrail_notes=(
                "Trade both sides together: half a hedge moves the funded status more than none.",
                "STRIPS trade by yield. Check the dollar duration of a fill, not its face.",
            ),
        ),
    )


def _params(params: type[BaseModel]) -> tuple[ParamGroupSpec, ...]:
    return (
        ParamGroupSpec(
            id="glide",
            title="Glide path",
            fields=(
                b.param(params, "glide_from", "Path begins at funded status", fmt=b.percent(0), step=0.01),
                b.param(params, "least_hedged", "Hedge ratio there", fmt=b.percent(0), step=0.05, sweep=(0.3, 0.4, 0.5, 0.6)),
                b.param(params, "glide_to", "Path ends at funded status", fmt=b.percent(0), step=0.01),
                b.param(params, "most_hedged", "Hedge ratio there", fmt=b.percent(0), step=0.05, sweep=(0.9, 1.0, 1.1)),
                b.param(params, "hedge_tilt", "Tilt", fmt=b.percent(0, signed=True), step=0.01, sweep=(-0.1, -0.05, 0.0, 0.05, 0.1)),
                b.param(params, "hedge_band", "Band around the target", fmt=b.percent(0), step=0.01, low=0.01),
            ),
        ),
        ParamGroupSpec(
            id="curve",
            title="Curve and credit",
            fields=(
                b.param(params, "krd_penalty_bps", "Charge for a key-rate miss", fmt=b.number(0), step=1, sweep=(5.0, 15.0, 30.0, 60.0, 120.0)),
                b.param(params, "min_rating", "Lowest rating", options={rating: rating for rating in RATINGS}, sweep=("AA-", "A-", "BBB+")),
                b.param(params, "max_credit_pct", "Credit cap", fmt=b.percent(0), step=0.05, sweep=(0.3, 0.4, 0.5, 0.65)),
                b.param(params, "max_strips_pct", "STRIPS cap", fmt=b.percent(0), step=0.05, sweep=(0.25, 0.4, 0.55)),
                b.param(params, "max_issuer_pct", "Issuer cap", fmt=b.percent(1), step=0.005, low=0.005),
            ),
        ),
        ParamGroupSpec(
            id="trading",
            title="Trading and cash",
            fields=(
                b.param(params, "max_turnover_pct", "Turnover cap", fmt=b.percent(0), step=0.01, low=0.01, sweep=(0.15, 0.2, 0.25, 0.4)),
                b.param(params, "max_cash_pct", "Most cash left", fmt=b.percent(1), step=0.001),
                b.param(params, "min_cash_cover", "Benefits covered, five years", fmt=b.percent(0), step=0.05),
                b.param(params, "min_piece_usd", "Smallest trade", fmt=b.USD, step=100_000),
            ),
        ),
    )


def _tabs() -> tuple[ViewTabSpec, ...]:
    tenors, by_stage, by_rating = {"tenor": "tenor"}, {"stage": STAGES}, {"rating": RATINGS}
    hedge = b.tab(
        "hedge",
        "Hedge",
        "How much of the liability is hedged, and where on the curve.",
        PANELS.chart(
            "dollar_duration",
            "Dollar duration by key rate",
            "liability_krd",
            b.bars(
                "tenor",
                (b.total("before_usd", "Before", fmt=b.DOLLARS_K), b.total("after_usd", "After", fmt=b.DOLLARS_K), b.total("target_usd", "Target", fmt=b.DOLLARS_K)),
                orders=tenors,
            ),
            subtitle="Dollars per basis point. After should meet the target throughout.",
            span=7,
            layout_label="Against target",
            variants={
                "Against liability": b.bars("tenor", (b.total("liability_usd", fmt=b.DOLLARS_K), b.total("after_usd", fmt=b.DOLLARS_K)), orders=tenors),
                "Gap by plan": b.heatmap("tenor", "portfolio_id", b.total("gap_after_usd", fmt=b.DOLLARS_K), orders=tenors),
            },
        ),
        PANELS.chart(
            "glide",
            "Glide path",
            "glide_path",
            b.lines("funded_status", "hedge_ratio", series="stage", orders=by_stage),
            subtitle="Each plan by its funded status. After should lie on the path.",
            span=5,
        ),
        PANELS.grid(
            "plans",
            "Plans",
            "plans",
            b.table(
                (
                    "portfolio_id", "plan_name", "liabilities_usd", "funded_status", "matching_usd", "hedge_target", "hedge_ratio_before", "hedge_ratio", "surplus_duration_gap",
                    "funded_volatility_before", "funded_volatility", "matching_yield", "credit_pct", "cash_cover", "turnover_pct",
                ),
                pinned=("portfolio_id", "plan_name"),
                sort=("funded_status",),
                cells={"hedge_ratio": b.BAR, "surplus_duration_gap": b.DIVERGING, "funded_volatility": b.HEAT},
                totals=("liabilities_usd", "matching_usd"),
                dollars=b.DOLLARS_M,
            ),
            brief=("portfolio_id", "plan_name", "liabilities_usd", "funded_status", "matching_usd", "hedge_target", "hedge_ratio_before", "hedge_ratio"),
            span=12,
            row_key="portfolio_id",
            cross_filter_column="portfolio_id",
        ),
    )  # fmt: skip
    cash = b.tab(
        "cashflows",
        "Cash flows",
        "What the bonds pay, against the benefits due.",
        PANELS.chart(
            "match",
            "Bond cash flows against benefits",
            "cashflow_match",
            b.bars("year", (b.total("benefit_usd", "Benefits due", fmt=b.DOLLARS_M), b.total("after_usd", "Paid by the bonds", fmt=b.DOLLARS_M))),
            subtitle="The spikes are STRIPS and bonds maturing. Growth assets and contributions meet the rest.",
            span=12,
            height="lg",
            layout_label="After",
            variants={
                "Before and after": b.bars(
                    "year",
                    (
                        b.total("before_usd", "Paid before", fmt=b.DOLLARS_M),
                        b.total("after_usd", "Paid after", fmt=b.DOLLARS_M),
                        b.total("benefit_usd", "Benefits due", fmt=b.DOLLARS_M),
                    ),
                )
            },
        ),
        PANELS.chart(
            "running",
            "Running gap",
            "cashflow_match",
            b.lines("year", "running_gap_usd", series="portfolio_id"),
            subtitle="Benefits not yet met by the bonds' own payments, added up over the years.",
            span=6,
        ),
        PANELS.grid(
            "years",
            "Year by year",
            "cashflow_match",
            b.table(
                ("portfolio_id", "year", "benefit_usd", "after_usd", "gap_usd", "running_gap_usd"),
                pinned=("portfolio_id", "year"),
                sort=("portfolio_id", "year"),
                cells={"gap_usd": b.DIVERGING},
                dollars=b.DOLLARS_M,
            ),
            brief=("portfolio_id", "year", "benefit_usd", "after_usd", "gap_usd"),
            span=6,
            cross_filter_column="portfolio_id",
        ),
    )
    trades = b.tab(
        "trades",
        "Trades and rules",
        "What to trade, and every check.",
        PANELS.chart(
            "trade_map",
            "Dollar duration added",
            "proposals",
            b.bars("sector", b.total("dv01_usd", fmt=b.DOLLARS_K), split_by="side", horizontal=True, orders=SECTOR_ORDER),
            subtitle="Dollars per basis point each trade adds, or takes away.",
            span=5,
        ),
        PANELS.chart(
            "trade_dots",
            "Yield against duration, a dot per trade",
            "proposals",
            b.dots("effective_duration", "ytm", id="proposal_id", series="side", size="net_money_usd", tooltip=("plan_name", "issuer_name", "rating", "dv01_usd")),
            subtitle="The longer the bond, the more dollar duration each dollar traded moves.",
            span=7,
        ),
        PANELS.grid(
            "orders",
            "Proposed trades",
            "proposals",
            b.table(
                (
                    "portfolio_id",
                    "side",
                    "issuer_name",
                    "sector",
                    "rating",
                    "coupon",
                    "maturity_date",
                    "face_usd",
                    "limit_price",
                    "net_money_usd",
                    "dv01_usd",
                    "ytm",
                    "effective_duration",
                    "cost_usd",
                    "weight_change",
                ),
                pinned=("portfolio_id", "side"),
                sort=("portfolio_id", "side", "-net_money_usd"),
                cells={"side": b.SIDE, "dv01_usd": b.DIVERGING},
                totals=("dv01_usd", "cost_usd"),
                orders=by_rating,
                dollars=b.DOLLARS_K,
                formats={"face_usd": b.DOLLARS_M, "net_money_usd": b.DOLLARS_M},
                widths={"side": 120},
            ),
            brief=("portfolio_id", "side", "issuer_name", "sector", "rating", "face_usd", "dv01_usd", "ytm", "weight_change"),
            span=12,
            height="lg",
            row_key="proposal_id",
        ),
        PANELS.compliance(),
    )
    return hedge, cash, trades
