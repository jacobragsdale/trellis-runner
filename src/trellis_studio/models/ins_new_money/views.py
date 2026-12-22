"""The new-money workspace: what the premium earns for the capital it uses, and how it fits the policies."""

from pydantic import BaseModel

from trellis_studio.compliance import COMPLIANCE
from trellis_studio.insurance_views import ALM, DESIGNATION_ORDER, NAIC_ORDER, RBC, alm_panel, rbc_panel
from trellis_studio.models.ins_new_money.analysis import PARTS, InsurerView, ProposalView, YieldPartView
from trellis_studio.quant.ratings import RATINGS
from trellis_studio.taxable_views import SECTOR_ORDER, SLEEVE_ORDER
from trellis_studio.views import builders as b
from trellis_studio.views.spec import BlotterColumn, BlotterSpec, ComplianceBadge, DatasetSpec, DiffSpec, ParamGroupSpec, ParamPreset, SweepSpec, ViewSpec, ViewTabSpec

DATASETS: tuple[DatasetSpec, ...] = (
    b.dataset("insurers", "Insurers", "one row per insurer", InsurerView, key=()),
    b.dataset("proposals", "Proposed purchases", "one row per bond bought for an insurer", ProposalView, key=("proposal_id",)),
    b.dataset("yield_parts", "Income and its cost", "one row per part of a purchase's yearly income", YieldPartView, key=("bond_id", "part")),
    RBC,
    ALM,
    COMPLIANCE,
)
PANELS = b.Panels(
    DATASETS,
    short={
        "company_name": "Company",
        "naic": "NAIC",
        "book_yield": "Yield",
        "c1_factor": "C-1",
        "c1_charge_usd": "C-1 charge",
        "capital_adjusted_yield": "Net yield",
        "return_on_capital": "On capital",
        "premium_usd": "Premium",
        "crediting_rate": "Credited",
        "spread_over_crediting": "Spread",
        "new_c1_pct": "C-1",
        "naic2_pct": "NAIC 2",
        "account_yield_before": "Was",
        "account_yield": "Account",
        "c1_budget_used": "C-1 budget",
        "surplus_to_c1": "Surplus/C-1",
        "duration_gap_before": "Gap before",
        "tenor": "Key rate",
        "liability_usd": "Policies",
        "after_usd": "Assets",
        "gap_before_usd": "Before",
        "gap_after_usd": "After",
    },
)
NAMES = ("company_name", "issuer_name", "rating")
"""What a dot's tooltip says it is."""
NEW, ACCOUNT = "invested_usd", "account_book_usd"


