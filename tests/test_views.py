"""Every model's `ViewSpec` fits the model and what its analysis returns, and the validator notices when one does not."""

import subprocess
import sys
from collections.abc import Callable
from typing import Any

import pyarrow as pa
import pytest
from helpers import MODELS, decide_all, fixture, module, preset, spec_of

from trellis_studio.views import Layout, ViewSpec, ViewSpecError, validate_view_spec
from trellis_studio.views.layout import AxisRange

type Analysed = Callable[[str], dict[str, pa.Table]]
SMALL = [model_id for model_id in MODELS if model_id != "muni_ladder"]
"""The ladder's thousand accounts have tests of their own, in `test_thousand_portfolios.py`."""


@pytest.mark.parametrize("model_id", MODELS)
def test_a_models_views_fit_it(model_id: str, analysed: Analysed) -> None:
    validate_view_spec(module(model_id), spec_of(model_id), analysed(model_id))


@pytest.mark.parametrize("model_id", MODELS)
def test_a_spec_survives_the_trip_to_a_browser(model_id: str) -> None:
    spec = spec_of(model_id)
    assert ViewSpec.model_validate_json(spec.model_dump_json()) == spec
    assert spec.model_dump_json(by_alias=True) == spec.model_dump_json(), "a web framework, which asks for aliases, sends another spec"


def test_a_range_is_written_from_and_never_from_() -> None:
    limits = AxisRange.model_validate({"from": 0.0, "to": 1.0})
    assert limits.model_dump() == limits.model_dump(by_alias=True) == {"from": 0.0, "to": 1.0}


def test_a_layout_s_schema_is_of_what_it_writes() -> None:
    shapes = ViewSpec.model_json_schema(mode="serialization")["$defs"]
    assert AxisRange.model_json_schema(mode="serialization")["properties"].keys() == {"from", "to"}
    assert set(shapes["Layout"]["properties"]) == {field.serialization_alias or name for name, field in Layout.model_fields.items()}
    assert "required" not in shapes["Layout"], "a layout leaves out what is at its default"


@pytest.mark.parametrize("model_id", MODELS)
def test_a_model_has_two_to_four_tabs_and_three_or_more_presets(model_id: str) -> None:
    spec = spec_of(model_id)
    assert 2 <= len(spec.views) <= 4
    assert len(spec.presets) >= 3
    assert spec.presets[0].id == "default"


@pytest.mark.parametrize(("model_id", "preset_id"), [(model_id, found.id) for model_id in SMALL for found in spec_of(model_id).presets])
def test_a_preset_rejects_some_accounts_only_when_it_says_so(model_id: str, preset_id: str) -> None:
    accounts = fixture(model_id).portfolio_ids
    assert accounts is not None
    decisions = decide_all(model_id, list(accounts), **preset(model_id, preset_id))
    expected = next(found.expects_rejections for found in spec_of(model_id).presets if found.id == preset_id)
    rejected = [decision for decision in decisions.values() if not decision.accepted]
    assert bool(rejected) is expected
    assert len(rejected) < len(decisions), "a preset that accepts nobody shows nothing"
    # Trellis rejects a portfolio whose solve raises, with the exception as its reason
    assert not [why for decision in rejected for why in decision.reasons if "Error" in why]


def test_the_view_contract_imports_only_the_standard_library_and_pydantic() -> None:
    """A model's `model.py` imports it, so it must reach no I/O; it also keeps a spec cheap to read."""
    script = "import sys; before = set(sys.modules); import trellis_studio.views; print(*sorted({name.split('.')[0] for name in set(sys.modules) - before}))"
    found = set(subprocess.run([sys.executable, "-c", script], check=True, capture_output=True, text=True).stdout.split())
    third_party = found - set(sys.stdlib_module_names) - {"trellis_studio"}
    assert {name for name in third_party if not name.startswith("_")} <= {"pydantic", "pydantic_core", "annotated_types", "typing_extensions", "typing_inspection"}


# the validator


def broken(model_id: str, *path: str | int, value: object) -> ViewSpec:
    """The model's spec with the value at `path` replaced, unchecked by anything but its own types."""
    document = spec_of(model_id).model_dump(mode="json")
    at: Any = document
    for step in path[:-1]:
        at = at[step]
    at[path[-1]] = value
    return ViewSpec.model_validate(document)


@pytest.mark.parametrize(
    ("path", "value", "complaint"),
    [
        (("model_id",), "other", "model_id is 'other'"),
        (("uses_plan",), True, "uses_plan is True"),
        (("params_ui", 0, "fields", 0, "name"), "no_such_param", "which is not a field of Params"),
        (("presets", 1, "params"), {"no_such_param": 1}, "which are not fields of Params"),
        (("presets", 1, "params"), {"max_issuer_pct": 7.0}, "Params refuses it"),
        (("kpis", 0, "key"), "no_such_metric", "no_such_metric"),
        (("sweep", "default_param"), "no_such_param", "no_such_param"),
        (("sweep", "x", "metric"), "no_such_metric", "no_such_metric"),
        (("diff", "breakdown_dataset"), "no_such_table", "no_such_table"),
        (("diff", "metric_column"), "no_such_column", "no_such_column"),
        (("blotter", "allowed_sides"), ["Buy", "Sell"], "a buy_only model allows"),
        (("views", 0, "panels", 0, "dataset"), "no_such_table", "no_such_table"),
        (("datasets", 0, "columns", 1, "name"), "no_such_column", "no_such_column"),
        (("datasets", 0, "columns", 1, "dtype"), "bool", "bool"),
    ],
)
def test_the_validator_names_what_does_not_fit(path: tuple[str | int, ...], value: object, complaint: str, analysed: Analysed) -> None:
    with pytest.raises(ViewSpecError) as found:
        validate_view_spec(module("taxable_cash"), broken("taxable_cash", *path, value=value), analysed("taxable_cash"))
    assert complaint in str(found.value)


def test_the_validator_notices_a_layout_that_names_a_missing_column(analysed: Analysed) -> None:
    spec = spec_of("taxable_cash")
    places = [(tab, panel) for tab, found in enumerate(spec.views) for panel, one in enumerate(found.panels) if one.type == "chart"]
    tab, panel = places[0]
    changed = broken("taxable_cash", "views", tab, "panels", panel, "layout", "group_by", value=["no_such_column"])
    with pytest.raises(ViewSpecError, match="no_such_column"):
        validate_view_spec(module("taxable_cash"), changed, analysed("taxable_cash"))


def test_the_validator_notices_a_table_the_analysis_leaves_out(analysed: Analysed) -> None:
    tables = {name: table for name, table in analysed("taxable_cash").items() if name != "compliance"}
    with pytest.raises(ViewSpecError, match="compliance"):
        validate_view_spec(module("taxable_cash"), spec_of("taxable_cash"), tables)


def test_the_validator_lists_every_problem_at_once(analysed: Analysed) -> None:
    spec = broken("taxable_cash", "kpis", 0, "key", value="no_such_metric").model_copy(update={"uses_state": True})
    with pytest.raises(ViewSpecError) as found:
        validate_view_spec(module("taxable_cash"), spec, analysed("taxable_cash"))
    assert len(found.value.problems) >= 2
