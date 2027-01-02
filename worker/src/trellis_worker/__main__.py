"""Release exporter and batch entry point for Trellis models. Run once per Job."""
# ruff: noqa: E402 -- the collector is off before the first import

import gc

gc.disable()  # what an import makes lasts as long as the process, and looking through it for garbage takes a tenth of a Job

import argparse
import json
import logging
import os
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime
from itertools import batched
from pathlib import Path
from typing import Any, cast

import trellis
from fi_core.views import validate_view_spec
from pydantic import JsonValue, ValidationError

from trellis_worker import registry
from trellis_worker.registry import RegisteredModel
from trellis_worker.results import blotter, catalog, diffing, inspecting, orders, problems, records, releasing, sweeps
from trellis_worker.results.arrow_ipc import read_arrow, write_arrow
from trellis_worker.results.schemas import ModelDetail, RunSummary

STDERR = sys.stderr


def dump(path: Path, data: object) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, allow_nan=False, separators=(",", ":")))
    temporary.replace(path)


def release(path: Path, version: str, image: str) -> None:
    """Export the release and a dated listing from the synthetic pilot."""
    models = {}
    for key, model in registry.discover().items():
        book = catalog.read_book(model)
        detail = ModelDetail(
            summary=model.summary,
            view_spec=model.spec,
            trellis_schema=cast("dict[str, JsonValue]", cast("object", registry.describe(key))),
            presets=list(model.spec.presets),
            as_of_date=book.as_of_date,
            portfolio_count=len(book.portfolios),
            sample_portfolios=list(book.portfolios[:20]),
        )
        policy = releasing.policy_of(model)
        models[key] = {
            "detail": detail.model_dump(mode="json"),
            "portfolios": [one.model_dump(mode="json") for one in book.portfolios],
            "days": list(model.days),
            "release_checks": None if policy is None else policy.model_dump(mode="json"),
        }
    dump(path, {"contract": 1, "version": version, "trellis_version": trellis.__version__, "image": image, "models": models})


def report(run_id: int, output: Path, model: RegisteredModel, snapshot_id: str, params: dict[str, Any]) -> dict[str, Any]:
    path = output / "snapshots" / snapshot_id
    run = trellis.open_run(path, env_file=None)
    tables = registry.extract_analysis_datasets(model.model_id, run)
    validate_view_spec(model.module, model.spec, tables)
    analysis = output / "analysis"
    analysis.mkdir()
    for name, table in tables.items():
        if not name.isascii() or not name.replace("_", "").replace("-", "").isalnum():
            msg = "Invalid analysis dataset name"
            raise ValueError(msg)
        write_arrow(table, analysis / name)
    rows = blotter.proposal_rows(tables[model.spec.blotter.dataset])
    portfolios = inspecting.portfolio_results(model, run, rows)
    dump(output / "portfolios.json", [one.model_dump(mode="json") for one in portfolios])
    dump(output / "snapshot.json", inspecting.snapshot_file(run).model_dump(mode="json"))
    encode = json.JSONEncoder(allow_nan=False, separators=(",", ":")).encode  # in C, where `json.dump` to a stream is not
    with (output / "proposals.json").open("w") as stream:
        stream.write("[")
        for index, block in enumerate(batched(blotter.proposals(model, tables, rows), blotter.BLOCK, strict=False)):
            stream.write(("," if index else "") + encode(block)[1:-1])
        stream.write("]")
    if model.trellis.uses_state:
        dump(output / "states.json", inspecting.states_before(model, run, run_id, path))
    return records.report(model, params, run, tables, portfolios).model_dump(mode="json")


class Events:
    """Keep a cursor-readable, bounded file even if the solver dies before writing its outcome."""

    def __init__(self, output: Path, run_id: int, attempt: str) -> None:
        self.count = 0
        self.stream = (output / "events.ndjson").open("ab", buffering=0)  # a line is on disk once written
        self.context = {"run_id": run_id, "attempt": attempt}

    @property
    def full(self) -> bool:
        return self.count >= 500

    def write(self, event: str, **fields: object) -> None:
        if self.full and event != "finished":
            return
        self.count += 1
        line = json.dumps({**self.context, "time": datetime.now(UTC).isoformat(), "event": event, **fields})
        STDERR.write(line + "\n")
        self.stream.write(f"{line}\n".encode())


