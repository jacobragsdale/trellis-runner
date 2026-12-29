"""Release exporter and batch entry point for Studio models. Run once per Job."""

import argparse
import json
import logging
import os
import sys
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pyarrow as pa
import trellis
from fi_core.views import validate_view_spec
from pydantic import JsonValue, ValidationError

from trellis_worker import registry
from trellis_worker.registry import StudioModel
from trellis_worker.results import blotter, catalog, diffing, inspecting, launch, orders, problems, records, sweeps
from trellis_worker.results.arrow_ipc import write_arrow
from trellis_worker.results.schemas import ModelDetail, RunSummary, SweepPoint
from trellis_worker.results.snapshots import Snapshots

STDERR = sys.stderr


def dump(path: Path, data: object) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, allow_nan=False, separators=(",", ":")))
    temporary.replace(path)


def release(path: Path, version: str, image: str) -> None:
    """Export the release and a dated listing from the synthetic pilot."""
    books = catalog.Books()
    models = {}
    for key, model in registry.discover().items():
        book = books.of(model)
        detail = ModelDetail(
            summary=model.summary,
            view_spec=model.spec,
            trellis_schema=cast("dict[str, JsonValue]", cast("object", registry.describe(key))),
            presets=list(model.spec.presets),
            as_of_date=book.as_of_date,
            portfolio_count=len(book.portfolios),
            sample_portfolios=list(book.portfolios[:20]),
        )
        models[key] = {"detail": detail.model_dump(mode="json"), "portfolios": [one.model_dump(mode="json") for one in book.portfolios]}
    dump(path, {"contract": 1, "version": version, "trellis_version": trellis.__version__, "image": image, "models": models})


def report(run_id: int, output: Path, model: StudioModel, snapshot_id: str, params: dict[str, Any]) -> dict[str, Any]:
    snapshots = Snapshots(output / "snapshots")
    measured = records.measured(model, params, snapshots, snapshot_id)
    tables = snapshots.tables(model, snapshot_id)
    validate_view_spec(model.module, model.spec, tables)
    analysis = output / "analysis"
    analysis.mkdir()
    for name, table in tables.items():
        if not name.isascii() or not name.replace("_", "").replace("-", "").isalnum():
            msg = "Invalid analysis dataset name"
            raise ValueError(msg)
        with pa.OSFile(str(analysis / name), "wb") as stream:
            write_arrow(table, stream)
    run = snapshots.open(snapshot_id)
    portfolios = inspecting.portfolio_results(model, run, tables[model.spec.blotter.dataset].to_pandas())
    dump(output / "portfolios.json", [one.model_dump(mode="json") for one in portfolios])
    dump(output / "snapshot.json", inspecting.snapshot_file(run).model_dump(mode="json"))
    book = blotter.Blotters(snapshots).of(model, snapshot_id)
    rows = book.matching(blotter.ProposalFilter(), {})
    # Write in blocks and retain the model's search text and signed totals.
    with (output / "proposals.json").open("w") as stream:
        stream.write("[")
        for start in range(0, len(rows), 512):
            page = book.page(rows, limit=512, offset=start)
            for index, proposal in enumerate(page.items, start):
                row = proposal.model_dump(mode="json")
                row["_search"] = rows["__search"].iloc[index]
                row["_net"] = proposal.net_money_usd * (1 if proposal.side == "Sell" else -1)
                row["_buy"] = proposal.face_usd if proposal.side == "Buy" else 0
                row["_sell"] = proposal.face_usd if proposal.side == "Sell" else 0
                if index:
                    stream.write(",")
                json.dump(row, stream, allow_nan=False, separators=(",", ":"))
        stream.write("]")
    if model.trellis.uses_state:
        states = {}
        for portfolio in portfolios:
            try:
                state = inspecting.state_before(model, snapshots, run_id, snapshot_id, portfolio.portfolio_id)
            except problems.RefusedError:
                continue
            states[portfolio.portfolio_id] = state.model_dump(mode="json")
        dump(output / "states.json", states)
    return {
        "status": measured.status,
        "snapshot_id": snapshot_id,
        "summary": {
            "params": params,
            "portfolio_count": len(portfolios),
            "accepted_count": measured.accepted,
            "rejected_count": measured.rejected,
            "fault_count": measured.faults,
            "proposal_count": measured.proposals,
            "gross_notional_usd": measured.gross_notional,
            "kpis": [one.model_dump(mode="json") for one in measured.kpis],
        },
        "details": measured.results.model_dump(mode="json"),
    }


class Events:
    """Keep a cursor-readable, bounded file even if the solver dies before writing its outcome."""

    def __init__(self, output: Path, run_id: int, attempt: str) -> None:
        self.count = 0
        self.path = output / "events.ndjson"
        self.context = {"run_id": run_id, "attempt": attempt}

    def write(self, event: str, **fields: object) -> None:

        if self.count >= 500 and event != "finished":
            return
        self.count += 1
        line = json.dumps({**self.context, "time": datetime.now(UTC).isoformat(), "event": event, **fields})
        STDERR.write(line + "\n")
        with self.path.open("a") as stream:
            stream.write(line + "\n")


class ModelLogs:
    """Forward structured operational fields. Keep raw data and traceback text out of the API."""

    def __init__(self, events: Events) -> None:
        self.events = events

    def write(self, text: str) -> int:
        STDERR.write(text)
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


