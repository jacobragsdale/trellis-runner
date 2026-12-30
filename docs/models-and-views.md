# Model-defined workspaces

Start with the institutional allocator. Its [model](../examples/src/trellis_examples/models/inst_allocator/model.py)
exposes two hooks on top of the Trellis model interface.

```python
def describe_views() -> ViewSpec: ...
def build_analysis_datasets(run: SavedRun) -> dict[str, pyarrow.Table]: ...
```

## The view contract

1. At release time the [registry](../worker/src/trellis_worker/registry.py) discovers
   `trellis.models` entry points. The [view definition](../examples/src/trellis_examples/models/inst_allocator/views.py)
   declares controls, presets, KPIs, tabs, dataset schemas, comparisons and paper-order
   rules using [fi-core](https://github.com/jacobragsdale/fi-core). Export the release
   in the model environment with `python -m trellis_worker --export catalog.json --version RELEASE --image REPOSITORY@sha256:DIGEST`.
2. At Job startup the worker applies overrides and validates them with the model's
   Pydantic class. A preset can deliberately produce portfolio rejections. A failed
   validation prevents the solve. Report solver faults separately from both.
3. After solving, the [analysis hook](../examples/src/trellis_examples/models/inst_allocator/analysis.py)
   turns a saved snapshot into named Arrow tables. The worker calls
   `fi_core.views.validate_view_spec` against those tables, computes the declared
   rollups and saves the results once. Comparisons and order checks read the saved tables.
4. The [workspace](../ui/src/workspace/) uses the run's original release, even
   after a newer catalogue ships. The [panels](../ui/src/panels/) render charts,
   pivots, grids, compliance and plans. A new formula or layout using existing
   panels ships with the model. A new panel type needs a UI renderer too.

For a stateful plan, `trellis.state_before` reconstructs the state at entry to each
step. Group members share that state. The optional `describe_state` hook gives
resources names and units. Only accepted decisions consume the allocator's inventory.

## Choose an example

All [ten models](../examples/src/trellis_examples/models/) use synthetic inputs.
Their assumptions about taxes, risk, pricing and compliance belong to the examples.

| Model | Pattern worth tracing |
| --- | --- |
| `inst_allocator` | Allocate scarce inventory across parallel groups and sequential waves |
| `muni_ladder` | Prepare the universe once for 1,000 accounts |
| `muni_tlh` | Combine tax lots and household trade history for loss harvesting |
| `muni_liquidity` | Sell holdings to fund a withdrawal |
| `taxable_cash` | Invest cash with buy-only constraints |
| `taxable_rebalance` | Balance expected return and benchmark exposure |
| `taxable_liquidation` | Schedule sales over multiple days |
| `inst_ldi` | Hedge a pension liability cash flow |
| `ins_new_money` | Invest premium under capital limits |
| `ins_alm_rebal` | Rebalance within realized gain and loss budgets |

## Add a model

1. Copy the closest example's `tables.py`, `model.py`, `analysis.py`, `views.py`
   and tests. Register it in [examples/pyproject.toml](../examples/pyproject.toml)
   and run `uv sync`. Keep model IDs out of the Rust handlers and `ui/src`.
2. Register synthetic inputs in [fixtures.py](../examples/src/trellis_examples/market/fixtures.py),
   [environments.toml](../environments.toml) and [test helpers](../examples/tests/helpers.py).
   Run `uv run python -m trellis_examples.regenerate <id>`.
3. Check real results with `uv run pytest examples/tests/test_views.py examples/tests/test_registry.py`.
   Include rejected portfolios and empty tables. Verify keys, nullability, units,
   rule IDs and layout bindings. Run the [browser checks](../README.md#checks).

4. To hold its releases to checks, add `release_checks.json` beside `model.py`. See
   [release checks](release-check.md#how-it-works).

## UI checks

- Store rates as fractions. Keep units and signs consistent across cards, sweeps
  and comparisons. Read ticket prices from the JSON projection and check whole
  price ticks. Reuse the same mutation key on retry.
- Scope cross-filters to one tab. At 1440 × 900, check both themes for clipped
  values and titles. Verify keyboard access, visible focus and labels for changes
  communicated with color. Check the route accessibility tests.
- Keep logs and file downloads available if the view cannot be decoded. Show the
  cause of empty panels and distinguish a rejected portfolio from a failed Job.
