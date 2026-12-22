"""What an empty app starts with: a run of every model with its default params, and, for the first model of each mandate, a
second preset, so there are two runs to compare. Which models those are is read from the registry's order."""

import logging
import time

from trellis_studio import registry
from trellis_studio.api.catalog import Books
from trellis_studio.api.db import Database
from trellis_studio.api.launch import default_launch
from trellis_studio.api.runner import Runner, insert_run

log = logging.getLogger(__name__)


def wanted() -> list[tuple[str, str]]:
    """The model and preset of each seed, the defaults first. A model without data to run on has none."""
    catalogue = [model for model in registry.catalog() if model.has_fixture]
    first = {model.mandate: model for model in reversed(catalogue)}.values()
    second = [(model.model_id, preset.id) for model in first if (preset := next((preset for preset in model.presets[1:] if not preset.expects_rejections), None)) is not None]
    return [(model.model_id, model.presets[0].id) for model in catalogue] + sorted(second, key=lambda seed: registry.model_ids().index(seed[0]))


def seed(db: Database, runner: Runner, books: Books) -> None:
    """Solve what an empty app starts with. A start that was cut short is taken up where it stopped."""
    with db.write() as connection:
        if connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0:
            connection.executemany("INSERT OR IGNORE INTO seeds (model_id, preset_id) VALUES (?, ?)", wanted())
        waiting = [(row["model_id"], row["preset_id"]) for row in connection.execute("SELECT model_id, preset_id FROM seeds WHERE run_id IS NULL ORDER BY rowid")]
    waiting = [found for found in waiting if found[0] in registry.model_ids()]
    if not waiting:
        return
    start = time.perf_counter()
    for model_id, preset_id in waiting:
        launch = default_launch(registry.find(model_id), books, preset_id)
        with db.write() as connection:
            run_id = insert_run(connection, launch)
            connection.execute("UPDATE seeds SET run_id = ? WHERE model_id = ? AND preset_id = ?", (run_id, model_id, preset_id))
        runner.start_run(run_id).result()
    log.info("seeded %s runs in %.1f s", len(waiting), time.perf_counter() - start)


def forget_unfinished(db: Database) -> None:
    """Drop a seed that was solving when the server stopped, so that it is solved again and not left as a failure."""
    with db.write() as connection:
        unfinished = [row["id"] for row in connection.execute("SELECT runs.id FROM seeds JOIN runs ON runs.id = seeds.run_id WHERE runs.status IN ('Queued', 'Running')")]
        connection.executemany("UPDATE seeds SET run_id = NULL WHERE run_id = ?", [(run_id,) for run_id in unfinished])
        connection.executemany("DELETE FROM runs WHERE id = ?", [(run_id,) for run_id in unfinished])
