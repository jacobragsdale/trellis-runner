"""The allocator's workspace: who took what of each offer and in what order, and how each account fits its benchmark."""

from pydantic import BaseModel

from trellis_studio.compliance import COMPLIANCE
from trellis_studio.models.inst_allocator.analysis import AccountView, FillView, OfferView, ProposalView
from trellis_studio.quant.ratings import RATINGS
from trellis_studio.taxable_views import KRD_PROFILE, SECTOR_ORDER, SECTOR_PROFILE, SLEEVE_ORDER, krd_panel, sector_panel
from trellis_studio.views import builders as b
from trellis_studio.views.spec import BlotterColumn, BlotterSpec, ComplianceBadge, DatasetSpec, DiffSpec, ParamGroupSpec, ParamPreset, SweepSpec, ViewSpec, ViewTabSpec

DATASETS: tuple[DatasetSpec, ...] = (
    b.dataset("accounts", "Accounts", "one row per account", AccountView, key=()),
    b.dataset("proposals", "Proposed trades", "one row per bond traded for an account", ProposalView, key=("proposal_id",)),
    b.dataset("inventory_fills", "Inventory by wave", "one row per account and dealer offer", FillView, key=("bond_id",)),
    b.dataset("offers", "Dealer offers", "one row per dealer offer, over the whole run", OfferView, key=("bond_id",), per_portfolio=False),
    KRD_PROFILE,
    SECTOR_PROFILE,
    COMPLIANCE,
)
PANELS = b.Panels(
    DATASETS,
    short={
        "offered_usd": "Offered",
        "before_usd": "Found",
        "asked_usd": "Asked",
        "taken_usd": "Took",
        "short_usd": "Short",
        "after_usd": "Left",
        "benchmark_name": "Benchmark",
        "bought_usd": "Bought",
        "fill_ratio": "Filled",
        "sold_usd": "Sold",
        "turnover_pct": "Turnover",
        "net_gain_bps": "Gained",
        "concession_bps": "Concession",
    },
)
WEIGHT = "account_usd"


