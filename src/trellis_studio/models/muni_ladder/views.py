"""The ladder builder's workspace: a book of a thousand clients first, then what they buy, then the rules."""

from pydantic import BaseModel

from trellis_studio.compliance import CheckView
from trellis_studio.datasets.munis import STATES
from trellis_studio.models.muni_ladder.analysis import CASH_BANDS, LADDERS, TAX_BANDS, ClientView, ProposalView, RungView
from trellis_studio.models.muni_ladder.tables import MANDATES
from trellis_studio.quant.ratings import RATINGS
from trellis_studio.views.builders import (
    BAR,
    DOLLARS_K,
    DOLLARS_M,
    HEAT,
    INTEGER,
    PCT,
    PCT1,
    SIDE,
    TWO_DP,
    USD,
    USD_MILLIONS,
    Panels,
    average,
    axis,
    badges,
    bars,
    by_measure,
    dataset,
    distinct,
    dots,
    flag,
    having,
    heatmap,
    histogram,
    kpi,
    limit_param,
    number,
    param,
    percent,
    pivot,
    rows,
    tab,
    table,
    total,
    years,
    yields,
)
from trellis_studio.views.layout import TopN
from trellis_studio.views.spec import BlotterColumn, BlotterSpec, ComplianceBadge, DatasetSpec, DiffSpec, ParamGroupSpec, ParamPreset, SweepSpec, ViewSpec, ViewTabSpec

DATASETS: tuple[DatasetSpec, ...] = (
    dataset("clients", "Client portfolios", "one row per client account, accepted or rejected", ClientView, key=()),
    dataset("proposals", "Proposed purchases", "one row per bond bought for a client", ProposalView, key=("bond_id",)),
    dataset("ladder_rungs", "Ladder rungs", "one row per rung of a client's ladder", RungView, key=("rung",)),
    dataset("compliance", "Rule checks", "one row per rule checked for a client", CheckView, key=("rule_id",)),
)
WEIGHT = "invested_usd"


