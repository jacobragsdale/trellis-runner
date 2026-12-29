/* The line over a tab's panels: what the tab is for and, at its end, what it is narrowed to, with a chip for each choice
 * made in a panel and how many panels it narrows. Without one it says how to make one, in the same height, so that the
 * panels below never move. */

import { Button, FilterChip, FunnelIcon, Kbd, cn } from "@basis/ui";
import type { ReactElement } from "react";

import type { ViewSpec, ViewTabSpec } from "#api/client.ts";
import { plural } from "#format/labels.ts";
import { columnLabel } from "#spec/layouts.ts";

import { narrowedBy } from "./cross-filter.ts";
import type { CrossFilter } from "./cross-filter.ts";

interface FilterBarProps {
  readonly spec: ViewSpec;
  readonly tab: ViewTabSpec;
  readonly filters: readonly CrossFilter[];
  /** Whether the run has rows to choose from. */
  readonly hasRows: boolean;
  readonly onRemove: (filter: CrossFilter) => void;
  readonly onClear: () => void;
}

/** Whether any panel of the tab narrows another. */
function narrows(spec: ViewSpec, tab: ViewTabSpec): boolean {
  return tab.panels.some(
    (panel) =>
      "cross_filter_column" in panel &&
      typeof panel.cross_filter_column === "string" &&
      narrowedBy(spec, tab, { column: panel.cross_filter_column, source: panel.id }) > 0,
  );
}

function Filters({
  spec,
  tab,
  filters,
  hasRows,
  onRemove,
  onClear,
}: FilterBarProps): ReactElement | null {
  if (!hasRows || !narrows(spec, tab)) {
    return null;
  }
  const on = filters.length > 0;
  return (
    <section
      aria-label="Filters of this tab"
      className={cn(
        "flex min-h-11 flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border py-1 text-xs text-muted-foreground motion-safe:transition-colors",
        on ? "border-ring bg-selection px-3" : "border-transparent",
      )}
    >
      <FunnelIcon aria-hidden="true" className="size-3.5" />
      {on ? (
        <>
          {filters.map((filter) => {
            const source = tab.panels.find(({ id }) => id === filter.source);
            const count = narrowedBy(spec, tab, filter);
            return (
              <span className="flex items-center gap-1.5" key={filter.column}>
                <FilterChip
                  onRemove={() => {
                    onRemove(filter);
                  }}
                >
                  {columnLabel(spec, source?.dataset ?? "", filter.column)} = {filter.label}
                </FilterChip>
                <span className="text-foreground">
                  narrows {count} {plural("panel", count)}
                </span>
              </span>
            );
          })}
          <Button onClick={onClear} size="xs" variant="ghost">
            Clear all
            <Kbd>Esc</Kbd>
          </Button>
        </>
      ) : (
        <span>Choose a mark or a row in one panel to narrow the others to it.</span>
      )}
    </section>
  );
}

function FilterBar(props: FilterBarProps): ReactElement {
  const { description = "" } = props.tab;
  return (
    <div className="flex min-h-11 flex-wrap items-center justify-between gap-x-6 gap-y-1">
      <p className="text-sm text-muted-foreground">{description}</p>
      <Filters {...props} />
    </div>
  );
}

export { FilterBar };
