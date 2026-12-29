"""Compute the model-defined sweep frontier from the solved variants."""

import pandas as pd

from trellis_worker.registry import StudioModel
from trellis_worker.results import rollups
from trellis_worker.results.records import SolvedPoint


def sweep_points(model: StudioModel, swept: pd.DataFrame, count: int) -> list[SolvedPoint]:
    """Apply the model's declared axes and frontier once for either execution backend."""
    spec = model.spec.sweep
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
        SolvedPoint(
            x_value=x,
            y_value=y,
            table_values={axis.metric: rollups.along(kept, axis) for axis in spec.table_metrics},
            accepted_count=len(kept),
            rejected_count=len(block) - len(kept) - faulty,
            fault_count=faulty,
            seconds=float(block["seconds"].sum()),
            is_frontier=on_frontier,
        )
        for block, kept, faulty, (x, y), on_frontier in zip(blocks, accepted, faults, axes, best, strict=True)
    ]
