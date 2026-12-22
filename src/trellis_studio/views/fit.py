"""Whether a table fits its card: how wide Parallax draws a column, from its title, its format and what it holds.

Parallax opens a pivot's columns at one width whatever they hold, and a grid's at room for a sort mark each has not got, so
a table left to it runs past its card. A builder gives each number a width from here, and the validator refuses a panel
whose first look does not show every column at once on the screen the studio is designed for.

Pure: the standard library, over pydantic's layouts."""

import math
import textwrap
from collections.abc import Iterable, Sequence

from trellis_studio.views.layout import LayoutFormat, Measure
from trellis_studio.views.spec import ColumnSpec

SCREEN = 1440
"""The width of the smallest screen every panel is laid out for, in pixels, with the sidebar open."""
CHARACTER = 8
"""A digit or a letter in the grid's own type, which is as wide as any other."""
CELL = 28
"""A cell's padding and its rule."""
MARK = 14
"""What a header keeps beside its title for the mark that opens its menu, over a cell's own padding."""
SORTED = 16
RANK = 10
"""The arrow of a sorted column, and its place among several."""
PINNED = 18
FITTED = 31
"""What Parallax leaves beside a title it fits a column to itself: a sort's arrow and a filter's mark, had or not."""
BADGE = 21
"""A badge's dot and its ends."""
INDENT = 14
MARKER = 20
"""A level of a pivot's tree, and the mark that opens one."""
WIDEST = 320
"""The widest Parallax fits a column of text; it cuts a longer one."""
LABEL = 7.2
LABEL_GAP = 8
"""A letter of a chart's label, which is set smaller than a grid's, and what stands between the label and the plot."""
BESIDE = {"heatmap": 1 / 3, "bar": 0.45}
"""The most of a chart's width that the names down its side may take."""
TURNED = 120
"""The longest a name turned 45 degrees may be, in pixels."""
AXIS = 48
"""What the numbers beside a plot of bars usually take."""
RAIL = 53
"""The edge of a pivot's settings, which stay beside it when closed."""


def room(span: int, *, pivot: bool = False) -> int:
    """How wide a panel's table is, in a card of `span` of the page's twelve columns."""
    return math.floor(span * 96.1) - 34 - (RAIL if pivot else 0)


def titled(title: str, *, pinned: bool = False, sorts: int = 0) -> int:
    """How wide a header needs to be to show its title whole. `sorts` is how many columns sort, where this is one."""
    return len(title) * CHARACTER + CELL + MARK + (PINNED if pinned else 0) + (SORTED if sorts else 0) + (RANK if sorts > 1 else 0)


def held(text: str, *, badge: bool = False) -> int:
    return len(text) * CHARACTER + CELL + (BADGE if badge else 0)


def beside(texts: Iterable[str], span: int, *, kind: str) -> list[str]:
    """Those of a chart's names down its side, a heatmap's or a horizontal bar's, that it cuts for want of room."""
    most = math.floor(room(span) * BESIDE[kind]) - LABEL_GAP
    return [text for text in texts if len(text) * LABEL > most]


def beneath(texts: Sequence[str], across: float) -> list[str]:
    """Those of a chart's names along its foot, `across` pixels wide, that it cuts. It writes them level where each fits its
    share, then on two lines, and then turned, where the longest have `TURNED` pixels."""
    band = across / max(1, len(texts))
    if all(len(text) * LABEL + 8 <= band for text in texts):
        return []
    lines = [textwrap.wrap(text, max(1, math.floor((band - 4) / LABEL)), break_long_words=False, break_on_hyphens=False) for text in texts]
    if all(len(broken) <= 2 and all(len(line) * LABEL + 4 <= band for line in broken) for broken in lines):
        return []
    return [text for text in texts if len(text) * LABEL > TURNED]


def tree(titles: Sequence[str], labels: Iterable[tuple[int, str]] = ()) -> int:
    """How wide a pivot's first column is to show `labels`, each with its depth, the word Total, and the `titles` of what it
    groups by, which Parallax writes in one heading with a mark between them."""
    heading = sum(map(len, titles)) + 3 * (len(titles) - 1)
    return max(heading * CHARACTER + CELL, MARKER + held("Total"), *((depth + 1) * INDENT + MARKER + held(label) for depth, label in labels))


def written(value: float, form: LayoutFormat | None) -> str:
    """A number about as Parallax writes it, for its length."""
    found = form or LayoutFormat()
    decimals = 2 if found.decimals is None else found.decimals
    if found.thirty_seconds is not None:
        return f"{int(value)}-16+"
    if found.bps is True:
        return f"{value * 1e4:,.{decimals}f} bp"
    if found.percent is True:
        return f"{value * 100:,.{decimals}f}%"
    scale, unit = {"thousands": (1e3, "K"), "millions": (1e6, "M"), "billions": (1e9, "B"), None: (1.0, "")}[found.abbreviate]
    return f"{value / scale:,.{decimals}f}{unit}"


def usual_width(column: ColumnSpec, form: LayoutFormat | None) -> int | None:
    """Room for the longest value a column of its kind usually holds, before anyone has run the model; None for text, whose
    length only its values say."""
    if column.role == "identifier" and column.dtype == "string":
        return held("LA-00001" if column.name.endswith("bond_id") else "MUNI-00001")
    match column.dtype:
        case "date":
            return held("2026-10-16")
        case "int":
            return held("9,999")
        case "float":
            return held(written(_usual(column, form or LayoutFormat()), form))
        case _:
            return None


def _usual(column: ColumnSpec, form: LayoutFormat) -> float:
    """A number as large as a column of its format is likely to need room for, its sign included."""
    if form.bps is True:
        return -0.0999
    if form.percent is True:
        return -0.99
    if not column.name.endswith("_usd"):
        return -99.0
    return {"thousands": -9.999e6, "millions": -999.9e6, "billions": -99.9e9, None: -99.9e6}[form.abbreviate]


def measure_width(measure: Measure, column: ColumnSpec | None, *, split: bool, sorts: bool) -> int:
    """A pivot's column: its measure's name, after the value it is split by, and the longest number it usually holds."""
    title = f"{'Total | ' if split else ''}{measure.title or ''}"
    counted = measure.aggregate in {"count", "count_all", "distinct_count"} or column is None
    return max(titled(title, sorts=int(sorts)), held("9,999") if counted else usual_width(column, measure.format or column.format) or 0)