def view_spec(params: type[BaseModel]) -> ViewSpec:
    return ViewSpec(
        model_id="ins_new_money",
        title="Insurance — General Account New Money",
        short_title="New Money",
        mandate="insurance",
        direction="buy_only",
        summary="Invests premium for the most book yield after expected loss and the cost of C-1 capital, inside NAIC, issuer and duration limits.",
        methodology=(
            "A bond held at amortized cost earns the yield it was bought at, so each is valued at that yield, less expected loss, less the cost of the capital its NAIC "
            "designation calls for: the C-1 factor, times the capital held per dollar of charge, times what capital must earn. An integer program buys whole lots worth the "
            "most, under a ceiling on the average charge, the account's C-1 budget, and caps on NAIC 2, issuers and sectors, and keeps the account's duration near its "
            "policies'."
        ),
        tags=("Insurance", "Book yield", "RBC C-1", "New money"),
        portfolio_noun="insurer",
        presets=(
            ParamPreset(id="default", label="Capital-aware yield", description="Book yield net of the cost of capital, with up to 45% in NAIC 2.", params={}),
            ParamPreset(
                id="capital_light", label="Light on capital", description="A lower ceiling on C-1 and little BBB.", params={"max_new_c1_pct": 0.0045, "max_naic2_pct": 0.1}
            ),
            ParamPreset(
                id="income",
                label="Income first",
                description="Counts capital as cheap, and lets BBB- in, for the most book yield.",
                params={"cost_of_capital": 0.02, "max_new_c1_pct": 0.014, "max_naic2_pct": 0.6, "min_rating": "BBB-"},
            ),
            ParamPreset(
                id="spread_hurdle",
                label="Hold the hurdle",
                description="Turns down new money that does not earn 120 bp over what policyholders are credited.",
                params={"min_spread_bps": 120.0},
                expects_rejections=True,
            ),
        ),
        params_ui=_params(params),
        kpis=(
            b.kpi("invested_usd", "Premium invested", b.USD_MILLIONS),
            b.kpi(
                "book_yield",
                "New-money yield",
                b.yields(2),
                "up",
                weight=NEW,
                reference=b.before("account_yield_before", "Book was"),
                help="Book yield of the purchases, beside the whole account's before them.",
            ),
            b.kpi(
                "spread_over_crediting",
                "Spread to crediting",
                b.bps(0),
                "up",
                weight=NEW,
                reference=b.limit_param("min_spread_bps", "Hurdle", "at_least"),
                help="Book yield over the rate credited to policies.",
            ),
            b.kpi("return_on_capital", "Return on capital", b.percent(0), "up", weight=NEW, help="Spread over the crediting rate, less expected loss, per dollar of C-1 capital."),
            b.kpi(
                "new_c1_pct",
                "New-money C-1",
                b.percent(2),
                "down",
                weight=NEW,
                reference=b.limit_param("max_new_c1_pct", "Ceiling"),
                help="The capital charge on what is bought, as a share of it.",
            ),
            b.kpi(
                "duration_gap",
                "Duration gap",
                b.years(2, signed=True),
                "target_zero",
                weight=ACCOUNT,
                reference=b.limit_param("duration_band", "Band"),
                help="The assets' duration less the policies'.",
            ),
        ),
        datasets=DATASETS,
        views=_tabs(),
        sweep=SweepSpec(
            default_param="max_new_c1_pct",
            x=b.axis("new_c1_pct", "C-1 charge", b.percent(2), "down", weight=NEW),
            y=b.axis("book_yield", "Book yield", b.yields(2), "up", weight=NEW),
            frontier="min_x_max_y",
            reading="What each extra basis point of capital charge buys in yield. Past the bend, more BBB pays for itself no longer.",
            table_metrics=(
                b.axis("book_yield", "Book yield", b.yields(2), "up", weight=NEW),
                b.axis("new_c1_pct", "C-1 charge", b.percent(2), "down", weight=NEW),
                b.axis("capital_adjusted_yield", "After capital", b.yields(2), "up", weight=NEW),
                b.axis("return_on_capital", "Return on capital", b.percent(0), "up", weight=NEW),
                b.axis("naic2_pct", "NAIC 2", b.percent(0), weight=NEW),
            ),
        ),
        diff=DiffSpec(
            headline_metrics=(
                b.axis("book_yield", "Book yield", b.yields(2), "up", weight=NEW),
                b.axis("new_c1_usd", "C-1 capital used", b.USD_THOUSANDS, "down"),
                b.axis("return_on_capital", "Return on capital", b.percent(1), "up", weight=NEW),
                b.axis("naic2_pct", "NAIC 2", b.percent(1), weight=NEW),
            ),
            breakdown_title="Purchases by NAIC category",
            breakdown_dataset="proposals",
            dimension_column="naic",
            metric_column="net_money_usd",
            metric_label="Purchases",
            before_after_layout=PANELS.labelled("proposals", b.bars("naic", b.total("net_money_usd", fmt=b.DOLLARS_M), orders=NAIC_ORDER)),
            trade_diff_columns=("issuer_name", "naic", "face_usd", "limit_price", "book_yield", "c1_charge_usd"),
        ),
        blotter=BlotterSpec(
            allowed_sides=("Buy",),
            lot_increment_usd=100_000,
            min_trade_usd=100_000,
            price_tolerance_pts=0.5,
            extra_columns=(
                BlotterColumn(column="book_yield", label="Book yield", good="up"),
                BlotterColumn(column="naic", label="NAIC"),
                BlotterColumn(column="c1_charge_usd", label="C-1 capital", good="down"),
                BlotterColumn(column="capital_adjusted_yield", label="After capital", good="up"),
            ),
            compliance_badges=(
                ComplianceBadge(rule_id="new_c1", label="C-1 ceiling"),
                ComplianceBadge(rule_id="naic2", label="NAIC 2"),
                ComplianceBadge(rule_id="duration_gap", label="Duration"),
            ),
            submit_label="Send purchases",
            guardrail_notes=(
                "The book yield is locked in at the fill: a point of price on a ten-year bond is about 13 bp a year.",
                "Check the NAIC designation on the trade date. A change moves the capital charge.",
            ),
        ),
    )


