/* A tab's cross-filters: what the user chose in one panel, which narrows the others. A column has one filter at a time,
 * and the panel it was chosen in keeps showing everything, so the choice can be seen among what it was chosen from. */

import type { LayoutFilter, LayoutScalar } from "@basis/ui/analytics";

import type { PanelSpec, ViewSpec, ViewTabSpec } from "#api/client.ts";
import { hasColumn } from "#spec/layouts.ts";

interface CrossFilter {
  readonly column: string;
  readonly value: LayoutScalar;
  /** The value as the panel showed it. */
  readonly label: string;
  /** The panel it was chosen in. */
  readonly source: string;
}

/** The filters with `chosen` in place of any on its column, or without it when it was already chosen there. */
function toggled(filters: readonly CrossFilter[], chosen: CrossFilter): readonly CrossFilter[] {
  const others = filters.filter(({ column }) => column !== chosen.column);
  const held = filters.find(({ column }) => column === chosen.column);
  return held?.value === chosen.value && held.source === chosen.source
    ? others
    : [...others, chosen];
}

function takes(spec: ViewSpec, panel: PanelSpec, filter: CrossFilter): boolean {
  return panel.id !== filter.source && hasColumn(spec, panel.dataset, filter.column);
}

/** The filters a panel takes, as Parallax writes them. */
function filtersFor(
  spec: ViewSpec,
  panel: PanelSpec,
  filters: readonly CrossFilter[],
): readonly LayoutFilter[] {
  return filters
    .filter((filter) => takes(spec, panel, filter))
    .map(({ column, value }) => ({ column, columns: [], op: "eq", value, values: [] }));
}

/** How many panels of the tab a choice in `source` of `column` narrows. */
function narrowedBy(
  spec: ViewSpec,
  tab: ViewTabSpec,
  { column, source }: Pick<CrossFilter, "column" | "source">,
): number {
  return tab.panels.filter((panel) => panel.id !== source && hasColumn(spec, panel.dataset, column))
    .length;
}

export { filtersFor, narrowedBy, toggled };
export type { CrossFilter };