def view_spec(params: type[BaseModel]) -> ViewSpec:
    return ViewSpec(
        model_id="muni_ladder",
        title="Muni SMA — Ladder Builder",
        short_title="Muni Ladder",
        mandate="muni_sma",
        direction="buy_only",
        summary="Invests a thousand clients' cash in muni ladders, each in the bonds that pay that client the most after tax.",
        methodology=(
            "Each client's cash is split evenly across its rungs. In every rung the model ranks the eligible bonds by their tax-equivalent yield to that client, "
            "less a charge for poor liquidity, and buys the best in whole lots within the issuer, state and AMT caps. Rungs with the fewest bonds choose first, and "
            "a rung that still finds the caps spent is filled first on another try. Cash left by whole lots tops up the lightest rungs. Bonds near or under their "
            "de minimis price are left out."
        ),
        tags=("Municipal", "Tax-exempt", "Ladder", "1,000 accounts"),
        recommended_workers=4,
        portfolio_noun="client",
        presets=(
            ParamPreset(id="default", label="Standard ladder", description="The house ladder: A- and better, with moderate issuer and state caps.", params={}),
            ParamPreset(
                id="high_quality",
                label="High quality",
                description="AA- and better, no AMT bonds, and a wider de minimis cushion, for cautious clients.",
                params={"min_rating": "AA-", "allow_amt": False, "de_minimis_buffer_pts": 1.0},
            ),
            ParamPreset(
                id="strict_yield",
                label="Yield floor",
                description="Asks every ladder for a 4.6% tax-equivalent yield, which clients in low brackets cannot reach.",
                params={"min_tey_pct": 0.046},
                expects_rejections=True,
            ),
            ParamPreset(
                id="institutional_lots",
                label="Institutional lots",
                description="Lots of $100,000 or more for better prices, which small accounts cannot spread across their rungs.",
                params={"min_lot_usd": 100_000},
                expects_rejections=True,
            ),
        ),
        params_ui=_params(params),
        kpis=(
            kpi(
                "tey",
                "Tax-equivalent yield",
                yields(2),
                "up",
                weight=WEIGHT,
                reference=limit_param("min_tey_pct", "Floor", "at_least"),
                help="What a taxable bond would have to yield to leave as much after tax.",
            ),
            kpi("invested_usd", "Cash put to work", USD_MILLIONS, "up"),
            kpi("effective_duration", "Effective duration", years(2), weight=WEIGHT, help="Call-adjusted, across every client."),
            kpi("in_state_pct", "In-state share", percent(1), "up", weight=WEIGHT, help="The share whose interest the client's own state exempts too."),
            kpi("max_rung_drift_pct", "Worst rung drift", percent(1), "down", rollup="max", reference=limit_param("max_rung_drift_pct", "Limit")),
            kpi("annual_income_usd", "Tax-exempt income", USD_MILLIONS, "up", help="What the ladders pay in a year, free of federal tax."),
        ),
        datasets=DATASETS,
        views=_tabs(),
        sweep=SweepSpec(
            default_param="max_state_pct",
            x=axis("in_state_pct", "In-state share", percent(1), weight=WEIGHT),
            y=axis("tey", "Tax-equivalent yield", yields(3), "up", weight=WEIGHT),
            frontier="min_x_max_y",
            reading="A looser cap on other states lets a ladder follow yield out of the client's own state. The curve shows what that concentration pays.",
            table_metrics=(
                axis("tey", "Tax-equivalent yield", yields(3), "up", weight=WEIGHT),
                axis("in_state_pct", "In-state share", percent(1), weight=WEIGHT),
                axis("effective_duration", "Duration", years(2), weight=WEIGHT),
                axis("invested_usd", "Invested", USD_MILLIONS, "up"),
                axis("positions", "Purchases", INTEGER),
            ),
        ),
        diff=DiffSpec(
            headline_metrics=(
                axis("tey", "Tax-equivalent yield", yields(2), "up", weight=WEIGHT),
                axis("effective_duration", "Duration", years(2), weight=WEIGHT),
                axis("invested_usd", "Invested", USD_MILLIONS, "up"),
                axis("in_state_pct", "In-state share", percent(1), weight=WEIGHT),
            ),
            breakdown_title="Purchases by state",
            breakdown_dataset="proposals",
            dimension_column="state",
            metric_column="net_money_usd",
            metric_label="Purchases",
            before_after_layout=PANELS.labelled("proposals", bars("state", total("net_money_usd", fmt=DOLLARS_M), orders={"state": STATES})),
            trade_diff_columns=("issuer_name", "rung", "face_usd", "limit_price", "tey"),
        ),
        blotter=BlotterSpec(
            allowed_sides=("Buy",),
            lot_increment_usd=5_000,
            min_trade_usd=5_000,
            price_tolerance_pts=0.25,
            extra_columns=(
                BlotterColumn(column="tey", label="TEY", good="up"),
                BlotterColumn(column="rung", label="Rung"),
                BlotterColumn(column="cushion_pts", label="De minimis cushion", good="up"),
                BlotterColumn(column="in_state", label="In state"),
            ),
            compliance_badges=(
                ComplianceBadge(rule_id="de_minimis", label="De minimis"),
                ComplianceBadge(rule_id="amt_cap", label="AMT"),
                ComplianceBadge(rule_id="issuer_cap", label="Issuer cap"),
            ),
            submit_label="Send ladder orders",
            guardrail_notes=(
                "Munis trade in $5,000 pieces; a smaller lot than the preset's minimum trades at a worse price.",
                "A limit under the de minimis line would make the client's discount taxable as income.",
            ),
        ),
    )


def _params(params: type[BaseModel]) -> tuple[ParamGroupSpec, ...]:
    return (
        ParamGroupSpec(
            id="ladder",
            title="Ladder",
            description="How the rungs are filled.",
            fields=(
                param(params, "min_tey_pct", "Least tax-equivalent yield", fmt=percent(2), step=0.001, sweep=(0.03, 0.036, 0.042, 0.048, 0.054)),
                param(params, "bonds_per_rung", "Bonds per rung", fmt=INTEGER, step=1, sweep=(1, 2, 3)),
                param(params, "max_rung_drift_pct", "Rung drift allowed", fmt=percent(0), step=0.05, sweep=(0.2, 0.3, 0.4, 0.5, 0.6)),
                param(params, "min_lot_usd", "Smallest lot", fmt=USD, step=5_000, sweep=(25_000, 50_000, 75_000, 100_000)),
                param(params, "min_invested_pct", "Least invested", fmt=percent(0), step=0.01),
            ),
        ),
        ParamGroupSpec(
            id="limits",
            title="Concentration",
            fields=(
                param(params, "max_issuer_pct", "Issuer cap", fmt=percent(0), step=0.01, low=0.01, sweep=(0.15, 0.2, 0.25, 0.3, 0.35)),
                param(params, "max_state_pct", "Other-state cap", fmt=percent(0), step=0.05, low=0.05, sweep=(0.3, 0.4, 0.5, 0.65, 0.8)),
            ),
        ),
        ParamGroupSpec(
            id="tax_credit",
            title="Tax and credit",
            fields=(
                param(params, "min_rating", "Lowest rating", options={"AA": "AA", "AA-": "AA-", "A": "A", "A-": "A-"}),
                param(params, "allow_amt", "Allow AMT bonds"),
                param(params, "max_amt_pct", "AMT cap", fmt=percent(0), step=0.05),
                param(params, "de_minimis_buffer_pts", "De minimis cushion", fmt=number(2), step=0.25, sweep=(0.0, 0.5, 1.0, 2.0)),
                param(params, "liquidity_penalty_bps", "Liquidity charge", fmt=number(1), step=0.5),
            ),
        ),
    )


