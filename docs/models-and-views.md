# Models and views

Ten models decide trades for four kinds of client. Each also declares its workspace, a `ViewSpec`, so an app can offer
its parameters, draw its results, sweep it, compare two runs and turn its proposals into orders without code of its own
for that model.

- [What the models share](#what-the-models-share)
- [Muni SMA](#muni-sma): `muni_ladder`, `muni_tlh`, `muni_liquidity`
- [Taxable SMA](#taxable-sma): `taxable_cash`, `taxable_rebalance`, `taxable_liquidation`
- [Institutional](#institutional): `inst_allocator`, `inst_ldi`
- [Insurance](#insurance): `ins_new_money`, `ins_alm_rebal`
- [Trellis patterns](#trellis-patterns)
- [The view contract](#the-view-contract)
- [Add a model](#add-a-model)

This page says what each model decides and why. For the parameters, with their defaults and limits, and the columns of
every table, ask the registry: `registry.describe(model_id)`.

## What the models share

**Tables.** Every model returns `proposals`, a row per trade with its side, bond, face, limit price, money, cost and
reason-specific columns, and `compliance`, a row per rule checked with its actual value, its limit and its status. It adds
tables of its own, named below.

**Rules.** A model lists its rules once, in `RULES`. Each is hard or soft: a hard rule that fails rejects the portfolio and
gives a sentence saying by how much; a soft one warns. A decision that is rejected still returns its tables, so a user can
see what was wrong with it: at least one hard rule in them has failed. A reason gives as many decimals as it takes to tell
the value from its limit (`told_apart` in `compliance.py`).

**Integer programs.** Bonds trade in whole lots, a position is either gone or large enough to sell later, and a trade is
either worth making or not made. Every model but the ladder chooses with a mixed-integer linear program (`quant/program.py`, over
SciPy's HiGHS). Limits that a portfolio may already break before it trades are written as steep penalties, so the program
returns the nearest portfolio it can, and the rule check explains the rejection. Where there are many bonds,
the solver first prices them all with the linear relaxation, then decides over a short list. Each solve stays under 500 ms.

**Expected return.** For taxable bonds, the return over a year if the curve does not move: yield, plus roll-down, less
expected loss from default and downgrade.

**Risk to a benchmark.** The gap in key-rate duration at 2, 5, 10, 20 and 30 years, and the ratio of the account's
duration times spread (DTS) to the benchmark's. Tracking error comes from the five gaps, a yearly rate volatility of 95 bp
and a correlation of 0.85 between neighbours, so it covers the curve and not issuer risk.

## Muni SMA

### `muni_ladder`: ladder builder

*Buys only. 1,000 accounts in one run.*

**Decides** which munis to buy with a client's cash, so that an equal share matures in each year of its ladder and pays that
client the most after tax.

**Logic.** A muni's worth depends on who holds it. Its tax-equivalent yield is what a taxable bond would have to yield:

```
TEY = yield to worst / (1 - federal rate - net investment income tax - state rate if the bond is in the client's state)
```

In each rung the model ranks the bonds by TEY less a charge for poor liquidity and buys the best, in lots of $5,000, within
caps on issuer, state (other than a client's own-state mandate) and AMT bonds. A client that pays the AMT gets no AMT bonds.

The **de minimis guard** leaves out a bond priced near or under its de minimis line, a quarter point under par for each full
year to maturity. Below it the discount is taxed as ordinary income, and buyers mark the bond down for it.

**Rejects** a client whose rungs whole lots cannot fill, whose cash is not invested enough, or whose ladder yields less than
`min_tey_pct`. The presets `strict_yield` and `institutional_lots` reject about a fifth and a half of the book.

**Tables.** `ladder_rungs`: each rung's target and what filled it. In the analysis tables each client also has a `tax_band`,
which is what its yield turns on and the color of its dot.

**Limit.** Rungs are filled one at a time, not solved together, which takes under a millisecond a client. With the caps
moved from their defaults, a few of the smallest accounts can miss a ladder that exists.

### `muni_tlh`: tax-loss harvester

*Buys and sells.*

**Decides** which lots to sell at a loss, and which different bond to buy in place of each.

**Logic.** A loss is worth what it saves, and that falls as it is used. It offsets short-term gains first, then long-term
gains, then $3,000 of other income, and the rest carries forward at a discount. The program picks all the pairs together
to maximize the tax saved less the spread both trades pay.

The **wash-sale guard** works both ways over 30 days. A lot is not sold at a loss if the account bought the same bond in
the last 30 days, and nothing like a bond recently sold at a loss, or being sold now, is bought. "The same" means the bond
itself, or another of its issuer's unless both coupon and maturity differ materially. A replacement must also be of like
duration, rating and state, and clear the de minimis line.

**Rejects** an account with nothing worth harvesting. **Tables.** `harvest_pairs`; `tax_lots_impact`, which says why each
lot was sold or kept.

### `muni_liquidity`: client withdrawal

*Sells only.*

**Decides** how much of each tax lot to sell to raise a client's cash.

**Logic.** Tax makes the lots one problem. Short- and long-term gains net separately, then against each other, along with
the year's gains so far and losses carried in, so one lot's loss can shelter another's gain. The program charges the tax on
the result, the bid-ask spread, and a penalty for bending the ladder. A loss the year cannot use still counts for part of
what it would save later (`carryforward_value`), so the model does not spend it on gains it had no need to take.

The **no-dust rule** sells whole $5,000 pieces and either clears a lot or leaves at least `min_remaining_lot_usd`. Sales raise the
target, and at most one piece more.

**Rejects** a client whose lots cannot raise the cash, or whose cost passes `max_cost_pct` and needs a person's review.
**Tables.** `lot_liquidation`, `rung_impact`, `cost_bridge` against selling every lot pro rata.

## Taxable SMA

### `taxable_cash`: core cash investment

*Buys only.*

**Decides** which Treasuries, agencies and investment-grade corporates to buy with an account's cash.

**Logic.** The program maximizes expected return less the cost of buying, and pays `krd_penalty_bps` for each year of gap to
the benchmark at each key rate. It measures the *whole* account, holdings and purchases, so cash repairs a drifted account.
Duration, DTS, issuers and sectors stay inside bands. It does not buy a sector the client excludes, or a bond with a credit
flag.

**Rejects** an account whose cash cannot bring it inside its limits. **Tables.** `krd_profile`, `sector_allocation`.

### `taxable_rebalance`: rebalance and roll-down

*Buys and sells.*

**Decides** what to sell and buy to bring an account back to its benchmark and lift its return.

**Logic.** Each dollar moved earns the difference in expected return and pays half the bid-ask spread twice. The same
penalty as above draws key-rate gaps to zero. The turnover cap limits how much of either the account can have, so the sweep
over it is the model's trade-off. A floor on DTS stops the model from buying safety where the client pays for credit.

**Rejects** an account that the turnover cap leaves outside its bands, and one that no trade improves by
`min_improvement_bps`. **Tables.** `positions_after`, `return_bridge`.

### `taxable_liquidation`: fallen angels and watchlist

*Sells only.*

**Decides** how much of each bond that must go to sell on each day.

**Logic.** Fast sales move the price, and slow ones hold the risk. For each bond and day the program pays:

```
half the bid-ask spread
+ impact_bps x DTS / 1,000 x sqrt(day's sale / average daily volume)
+ urgency charge x days still held
```

Restricted issuers have the shortest deadline, then fallen angels, then the watchlist; an issuer over its cap is only
trimmed to it. Caps on a bond's share of volume, the day's sales and the day's fall in DTS spread the shock.

**Rejects** an account with nothing to sell, and one whose exits cannot meet their deadlines inside those caps. **Tables.**
`exit_schedule`, `risk_shock`.

## Institutional

### `inst_allocator`: core-plus allocator

*Buys and sells. Plans its run and keeps state.*

**Decides** which accounts get how much of a dealer's scarce offers, and each account's trades.

**Logic.** Each account solves the rebalancing problem against its own benchmark, with a cap on high yield. They are tied
together by the inventory: no bond can be bought beyond what dealers offer. `allocation_policy` sets who chooses when.

| Policy | Plan |
| --- | --- |
| `waves` | Accounts of equal priority share a wave; each wave sees what the last one left |
| `sequential` | One account at a time, in the order `line_up` gives: `assigned`, `rotating` by date, or `reversed` |
| `pooled` | Every account in one group |

Inside a shared wave, each account first asks as if the offers were its alone. A bond asked too much of is divided in
proportion to the asks, with odd lots to the largest fractions, and each account solves again within its share.

**Rejects** an account that ends outside its bands. In the preset `scarce`, dealers show a quarter of their offers and those
last in line cannot reach their benchmark. **Tables.** `inventory_fills`: before, asked, taken and after, by bond and wave.

### `inst_ldi`: liability-driven hedge

*Buys and sells.*

**Decides** the bond trades that hedge a pension plan's liabilities as far as its funded status calls for.

**Logic.**

```
funded status = (growth assets + matching bonds + cash) / present value of benefits on the AA curve
hedge ratio   = dollar duration of the matching bonds / dollar duration of the benefits
target        = the glide path at that funded status, plus hedge_tilt
```

The glide path is flat at `least_hedged` up to `glide_from`, straight to `most_hedged` at `glide_to`, and flat after it. A
well-funded plan has a surplus to protect; a poorly funded one needs growth. The program meets the target at *each* key
rate, not only in total, so a steeper curve does not open a gap. STRIPS hedge the most per dollar, long Treasuries pay
income, and credit earns the spread that the AA discount rate assumes. Growth assets count as assets and hedge nothing.

**Rejects** a plan that cannot reach its target inside the turnover cap, as `full_hedge` shows for the least hedged.
**Tables.** `liability_krd`, `cashflow_match`.

## Insurance

An insurer's bonds are held at amortized cost, so what matters is income and capital, not market value.

**C-1 capital.** Risk-based capital charges each bond's book value a factor by its NAIC designation category, from 0.158%
for 1.A to 30% for 5.C and 6. Bonds the US government backs carry none. The table is `quant/ratings.py::C1_FACTOR`.

### `ins_new_money`: general account new money

*Buys only.*

**Decides** how to invest new premium.

**Logic.** A bond bought today earns today's yield until it matures, so each is valued at:

```
book yield - expected loss - cost_of_capital x capital_multiple x C-1 factor
```

The program buys the whole lots worth the most under a ceiling on the purchases' average C-1 charge, the account's own C-1
budget, caps on NAIC 2, issuers and sectors, and a band around the policies' duration.

**Rejects** an insurer whose purchases do not earn `min_spread_bps` over what it credits to policyholders, or whose capital
is spent. **Tables.** `rbc_breakdown` by designation, `alm_profile` against the policies.

### `ins_alm_rebal`: ALM and gain/loss budgets

*Buys and sells; sells only in `de_risk_sell_only`.*

**Decides** which bonds to sell and buy to raise income and close the duration gap, within what may be realized.

**Logic.** A sale realizes its price less its amortized cost, which goes to one of two reserves.

| Reserve | Takes | Effect |
| --- | --- | --- |
| IMR | Gains and losses that interest rates caused | Returned to income over the bond's remaining life |
| AVR | Those that credit caused | Taken from surplus now |

Each has its own loss budget. A negative IMR is limited to 10% of surplus. Selling low-yielding bonds at a loss to buy
at today's yields lifts income, and the program weighs that against the yearly charge the IMR loss brings, expected loss and
the cost of capital.

`reserve_rule` chooses how a sale is sorted. `designation` is the rule in force: a change of more than one NAIC designation
since purchase makes the whole amount credit-related. `category_2028` is the rule adopted for 2028: every gain goes to the
IMR, and a loss goes to the AVR only after a fall of more than three designation categories that does not end in NAIC 1.

**Rejects** an insurer that cannot get inside its limits within its budgets. **Tables.** `statutory_impact` per sale,
`rbc_breakdown`, `alm_profile`.

## Trellis patterns

These models use Trellis 0.8.0 as follows. `inst_allocator` uses them all.

| Hook | Used by | For |
| --- | --- | --- |
| `prepare_run` | all | Turns the shared universe into numpy arrays once a run, for every portfolio |
| `prepare_portfolio` | all | Gathers one portfolio's part, and raises `trellis.Reject` where its data cannot be solved |
| `solve` | all | Decides one portfolio, from prepared inputs only |
| `solve_group` | `inst_allocator` | Decides the accounts of a wave together, and returns `trellis.Decisions` |
| `plan` | `inst_allocator` | Sets the waves and groups from the accounts' priorities and `allocation_policy` |
| `initial_state`, `next_state` | `inst_allocator` | Carries dealers' inventory from one step to the next |
| `Metrics`, `GroupMetrics` | all; `inst_allocator` | One number each per portfolio or group, for KPIs, sweeps and comparisons |
| `Outputs` | all | Renders accepted proposals as orders for `order_staging` |

**Stateful planning.** State is the reason the allocator can be both parallel and exact.

1. `plan` returns waves. Those in a wave start from the same state; Trellis runs waves in order.
2. `initial_state` returns `Inventory`, a frozen dataclass of lots left per bond.
3. `solve` and `solve_group` read the state and cannot change it. They return what they took as `inventory_fills`.
4. `next_state` subtracts a finished step's accepted purchases. A rejected account takes nothing, so its share stays for the
   next. It raises if a step took more than there was.
5. `trellis.state_before(model, run_id, portfolio_id=...)` rebuilds what an account saw from the saved run, without solving.
6. `describe_state(run, state)`, which is this repo's hook and not Trellis', names what a state holds as `analysis.Resource`s:
   an id, a label, an amount and its unit. The API shows them beside the raw state. A model that leaves it out still has
   its state shown, field by field.

**Rejections.** An exception raised in a hook rejects that portfolio, with the exception as its reason, and the run goes on.
That is right for production and hides bugs in development, so the tests fail on any reason that contains `Error`.

**A thousand portfolios.** `muni_ladder` decides a client in half a millisecond, because `prepare_run` has already sorted
the universe into arrays by rung. Trellis then spends about 6 ms a client checking and collecting its tables. The whole book
solves in about 6.5 seconds with one worker and 4 with four; more do not help, because the main process hands out clients and
collects tables. The model's spec recommends four.

**Working with runs.** `run`, `open_run`, `replay`, `sweep` and `regress` work for all ten and are tested for each. `regress`
replays only runs whose data came from an environment, not from `--fixture`; the `local` environment in `environments.toml`
gives it such runs without a database.

## The view contract

`fi_core/views/` holds a strict, immutable set of pydantic models. It imports nothing but pydantic, so reading a spec costs nothing
and a `model.py` may import it. A model exposes two functions beside Trellis' own:

```python
def describe_views() -> ViewSpec: ...
def build_analysis_datasets(run: SavedRun) -> dict[str, pyarrow.Table]: ...
```

`spec.model_dump(mode="json")` is what a browser reads, and `ViewSpec.model_validate` reads it back unchanged.

| Part | Says |
| --- | --- |
| `title`, `mandate`, `direction`, `summary`, `methodology`, `tags` | What the model is, in words a portfolio manager would use |
| `uses_plan`, `uses_state`, `recommended_workers`, `portfolio_noun` | How it runs |
| `presets` | Named params. `expects_rejections` marks one that is tight by design |
| `params_ui` | Groups of controls: a slider, number, toggle or select for every `Params` field, with help, unit and sweep values |
| `kpis` | Headline cards. `rollup` says how many portfolios' metrics become one number, and `reference` what it is read against |
| `datasets` | Each Arrow table: its grain, key, and every column's type, role and format |
| `views` | Two to four tabs of panels on a twelve-column page |
| `sweep` | The param to vary, the two metrics it trades off, and which corner is best |
| `diff` | How two runs compare: headline metrics, a breakdown to chart, and what makes two trades the same trade |
| `blotter` | How proposals become orders: sides allowed, lot size, price tolerance, columns and badges |

**Panels.** Each has a `type`.

| Type | Draws | Needs |
| --- | --- | --- |
| `chart` | Parallax's `<Chart>` | A layout with a `chart` |
| `pivot` | `<Pivot>` | A layout that groups rows and measures them |
| `grid` | `<Grid>` | A layout that lists rows |
| `compliance` | The rule table or cards | A dataset with the compliance columns |
| `plan` | Waves, and what each step took from the state | The wave, resource, before, taken and after columns |

The first three hold a Parallax layout (version 3) as is, so the page passes it on. `variants` offers other layouts of the
same card, and `cross_filter_column` makes a click filter the tab.

A click filters by a column the panel shows: the groups or series of a chart, or a column of a grid. A grid whose layout has
more columns than its card opens on those its builder names in `brief`, and offers the rest as *Every column*.

**Formats.** A percentage or a spread is a fraction in every table, metric and param. A `ValueFormat` says how it reads, and
`change_in: "bps"` that its changes read in basis points, as a yield's do. `b.yields()` is that format. A metric has one unit
and one sign wherever the spec shows it, and the same unit in every table with a column of its name.

**References.** A KPI's `reference` comes from a param, another metric or a fixed value. `at_most` and `at_least` are limits, and
the API gives their status. `equal` is a target. `was` is what the metric was before the trades: it has no status, and the API
gives `reference_delta`, the change. `b.limit_param` and `b.before` write them.

**Sweeps and comparisons.** A sweep over one param labels each variant with its value in the param's own format, `0.45%`; one
over presets uses their titles. In a comparison's trades, a column of text is written once, as `A → B` where the runs differ,
and a number is written for both.

**Analysis tables.** `build_analysis_datasets` joins what a saved run returned with its inputs, so no panel joins anything.
Each text column that repeats is dictionary-encoded, and each number carries `basis.format` metadata, which Parallax reads.
A run that accepted nobody yields the same tables with no rows.

**Validation.** `validate_view_spec(model, spec, sample_datasets)` raises `ViewSpecError` with every problem at once. It
checks that:

- each param, metric, dataset, column and rule named exists, and is of a type its use allows
- every `Params` field has exactly one control, whose default and limits are the field's own
- every preset is a set of params the model accepts
- each table's columns, types, formats, nulls and key are what the spec says
- each layout is one Parallax can read, and draws few enough groups and series to show
- each table's first look fits its card at 1440px, with every number, id and title whole (`fi_core/views/fit.py`)
- each chart has eight colored series at most, cuts none of its names, and gives a column's values the colors they have in the
  spec's other charts
- a metric reads in one unit and one sign everywhere
- a click on a panel that filters its tab chooses a value
- `uses_plan`, `uses_state` and the blotter's sides agree with the model

The tests run it for every model on real tables, and pass every layout to Parallax's own check where Node and the `basis-ui`
checkout are present.

**The registry.** `registry` finds models by their `trellis.models` entry point and serves everything an app needs.

| Call | Returns |
| --- | --- |
| `catalog()` | A summary per model, for a menu |
| `describe(model_id)` | `trellis.describe`: its params' JSON schema, and every dataset, result table and metric |
| `view_spec(model_id)` | Its `ViewSpec` |
| `presets(model_id)` | Its presets |
| `find(model_id)` | The model itself: `.trellis` to run, `.params(preset_id)`, `.fixture` |
| `extract_analysis_datasets(model_id, opened_run)` | The Arrow tables its panels draw |

## Add a model

1. Write `examples/src/trellis_examples/models/<id>/` with `tables.py`, `model.py`, `analysis.py` and `views.py`. Start from the nearest model.
2. Add its entry point to `examples/pyproject.toml` under `trellis.models`, and run `uv sync`.
3. Add its fixture to `market/fixtures.py` and its id to `MODELS` in `examples/tests/helpers.py`, and its fixture folder to
   `environments.toml`.
4. Run `uv run python -m trellis_examples.regenerate <id>`.
5. Add `tests/test_contract.py` and `tests/test_model.py`. The tests in `tests/` pick the model up by its id.

A stateful model can also define `describe_state` in its `model.py`. The API needs no change: it finds the model, its
params, its presets and its order rules through the registry.