class ModelLogs:
    """Forward structured operational fields. Keep raw data and traceback text out of the API."""

    def __init__(self, events: Events) -> None:
        self.events = events

    def write(self, text: str) -> int:
        STDERR.write(text)
        if self.events.full:
            return len(text)
        try:
            entry = json.loads(text)
        except ValueError:
            return len(text)
        if isinstance(entry, dict):
            self.events.write("log", **{key: str(entry[key])[:240] for key in ("message", "level", "ms", "rows", "dataset", "accepted", "rejected") if key in entry})
        return len(text)

    def flush(self) -> None:
        STDERR.flush()


def failure(code: str, message: str, fields: list[dict[str, Any]]) -> dict[str, Any]:
    return {"status": "Failed", "error": {"code": code, "message": message, "fields": fields, "retryable": False}}


def settle(model: RegisteredModel, defaults: dict[str, Any], changes: dict[str, Any]) -> trellis.Params | dict[str, Any]:
    """The params the model accepts, or the failure that names each field it does not."""
    try:
        raw = catalog.overlaid(defaults, changes)
        return model.trellis.params.model_validate_json(json.dumps(raw, allow_nan=False))
    except ValidationError as exc:
        fields = [{"path": list(err["loc"]), "message": err["msg"][:256]} for err in exc.errors(include_input=False, include_url=False)[:32]]
        return failure("invalid_params", "Correct the highlighted parameters.", fields)


def execute(output: Path, request: dict[str, Any], events: Events) -> dict[str, Any]:
    spec = request["request"]
    model = registry.find(spec["model_id"])
    base = Path(os.environ.get("BASE_DIR", "/base"))
    events.write("validating", model=model.model_id)
    original = json.loads((base / "outcome.json").read_bytes()) if spec.get("replay_from_run_id") else None
    preset = spec.get("preset_id")
    try:
        if preset is not None:
            defaults = model.params(preset).model_dump(mode="json")
        elif original is not None:
            defaults = original["summary"]["params"]
        else:
            # A nested group may override its field defaults. Preserve siblings of dotted overrides.
            defaults = model.trellis.params.model_validate_json("{}").model_dump(mode="json")
    except LookupError:
        return failure("invalid_params", "Unknown preset.", [{"path": ["preset_id"], "message": "Unknown preset."}])
    params = settle(model, defaults, spec.get("params") or {})
    if isinstance(params, dict):
        return params
    events.write("solving")
    os.environ["FI_LOG_FORMAT"] = "json"
    with redirect_stdout(sys.stderr), redirect_stderr(ModelLogs(events)):
        if original is not None:
            run = trellis.replay(model.trellis, str(base / "snapshots" / original["snapshot_id"]), params=params, snapshots=output / "snapshots", workers=1, env_file=None)
        else:
            # PORT: replace the synthetic days with the configured environment's datasets.
            layers = model.days.get(str(spec.get("as_of_date")), (model.fixture,))
            run = trellis.run(
                model.trellis,
                params=params,
                data=[str(folder) for folder in layers],
                as_of=spec.get("as_of_date"),
                portfolios=spec.get("portfolios"),
                snapshots=output / "snapshots",
                labels={"request_id": str(request["id"])},
                workers=1,
                env_file=None,
            )
    if run.run_id is None:
        msg = "Run has no snapshot"
        raise RuntimeError(msg)
    events.write("preparing_views", snapshot_id=run.run_id)
    return report(request["id"], output, model, run.run_id, params.model_dump(mode="json"))