def view_spec(params: type[BaseModel]) -> ViewSpec:
    return ViewSpec(
        model_id="inst_allocator",
        title="Institutional — Core Plus Multi-Account Allocator",
        short_title="Core Plus Allocator",
        mandate="institutional",
        direction="mixed",
        summary="Shares scarce dealer offers among institutional accounts in priority waves, while each one tracks its own benchmark.",
        methodology=(
            "The run's plan puts accounts in waves. A wave sees only what earlier waves left, held in a state that no solve can change. Accounts in one wave are solved together: "
            "each asks for what it would buy with the offers to itself, a bond asked too much of is split in proportion to the asks, and each is solved again within its share. "
            "Every account buys and sells whole lots for yield and roll-down net of cost, and pays a charge for its gaps to its benchmark's key-rate durations and credit risk."
        ),
        tags=("Institutional", "Core Plus", "Scarce inventory", "Waves"),
        uses_plan=True,
        uses_state=True,
        portfolio_noun="account",
        presets=(
            ParamPreset(id="default", label="Priority waves", description="The pension plan first, the endowment and Core Plus together, then the short sleeve.", params={}),
            ParamPreset(
                id="pooled", label="One pool, pro rata", description="Every account shares every offer in proportion to what it asks for.", params={"allocation_policy": "pooled"}
            ),
            ParamPreset(
                id="last_first",
                label="Last goes first",
                description="One account at a time, in the reverse order, to show what going first is worth.",
                params={"allocation_policy": "sequential", "line_up": "reversed"},
            ),
            ParamPreset(
                id="scarce",
                label="A thin market",
                description="Counts on a quarter of each offer and holds accounts close to their credit risk, which those who come late cannot reach.",
                params={"offer_share": 0.25, "min_dts_ratio": 0.85},
                expects_rejections=True,
            ),
        ),
        params_ui=_params(params),
        kpis=(
            b.kpi("bought_usd", "Bought from offers", b.USD_MILLIONS),
            b.kpi("fill_ratio", "Asks filled", b.percent(0), "up", weight="asked_usd", help="Of what each account would buy with the offers to itself, the share it got."),
            b.kpi("contested_offers", "Offers split", b.INTEGER, "neutral", group=True, help="Offers a shared wave asked more of than there was."),
            b.kpi("net_gain_bps", "Net return gained", b.bps(1, signed=True), "up", weight=WEIGHT),
            b.kpi("tracking_error", "Curve tracking error", b.bps(1), "down", weight=WEIGHT, reference=b.before("tracking_error_before")),
            b.kpi(
                "dts_ratio", "Credit risk ratio", b.ratio(2), "neutral", weight=WEIGHT, reference=b.before("dts_ratio_before"), help="Duration times spread, over the benchmark's."
            ),
        ),
        datasets=DATASETS,
        views=_tabs(),
        sweep=SweepSpec(
            default_param="offer_share",
            x=b.axis("bought_usd", "Bought from offers", b.USD_MILLIONS),
            y=b.axis("net_gain_bps", "Return gained", b.bps(1, signed=True), "up", weight=WEIGHT),
            frontier="min_x_max_y",
            reading="How much each account's result depends on supply. A steep line says the offers are worth chasing.",
            table_metrics=(
                b.axis("bought_usd", "Bought", b.USD_MILLIONS),
                b.axis("fill_ratio", "Filled", b.percent(0), "up", weight="asked_usd"),
                b.axis("net_gain_bps", "Return gained", b.bps(1, signed=True), "up", weight=WEIGHT),
                b.axis("tracking_error", "Tracking error", b.bps(1), "down", weight=WEIGHT),
                b.axis("dts_ratio", "Credit risk", b.ratio(2), weight=WEIGHT),
                b.axis("turnover_pct", "Turnover", b.percent(1), "down", weight=WEIGHT),
            ),
        ),
        diff=DiffSpec(
            headline_metrics=(
                b.axis("bought_usd", "Bought", b.USD_MILLIONS),
                b.axis("fill_ratio", "Filled", b.percent(0), "up", weight="asked_usd"),
                b.axis("net_gain_bps", "Return gained", b.bps(1, signed=True), "up", weight=WEIGHT),
                b.axis("tracking_error", "Tracking error", b.bps(1), "down", weight=WEIGHT),
            ),
            breakdown_title="Purchases by account",
            breakdown_dataset="inventory_fills",
            dimension_column="mandate_name",
            metric_column="taken_usd",
            metric_label="Taken from offers",
            before_after_layout=PANELS.labelled(
                "inventory_fills", b.bars("mandate_name", b.total("taken_usd", fmt=b.DOLLARS_M), split_by="sleeve", stacked=True, orders=SLEEVE_ORDER)
            ),
            trade_diff_columns=("issuer_name", "face_usd", "limit_price", "weight_change"),
        ),
        blotter=BlotterSpec(
            allowed_sides=("Buy", "Sell"),
            lot_increment_usd=100_000,
            min_trade_usd=100_000,
            price_tolerance_pts=0.5,
            extra_columns=(
                BlotterColumn(column="wave", label="Wave"),
                BlotterColumn(column="concession_bps", label="Concession", good="up"),
                BlotterColumn(column="expected_return", label="Return, 12m", good="up"),
                BlotterColumn(column="weight_change", label="Weight change"),
            ),
            compliance_badges=(
                ComplianceBadge(rule_id="inventory", label="Within the offer"),
                ComplianceBadge(rule_id="high_yield", label="High yield"),
                ComplianceBadge(rule_id="duration_gap", label="Duration"),
            ),
            submit_label="Send allocation",
            guardrail_notes=(
                "Raising a size here can take a bond another account was given: change the params and solve again instead.",
                "An offer's split is pro rata to what each account asked for. Record a reason for any change to it.",
            ),
        ),
    )


