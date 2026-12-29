# Trellis Studio

Ten portfolio models on [Trellis](https://github.com/jacobragsdale/trellis), and a declared workspace for each: its parameters, headline numbers,
charts, sweeps, run comparisons and order rules, as data an app can draw without knowing the model. An HTTP API runs them,
compares them and keeps paper orders, the same way for each.

## Rust runner and model Jobs

The standalone preview uses FastAPI. To use the Rust runner, follow the
[runner setup](https://github.com/jacobragsdale/trellis-runner#try-it-on-a-disposable-k3s-cluster). Build the same Studio UI with
`npx vp build --mode runner`. This mode reads the pinned model definition for
each run, shows structured logs and snapshot downloads, and launches runs,
replays and sweeps. The Job reports Pydantic errors after submission.
Paper orders, portfolio inspection and cross-run comparisons remain preview features.

The model declares its workspace with `fi_core.views` and supplies
`describe_views()` and `build_analysis_datasets(run)`. The release exporter
is `python -m trellis_studio.worker --export catalog.json --version RELEASE --image IMAGE`.
Its default version and image are for a synthetic lab. Without `--export` the
entry point processes one Job in the directory indicated by `JOB_DIR`.

The generated UI client covers both backends. Pass `--without-prefix --runner`
when regenerating `ui/openapi.json`. The Python server's own OpenAPI document
continues to list only the routes it serves.

## Models

| | Buys only | Buys and sells | Sells only |
| --- | --- | --- | --- |
| **Muni SMA** | `muni_ladder` | `muni_tlh` | `muni_liquidity` |
| **Taxable SMA** | `taxable_cash` | `taxable_rebalance` | `taxable_liquidation` |
| **Institutional** | | `inst_allocator`, `inst_ldi` | |
| **Insurance** | `ins_new_money` | `ins_alm_rebal` | `ins_alm_rebal` in `de_risk_sell_only` |

`muni_ladder` builds ladders for 1,000 client accounts in one run. Every bond, account and price here is made up.

## Start

Clone [Trellis](https://github.com/jacobragsdale/trellis) and
[fi-core](https://github.com/jacobragsdale/fi-core) beside this repository.
The Python project uses the sibling paths `../trellis` and `../fi-core`.

```console
$ uv sync
$ uv run trellis list
$ uv run trellis run muni_ladder --fixture
$ uv run trellis plan inst_allocator --fixture
```

`--fixture` reads the model's committed synthetic data and needs no database. To run by date, and to compare your code
with past runs through `trellis regress`, copy `.env.example` to `.env`; its `local` environment reads the same data.

## Serve it

```console
$ uv run python -m trellis_studio.api
```

The API is at <http://127.0.0.1:8820/api>, with its documentation at `/api/docs`. The first start runs every model, which
takes about twenty seconds, and later ones are ready at once. Runs, sweeps and paper orders are kept in `state/`; give
`--state-dir` to keep them elsewhere.

The app is at <http://127.0.0.1:8820> once it is built. Use Node 26 and place the
[Basis UI](https://github.com/jacobragsdale/basis-ui/tree/main/packages/ui) package
at `../basis-ui-dist/basis-ui.tgz` relative to the Studio repository root.
Build the UI before starting the API, which checks for it at startup.

```console
$ cd ui
$ npx vp install
$ npx vp build
```

## Test it

```console
$ uv run pytest                          # models, views and API; -m "not slow" leaves out the longest
$ cd ui
$ npx vp test run                        # the frontend's own tests
$ npx playwright install chromium        # once
$ npx playwright test                    # the whole app in a browser, under three minutes
```

The browser tests build the app and serve it on port 18820, with a state folder of their own. [AGENTS.md](AGENTS.md) lists
the linters and type checkers too.

## Use it from Python

```python
import trellis
from trellis_studio import registry

registry.catalog()  # every model, for a menu
spec = registry.view_spec("inst_ldi")  # its whole workspace: params, KPIs, panels, sweep, diff, blotter
model = registry.find("inst_ldi")
run = trellis.run(model.trellis, params=model.params("credit_carry"), data=model.fixture)
tables = registry.extract_analysis_datasets("inst_ldi", trellis.open_run(run.run_id))  # Arrow, for the panels
```

## Read more

- [docs/models-and-views.md](docs/models-and-views.md): what each model decides and why, the Trellis patterns it uses, and
  the `ViewSpec` contract
- [docs/ui-design.md](docs/ui-design.md): how the app looks and behaves, and why
- [docs/porting.md](docs/porting.md): what to change to run on real data
- [AGENTS.md](AGENTS.md): how the repo is laid out, and how to check a change