def sweep(request: dict[str, Any], events: Events) -> dict[str, Any]:
    """Solve the entire bounded sweep on one saved input, including group and sequential constraints."""
    spec = request["request"]
    model = registry.find(request["model_id"])
    base = Path(os.environ.get("BASE_DIR", "/base"))
    original = json.loads((base / "outcome.json").read_bytes())
    events.write("validating", model=model.model_id)
    try:
        if spec["mode"] == "grid":
            name = spec["param_name"]
            variants = sweeps.grid_variants(model, original["summary"]["params"], name, spec["values"])
            label = model.spec.param_fields()[name].label
        else:
            variants = sweeps.preset_variants(model, spec["preset_ids"])
            label = None
    except problems.RefusedError as exc:
        return failure("invalid_params", exc.problem.detail, [{"path": [err.pointer or ""], "message": err.detail} for err in exc.problem.errors])
    except ValidationError:
        return failure("invalid_params", "Invalid sweep parameters.", [])
    events.write("solving", variants=len(variants))
    os.environ["FI_LOG_FORMAT"] = "json"
    with redirect_stdout(sys.stderr), redirect_stderr(ModelLogs(events)):
        data = trellis.sweep(model.trellis, str(base / "snapshots" / original["snapshot_id"]), params=[v.params for v in variants], workers=1, env_file=None)
    answers = sweeps.sweep_points(model, data, variants)
    return {
        "status": "Completed",
        "details": {"param_label": label, "variants": [v.model_dump(mode="json") for v in variants], "points": [p.model_dump(mode="json") for p in answers]},
    }


def action(output: Path, request: dict[str, Any], events: Events) -> dict[str, Any]:
    """Explicit comparison or paper order on read-only saved inputs."""
    context = request["context"]
    model = registry.find(request["model_id"])
    events.write("validating", model=model.model_id)
    base = Path(os.environ.get("BASE_DIR", "/base"))
    if request["operation"] == "comparison":
        events.write("comparing")
        other = Path(os.environ.get("COMPARE_DIR", "/compare"))
        left, right = (diffing.Side(RunSummary.model_validate(context[key]), root, context[key]["snapshot_id"]) for key, root in (("base", base), ("compare", other)))
        report = diffing.compare_runs(model, left, right, output / "analysis")
        dump(output / "comparison.json", report.model_dump(mode="json"))
    else:
        events.write("checking_tickets")
        rows = blotter.proposal_rows(read_arrow(base / "analysis" / model.spec.blotter.dataset))
        taken = {(a, b) for a, b in context["occupied"]}
        tickets = orders.decide(model, rows, request["request"], taken, filtered=context["filtered"])
        dump(output / "batch.json", tickets)
    return {"status": "Completed"}


def saved_runs(context: dict[str, Any]) -> list[tuple[dict[str, Any], Path]]:
    """Each saved run the Job was given, with the read-only folder that holds it."""
    folders = json.loads(os.environ["BASES"])
    return [(base, Path(folders[str(base["run_id"])]) / "snapshots" / base["snapshot_id"]) for base in context["bases"]]


def release_check(output: Path, request: dict[str, Any], events: Events) -> dict[str, Any]:
    """Solve each saved run again with this image's model, and hold every result against what was saved."""
    model = registry.find(request["model_id"])
    policy = releasing.Policy.model_validate(request["context"]["policy"])
    events.write("validating", model=model.model_id)
    os.environ["FI_LOG_FORMAT"] = "json"
    days: list[releasing.Day] = []
    found: list[tuple[releasing.Item, releasing.Difference | None]] = []
    (output / "differences").mkdir()
    for base, snapshot in saved_runs(request["context"]):
        events.write("solving", run_id_checked=base["run_id"], as_of_date=base["as_of_date"])
        saved = trellis.open_run(snapshot, env_file=None)
        portfolios = [str(one) for one in saved.portfolios["portfolio_id"]]
        day = releasing.Day(run_id=base["run_id"], as_of_date=base["as_of_date"], portfolio_count=len(portfolios), matched_count=0)
        try:
            with redirect_stdout(sys.stderr), redirect_stderr(ModelLogs(events)):
                run = trellis.replay(model.trellis, str(snapshot), snapshots=output / "snapshots", workers=1, env_file=None)
            differences = releasing.compare(model, snapshot, output / "snapshots" / str(run.run_id), policy.tolerance)
        except Exception:  # one day the candidate cannot solve must not hide the others
            logging.getLogger(__name__).exception("The candidate could not replay a saved run")
            day.error = "The candidate could not solve this saved run. The Job log has the cause."
            found += [
                (releasing.Item(run_id=day.run_id, portfolio_id=one, outcome="failed", before_status=None, after_status=None, headline=day.error), None) for one in portfolios
            ]
        else:
            day.matched_count = len(portfolios) - sum(one.before.status is not None for one in differences.values())
            dump(output / "differences" / f"{day.run_id}.json", {key: one.model_dump(mode="json") for key, one in differences.items()})
            found += [(releasing.item(day.run_id, one), one) for one in differences.values()]
        days.append(day)
    events.write("comparing", differing=len(found))
    moves = releasing.largest_moves(policy, [one for _, one in found if one is not None])
    checks = releasing.evaluate(policy, days, found, moves=moves)
    dump(output / "release.json", releasing.Report(days=days, items=[item for item, _ in found], checks=checks).model_dump(mode="json"))
    return {"status": "Completed"}


