"""Two runs of one model, compared."""

from http import HTTPStatus
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from trellis_studio.api import catalog, diffing
from trellis_studio.api.arrow_ipc import ARROW_ANSWER, ArrowResponse
from trellis_studio.api.diffing import DiffKind, Side
from trellis_studio.api.problems import answers
from trellis_studio.api.schemas import RecordId, RunDiff
from trellis_studio.api.studio import CurrentStudio, Limit, Offset, Search, Studio
from trellis_studio.registry import StudioModel

type Kept = Literal["all", "changed", "added", "removed", "modified", "unchanged"]

router = APIRouter(prefix="/diffs", tags=["diffs"])
UNREADY = answers(HTTPStatus.NOT_FOUND, HTTPStatus.CONFLICT)
BaseRun = Annotated[RecordId, Query(description="The run to compare from.")]
CompareRun = Annotated[RecordId, Query(description="The run to compare with it, of the same model.")]


def _sides(studio: Studio, base_run_id: int, compare_run_id: int) -> tuple[StudioModel, Side, Side]:
    base, compare = (studio.solved(run_id) for run_id in (base_run_id, compare_run_id))
    model = catalog.find(diffing.same_model(base.detail, compare.detail))
    return model, Side(base.detail, base.snapshot_id), Side(compare.detail, compare.snapshot_id)


@router.get("", responses=UNREADY)
def get_diff(
    base_run_id: BaseRun, compare_run_id: CompareRun, studio: CurrentStudio, *, change_type: Kept = "all", search: Search = None, limit: Limit = 100, offset: Offset = 0
) -> RunDiff:
    """What two runs were asked differently and what came of it. The filters and the page are of `trade_diffs` alone, whose
    changes come first, largest first."""
    model, base, compare = _sides(studio, base_run_id, compare_run_id)
    found = studio.diffs.between(model, base, compare)
    return diffing.run_diff(model, base, compare, found, diffing.trade_page(found.trades, change_type=change_type, search=search, limit=limit, offset=offset))


@router.get("/analysis", responses=UNREADY | ARROW_ANSWER, response_class=ArrowResponse)
def get_diff_analysis(base_run_id: BaseRun, compare_run_id: CompareRun, kind: DiffKind, studio: CurrentStudio) -> ArrowResponse:
    """The breakdown, or every trade of either run, whole, as an Arrow IPC stream."""
    return ArrowResponse(studio.diffs.stream(*_sides(studio, base_run_id, compare_run_id), kind))
