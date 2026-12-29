"""Construct sweep variants and compute the model-defined frontier."""

import json
from collections.abc import Mapping, Sequence

import pandas as pd
from fi_core.views import ParamFieldSpec, ValueFormat
from pydantic import JsonValue, ValidationError

from trellis_worker.registry import RegisteredModel
from trellis_worker.results import catalog, problems, rollups
from trellis_worker.results.problems import FieldProblem, pointer
from trellis_worker.results.schemas import SweepPoint, SweepVariant


def grid_variants(model: RegisteredModel, base: Mapping[str, JsonValue], name: str, values: Sequence[JsonValue]) -> list[SweepVariant]:
    """A variant for each value of one param. Its label is the value alone: the param is the sweep's, and the same for all."""
    field = model.spec.param_fields().get(name)
    if field is None:
        raise problems.invalid(f"{model.model_id} has no param {name!r}.", [FieldProblem(detail="No such param.", pointer=pointer("param_name"))])
    presets = [(preset.id, model.params(preset.id).model_dump(mode="json")) for preset in model.spec.presets]
    variants: list[SweepVariant] = []
    wrong: list[FieldProblem] = []
    for place, value in enumerate(values):
        try:
            candidate = catalog.overlaid(base, {name: value})
            params = model.trellis.params.model_validate_json(json.dumps(candidate, allow_nan=False)).model_dump(mode="json")
        except ValidationError as error:
            wrong += [FieldProblem(detail=found["msg"], pointer=pointer("values", place)) for found in error.errors(include_input=False)]
            continue
        if any(variant.params == params for variant in variants):
            wrong.append(FieldProblem(detail="This value is given twice.", pointer=pointer("values", place)))
            continue
        variants.append(
            SweepVariant(
                variant_index=place, label=shown(field, value), params=params, param_value=value, preset_id=next((key for key, preset in presets if params == preset), None)
            )
        )
    if wrong:
        raise problems.invalid(f"{field.label}: {wrong[0].detail}", wrong)
    return variants


def preset_variants(model: RegisteredModel, preset_ids: Sequence[str]) -> list[SweepVariant]:
    labels = {preset.id: preset.label for preset in model.spec.presets}
    wrong = [
        FieldProblem(detail=f"{model.model_id} has no preset {preset_id!r}." if preset_id not in labels else "This preset is given twice.", pointer=pointer("preset_ids", place))
        for place, preset_id in enumerate(preset_ids)
        if preset_id not in labels or preset_id in preset_ids[:place]
    ]
    if wrong:
        raise problems.invalid(wrong[0].detail, wrong)
    return [
        SweepVariant(variant_index=place, label=labels[preset_id], params=model.params(preset_id).model_dump(mode="json"), param_value=None, preset_id=preset_id)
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


def sweep_points(model: RegisteredModel, swept: pd.DataFrame, variants: list[SweepVariant]) -> list[SweepPoint]:
    """Apply the model's declared axes and frontier to the variants in input order."""
    spec = model.spec.sweep
    count = len(variants)
    # Trellis returns the variants in the order given, each with every portfolio
    size, left = divmod(len(swept), count)
    if left:
        msg = f"the sweep returned {len(swept)} rows for {count} variants"
        raise RuntimeError(msg)
    blocks = [swept.iloc[place * size : (place + 1) * size] for place in range(count)]
    accepted = [block[block["accepted"].astype(bool)] for block in blocks]
    faults = [sum(rollups.is_fault(str(reasons)) for reasons in block.loc[~block["accepted"].astype(bool), "reasons"]) for block in blocks]
    axes = [(rollups.along(kept, spec.x), rollups.along(kept, spec.y)) for kept in accepted]
    best = rollups.efficient([None if x is None or y is None else (x, y) for x, y in axes], spec.frontier)
    return [
        SweepPoint(
            **variant.model_dump(),
            promoted_run_id=None,
            x_value=x,
            y_value=y,
            table_values={axis.metric: rollups.along(kept, axis) for axis in spec.table_metrics},
            accepted_count=len(kept),
            rejected_count=len(block) - len(kept) - faulty,
            fault_count=faulty,
            seconds=float(block["seconds"].sum()),
            is_frontier=on_frontier,
        )
        for variant, block, kept, faulty, (x, y), on_frontier in zip(variants, blocks, accepted, faults, axes, best, strict=True)
    ]
