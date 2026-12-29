"""A request to run or sweep, checked whole before it is queued: a misspelled param, an unknown portfolio or a parent
without results is refused at once, not after the wait."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from fi_core.views import ParamFieldSpec, ValueFormat
from pydantic import JsonValue

from trellis_studio.api import catalog, problems, records
from trellis_studio.api.catalog import Books, ParamsError
from trellis_studio.api.db import Database
from trellis_studio.api.problems import FieldProblem, pointer
from trellis_studio.api.schemas import GridSweep, PresetSweep, RunRequest, SweepVariant
from trellis_studio.registry import StudioModel


@dataclass(frozen=True)
class Launch:
    """A run ready to queue."""

    model: StudioModel
    params: dict[str, JsonValue]
    """Whole and valid."""
    label: str
    as_of_date: date
    portfolio_count: int
    portfolios: list[str] | None = None
    parent_run_id: int | None = None
    sweep_id: int | None = None
    variant_index: int | None = None

    @property
    def preset_id(self) -> str | None:
        """The preset the params are, if they are one."""
        return catalog.preset_of(self.model, self.params)


@dataclass(frozen=True)
class SweepLaunch:
    """A sweep ready to queue."""

    model: StudioModel
    base_run_id: int
    mode: str
    param_name: str | None
    variants: list[SweepVariant]


def default_launch(model: StudioModel, books: Books, preset_id: str) -> Launch:
    """The model's whole book with one of its presets."""
    book, params = books.of(model), catalog.preset_params(model, preset_id)
    return Launch(model=model, params=params, label=label_of(model, params), as_of_date=book.as_of_date, portfolio_count=len(book.portfolios))


def label_of(model: StudioModel, params: Mapping[str, JsonValue]) -> str:
    preset_id = catalog.preset_of(model, params)
    return next((preset.label for preset in model.spec.presets if preset.id == preset_id), "Custom")


def checked_run(request: RunRequest, books: Books, db: Database) -> Launch:
    model = catalog.find(request.model_id)
    if request.replay_from_run_id is not None:
        return _checked_replay(model, request, request.replay_from_run_id, db)
    params = _params(model, catalog.preset_params(model, request.preset_id), request.params)
    book = books.of(model)
    if request.as_of_date is not None and request.as_of_date != book.as_of_date:
        raise problems.invalid(
            f"{model.model_id}'s data is of {book.as_of_date}, so it cannot run as of {request.as_of_date}. Leave as_of_date out.",
            [FieldProblem(detail=f"The data is of {book.as_of_date}.", pointer=pointer("as_of_date"))],
        )
    chosen = None if request.portfolios is None else list(dict.fromkeys(request.portfolios))
    if chosen is not None:
        known = set(book.ids)
        if unknown := [(place, portfolio) for place, portfolio in enumerate(request.portfolios or []) if portfolio not in known]:
            raise problems.invalid(
                f"{model.model_id} has no {model.spec.portfolio_noun} {unknown[0][1]!r}{f', nor {len(unknown) - 1} more of those given' if len(unknown) > 1 else ''}.",
                [FieldProblem(detail=f"There is no {portfolio}.", pointer=pointer("portfolios", place)) for place, portfolio in unknown[:20]],
            )
    return Launch(
        model=model,
        params=params,
        label=request.label or label_of(model, params),
        as_of_date=book.as_of_date,
        portfolio_count=len(book.portfolios if chosen is None else chosen),
        portfolios=chosen,
    )


def _checked_replay(model: StudioModel, request: RunRequest, parent_id: int, db: Database) -> Launch:
    with db.read() as connection:
        parent = records.run_row(connection, parent_id)
    records.solved(parent)
    code, saved = records.run_code(parent_id), records.run_summary(parent)
    if saved.model_id != model.model_id:
        raise problems.invalid(
            f"{code} is a run of {saved.model_id}, not of {model.model_id}.", [FieldProblem(detail=f"{code} is of {saved.model_id}.", pointer=pointer("replay_from_run_id"))]
        )
    if request.portfolios is not None:
        raise problems.invalid(
            f"A replay solves every portfolio of {code} again. To solve some, start a new run.", [FieldProblem(detail="Leave this out of a replay.", pointer=pointer("portfolios"))]
        )
    if request.as_of_date is not None and request.as_of_date != saved.as_of_date:
        raise problems.invalid(f"A replay keeps the date of {code}, {saved.as_of_date}.", [FieldProblem(detail=f"{code} is of {saved.as_of_date}.", pointer=pointer("as_of_date"))])
    base = saved.params if request.preset_id is None else catalog.preset_params(model, request.preset_id)
    params = _params(model, base, request.params)
    return Launch(
        model=model, params=params, label=request.label or label_of(model, params), as_of_date=saved.as_of_date, portfolio_count=saved.portfolio_count, parent_run_id=parent_id
    )


def _params(model: StudioModel, base: Mapping[str, JsonValue], changes: Mapping[str, JsonValue] | None) -> dict[str, JsonValue]:
    try:
        return catalog.normalized(model, catalog.overlaid(base, changes or {}))
    except ParamsError as error:
        raise problems.invalid(
            f"{error}.", [FieldProblem(detail=found.message, pointer=pointer("params", *(found.field.split(".") if found.field else ()))) for found in error.problems]
        ) from error


# sweeps


def checked_sweep(request: GridSweep | PresetSweep, db: Database) -> SweepLaunch:
    with db.read() as connection:
        base = records.run_row(connection, request.base_run_id)
    records.solved(base)
    saved = records.run_summary(base)
    model = catalog.find(saved.model_id)
    match request:
        case GridSweep():
            variants = grid_variants(model, saved.params, request.param_name, request.values)
        case PresetSweep():
            variants = preset_variants(model, request.preset_ids)
    return SweepLaunch(model=model, base_run_id=saved.id, mode=request.mode, param_name=request.param_name if isinstance(request, GridSweep) else None, variants=variants)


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


def promoted(sweep_id: int, variant_index: int, db: Database) -> Launch:
    """A sweep's point as a full run: the base run solved again with that variant's own params."""
    with db.read() as connection:
        sweep = records.sweep_row(connection, sweep_id)
        base = records.run_row(connection, sweep["base_run_id"])
    if sweep["status"] != "Completed":
        raise problems.conflict(f"Sweep {sweep_id} is {sweep['status'].lower()}: only a completed sweep's points can be promoted.")
    variants = records.variants_of(sweep)
    if not 0 <= variant_index < len(variants):
        raise problems.not_found(f"Sweep {sweep_id} has no point {variant_index}: its points are 0 to {len(variants) - 1}.")
    records.solved(base)
    variant, saved, model = variants[variant_index], records.run_summary(base), catalog.find(sweep["model_id"])
    swept = model.spec.param_fields().get(sweep["param_name"] or "")
    return Launch(
        model=model,
        params=variant.params,
        label=variant.label if swept is None else f"{swept.label} {shown(swept, variant.param_value)}",  # a value alone says nothing in a list of runs
        as_of_date=saved.as_of_date,
        portfolio_count=saved.portfolio_count,
        parent_run_id=saved.id,
        sweep_id=sweep_id,
        variant_index=variant_index,
    )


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
