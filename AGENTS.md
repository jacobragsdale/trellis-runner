# Trellis Studio

Ten Trellis models and the declared views an app draws them with. Read `docs/models-and-views.md` before changing a model
or the view contract.

## Layout

```
src/trellis_studio/
  registry.py      finds the models and serves their specs, presets and analysis tables; names no model
  views/           ViewSpec, the Parallax layouts it holds, builders, and validate_view_spec: pydantic only, no I/O
  quant/           arithmetic: tax, ratings and C-1, curves, key rates, liabilities, integer programs
  datasets/        rows and datasets that several models read; every query comes from datasets/source.py
  compliance.py    a model's rules, the check of each, and the reason a failed one gives
  analysis.py      a saved run in, Arrow tables out
  market/          the synthetic market the fixtures come from; no model imports it
  models/<id>/
    model.py       params, hooks and solve: the decision, and nothing about how it is drawn
    tables.py      inputs, result rows, Metrics and RULES
    analysis.py    the rows and tables its panels read
    views.py       its ViewSpec
    params/, tests/fixture/   written by regenerate.py; never edit them by hand
tests/             the registry, views, end-to-end, CLI and thousand-portfolio tests; helpers.py is shared
```

## Checks

```console
$ uv run ruff check && uv run ruff format --check && uv run ty check
$ uv run pytest -m "not slow"                          # leaves out the 1,000-portfolio book
$ uv run pytest                                        # everything, about four minutes
$ uv run python -m trellis_studio.regenerate [MODEL]   # after a change to market/, Params or presets
```

The parts of the suite share nothing, so running `src/trellis_studio/models`, `tests/test_views.py`,
`tests/test_end_to_end.py` and the rest in separate processes finishes in about a minute.

## Rules

- An exception inside `solve` does not fail a run: Trellis rejects that portfolio, with the exception as its reason. A
  test of a rejection must look at the reason, and none may contain `Error`.
- Keep one portfolio's solve under 500 ms. Give an integer program a gap, a node limit and a short list
  (`quant/program.py`), and keep every big-M as small as the data allows.
- Prepare what portfolios share once, as numpy arrays, in `prepare_run`. In the ladder a pandas call per client costs
  more than the decision.
- A result table is checked by the row model Trellis already has. State a limit once, in `RULES`, and give
  `RULES.reasons` for a rejection.
- Name everything a view shows in the spec: the validator refuses a metric, param, column or rule that does not exist,
  and a `Params` field that no control shows.
- Use `contoso` for every name, and mark with `PORT:` each place where work's own value goes. List the step that fills it
  in in `docs/porting.md`.
