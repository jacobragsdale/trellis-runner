# Example models

The ten synthetic models in `src/trellis_examples/models` are Python packages
registered through `trellis.models` in [pyproject.toml](pyproject.toml).
Each model supplies its Pydantic parameters, fixture, presets, analysis and view
definition. The [model guide](../docs/models-and-views.md) explains each
example and how to add one.

From the repository root, run `uv sync --locked` and `uv run pytest`.
To regenerate one example's synthetic data and parameters, use
`uv run python -m trellis_examples.regenerate muni_ladder`.

Use the [runner setup](../README.md#setup) for the UI and Job image.
Review the [porting notes](../docs/model-porting.md) before using other inputs.
