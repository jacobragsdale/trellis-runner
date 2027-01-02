"""The arithmetic under the API: rolling metrics up, telling faults apart, grouping reasons and finding a frontier."""

import json
import math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest
from pydantic import JsonValue

from trellis_worker.results.arrow_ipc import BATCH_ROWS, FIRST_ROWS, read_arrow, write_arrow
from trellis_worker.results.catalog import overlaid
from trellis_worker.results.records import status_of
from trellis_worker.results.rollups import efficient, is_fault, plain, plains, rejection_reasons, rolled

METRICS = pd.DataFrame({"yield": [0.04, 0.06, np.nan], "size": [1.0, 3.0, 100.0], "nothing": [0.0, 0.0, 0.0]})


@pytest.mark.parametrize(("rollup", "expected"), [("sum", 0.1), ("mean", 0.05), ("min", 0.04), ("max", 0.06), ("weighted_mean", 0.055)])
def test_a_metric_rolls_up_over_those_that_report_it(rollup: str, expected: float) -> None:
    assert rolled(METRICS, "yield", rollup, "size") == pytest.approx(expected)  # ty: ignore[invalid-argument-type]


def test_nothing_to_roll_up_is_none_and_not_zero() -> None:
    assert rolled(METRICS, "yield", "weighted_mean", "nothing") is None
    assert rolled(METRICS.iloc[:0], "yield", "sum", None) is None
    assert rolled(METRICS, "missing", "sum", None) is None
    assert rolled(METRICS.iloc[2:], "yield", "mean", None) is None


@pytest.mark.parametrize(
    "values",
    [
        [1, 2],
        [True, False],
        [0.5, -0.0],
        [0.5, float("nan")],
        [float("inf"), 1.0],
        ["a", None],
        ["a", 1],
        [date(2026, 1, 2), None],
        pd.Categorical(["a", "b"]),
        [pd.Timestamp("2026-01-02"), pd.NaT],
        [],
    ],
    ids=str,
)
def test_a_column_is_written_as_each_of_its_cells_is(values: list[object]) -> None:
    column = pd.Series(values)
    found = plains(column)
    assert found == [plain(value) for value in column.tolist()]
    json.dumps(found, allow_nan=False)


def test_a_frontier_is_the_points_nothing_beats() -> None:
    points = [(1.0, 1.0), (2.0, 3.0), (2.0, 2.0), (3.0, 3.0), (4.0, 5.0), None]
    assert efficient(points, "min_x_max_y") == [True, True, False, False, True, False]
    assert efficient(points, "min_x_min_y") == [True, False, False, False, False, False]
    assert efficient(points, "max_x_max_y") == [False, False, False, False, True, False]
    assert efficient(points, "max_x_min_y") == [True, False, True, True, True, False]
    assert efficient([(1.0, 1.0), (1.0, 1.0)], "min_x_max_y") == [True, True], "equal points both stand"


def test_only_the_model_s_own_error_is_a_fault() -> None:
    assert is_fault("KeyError: 'score', at models/income/model.py:84 in solve")
    assert is_fault("StopIteration, at models/income/model.py:84 in solve")
    assert is_fault(["Turnover is 12%, over 10%", "ValueError: no"])
    assert not is_fault("Turnover is 12.5%, over the 10% limit, at the cap")
    assert not is_fault([])


def test_reasons_that_differ_only_in_their_numbers_are_one() -> None:
    given = ["Yield 3.10% is under 4.00%", "Yield 2.95% is under 4.00%", "Raised $1,250 of $2,000", "KeyError: 'x', at a/b.py:3 in solve"]
    reasons = rejection_reasons(pd.DataFrame({"portfolio_id": ["A", "B", "C", "D"], "reason": given}))
    assert [(reason.reason, reason.count, reason.is_fault) for reason in reasons] == [
        ("KeyError: 'x', at a/b.py:3 in solve", 1, True),
        ("Yield … is under 4.00%", 2, False),
        ("Raised $1,250 of $2,000", 1, False),
    ]
    assert reasons[1].example == given[0]
    assert reasons[1].portfolio_ids == ["A", "B"]


@pytest.mark.parametrize(("counts", "status"), [((3, 0, 0), "Completed"), ((2, 1, 0), "Partial"), ((2, 0, 1), "Partial"), ((0, 3, 0), "Rejected"), ((0, 2, 1), "Failed")])
def test_a_run_s_status_is_what_came_of_its_portfolios(counts: tuple[int, int, int], status: str) -> None:
    assert status_of(*counts) == status


def test_a_cell_is_written_as_json_can_hold_it() -> None:
    cells = [np.float64("nan"), math.inf, pd.NA, pd.NaT, None, np.int64(3), np.bool_(True), pd.Timestamp("2026-10-16"), "x", 0.5]
    assert [plain(cell) for cell in cells] == [None, None, None, None, None, 3, True, "2026-10-16T00:00:00", "x", 0.5]


def test_params_are_changed_by_name_or_path() -> None:
    base: dict[str, JsonValue] = {"a": 1, "group": {"b": 2, "c": 3}}
    assert overlaid(base, {"group.b": 5}) == overlaid(base, {"group": {"b": 5}}) == {"a": 1, "group": {"b": 5, "c": 3}}
    assert overlaid(base, {"d": 1})["d"] == 1
    assert base == {"a": 1, "group": {"b": 2, "c": 3}}


def test_a_long_table_streams_a_small_batch_and_then_large_ones(tmp_path: Path) -> None:
    text = pa.chunked_array([pa.array(["a", "b"] * 40_000).dictionary_encode(), pa.array(["c", "a"] * 40_000).dictionary_encode()])
    table = pa.table({"text": text, "number": pa.array(range(160_000))}).replace_schema_metadata({"basis.format": "{}"})
    path = tmp_path / "large"
    write_arrow(table, path)
    with pa.ipc.open_stream(str(path)) as stream:
        batches = list(stream)
    assert batches[0].num_rows == FIRST_ROWS
    assert max(batch.num_rows for batch in batches) <= BATCH_ROWS
    assert {tuple(batch["text"].dictionary.to_pylist()) for batch in batches} == {("a", "b", "c")}, "a batch has its own dictionary"
    back = pa.Table.from_batches(batches)
    assert back.schema.metadata == {b"basis.format": b"{}"}
    assert back["number"].to_pylist() == list(range(160_000))
    assert back["text"].to_pylist() == table["text"].to_pylist()


def test_an_empty_table_still_streams_its_schema(tmp_path: Path) -> None:
    table = pa.table({"text": pa.array([], type=pa.dictionary(pa.int32(), pa.string())), "number": pa.array([], type=pa.float64())})
    path = tmp_path / "empty"
    write_arrow(table, path)
    back = read_arrow(path)
    assert (back.num_rows, back.schema) == (0, table.schema)