PANELS = Panels(
    DATASETS,
    short={"invested_pct": "Invested", "in_state_pct": "In state", "max_rung_drift_pct": "Rung drift", "annual_income_usd": "Income", "ytw": "YTW", "cushion_pts": "Cushion"},
)


def _tabs() -> tuple[ViewTabSpec, ...]:
    chart, grid, pivots = PANELS.chart, PANELS.grid, PANELS.pivot
    mandates, by_rating, by_tax = {"mandate": MANDATES}, {"rating": RATINGS}, {"tax_band": TAX_BANDS}
    book = tab(
        "book",
        "Client book",
        "Every client at once: who got a ladder, what it yields after tax, and how long it is.",
        chart(
            "yield_duration",
            "Yield against duration",
            "clients",
            dots(
                "effective_duration",
                "tey",
                id="portfolio_id",
                series="tax_band",
                orders=by_tax,
                size="invested_usd",
                tooltip=("mandate", "ladder", "combined_rate", "in_state_pct"),
            ),
            subtitle="Each dot is a client. The same bond is worth more to one who pays more tax.",
            span=5,
            height="lg",
            cross_filter_column="portfolio_id",
            layout_label="By tax rate",
            variants={
                "By ladder": dots(
                    "effective_duration",
                    "tey",
                    id="portfolio_id",
                    series="ladder",
                    orders={"ladder": LADDERS},
                    size="invested_usd",
                    tooltip=("mandate", "combined_rate", "invested_usd"),
                ),
                "Against tax rate": dots(
                    "combined_rate", "tey", id="portfolio_id", series="ladder", orders={"ladder": LADDERS}, size="invested_usd", tooltip=("ladder", "in_state_pct")
                ),
            },
        ),
        pivots(
            "mandate_pivot",
            "Book by mandate",
            "clients",
            pivot(
                ("mandate", "ladder"),
                (distinct("portfolio_id", "Clients"), having("invested_usd", "Accepted"), total("invested_usd", fmt=DOLLARS_M), average("tey", "cash_usd", fmt=PCT)),
                orders={"mandate": MANDATES, "ladder": LADDERS},
            ),
            layout_label="By mandate",
            span=7,
            height="lg",
            cross_filter_column="mandate",
            variants={
                "By ladder": pivot(
                    ("ladder", "mandate"),
                    (
                        having("invested_usd", "Accepted"),
                        total("invested_usd", fmt=DOLLARS_M),
                        average("tey", "cash_usd", fmt=PCT),
                        average("effective_duration", "cash_usd", "Duration", fmt=TWO_DP),
                    ),
                    orders={"mandate": MANDATES, "ladder": LADDERS},
                ),
                "By account size": pivot(
                    ("cash_band", "mandate"),
                    (
                        distinct("portfolio_id", "Clients"),
                        having("invested_usd", "Accepted"),
                        total("invested_usd", fmt=DOLLARS_M),
                        average("tey", "cash_usd", fmt=PCT),
                        average("in_state_pct", "cash_usd", fmt=PCT1),
                    ),
                    orders={"cash_band": CASH_BANDS} | mandates,
                ),
                "By outcome": pivot(("status", "mandate"), (distinct("portfolio_id", "Clients"), total("cash_usd", fmt=DOLLARS_M)), orders=mandates, expand_depth=1),
            },
        ),
        grid(
            "client_grid",
            "Client portfolio summary",
            "clients",
            table(
                (
                    "portfolio_id",
                    "status",
                    "mandate",
                    "ladder",
                    "cash_usd",
                    "invested_pct",
                    "tey",
                    "effective_duration",
                    "in_state_pct",
                    "max_rung_drift_pct",
                    "positions",
                    "annual_income_usd",
                    "reason",
                ),
                pinned=("portfolio_id",),
                sort=("-status", "-tey"),
                cells={"status": badges({"accepted": "positive", "rejected": "negative"}), "tey": BAR, "in_state_pct": HEAT},
                rules={"max_rung_drift_pct": [flag("gt", 0.3, "warning")], "invested_pct": [flag("lt", 0.95, "warning")]},
                dollars=DOLLARS_K,
                widths={"status": 118},
            ),
            brief=("portfolio_id", "status", "mandate", "ladder", "cash_usd", "invested_pct", "tey", "effective_duration", "in_state_pct", "max_rung_drift_pct"),
            span=12,
            height="xl",
            row_key="portfolio_id",
            cross_filter_column="portfolio_id",
        ),
    )
    bought = tab(
        "ladder",
        "Ladder and rungs",
        "Where the cash goes: which rungs, which states and which credits.",
        chart(
            "rungs",
            "Cash by rung",
            "ladder_rungs",
            bars("rung", (total("target_usd", "Target", fmt=DOLLARS_M), total("filled_usd", "Filled", fmt=DOLLARS_M))),
            subtitle="A gap is where whole lots, or a cap, left cash.",
            span=6,
            cross_filter_column="rung",
            layout_label="Target and filled",
            variants={
                "By ladder type": bars("rung", total("filled_usd", fmt=DOLLARS_M), split_by="ladder", stacked=True, orders={"ladder": LADDERS}),
                "By mandate": heatmap("rung", "mandate", total("filled_usd", fmt=DOLLARS_M), orders=mandates),
            },
        ),
        chart(
            "state_rung",
            "Purchases by state and rung",
            "proposals",
            heatmap("rung", "state", total("net_money_usd", fmt=DOLLARS_M), orders={"state": STATES}),
            subtitle="The strongest cells are where the book leans on one state.",
            span=6,
            cross_filter_column="state",
            layout_label="Dollars",
            variants={
                "Average yield": heatmap("rung", "state", average("tey", "net_money_usd", fmt=PCT), orders={"state": STATES}),
                "By rating": heatmap("rung", "rating", total("net_money_usd", fmt=DOLLARS_M), orders=by_rating),
            },
        ),
        chart(
            "top_bonds",
            "Most-used issuers",
            "proposals",
            bars("issuer_name", total("net_money_usd", fmt=DOLLARS_M), horizontal=True, sort=by_measure(), top_n=TopN(n=15, measure=0)),
            subtitle="A block bought once and split across clients trades better than many small pieces.",
            span=7,
            height="lg",
        ),
        chart(
            "sectors",
            "Sectors and credit",
            "proposals",
            bars("sector", total("net_money_usd", fmt=DOLLARS_M), split_by="rating", stacked=True, horizontal=True, orders=by_rating),
            subtitle="How far down in credit each sector's purchases go.",
            span=5,
            height="lg",
        ),
        grid(
            "trade_grid",
            "Proposed purchases",
            "proposals",
            table(
                (
                    "portfolio_id",
                    "side",
                    "issuer_name",
                    "state",
                    "rung",
                    "rating",
                    "coupon",
                    "maturity_date",
                    "face_usd",
                    "limit_price",
                    "net_money_usd",
                    "tey",
                    "ytw",
                    "effective_duration",
                    "cushion_pts",
                    "in_state",
                ),
                pinned=("portfolio_id",),
                sort=("portfolio_id", "rung"),
                cells={"side": SIDE, "tey": HEAT},
                rules={"cushion_pts": [flag("lt", 1.0, "warning")]},
                totals=("face_usd", "net_money_usd"),
                orders=by_rating,
                dollars=DOLLARS_K,
                widths={"issuer_name": 324, "face_usd": 112, "net_money_usd": 112},
            ),
            brief=("portfolio_id", "issuer_name", "state", "rung", "rating", "face_usd", "tey", "effective_duration"),
            span=12,
            height="lg",
            row_key="proposal_id",
            cross_filter_column="portfolio_id",
        ),
    )
    checks = tab(
        "rules",
        "Rules",
        "Every rule on every client, and how close each came to its limit.",
        chart(
            "tey_spread",
            "How tax-equivalent yields are spread",
            "clients",
            histogram("tey"),
            subtitle="A yield floor rejects those to its left.",
            span=5,
            layout_label="All clients",
            variants={"By ladder": histogram("tey", series="ladder", orders={"ladder": LADDERS}), "Duration": histogram("effective_duration")},
        ),
        pivots(
            "rule_pivot",
            "Rules by outcome",
            "compliance",
            pivot(("category", "rule"), (rows("Checks"),), split_by=("status",), expand_depth=1, orders={"status": ("pass", "warn", "fail")}, tree=240),
            span=7,
            subtitle="How many clients each rule passes, warns of and fails.",
        ),
        PANELS.compliance(subtitle="With many clients, each rule shows its worst status and counts the rest."),
    )
    return book, bought, checks
