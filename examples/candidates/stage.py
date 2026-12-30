"""Stage a synthetic version of the example models for the local demo: a copy of the package, with a candidate's patch.

    python3 examples/candidates/stage.py target/live
    python3 examples/candidates/stage.py target/rc1 large-inflows-rc1.patch

It prints `trellis-models@sha256:DIGEST`, a digest of the staged source. The demo has no container image to pin, and this
changes whenever the code does. Put the folder on PYTHONPATH to run it."""

import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parent / "src" / "trellis_examples"


def stage(folder: Path, patch: str | None = None) -> str:
    shutil.copytree(PACKAGE, folder / PACKAGE.name, ignore=shutil.ignore_patterns("__pycache__"))
    if patch is not None:
        subprocess.run(["patch", "--strip=1", "--forward", "--directory", str(folder), "--input", str(HERE / patch)], check=True, stdout=subprocess.DEVNULL)
    digest = hashlib.sha256()
    for file in sorted(one for one in folder.rglob("*") if one.is_file()):
        digest.update(f"{file.relative_to(folder).as_posix()}\0{file.stat().st_size}\0".encode())
        digest.update(file.read_bytes())
    return f"trellis-models@sha256:{digest.hexdigest()}"


if __name__ == "__main__":
    sys.stdout.write(stage(Path(sys.argv[1]), *sys.argv[2:3]) + "\n")
