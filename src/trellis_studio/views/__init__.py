"""The declarative contract a model describes its own workspace with. `ViewSpec` is the document, `Layout` the part of it
that is Parallax's own layout JSON, `builders` the short way to write one, and `validate_view_spec` the check that it
fits its model.

This package is pure: the standard library and pydantic, and no I/O, since a model's `model.py` imports it."""

from trellis_studio.views.layout import Layout, LayoutFormat, Measure
from trellis_studio.views.spec import (
    BlotterColumn,
    BlotterSpec,
    ChartPanelSpec,
    ColumnSpec,
    ComplianceBadge,
    CompliancePanelSpec,
    DatasetSpec,
    DiffSpec,
    GridPanelSpec,
    KpiSpec,
    LayoutVariant,
    MetricAxis,
    ParamFieldSpec,
    ParamGroupSpec,
    ParamPreset,
    PivotPanelSpec,
    PlanPanelSpec,
    Reference,
    SweepSpec,
    ValueFormat,
    ViewSpec,
    ViewTabSpec,
)
from trellis_studio.views.validate import ViewSpecError, validate_view_spec

__all__ = [
    "BlotterColumn",
    "BlotterSpec",
    "ChartPanelSpec",
    "ColumnSpec",
    "ComplianceBadge",
    "CompliancePanelSpec",
    "DatasetSpec",
    "DiffSpec",
    "GridPanelSpec",
    "KpiSpec",
    "Layout",
    "LayoutFormat",
    "LayoutVariant",
    "Measure",
    "MetricAxis",
    "ParamFieldSpec",
    "ParamGroupSpec",
    "ParamPreset",
    "PivotPanelSpec",
    "PlanPanelSpec",
    "Reference",
    "SweepSpec",
    "ValueFormat",
    "ViewSpec",
    "ViewSpecError",
    "ViewTabSpec",
    "validate_view_spec",
]
