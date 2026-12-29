# Trellis Studio

Ten Trellis models, the declared views an app draws them with, the API that serves them, and that app. Read
`docs/models-and-views.md` before changing a model or the view contract, and `docs/ui-design.md` before changing how
anything looks.

## Layout

```
src/trellis_studio/
  registry.py      finds the models and serves their specs, presets and analysis tables; names no model
  (fi_core.views)  ViewSpec, the Parallax layouts it holds, builders, and validate_view_spec: pydantic only, no I/O;
                   fit.py measures whether a table or a chart's names fit the card
  quant/           arithmetic: tax, ratings and C-1, curves, key rates, liabilities, integer programs
  datasets/        rows and datasets that several models read; every query comes from datasets/source.py
  compliance.py    a model's rules, the check of each, and the reason a failed one gives
  analysis.py      a saved run in, Arrow tables out
  api/             the HTTP API, for every model alike
    app.py         create_app and `app`; studio.py holds what the routes share
    routes/        an endpoint per function: checks the request, asks a module below, shapes the answer
    schemas.py     every body in and out; the OpenAPI document, and so the frontend's types, come from it
    launch.py      checks a run or sweep before it is queued; runner.py solves the queue in one thread
    records.py     rows of db.py as answers, and what a finished run is worth recording
    rollups.py     KPIs, rules, reasons, faults and the frontier; blotter.py, diffing.py, inspecting.py read snapshots
    orders.py      paper orders: guardrails, batches, cancels and the audit
  market/          the synthetic market the fixtures come from; no model imports it
  models/<id>/
    model.py       params, hooks and solve: the decision, and nothing about how it is drawn
    tables.py      inputs, result rows, Metrics and RULES
    analysis.py    the rows and tables its panels read
    views.py       its ViewSpec
    params/, tests/fixture/   written by regenerate.py; never edit them by hand
tests/             the registry, views, end-to-end, CLI, porting and thousand-portfolio tests; helpers.py is shared
  test_adversarial_models.py   every param at both ends and at random, odd amounts of money, and what decisions must keep
  api/             the API's; api_client.py launches a run, waits for it and reads its tables
    test_adversarial_api.py    races between threads, refusals that must roll back whole, and hostile input
ui/                the frontend, on @basis/ui; `vp build` writes it to dist/, which the API serves
  openapi.json     the API's document without its /api prefix; src/api/generated/ is made from it, never by hand
  fixtures/        recorded answers the tests open every page on; scripts/record_fixtures.py writes them
  e2e/             Playwright: the built app, the API and the solver together, on a state folder made for the tests;
                   studio.ts fails a test on any error it did not expect, and serve.mjs builds and serves the app
  src/
    routes.ts      every address and its search params; pages/ has a file for each
    spec/, format/ a ViewSpec's formats, units and layouts as text, numbers and Parallax settings
    panels/        a panel per type a spec can ask for, the tab they sit in, and its cross-filters
    workspace/     a run's page: its bar, alerts, KPIs, inspector and actions; launch/ is the sheet that starts one
    blotter/, orders/, sweeps/, diff/, catalog/, runs/, shell/   what each page is made of
```

## Checks

```console
$ uv run ruff check && uv run ruff format --check && uv run ty check
$ uv run pytest -m "not slow"                          # leaves out the 1,000-portfolio book and the longest fuzzing
$ uv run pytest                                        # everything; in parts, below, it takes three minutes
$ uv run python -m trellis_studio.regenerate [MODEL]   # after a change to market/, Params or presets
$ uv run python -m trellis_studio.api                  # serve on 127.0.0.1:8820; --state-dir, --no-seed, --port
$ uv run python -m trellis_studio.api.openapi [PATH]   # the OpenAPI document, after a change to a route or schema
```

The parts of the suite share nothing, so running `src/trellis_studio/models`, `tests/test_views.py`,
`tests/test_end_to_end.py`, each file of `tests/api` and the rest in separate processes takes about three minutes,
most of it `tests/test_adversarial_models.py`: split that by model too, with `-k muni_ladder`. Set `OMP_NUM_THREADS=1` in each.

The frontend's, from `ui/`, after `npx vp install`:

