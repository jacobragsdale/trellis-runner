"""The general-account workspace: what the trades realize and in which reserve, the capital they use, and the gap they
close."""

from pydantic import BaseModel

from trellis_studio.compliance import COMPLIANCE
from trellis_studio.insurance_views import ALM, DESIGNATION_ORDER, NAIC_ORDER, RBC, alm_panel, rbc_panel
from trellis_studio.models.ins_alm_rebal.analysis import PARTS, BudgetView, ImpactView, IncomeView, InsurerView, ProposalView
from trellis_studio.models.ins_alm_rebal.tables import RESERVES
from trellis_studio.quant.ratings import RATINGS
from trellis_studio.views import builders as b
from trellis_studio.views.spec import BlotterColumn, BlotterSpec, ComplianceBadge, DatasetSpec, DiffSpec, ParamGroupSpec, ParamPreset, SweepSpec, ViewSpec, ViewTabSpec

DATASETS: tuple[DatasetSpec, ...] = (
    b.dataset("insurers", "Insurers", "one row per insurer", InsurerView, key=()),
    b.dataset("proposals", "Proposed trades", "one row per bond traded for an insurer", ProposalView, key=("proposal_id",)),
    b.dataset("statutory_impact", "Statutory impact", "one row per bond sold", ImpactView, key=("bond_id",)),
    b.dataset("income_bridge", "Income bridge", "one row per part of an insurer's change in income", IncomeView, key=("part",)),
    b.dataset("reserve_budgets", "Reserve budgets", "one row per insurer and reserve", BudgetView, key=("reserve",)),
    RBC,
    ALM,
    COMPLIANCE,
)
PANELS = b.Panels(
    DATASETS,
    short={
        "company_name": "Company",
        "purchase_naic": "Bought at",
        "naic": "NAIC",
        "book_price": "Book price",
        "sale_price": "Sale price",
        "book_usd": "Book",
        "realized_gain_usd": "Realized",
        "release_years": "Years",
        "yearly_release_usd": "A year",
        "c1_released_usd": "C-1 freed",
        "book_yield_before": "Yield was",
        "book_yield": "Yield",
        "income_change_usd": "Income",
        "net_benefit_usd": "Net gain",
        "imr_change_usd": "To IMR",
        "imr_budget_used": "IMR used",
        "avr_change_usd": "To AVR",
        "avr_budget_used": "AVR used",
        "imr_to_surplus": "IMR/surplus",
        "c1_budget_used": "C-1 used",
        "duration_gap_before": "Gap before",
        "surplus_at_risk_before": "Risk before",
        "surplus_at_risk": "At risk",
        "turnover_pct": "Turnover",
        "c1_change_usd": "C-1",
    },
)
BOOK = "book_usd"
BY_RESERVE = {"reserve": RESERVES}
RESERVE_BADGE = b.badges({"IMR": "info", "AVR": "warning"})