def _params(params: type[BaseModel]) -> tuple[ParamGroupSpec, ...]:
    return (
        ParamGroupSpec(
            id="capital",
            title="Capital",
            fields=(
                b.param(params, "max_new_c1_pct", "C-1 ceiling on new money", fmt=b.percent(2), step=0.0005, low=0.002, high=0.03, sweep=(0.003, 0.0045, 0.006, 0.0075, 0.01)),
                b.param(params, "cost_of_capital", "Cost of capital", fmt=b.percent(0), step=0.01, sweep=(0.0, 0.04, 0.08, 0.12)),
                b.param(params, "capital_multiple", "Capital per dollar of charge", fmt=b.ratio(1), step=0.1, sweep=(2.5, 3.5, 4.5)),
                b.param(params, "max_naic2_pct", "NAIC 2 cap", fmt=b.percent(0), step=0.05, sweep=(0.0, 0.15, 0.3, 0.45, 0.6)),
                b.param(params, "min_rating", "Lowest rating", options={rating: rating for rating in RATINGS}),
            ),
        ),
        ParamGroupSpec(
            id="policies",
            title="Policies",
            fields=(
                b.param(params, "min_spread_bps", "Least over crediting rate", fmt=b.number(0), step=5),
                b.param(params, "duration_band", "Duration band", fmt=b.years(2), step=0.05, low=0.05, sweep=(0.3, 0.45, 0.6, 1.0)),
                b.param(params, "krd_penalty_bps", "Charge for a key-rate gap", fmt=b.number(0), step=1, sweep=(0.0, 5.0, 15.0, 40.0)),
            ),
        ),
        ParamGroupSpec(
            id="concentration",
            title="Concentration and size",
            fields=(
                b.param(params, "max_issuer_pct", "Issuer cap", fmt=b.percent(1), step=0.005, low=0.005, sweep=(0.04, 0.055, 0.07, 0.1)),
                b.param(params, "max_sector_pct", "Sector cap", fmt=b.percent(0), step=0.01, low=0.01),
                b.param(params, "min_invested_pct", "Least invested", fmt=b.percent(0), step=0.01),
                b.param(params, "min_piece_usd", "Smallest purchase", fmt=b.USD, step=100_000),
            ),
        ),
    )


