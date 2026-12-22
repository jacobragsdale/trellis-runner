/* A panel's cross-filter as a list of its column's values, for what a click cannot choose: a heatmap's cell, a line, or
 * a pivot's group. It asks the engine for the values when it opens. */

import {
  Button,
  FunnelIcon,
  Popover,
  PopoverContent,
  PopoverHeader,
  PopoverTitle,
  PopoverTrigger,
  SearchInput,
  Spinner,
} from "@basis/ui";
import { useView } from "@basis/ui/analytics";
import type { CellValue, Dataset, LayoutScalar } from "@basis/ui/analytics";
import { useState } from "react";
import type { ReactElement } from "react";

import { inSentence } from "#format/labels.ts";

/** The most values the list holds; the search narrows what it shows of them. */
const most = 500;
const shownAtOnce = 100;

interface Choice {
  readonly value: LayoutScalar;
  readonly label: string;
}

/** A group's key as a filter takes it, or undefined for one that no `eq` finds, such as an empty one. */
function scalarOf(cell: CellValue): LayoutScalar | undefined {
  switch (cell.kind) {
    case "text":
    case "number":
    case "boolean": {
      return cell.value;
    }
    case "integer": {
      return Number(cell.value);
    }
    default: {
      return undefined;
    }
  }
}

function Values({
  dataset,
  column,
  onChoose,
}: {
  readonly dataset: Dataset;
  readonly column: string;
  readonly onChoose: (choice: Choice) => void;
}): ReactElement {
  const [search, setSearch] = useState("");
  const { frame, error } = useView(
    dataset,
    { group_by: [column], measures: [{ aggregate: "count", column }] },
    { viewport: { columnCount: 1, firstColumn: 0, firstRow: 0, rowCount: most } },
  );
  if (error !== null) {
    return <p className="text-xs text-destructive">{error}</p>;
  }
  if (frame === null) {
    return <Spinner aria-label="Loading the values" />;
  }
  const keys = frame.groups[0];
  const choices = Array.from({ length: frame.rowCount }, (_row, row): Choice | null => {
    const value = keys === undefined ? undefined : scalarOf(keys.value(row));
    return value === undefined || value === null ? null : { label: String(value), value };
  }).filter((choice) => choice !== null);
  const wanted = search.trim().toLocaleLowerCase();
  const found = choices.filter(({ label }) => label.toLocaleLowerCase().includes(wanted));
  return (
    <>
      {choices.length > 10 ? (
        <SearchInput
          aria-label="Search the values"
          focusKey={null}
          onValueChange={setSearch}
          size="sm"
          value={search}
        />
      ) : null}
      <ul className="flex max-h-64 flex-col overflow-y-auto">
        {found.slice(0, shownAtOnce).map((choice) => (
          <li key={choice.label}>
            <button
              className="w-full cursor-pointer rounded-sm px-2 py-1 text-left text-sm outline-none hover:bg-muted focus-visible:-outline-offset-2 focus-visible:outline-solid focus-visible:outline focus-visible:outline-ring"
              onClick={() => {
                onChoose(choice);
              }}
              type="button"
            >
              {choice.label}
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

interface ValueMenuProps {
  readonly dataset: Dataset;
  readonly column: string;
  /** What the column is called. */
  readonly label: string;
  readonly onChoose: (choice: Choice) => void;
}

function ValueMenu({ dataset, column, label, onChoose }: ValueMenuProps): ReactElement {
  const [open, setOpen] = useState(false);
  return (
    <Popover onOpenChange={setOpen} open={open}>
      <PopoverTrigger
        render={
          <Button aria-label={`Filter this tab by ${label}`} size="icon-sm" variant="outline" />
        }
      >
        <FunnelIcon />
      </PopoverTrigger>
      <PopoverContent align="end">
        <PopoverHeader>
          <PopoverTitle>Filter this tab by {inSentence(label)}</PopoverTitle>
        </PopoverHeader>
        {open ? (
          <Values
            column={column}
            dataset={dataset}
            onChoose={(choice) => {
              setOpen(false);
              onChoose(choice);
            }}
          />
        ) : null}
      </PopoverContent>
    </Popover>
  );
}

export { ValueMenu };