def release_trial(output: Path, request: dict[str, Any], events: Events) -> dict[str, Any]:
    """Solve one portfolio of a saved run on this image's model, with the params a reviewer changed."""
    spec, context = request["request"], request["context"]
    model = registry.find(request["model_id"])
    policy = releasing.Policy.model_validate(context["policy"])
    events.write("validating", model=model.model_id)
    [(base, snapshot)] = saved_runs(context)
    params = settle(model, base["params"], spec.get("params") or {})
    if isinstance(params, dict):
        return params
    events.write("solving")
    os.environ["FI_LOG_FORMAT"] = "json"
    portfolio = spec["portfolio_id"]
    # The saved inputs stay out of the output: a reviewer reads only the comparison.
    with tempfile.TemporaryDirectory() as folder:
        with redirect_stdout(sys.stderr), redirect_stderr(ModelLogs(events)):
            run = trellis.run(
                model.trellis, params=params, data=[str(snapshot)], as_of=base["as_of_date"], portfolios=[portfolio], snapshots=Path(folder), workers=1, env_file=None
            )
        difference = releasing.compare(model, snapshot, Path(folder) / str(run.run_id), policy.tolerance, portfolios=[portfolio])[portfolio]
    diffs = diffing.param_diffs(model, base["params"], params.model_dump(mode="json"))
    dump(output / "trial.json", releasing.Trial(param_diffs=diffs, difference=difference).model_dump(mode="json"))
    return {"status": "Completed"}


OPERATIONS = ("run", "sweep", "comparison", "paper", "release_check", "release_trial")


def job() -> None:
    root = Path(os.environ["JOB_DIR"]).resolve()
    output = root / os.environ["POD_UID"]
    output.mkdir()
    request = json.loads((root / "request.json").read_bytes())
    events = Events(output, request["id"], request["attempt"])
    if request["contract"] != 1 or request.get("operation", "run") not in OPERATIONS:
        msg = "Unsupported runner request"
        raise ValueError(msg)
    try:
        match request.get("operation"):
            case "comparison" | "paper":
                result = action(output, request, events)
            case "sweep":
                result = sweep(request, events)
            case "release_check":
                result = release_check(output, request, events)
            case "release_trial":
                result = release_trial(output, request, events)
            case _:
                result = execute(output, request, events)
    except problems.RefusedError as exc:
        problem = exc.problem
        result = failure(problem.type, problem.detail, [{"path": [e.pointer or ""], "message": e.detail} for e in problem.errors])
        dump(output / "refusal.json", problem.model_dump(mode="json"))
    except ValidationError as exc:
        result = failure("invalid_params", "Invalid request.", [{"path": list(e["loc"]), "message": e["msg"]} for e in exc.errors(include_input=False)[:32]])
    except Exception:
        logging.getLogger(__name__).exception("Model Job failed")
        result = failure("model_error", "The model could not complete. Check the Job logs.", [])
    events.write("finished", status=result["status"], code=result.get("error", {}).get("code"))
    files = {p.relative_to(output).as_posix(): p.stat().st_size for p in output.rglob("*") if p.is_file() and p.name != "events.ndjson"}
    dump(output / "outcome.json", {**result, "contract": 1, "id": request["id"], "release": request["release"], "attempt": request["attempt"], "files": files})


def main() -> None:
    gc.freeze()  # nor is it looked through again, by any later collection or at exit
    gc.enable()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path)
    parser.add_argument("--version", default="runner-v1")
    parser.add_argument("--image", default="trellis-model:demo")
    args = parser.parse_args()
    if args.export is None:
        job()
    else:
        release(args.export, args.version, args.image)


if __name__ == "__main__":
    main()
