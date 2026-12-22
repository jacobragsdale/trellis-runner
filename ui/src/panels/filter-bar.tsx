/* What the tab is narrowed to: a chip for each choice made in a panel, and how many panels it narrows. */

import { Button, FilterChip, FunnelIcon } from "@basis/ui";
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
  readonly onRemove: (filter: CrossFilter) => void;
  readonly onClear: () => void;
}

function FilterBar({ spec, tab, filters, onRemove, onClear }: FilterBarProps): ReactElement | null {
  const selectable = tab.panels.some(
    (panel) => "cross_filter_column" in panel && typeof panel.cross_filter_column === "string",
  );
  if (!selectable) {
    return null;
  }
  return (
    <section
      aria-label="Filters of this tab"
      className="flex min-h-8 flex-wrap items-center gap-2 text-xs text-muted-foreground"
    >
      <FunnelIcon className="size-3.5" />
      {filters.length === 0 ? (
        <span>Choose a mark or a row to narrow the other panels to it.</span>
      ) : (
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
                <span>
                  narrows {count} {plural("panel", count)}
                </span>
              </span>
            );
          })}
          <Button onClick={onClear} size="xs" variant="ghost">
            Clear all
          </Button>
        </>
      )}
    </section>
  );
}

export { FilterBar };