```console
$ npx vp check --fix && npx vp build       # lint, format and types; the React Compiler's errors show only in the build
$ npx vp test run                          # unit tests, and every page on its fixtures with an accessibility check
$ npx playwright install chromium          # once, for the browser tests
$ npx playwright test                      # the browser tests, under three minutes; or npx vp run e2e
$ BASIS_API_URL=http://127.0.0.1:8820/api npx vp dev   # against a running API; without the variable, on the fixtures
$ uv run python -m trellis_studio.api.openapi --without-prefix --runner openapi.json && npx vp run client-pull   # after a change to a route or schema
$ npx vp run client-check                  # whether src/api/generated matches openapi.json
$ uv run python scripts/record_fixtures.py http://127.0.0.1:8820/api   # from a studio on an empty --state-dir
```

The browser tests build the frontend themselves and serve it on 127.0.0.1:18820, which must be free. Keep them at one
worker: a page of charts beside a book of a thousand being solved is enough for a machine.

## Rules

- An exception inside `solve` does not fail a run: Trellis rejects that portfolio, with the exception as its reason. A
  test of a rejection must look at the reason, and none may contain `Error`.
- Keep one portfolio's solve under 500 ms. Give an integer program a gap, a node limit and a short list
  (`quant/program.py`), and keep every big-M as small as the data allows.
- Prepare what portfolios share once, as numpy arrays, in `prepare_run`. In the ladder a pandas call per client costs
  more than the decision.
- A result table is checked by the row model Trellis already has. State a limit once, in `RULES`, and give
  `RULES.reasons` for a rejection.
- Give a metric one unit wherever a spec shows it: `b.yields()` for a yield or return level, whose changes are in basis
  points, and `b.bps()` for a spread, cost or tracking error. A number's "Before" is `b.before(...)`, never a limit.
- Fit every panel at 1440px. Shorten a title in `SHORT`, open a wide grid on its `brief` columns, and give a column that
  colors charts the same `orders` in each.
- Name everything a view shows in the spec: the validator refuses a metric, param, column or rule that does not exist,
  and a `Params` field that no control shows.
- Use `contoso` for every name, and mark with `PORT:` each place where work's own value goes. List the step that fills it
  in in `docs/porting.md`.

## API rules

- Name no model in `api/`: a test reads the package for their ids. What differs by model comes from its `ViewSpec`.
- Write a route as a plain `def`, so FastAPI runs it in a thread. Solve only in `runner.py`, whose one thread takes one
  job at a time.
- Refuse with `problems.not_found`, `conflict`, `invalid` or `bad_request`: each is RFC 9457 JSON whose `detail` a user can
  read. Give a 422 the pointer of each field at fault, and find them all before refusing.
- `rejected_count` is the model's rules deciding and `fault_count` is its code raising. Never add them together, or show
  one as the other.
- Never return a run's rows whole as JSON: page them, or stream Arrow. Record a list's numbers when the run finishes.
- Do every write inside one `db.write()`, reading what it depends on inside it too.
- Keep a price as whole ticks and cash as whole cents. `est_net_usd` is positive when trades raise cash.
- One process serves the app: the queue is in memory. `uvicorn --workers 2` would solve and seed twice.

## Frontend rules

- Name no model in `ui/src`. A page draws what its `ViewSpec` says; what one model needs, add to the contract.
- Hand a spec's Parallax layout to `Chart`, `Pivot` or `Grid` as it is. Load Arrow with `useRunDataset`, which keeps one
  source per dataset: a second one for the same name is an error.
- Make tickets from the JSON of `/proposals`, never from Arrow, whose floats are not whole ticks. Always send `side`, and
  a new `idempotency_key` per attempt.
- Send every call that changes something through `useOnePress`: a double click is faster than a button is disabled.
- Invalidate what a change touches by the start of its path. A list's key does not match one record's.
- Write a number with `Figure`, `Num` or `valueText`, in its spec's format, and a change with `moveText`. Color a change only
  where the spec says which way is good, and never what it changed from.
- Use the kit's tokens and never a hex value. Give a kit component classes for its place only: margin, width, flex and grid.
- Register a shortcut once at a time. One that a tab needs belongs to what holds the tabs, which overlap as they switch.
- Show `fault_count` apart from `rejected_count`, and `accepted_count` beside every sweep point.
- Give a page or wrapper that fills its height `min-h-0 flex-1`, or its canvas and its footer leave the screen.
- An `aria-label` must contain the text on its control; the page tests fail one that does not.