def _params(params: type[BaseModel]) -> tuple[ParamGroupSpec, ...]:
    return (
        ParamGroupSpec(
            id="allocation",
            title="Allocation",
            fields=(
                b.param(
                    params,
                    "allocation_policy",
                    "Who shares",
                    options={"waves": "Waves by priority", "sequential": "One at a time", "pooled": "One pool, pro rata"},
                    sweep=("waves", "sequential", "pooled"),
                ),
                b.param(
                    params,
                    "line_up",
                    "Who goes first",
                    options={"assigned": "Assigned priority", "rotating": "Rotates daily", "reversed": "Reversed"},
                    sweep=("assigned", "rotating", "reversed"),
                ),
                b.param(params, "offer_share", "Share of offers to count on", fmt=b.percent(0), step=0.05, low=0.05, sweep=(0.2, 0.4, 0.6, 0.8, 1.0)),
            ),
        ),
        ParamGroupSpec(
            id="fit",
            title="Benchmark fit",
            fields=(
                b.param(params, "krd_penalty_bps", "Charge for a key-rate gap", fmt=b.number(0), step=1, sweep=(5.0, 15.0, 25.0, 60.0, 120.0)),
                b.param(params, "dts_penalty_bps", "Charge for a credit risk gap", fmt=b.number(0), step=1, sweep=(0.0, 3.0, 6.0, 15.0)),
                b.param(params, "duration_band", "Duration band", fmt=b.years(2), step=0.05, low=0.05),
                b.param(params, "max_dts_ratio", "Credit risk cap", fmt=b.ratio(2), step=0.05, sweep=(1.1, 1.3, 1.6)),
                b.param(params, "min_dts_ratio", "Credit risk floor", fmt=b.ratio(2), step=0.05),
            ),
        ),
        ParamGroupSpec(
            id="limits",
            title="Limits and trading",
            fields=(
                b.param(params, "max_issuer_pct", "Issuer cap", fmt=b.percent(1), step=0.005, low=0.005),
                b.param(params, "sector_band_pct", "Sector overweight", fmt=b.percent(0), step=0.01),
                b.param(params, "max_turnover_pct", "Turnover cap", fmt=b.percent(0), step=0.01, low=0.01, sweep=(0.04, 0.08, 0.12, 0.2)),
                b.param(params, "max_cash_pct", "Most cash left", fmt=b.percent(1), step=0.001),
                b.param(params, "min_piece_usd", "Smallest trade", fmt=b.USD, step=100_000),
            ),
        ),
    )


