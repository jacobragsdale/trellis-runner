"""Serve the app: `uv run python -m trellis_studio.api`. It listens on this machine alone unless told otherwise."""

import argparse
import sys
from pathlib import Path

import uvicorn
from fi_core import logs

from trellis_studio.api.app import STATE_DIR, STATIC_DIR, create_app

PORT = 8820


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m trellis_studio.api", description="Serve Trellis Studio's API, and its frontend where one is built.")
    parser.add_argument("--host", default="127.0.0.1", help="the address to listen on (default: %(default)s)")
    parser.add_argument("--port", type=int, default=PORT, help="default: %(default)s")
    parser.add_argument("--state-dir", type=Path, default=STATE_DIR, help="where runs and orders are kept (default: %(default)s)")
    parser.add_argument("--static-dir", type=Path, default=STATIC_DIR, help="the built frontend (default: %(default)s)")
    parser.add_argument("--no-seed", action="store_true", help="start an empty app without a run of every model")
    options = parser.parse_args(arguments)
    logs.setup()
    # One process: the queue of runs is this one's own. Trellis starts its own workers for a large book.
    uvicorn.run(create_app(options.state_dir, seed=not options.no_seed, static_dir=options.static_dir), host=options.host, port=options.port)
    return 0


if __name__ == "__main__":  # a worker Trellis spawns imports this module too, and must not serve
    sys.exit(main())