def view_spec(params: type[BaseModel]) -> ViewSpec:
    return ViewSpec(
        model_id="ins_alm_rebal",
        title="Insurance — ALM Surplus & Gain/Loss Budget Rebalancer",
        short_title="ALM Rebalance",
        mandate="insurance",
        direction="mixed",
        summary="Lifts a general account's book yield and closes its duration gap, inside separate budgets for interest and credit losses and a ceiling on C-1 capital.",
        methodology=(
            "A sale gives up a bond's book yield and realizes the gap to its amortized cost. An interest-related gain or loss goes to the IMR and returns to income over the "
            "bond's remaining life; a credit-related one goes to the AVR and takes from surplus. An integer program sells and buys whole lots for the most income, net of "
            "that release, expected loss and the cost of capital. Each reserve has its own loss budget, a negative IMR has a limit, and assets are drawn to the policies' "
            "key-rate durations."
        ),
        tags=("Insurance", "IMR and AVR", "Duration gap", "RBC C-1"),
        portfolio_noun="insurer",
        presets=(
            ParamPreset(id="default", label="Balanced", description="Full budgets, both sides, half a year of duration band.", params={}),
            ParamPreset(
                id="de_risk",
                label="De-risk, sell only",
                description="Frees 8% of the C-1 charge by selling, at the least loss, with a wide duration band.",
                params={"mode": "de_risk_sell_only", "duration_band": 1.5, "avr_budget_scale": 1.5},
            ),
            ParamPreset(
                id="no_losses",
                label="Hardly any losses",
                description="A tenth of each loss budget, which leaves the widest duration gaps open.",
                params={"imr_budget_scale": 0.1, "avr_budget_scale": 0.1, "max_turnover_pct": 0.05},
                expects_rejections=True,
            ),
            ParamPreset(
                id="rules_2028",
                label="Reserve rule for 2028",
                description="Splits gains and losses by the rule adopted for 2028: only a loss after a deep downgrade is credit-related.",
                params={"reserve_rule": "category_2028"},
            ),
        ),
        params_ui=_params(params),
        kpis=(
            b.kpi("income_change_usd", "Added income", b.USD_MILLIONS, "up", help="A year's. Yield bought less yield sold, and what the IMR returns or takes."),
            b.kpi("book_yield", "Book yield", b.yields(2), "up", weight=BOOK, reference=b.before("book_yield_before")),
            b.kpi("imr_change_usd", "To the IMR", b.USD_MILLIONS, "neutral", help="Interest-related gains less losses."),
            b.kpi("avr_change_usd", "To the AVR", b.USD_MILLIONS, "up", help="Credit-related gains less losses, which surplus bears."),
            b.kpi("c1_budget_used", "C-1 budget used", b.percent(1), "down", weight=BOOK, reference=b.limit_param("c1_ceiling", "Ceiling")),
            b.kpi(
                "surplus_at_risk",
                "Surplus at risk",
                b.percent(1),
                "down",
                weight=BOOK,
                reference=b.before("surplus_at_risk_before"),
                help="The share of surplus a parallel move of 100 bp would take.",
            ),
        ),
        datasets=DATASETS,
        views=_tabs(),
        sweep=SweepSpec(
            default_param="imr_budget_scale",
            x=b.axis("imr_budget_used", "Interest loss budget used", b.percent(0), "down", weight=BOOK),
            y=b.axis("income_change_usd", "Added income", b.USD_MILLIONS, "up"),
            frontier="min_x_max_y",
            reading="What a larger loss budget buys in income. Losses return through the IMR, so the line flattens early.",
            table_metrics=(
                b.axis("income_change_usd", "Added income", b.USD_MILLIONS, "up"),
                b.axis("imr_budget_used", "IMR budget used", b.percent(0), "down", weight=BOOK),
                b.axis("imr_change_usd", "To the IMR", b.USD_MILLIONS),
                b.axis("surplus_at_risk", "Surplus at risk", b.percent(1), "down", weight=BOOK),
                b.axis("turnover_pct", "Turnover", b.percent(1), "down", weight=BOOK),
            ),
        ),
        diff=DiffSpec(
            headline_metrics=(
                b.axis("income_change_usd", "Added income", b.USD_MILLIONS, "up"),
                b.axis("imr_change_usd", "To the IMR", b.USD_MILLIONS),
                b.axis("avr_change_usd", "To the AVR", b.USD_MILLIONS, "up"),
                b.axis("c1_after_usd", "C-1 capital", b.USD_MILLIONS, "down"),
            ),
            breakdown_title="C-1 capital by category",
            breakdown_dataset="rbc_breakdown",
            dimension_column="naic",
            metric_column="c1_after_usd",
            metric_label="C-1 capital after",
            before_after_layout=PANELS.labelled("rbc_breakdown", b.bars("naic", b.total("c1_after_usd", fmt=b.DOLLARS_M), orders=NAIC_ORDER)),
            trade_diff_columns=("issuer_name", "naic", "face_usd", "limit_price", "realized_gain_usd", "income_change_usd"),
        ),
        blotter=BlotterSpec(
            allowed_sides=("Buy", "Sell"),
            lot_increment_usd=100_000,
            min_trade_usd=100_000,
            price_tolerance_pts=0.5,
            extra_columns=(
                BlotterColumn(column="realized_gain_usd", label="Realized gain", good="up"),
                BlotterColumn(column="income_change_usd", label="Income a year", good="up"),
                BlotterColumn(column="naic", label="NAIC"),
                BlotterColumn(column="c1_change_usd", label="C-1 capital", good="down"),
            ),
            compliance_badges=(
                ComplianceBadge(rule_id="imr_loss", label="IMR budget"),
                ComplianceBadge(rule_id="avr_loss", label="AVR budget"),
                ComplianceBadge(rule_id="c1_budget", label="C-1"),
                ComplianceBadge(rule_id="duration_gap", label="Duration"),
            ),
            submit_label="Send rebalance",
            guardrail_notes=(
                "A fill away from the limit moves the realized loss: check both budgets before the last sale.",
                "Which reserve a loss goes to is the accountants' call. This follows the chosen rule.",
            ),
        ),
    )