def _tabs() -> tuple[ViewTabSpec, ...]:
    by_rating = {"rating": RATINGS}
    allocation = b.tab(
        "allocation",
        "Waves and inventory",
        "Who bought in which wave, and what each one left.",
        b.plan_panel(
            "waves",
            "Inventory by wave",
            "inventory_fills",
            wave="wave",
            resource="issuer_name",
            before="before_usd",
            taken="taken_usd",
            after="after_usd",
            subtitle="Each wave starts from what the one before it left.",
        ),
        PANELS.chart(
            "scarce",
            "Asked for against offered",
            "offers",
            b.bars(
                "bond_id",
                (b.total("offered_usd", fmt=b.DOLLARS_M), b.total("asked_usd", fmt=b.DOLLARS_M), b.total("taken_usd", fmt=b.DOLLARS_M)),
                sort=b.by_measure(1),
                top_n=b.top(10, 1),
            ),
            subtitle="Where the asks pass the offer, someone went short.",
            span=5,
            layout_label="Largest asks",
            variants={
                "Cover": b.dots(
                    "offered_usd", "cover", id="bond_id", series="sleeve", orders=SLEEVE_ORDER, size="asked_usd", tooltip=("issuer_name", "rating", "oas", "concession_bps")
                )
            },
        ),
        PANELS.chart(
            "who_got_what",
            "Who took each offer",
            "inventory_fills",
            b.heatmap("portfolio_id", "issuer_name", b.total("taken_usd", fmt=b.DOLLARS_M), where=b.some("taken_usd")),
            subtitle="The stronger, the more it took. A blank cell took none.",
            span=7,
            cross_filter_column="portfolio_id",
            layout_label="Taken",
            variants={
                "Went short": b.heatmap("portfolio_id", "issuer_name", b.total("short_usd", fmt=b.DOLLARS_M), where=b.some("short_usd")),
                "By sleeve": b.bars("portfolio_id", b.total("taken_usd", fmt=b.DOLLARS_M), split_by="sleeve", stacked=True, orders=SLEEVE_ORDER),
            },
        ),
        PANELS.grid(
            "fills",
            "Fills by account and offer",
            "inventory_fills",
            b.table(
                ("wave", "mandate_name", "issuer_name", "sleeve", "bond_id", "offered_usd", "before_usd", "asked_usd", "taken_usd", "short_usd", "after_usd"),
                pinned=("wave", "mandate_name"),
                sort=("wave", "mandate_name", "-asked_usd"),
                cells={"taken_usd": b.BAR},
                rules={"short_usd": (b.flag("gt", 0, "negative"),)},
                orders=SLEEVE_ORDER,
                dollars=b.DOLLARS_M,
                widths={"mandate_name": 196},
            ),
            brief=("wave", "mandate_name", "issuer_name", "bond_id", "before_usd", "asked_usd", "taken_usd", "short_usd", "after_usd"),
            span=12,
            height="lg",
        ),
    )
    fit = b.tab(
        "fit",
        "Benchmark fit",
        "How each account ends against its own benchmark.",
        krd_panel(PANELS),
        sector_panel(PANELS),
        PANELS.grid(
            "accounts",
            "Accounts",
            "accounts",
            b.table(
                (
                    "wave", "portfolio_id", "mandate_name", "benchmark_name", "account_usd", "asked_usd", "bought_usd", "fill_ratio", "sold_usd", "turnover_pct", "net_gain_bps",
                    "tracking_error_before", "tracking_error", "dts_ratio_before", "dts_ratio", "duration_gap",
                ),
                pinned=("wave", "portfolio_id"),
                sort=("wave",),
                cells={"fill_ratio": b.BAR, "net_gain_bps": b.DIVERGING, "tracking_error": b.HEAT},
                totals=("account_usd", "bought_usd", "sold_usd"),
                dollars=b.DOLLARS_M,
            ),
            brief=("wave", "portfolio_id", "mandate_name", "account_usd", "asked_usd", "bought_usd", "fill_ratio", "net_gain_bps", "tracking_error_before", "tracking_error"),
            span=12,
            row_key="portfolio_id",
            cross_filter_column="portfolio_id",
        ),
    )  # fmt: skip
    orders = b.tab(
        "orders",
        "Trades and rules",
        "Every trade, and every check.",
        PANELS.pivot(
            "trade_pivot",
            "Trades by account and sleeve",
            "proposals",
            b.pivot(
                ("mandate_name", "sleeve"),
                (b.total("net_money_usd", "Net", fmt=b.DOLLARS_M), b.average("oas", "net_money_usd", fmt=b.BP)),
                split_by=("side",),
                orders=SLEEVE_ORDER,
                expand_depth=1,
                tree=232,
            ),
            span=12,
            cross_filter_column="mandate_name",
            layout_label="By sleeve",
            variants={
                "By sector": b.pivot(
                    ("sector", "issuer_name"),
                    (b.total("net_money_usd", "Net", fmt=b.DOLLARS_M), b.total("cost_usd", "Cost", fmt=b.DOLLARS_K)),
                    split_by=("side",),
                    orders=SECTOR_ORDER,
                    tree=282,
                )
            },
        ),
        PANELS.grid(
            "trades",
            "Proposed trades",
            "proposals",
            b.table(
                (
                    "wave",
                    "mandate_name",
                    "side",
                    "issuer_name",
                    "sector",
                    "rating",
                    "maturity_date",
                    "face_usd",
                    "limit_price",
                    "net_money_usd",
                    "concession_bps",
                    "cost_usd",
                    "oas",
                    "expected_return",
                    "weight_change",
                ),
                pinned=("wave", "mandate_name", "side"),
                sort=("wave", "mandate_name", "side", "-net_money_usd"),
                cells={"side": b.SIDE, "weight_change": b.DIVERGING},
                orders=by_rating,
                dollars=b.DOLLARS_M,
                formats={"cost_usd": b.DOLLARS_K},
                widths={"mandate_name": 196, "side": 120},
            ),
            brief=("wave", "mandate_name", "side", "issuer_name", "rating", "face_usd", "limit_price", "expected_return", "weight_change"),
            span=12,
            height="lg",
            row_key="proposal_id",
        ),
        PANELS.compliance(),
    )
    return allocation, fit, orders