def execute(output: Path, request: dict[str, Any], events: Events) -> dict[str, Any]:
    spec = request["request"]
    model = registry.find(spec["model_id"])
    base = Path(os.environ.get("BASE_DIR", "/base"))
    replay = spec.get("replay_from_run_id")
    events.write("validating", model=model.model_id)
    if spec.get("preset_id") and not any(p.id == spec["preset_id"] for p in model.spec.presets):
        return failure("invalid_params", "Unknown preset.", [{"path": ["preset_id"], "message": "Unknown preset."}])
    try:
        if replay and not spec.get("preset_id"):
            defaults = json.loads((base / "outcome.json").read_bytes())["summary"]["params"]
        else:
            defaults = catalog.preset_params(model, spec.get("preset_id"))
        raw = catalog.overlaid(defaults, spec.get("params") or {})
        params = model.trellis.params.model_validate_json(json.dumps(raw, allow_nan=False))
    except ValidationError as exc:
        fields = [{"path": list(err["loc"]), "message": err["msg"][:256]} for err in exc.errors(include_input=False, include_url=False)[:32]]
        return failure("invalid_params", "Correct the highlighted parameters.", fields)
    except catalog.ParamsError:
        return failure("invalid_params", "Unknown preset.", [{"path": ["preset_id"], "message": "Unknown preset."}])
    events.write("solving")
    os.environ["FI_LOG_FORMAT"] = "json"
    with redirect_stdout(sys.stderr), redirect_stderr(ModelLogs(events)):
        if replay:
            original = json.loads((base / "outcome.json").read_bytes())["snapshot_id"]
            run = trellis.replay(model.trellis, str(base / "snapshots" / original), params=params, snapshots=output / "snapshots", workers=1, env_file=None)
        else:
            # PORT: replace the synthetic fixture with the configured environment's datasets.
            run = trellis.run(
                model.trellis,
                params=params,
                data=model.fixture,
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
            variants = launch.grid_variants(model, original["summary"]["params"], name, spec["values"])
            label = model.spec.param_fields()[name].label
        else:
            variants = launch.preset_variants(model, spec["preset_ids"])
            label = None
        for variant in variants:
            model.trellis.params.model_validate_json(json.dumps(variant.params, allow_nan=False))
    except problems.RefusedError as exc:
        return failure("invalid_params", exc.problem.detail, [{"path": [err.pointer or ""], "message": err.detail} for err in exc.problem.errors])
    except ValidationError:
        return failure("invalid_params", "Invalid sweep parameters.", [])
    events.write("solving", variants=len(variants))
    os.environ["FI_LOG_FORMAT"] = "json"
    with redirect_stdout(sys.stderr), redirect_stderr(ModelLogs(events)):
        data = trellis.sweep(model.trellis, str(base / "snapshots" / original["snapshot_id"]), params=[v.params for v in variants], workers=1, env_file=None)
    points = sweeps.sweep_points(model, data, len(variants))
    answers = [SweepPoint(**v.model_dump(), **point.model_dump(), promoted_run_id=None) for v, point in zip(variants, points, strict=True)]
    return {
        "status": "Completed",
        "details": {"param_label": label, "variants": [v.model_dump(mode="json") for v in variants], "points": [p.model_dump(mode="json") for p in answers]},
    }


def action(output: Path, request: dict[str, Any], events: Events) -> dict[str, Any]:
    """Explicit comparison or paper order on read-only saved inputs."""
    context = request["context"]
    model = registry.find(request["model_id"])
    events.write("validating", model=model.model_id)
    base = Path(os.environ.get("BASE_DIR", "/base")) / "snapshots"
    other = Path(os.environ.get("COMPARE_DIR", "/compare")) / "snapshots"
    snapshots = Snapshots(base, other)
    if request["operation"] == "comparison":
        events.write("comparing")
        left, right = (diffing.Side(RunSummary.model_validate(context[key]), context[key]["snapshot_id"]) for key in ("base", "compare"))
        diffs = diffing.Diffs(snapshots)
        found = diffs.between(model, left, right)
        page = diffing.trade_page(found.trades, change_type="all", search=None, limit=len(found.trades.rows), offset=0)
        report = diffing.run_diff(model, left, right, found, page)
        dump(output / "comparison.json", report.model_dump(mode="json"))
        (output / "analysis").mkdir()
        for kind in ("trades", "breakdown"):
            (output / "analysis" / kind).write_bytes(diffs.stream(model, left, right, kind))
    else:
        events.write("checking_tickets")
        book = blotter.Blotters(snapshots).of(model, context["base"]["snapshot_id"])
        taken = {(a, b) for a, b in context["occupied"]}
        tickets = orders.decide(model, book, request["request"], taken, filtered=context["filtered"])
        dump(output / "batch.json", tickets)
    return {"status": "Completed"}


def job() -> None:
    root = Path(os.environ["JOB_DIR"]).resolve()
    output = root / os.environ["POD_UID"]
    output.mkdir()
    request = json.loads((root / "request.json").read_bytes())
    events = Events(output, request["id"], request["attempt"])
    if request["contract"] != 1 or request.get("operation", "run") not in ("run", "sweep", "comparison", "paper"):
        msg = "Unsupported runner request"
        raise ValueError(msg)
    try:
        match request.get("operation"):
            case "comparison" | "paper":
                result = action(output, request, events)
            case "sweep":
                result = sweep(request, events)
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