def _params(params: type[BaseModel]) -> tuple[ParamGroupSpec, ...]:
    return (
        ParamGroupSpec(
            id="mode",
            title="Mode and budgets",
            fields=(
                b.param(params, "mode", "Mode", options={"rebalance": "Rebalance", "de_risk_sell_only": "De-risk, sell only"}),
                b.param(params, "imr_budget_scale", "Interest loss budget", fmt=b.percent(0), step=0.05, sweep=(0.0, 0.25, 0.5, 1.0, 2.0)),
                b.param(params, "avr_budget_scale", "Credit loss budget", fmt=b.percent(0), step=0.05, sweep=(0.0, 0.5, 1.0, 2.0)),
                b.param(
                    params,
                    "reserve_rule",
                    "What is credit-related",
                    options={"designation": "Rule in force", "category_2028": "Rule adopted for 2028"},
                    sweep=("designation", "category_2028"),
                ),
                b.param(params, "max_negative_imr_pct", "Most negative IMR", fmt=b.percent(0), step=0.01),
            ),
        ),
        ParamGroupSpec(
            id="capital",
            title="Capital",
            fields=(
                b.param(params, "c1_ceiling", "C-1 budget to use", fmt=b.percent(0), step=0.01, sweep=(0.94, 0.97, 1.0, 1.05)),
                b.param(params, "c1_release_pct", "C-1 to free when de-risking", fmt=b.percent(0), step=0.01, sweep=(0.04, 0.08, 0.12)),
                b.param(params, "cost_of_capital", "Cost of capital", fmt=b.percent(0), step=0.01, sweep=(0.0, 0.04, 0.08, 0.12)),
                b.param(params, "capital_multiple", "Capital per dollar of charge", fmt=b.ratio(1), step=0.1),
                b.param(params, "max_naic2_pct", "NAIC 2 cap", fmt=b.percent(0), step=0.01),
                b.param(params, "max_below_ig_pct", "Below investment grade cap", fmt=b.percent(0), step=0.01),
                b.param(params, "max_issuer_pct", "Issuer cap", fmt=b.percent(1), step=0.005, low=0.005),
            ),
        ),
        ParamGroupSpec(
            id="policies",
            title="Policies and trading",
            fields=(
                b.param(params, "duration_band", "Duration band", fmt=b.years(2), step=0.05, low=0.05, sweep=(0.3, 0.5, 0.8, 1.2)),
                b.param(params, "krd_penalty_bps", "Charge for a key-rate gap", fmt=b.number(0), step=1, sweep=(0.0, 8.0, 20.0, 50.0)),
                b.param(params, "max_turnover_pct", "Turnover cap", fmt=b.percent(0), step=0.01, low=0.01, sweep=(0.05, 0.1, 0.15)),
                b.param(params, "max_cash_pct", "Most cash left", fmt=b.percent(1), step=0.001),
                b.param(params, "min_piece_usd", "Smallest trade", fmt=b.USD, step=100_000),
            ),
        ),
    )


