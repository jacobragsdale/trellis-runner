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

/** What a panel has to do with the tab's cross-filters. */
interface PanelFilter {
  /** What of it a click chooses from, or `menu` where only its menu does; none for a panel that narrows nothing. */
  readonly by?: "bar" | "dot" | "menu" | "row" | "slice" | undefined;
  /** What a choice is of, as it reads in a sentence. */
  readonly chooses?: string;
  /** Whether a choice made in it is narrowing the others. */
  readonly chosen?: boolean;
  /** Whether a choice made elsewhere narrows it. */
  readonly narrowed?: boolean;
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

/** The panel's part in the tab's filters. `by` is how a choice is made in it, and `label` what its column is called. */
function partOf(
  { spec, tab, filters }: { spec: ViewSpec; tab: ViewTabSpec; filters: readonly CrossFilter[] },
  panel: PanelSpec,
  { by, column, label }: { by: PanelFilter["by"]; column: string | undefined; label: string },
): PanelFilter {
  const narrows = column !== undefined && narrowedBy(spec, tab, { column, source: panel.id }) > 0;
  return {
    by: narrows ? by : undefined,
    chooses: label,
    chosen: filters.some(({ source }) => source === panel.id),
    narrowed: filtersFor(spec, panel, filters).length > 0,
  };
}

export { filtersFor, narrowedBy, partOf, toggled };
export type { CrossFilter, PanelFilter };
