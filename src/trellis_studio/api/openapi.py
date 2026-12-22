"""Write the API's OpenAPI document, from which a client's types are made. It needs no server and no state.

uv run python -m trellis_studio.api.openapi openapi.json
uv run python -m trellis_studio.api.openapi --without-prefix openapi.json    # for a client that adds /api itself"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from trellis_studio.api.app import app

PREFIX = "/api"


def document(*, prefix: bool = True) -> dict[str, Any]:
    """The document, its paths as they are served or, without `prefix`, as a client whose base URL is `/api` asks."""
    found = app.openapi()
    return found if prefix else found | {"paths": {path.removeprefix(PREFIX): operations for path, operations in found["paths"].items()}}


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m trellis_studio.api.openapi", description="Write the API's OpenAPI document.")
    parser.add_argument("path", nargs="?", type=Path, help="the file to write (default: standard output)")
    parser.add_argument("--without-prefix", action="store_true", help=f"leave {PREFIX} off every path")
    options = parser.parse_args(arguments)
    text = json.dumps(document(prefix=not options.without_prefix), indent=2) + "\n"
    if options.path is None:
        sys.stdout.write(text)
    else:
        options.path.write_text(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
