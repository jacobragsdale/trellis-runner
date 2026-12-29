"""A request to run or sweep, checked whole before it is queued: a misspelled param, an unknown portfolio or a parent
without results is refused at once, not after the wait."""

from collections.abc import Mapping, Sequence

from fi_core.views import ParamFieldSpec, ValueFormat
from pydantic import JsonValue

from trellis_worker.registry import StudioModel
from trellis_worker.results import catalog, problems
from trellis_worker.results.catalog import ParamsError
from trellis_worker.results.problems import FieldProblem, pointer
from trellis_worker.results.schemas import SweepVariant


def grid_variants(model: StudioModel, base: Mapping[str, JsonValue], name: str, values: Sequence[JsonValue]) -> list[SweepVariant]:
    """A variant for each value of one param. Its label is the value alone: the param is the sweep's, and the same for all."""
    field = model.spec.param_fields().get(name)
    if field is None:
        raise problems.invalid(f"{model.model_id} has no param {name!r}.", [FieldProblem(detail="No such param.", pointer=pointer("param_name"))])
    variants: list[SweepVariant] = []
    wrong: list[FieldProblem] = []
    for place, value in enumerate(values):
        try:
            params = catalog.normalized(model, catalog.overlaid(base, {name: value}))
        except ParamsError as error:
            wrong += [FieldProblem(detail=found.message, pointer=pointer("values", place)) for found in error.problems]
            continue
        if any(variant.params == params for variant in variants):
            wrong.append(FieldProblem(detail="This value is given twice.", pointer=pointer("values", place)))
            continue
        variants.append(SweepVariant(variant_index=place, label=shown(field, value), params=params, param_value=value, preset_id=catalog.preset_of(model, params)))
    if wrong:
        raise problems.invalid(f"{field.label}: {wrong[0].detail}", wrong)
    return variants


def preset_variants(model: StudioModel, preset_ids: Sequence[str]) -> list[SweepVariant]:
    labels = {preset.id: preset.label for preset in model.spec.presets}
    wrong = [
        FieldProblem(detail=f"{model.model_id} has no preset {preset_id!r}." if preset_id not in labels else "This preset is given twice.", pointer=pointer("preset_ids", place))
        for place, preset_id in enumerate(preset_ids)
        if preset_id not in labels or preset_id in preset_ids[:place]
    ]
    if wrong:
        raise problems.invalid(wrong[0].detail, wrong)
    return [
        SweepVariant(variant_index=place, label=labels[preset_id], params=catalog.preset_params(model, preset_id), param_value=None, preset_id=preset_id)
        for place, preset_id in enumerate(preset_ids)
    ]


def shown(field: ParamFieldSpec, value: JsonValue) -> str:
    """A param's value as its control writes it."""
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, int | float) and field.format is not None:
        return _number(value, field.format)
    return next((option.label for option in field.options if option.value == value), str(value))


def _number(value: float, form: ValueFormat) -> str:
    match form.kind:
        case "percent":
            return f"{value:.{form.decimals}%}"
        case "bps":
            return f"{value * 1e4:,.{form.decimals}f} bp"
        case "currency":
            return f"${value:,.0f}"
        case "years":
            return f"{value:,.{form.decimals}f} yrs"
        case _:
            return f"{value:,.{form.decimals}f}"
