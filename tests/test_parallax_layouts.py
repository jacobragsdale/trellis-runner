"""Every layout a model writes is one Parallax reads, by Parallax's own check. It needs Node and the sibling checkout, so
it is skipped where either is missing; `layout.py` holds the same rules for everywhere else."""

import json
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from helpers import MODELS, spec_of

# PORT: point this at the installed @basis/ui package once it is on the internal registry.
LAYOUT_TS = Path(__file__).resolve().parents[2] / "basis-ui" / "packages" / "parallax" / "src" / "layout" / "layout.ts"
NODE = shutil.which("node")
SCRIPT = """
const { checkLayout } = await import(process.argv[1]);
let text = "";
for await (const part of process.stdin) text += part;
const found = JSON.parse(text).map(([where, layout]) => [where, checkLayout(layout)]);
console.log(JSON.stringify(found.filter(([, check]) => !check.ok).map(([where, check]) => `${where}: ${check.error}`)));
"""


def layouts(value: object, where: str) -> Iterator[tuple[str, object]]:
    """Every layout in a spec's JSON, with the path to it."""
    if isinstance(value, dict):
        for name, part in value.items():
            if name in {"layout", "before_after_layout"} and part is not None:
                yield f"{where}.{name}", part
            else:
                yield from layouts(part, f"{where}.{name}")
    elif isinstance(value, list):
        for place, part in enumerate(value):
            yield from layouts(part, f"{where}[{place}]")


@pytest.mark.skipif(NODE is None or not LAYOUT_TS.is_file(), reason="needs node and the basis-ui checkout")
def test_parallax_accepts_every_layout() -> None:
    found = [one for model_id in MODELS for one in layouts(spec_of(model_id).model_dump(mode="json"), model_id)]
    assert len(found) > 100
    done = subprocess.run([str(NODE), "--input-type=module", "-e", SCRIPT, "--", LAYOUT_TS.as_uri()], input=json.dumps(found), check=True, capture_output=True, text=True)
    assert json.loads(done.stdout) == []
