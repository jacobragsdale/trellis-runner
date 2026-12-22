/* A spec's layouts, as Parallax takes them. The API's document types a layout more loosely than Parallax does, so each
 * passes `checkLayout`, which returns it typed or says what is wrong with it. */

import { checkLayout } from "@basis/ui/analytics";
import type { LayoutFilter, LayoutInput } from "@basis/ui/analytics";

import type {
  ChartPanelSpec,
  DatasetSpec,
  GridPanelSpec,
  Layout,
  PivotPanelSpec,
  ViewSpec,
} from "#api/client.ts";

/** A panel Parallax draws. */
type LaidOutPanel = ChartPanelSpec | GridPanelSpec | PivotPanelSpec;

/** One way to look at a panel's data. */
interface Perspective {
  readonly id: string;
  readonly label: string;
  readonly layout: Layout;
}

/** The id of the layout a panel starts with. A spec's variants have ids of their own, none with a space. */
const firstPerspective = "the first";

/** The panel's layouts, the one it starts with first. */
function perspectivesOf(panel: LaidOutPanel): readonly Perspective[] {
  return [
    { id: firstPerspective, label: panel.layout_label ?? "Default", layout: panel.layout },
    ...(panel.variants ?? []),
  ];
}

/** The API's layout as Parallax's. The backend has already checked every layout a spec holds, so a refusal is a
 * mistake to fix, which the page's error boundary shows. */
function parallaxLayout(layout: Layout, filters: readonly LayoutFilter[] = []): LayoutInput {
  const checked = checkLayout(layout);
  if (!checked.ok) {
    throw new Error(checked.error);
  }
  return filters.length === 0
    ? checked.layout
    : { ...checked.layout, filters: [...checked.layout.filters, ...filters] };
}

function datasetOf(spec: ViewSpec, name: string): DatasetSpec | undefined {
  return spec.datasets.find((dataset) => dataset.name === name);
}

function hasColumn(spec: ViewSpec, dataset: string, column: string): boolean {
  return datasetOf(spec, dataset)?.columns.some(({ name }) => name === column) ?? false;
}

/** What a dataset's column is called, for a heading or a chip. */
function columnLabel(spec: ViewSpec, dataset: string, column: string): string {
  return datasetOf(spec, dataset)?.columns.find(({ name }) => name === column)?.label ?? column;
}

export { columnLabel, datasetOf, firstPerspective, hasColumn, parallaxLayout, perspectivesOf };
export type { LaidOutPanel, Perspective };