def _tabs() -> tuple[ViewTabSpec, ...]:
    by_rating = {"rating": RATINGS}
    statutory = b.tab(
        "statutory",
        "Income and reserves",
        "What the trades add to income, and what they realize.",
        PANELS.chart(
            "income",
            "Change in yearly income",
            "income_bridge",
            b.waterfall("part", b.total("amount_usd", fmt=b.DOLLARS_M), orders={"part": PARTS}),
            subtitle="A loss is not free: the IMR takes it back from income over the bond's remaining life.",
            span=6,
            layout_label="All insurers",
            variants={"By insurer": b.bars("company_name", b.total("amount_usd", fmt=b.DOLLARS_M), split_by="part", orders={"part": PARTS})},
        ),
        PANELS.chart(
            "budgets",
            "Loss budgets",
            "reserve_budgets",
            b.bars("company_name", (b.total("loss_usd", fmt=b.DOLLARS_M), b.total("budget_usd", fmt=b.DOLLARS_M)), split_by="reserve", orders=BY_RESERVE),
            subtitle="Losses taken against what each reserve may absorb this year.",
            span=6,
            cross_filter_column="company_name",
        ),
        PANELS.chart(
            "realized",
            "Realized gains and losses",
            "statutory_impact",
            b.bars(
                "issuer_name",
                b.total("realized_gain_usd", fmt=b.DOLLARS_M),
                split_by="reserve",
                stacked=True,
                horizontal=True,
                orders=BY_RESERVE,
                sort=b.by_measure(descending=False),
            ),
            subtitle="Interest-related ones go to the IMR, credit-related ones to the AVR.",
            span=12,
            height="lg",
            cross_filter_column="reserve",
            layout_label="By issuer",
            variants={
                "Against yield given up": b.dots(
                    "release_years",
                    "realized_gain_usd",
                    id="bond_id",
                    series="reserve",
                    orders=BY_RESERVE,
                    size="book_usd",
                    tooltip=("company_name", "issuer_name", "yearly_release_usd"),
                ),
                "By insurer": b.bars("company_name", b.total("realized_gain_usd", fmt=b.DOLLARS_M), split_by="reserve", stacked=True, orders=BY_RESERVE),
            },
        ),
        PANELS.grid(
            "impact",
            "Statutory impact of each sale",
            "statutory_impact",
            b.table(
                (
                    "company_name",
                    "issuer_name",
                    "reserve",
                    "purchase_naic",
                    "naic",
                    "book_price",
                    "sale_price",
                    "book_usd",
                    "realized_gain_usd",
                    "release_years",
                    "yearly_release_usd",
                    "c1_released_usd",
                ),
                pinned=("company_name", "issuer_name"),
                sort=("company_name", "realized_gain_usd"),
                cells={"reserve": RESERVE_BADGE, "realized_gain_usd": b.DIVERGING},
                totals=("book_usd", "realized_gain_usd", "yearly_release_usd", "c1_released_usd"),
                orders=BY_RESERVE,
                dollars=b.DOLLARS_K,
                formats={"book_usd": b.DOLLARS_M, "realized_gain_usd": b.DOLLARS_M2},
                widths={"company_name": 188},
            ),
            brief=("company_name", "issuer_name", "reserve", "naic", "book_usd", "realized_gain_usd", "yearly_release_usd", "c1_released_usd"),
            span=12,
            height="lg",
        ),
    )
    capital = b.tab(
        "capital",
        "Capital and policies",
        "The C-1 charge after the trades, and the gap to the policies.",
        rbc_panel(PANELS, span=6),
        alm_panel(PANELS, span=6),
        PANELS.grid(
            "insurers",
            "Insurers",
            "insurers",
            b.table(
                (
                    "portfolio_id", "company_name", "book_usd", "book_yield_before", "book_yield", "income_change_usd", "net_benefit_usd", "imr_change_usd", "imr_budget_used",
                    "avr_change_usd", "avr_budget_used", "imr_to_surplus", "c1_budget_used", "duration_gap_before", "duration_gap", "surplus_at_risk_before", "surplus_at_risk",
                    "turnover_pct",
                ),
                pinned=("portfolio_id", "company_name"),
                cells={"imr_budget_used": b.BAR, "avr_budget_used": b.BAR, "c1_budget_used": b.BAR, "duration_gap": b.DIVERGING},
                totals=("book_usd", "income_change_usd", "imr_change_usd", "avr_change_usd"),
                dollars=b.DOLLARS_M2, formats={"book_usd": b.DOLLARS_M0},
            ),
            brief=("portfolio_id", "company_name", "book_usd", "book_yield", "income_change_usd", "imr_budget_used", "avr_budget_used", "c1_budget_used", "duration_gap"),
            span=12,
            row_key="portfolio_id",
            cross_filter_column="portfolio_id",
        ),
    )  # fmt: skip
    trades = b.tab(
        "trades",
        "Trades and rules",
        "What to trade, and every check.",
        PANELS.pivot(
            "by_designation",
            "Trades by designation",
            "proposals",
            b.pivot(
                ("designation", "naic"),
                (b.total("net_money_usd", "Net", fmt=b.DOLLARS_M), b.average("book_yield", "net_money_usd", "Yield", fmt=b.PCT)),
                split_by=("side",),
                orders=DESIGNATION_ORDER | NAIC_ORDER,
                expand_depth=1,
            ),
            span=12,
            layout_label="Net and yield",
            variants={
                "Capital": b.pivot(
                    ("designation", "naic"), (b.total("c1_change_usd", "C-1", fmt=b.DOLLARS_K),), split_by=("side",), orders=DESIGNATION_ORDER | NAIC_ORDER, expand_depth=1
                )
            },
            cross_filter_column="designation",
        ),
        PANELS.grid(
            "orders",
            "Proposed trades",
            "proposals",
            b.table(
                (
                    "company_name", "side", "issuer_name", "sector", "rating", "naic", "maturity_date", "face_usd", "limit_price", "net_money_usd", "book_yield",
                    "realized_gain_usd", "income_change_usd", "c1_change_usd", "effective_duration",
                ),
                pinned=("company_name", "side"),
                sort=("company_name", "side", "-net_money_usd"),
                cells={"side": b.SIDE, "realized_gain_usd": b.DIVERGING, "income_change_usd": b.DIVERGING},
                totals=("realized_gain_usd", "income_change_usd", "c1_change_usd"),
                orders=by_rating | NAIC_ORDER,
                dollars=b.DOLLARS_K, formats={"face_usd": b.DOLLARS_M, "net_money_usd": b.DOLLARS_M}, widths={"company_name": 188, "side": 120},
            ),
            brief=("company_name", "side", "issuer_name", "naic", "face_usd", "limit_price", "book_yield", "realized_gain_usd", "income_change_usd"),
            span=12,
            height="lg",
            row_key="proposal_id",
        ),
        PANELS.compliance(),
    )  # fmt: skip
    return statutory, capital, trades
