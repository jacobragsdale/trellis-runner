"""The guide to porting names every file with a mark in it, so that none is found only once something fails at work."""

from pathlib import Path

ROOT = Path(__file__).parents[2]
MARK = "PORT" + ":"  # in two parts, or this file would hold one
GENERATED = {"node_modules", "generated", "__pycache__", "test-results", "playwright-report"}
SOURCES = {".py", ".ts", ".tsx", ".mjs", ".json", ".toml", ".yaml", ".html", ".css"}


def _sources() -> list[Path]:
    folders = [ROOT / "examples", ROOT / "worker", ROOT / "ui"]
    within = [file for folder in folders for file in folder.rglob("*") if not GENERATED & set(file.relative_to(ROOT).parts)]
    return [file for file in [*ROOT.iterdir(), *within] if file.is_file() and file.suffix in SOURCES]


def test_every_mark_is_a_step_of_the_guide() -> None:
    guide = (ROOT / "docs" / "model-porting.md").read_text(encoding="utf-8")
    marked = [file.relative_to(ROOT).as_posix() for file in _sources() if MARK in file.read_text(encoding="utf-8")]
    assert "examples/src/trellis_examples/meta.py" in marked, "the search finds no marks at all"
    # a step gives a file's path once, and the next file of its folder by a shorter one
    missing = [path for path in marked if not any("/".join(path.split("/")[start:]) in guide for start in range(min(3, path.count("/") + 1)))]
    assert missing == []


def test_the_guide_says_what_was_never_tried() -> None:
    guide = (ROOT / "docs" / "model-porting.md").read_text(encoding="utf-8")
    section = guide.partition("## Not verified from here")[2].partition("\n## ")[0]
    for system in ("SQL Server", "Oracle", "Azure DevOps", "AKS", "Citrix", "Windows sign-in", "Order routing"):
        assert system in section, system