def _tabs() -> tuple[ViewTabSpec, ...]:
    by_rating = {"rating": RATINGS}
    income = b.tab(
        "income",
        "Book yield",
        "What the premium earns, and what is left after capital.",
        PANELS.chart(
            "efficiency",
            "Book yield against capital",
            "proposals",
            b.dots("c1_factor", "book_yield", id="proposal_id", series="designation", size="net_money_usd", tooltip=(*NAMES, "capital_adjusted_yield")),
            subtitle="Up and to the left is yield that needs little capital.",
            span=7,
            layout_label="Book yield",
            variants={
                "After capital": b.dots("c1_factor", "capital_adjusted_yield", id="proposal_id", series="designation", size="net_money_usd", tooltip=(*NAMES, "book_yield")),
                "By duration": b.dots("effective_duration", "book_yield", id="proposal_id", series="designation", size="net_money_usd", tooltip=NAMES),
            },
        ),
        PANELS.chart(
            "bridge",
            "Income after its costs",
            "yield_parts",
            b.waterfall("part", b.total("amount_usd", fmt=b.DOLLARS_M), orders={"part": PARTS}),
            subtitle="A year's income on the new money, less expected loss and the cost of capital.",
            span=5,
            layout_label="Bridge",
            variants={"By designation": b.bars("designation", b.total("amount_usd", fmt=b.DOLLARS_M), split_by="part", orders=DESIGNATION_ORDER | {"part": PARTS})},
        ),
        PANELS.grid(
            "purchases",
            "Proposed purchases",
            "proposals",
            b.table(
                (
                    "company_name", "side", "issuer_name", "sector", "rating", "naic", "maturity_date", "face_usd", "limit_price", "net_money_usd", "book_yield", "c1_factor",
                    "c1_charge_usd", "capital_adjusted_yield", "return_on_capital", "effective_duration", "weight",
                ),
                pinned=("company_name",),
                sort=("company_name", "-net_money_usd"),
                cells={"side": b.SIDE, "capital_adjusted_yield": b.HEAT, "weight": b.BAR},
                totals=("net_money_usd", "c1_charge_usd"),
                orders=by_rating | NAIC_ORDER,
                dollars=b.DOLLARS_M, formats={"c1_charge_usd": b.DOLLARS_K}, widths={"company_name": 188},
            ),
            brief=("company_name", "issuer_name", "sector", "naic", "face_usd", "book_yield", "c1_factor", "capital_adjusted_yield", "return_on_capital"),
            span=12,
            height="lg",
            row_key="proposal_id",
            cross_filter_column="company_name",
        ),
    )  # fmt: skip
    capital = b.tab(
        "capital",
        "RBC capital",
        "The C-1 charge the purchases add, by NAIC category.",
        rbc_panel(PANELS, span=6),
        PANELS.pivot(
            "mix",
            "Purchases by designation",
            "proposals",
            b.pivot(
                ("designation", "naic"),
                (b.total("net_money_usd", "Net", fmt=b.DOLLARS_M), b.average("book_yield", "net_money_usd", "Yield", fmt=b.PCT), b.total("c1_charge_usd", "C-1", fmt=b.DOLLARS_K)),
                orders=DESIGNATION_ORDER | NAIC_ORDER,
                expand_depth=1,
            ),
            span=6,
            layout_label="By category",
            variants={
                "By sleeve": b.pivot(
                    ("sleeve", "sector"),
                    (b.total("net_money_usd", "Net", fmt=b.DOLLARS_M), b.average("book_yield", "net_money_usd", "Yield", fmt=b.PCT)),
                    orders=SLEEVE_ORDER | SECTOR_ORDER,
                )
            },
        ),
        PANELS.grid(
            "insurers",
            "Insurers",
            "insurers",
            b.table(
                (
                    "company_name", "premium_usd", "book_yield", "crediting_rate", "spread_over_crediting", "capital_adjusted_yield", "new_c1_pct", "return_on_capital",
                    "naic2_pct", "account_yield_before", "account_yield", "c1_budget_used", "surplus_to_c1", "duration_gap_before", "duration_gap",
                ),
                pinned=("company_name",),
                cells={"spread_over_crediting": b.HEAT, "c1_budget_used": b.BAR, "duration_gap": b.DIVERGING},
                totals=("premium_usd",),
                dollars=b.DOLLARS_M,
            ),
            brief=(
                "company_name", "premium_usd", "book_yield", "crediting_rate", "spread_over_crediting", "new_c1_pct", "return_on_capital", "naic2_pct", "c1_budget_used",
                "duration_gap",
            ),
            span=12,
            row_key="portfolio_id",
        ),
    )  # fmt: skip
    policies = b.tab(
        "policies",
        "Policies and rules",
        "How the account sits against what it owes, and every check.",
        alm_panel(PANELS, span=7),
        PANELS.grid(
            "gaps",
            "Gap by key rate",
            "alm_profile",
            b.table(
                ("portfolio_id", "tenor", "liability_usd", "after_usd", "gap_before_usd", "gap_after_usd"),
                pinned=("portfolio_id",),
                cells={"gap_after_usd": b.DIVERGING},
                dollars=b.DOLLARS_K,
            ),
            brief=("portfolio_id", "tenor", "gap_before_usd", "gap_after_usd"),
            span=5,
        ),
        PANELS.compliance(),
    )
    return income, capital, policies
