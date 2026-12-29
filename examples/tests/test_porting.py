"""Keep the work-fork checklist in step with integration points in this checkout."""

from pathlib import Path

ROOT = Path(__file__).parents[2]
GUIDE = (ROOT / "docs" / "porting.md").read_text(encoding="utf-8")
SKIP = {"node_modules", "generated", "__pycache__", "test-results", "playwright-report"}
SOURCES = {".py", ".rs", ".ts", ".tsx", ".mjs", ".json", ".toml", ".yaml", ".html", ".css"}


def test_every_mark_is_a_step_of_the_guide() -> None:
    files = list(ROOT.glob("*.toml"))
    for folder in ("src", "deploy", "examples", "worker", "ui"):
        for directory, dirs, names in (ROOT / folder).walk():
            dirs[:] = [name for name in dirs if name not in SKIP]
            files.extend(directory / name for name in names if Path(name).suffix in SOURCES)
    marked = {file.relative_to(ROOT).as_posix() for file in files if "PORT" + ":" in file.read_text(encoding="utf-8")}
    assert "src/jobs.rs" in marked
    assert [name for name in marked if name not in GUIDE] == []


def test_the_guide_says_what_was_never_tried() -> None:
    section = GUIDE.partition("## Not verified from here")[2].partition("\n## ")[0]
    for system in ("SQL Server", "Oracle", "Azure DevOps", "AKS", "Citrix", "Windows sign-in", "Order routing"):
        assert system in section, system
