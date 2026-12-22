/* The studio's front page: every model the API has, by mandate, by direction and by name. */

import { Page, QueryState, SearchInput, ToggleGroup, ToggleGroupItem } from "@basis/ui";
import { useNavigate, useSearch } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { useListModels } from "#api/client.ts";
import type { Direction, Mandate, ModelEntry } from "#api/client.ts";
import { ModelCard } from "#catalog/model-card.tsx";
import { ModelTable } from "#catalog/model-table.tsx";
import { directionLabels, directions, mandateLabels, mandates } from "#format/labels.ts";

interface Wanted {
  readonly mandate?: Mandate | undefined;
  readonly direction?: Direction | undefined;
  readonly q?: string | undefined;
}

function matches(model: ModelEntry, { mandate, direction, q = "" }: Wanted): boolean {
  const words = [model.title, model.short_title, model.summary, model.description, ...model.tags]
    .join(" ")
    .toLowerCase();
  return (
    (mandate === undefined || model.mandate === mandate) &&
    (direction === undefined || model.direction === direction) &&
    q
      .toLowerCase()
      .split(/\s+/u)
      .every((word) => words.includes(word))
  );
}

interface ChoiceProps<TValue extends string> {
  readonly label: string;
  readonly values: readonly TValue[];
  readonly names: Readonly<Record<TValue, string>>;
  readonly value: TValue | undefined;
  readonly onChange: (value: TValue | undefined) => void;
}

/** One of a few values, or all of them. */
function Choice<TValue extends string>({
  label,
  values,
  names,
  value,
  onChange,
}: ChoiceProps<TValue>): ReactElement {
  return (
    <ToggleGroup
      aria-label={label}
      onValueChange={(next: TValue | "all" | null) => {
        if (next !== null) {
          onChange(next === "all" ? undefined : next);
        }
      }}
      size="sm"
      spacing={0}
      value={value ?? "all"}
      variant="outline"
    >
      <ToggleGroupItem value="all">All</ToggleGroupItem>
      {values.map((each) => (
        <ToggleGroupItem key={each} value={each}>
          {names[each]}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  );
}

function CatalogPage(): ReactElement {
  const models = useListModels();
  const search = useSearch({ from: "/" });
  const navigate = useNavigate({ from: "/" });
  const { mandate, direction, q = "", view = "cards" } = search;
  const set = (changes: Partial<typeof search>): void => {
    void navigate({
      replace: true,
      resetScroll: false,
      search: (held) => ({ ...held, ...changes }),
    });
  };
  return (
    <Page
      actions={
        <ToggleGroup
          aria-label="Show the models as"
          onValueChange={(next) => {
            if (next !== null) {
              set({ view: next === "table" ? "table" : undefined });
            }
          }}
          size="sm"
          spacing={0}
          value={view}
          variant="outline"
        >
          <ToggleGroupItem value="cards">Cards</ToggleGroupItem>
          <ToggleGroupItem value="table">Table</ToggleGroupItem>
        </ToggleGroup>
      }
      description="Every model the studio runs, what it trades and how its latest run came out."
      title="Models"
    >
      <div className="flex flex-wrap items-center gap-3">
        <Choice
          label="Mandate"
          names={mandateLabels}
          onChange={(next) => {
            set({ mandate: next });
          }}
          value={mandate}
          values={mandates}
        />
        <Choice
          label="Direction"
          names={directionLabels}
          onChange={(next) => {
            set({ direction: next });
          }}
          value={direction}
          values={directions}
        />
        <SearchInput
          aria-label="Search models"
          className="w-72"
          onValueChange={(text) => {
            set({ q: text === "" ? undefined : text });
          }}
          placeholder="Name, method or tag"
          size="sm"
          value={q}
        />
      </div>
      <QueryState query={models}>
        {(entries) => {
          const found = entries.filter((model) => matches(model, search));
          if (found.length === 0) {
            return (
              <p className="text-sm text-muted-foreground">
                No model matches. Try another mandate or direction, or a shorter search.
              </p>
            );
          }
          return view === "table" ? (
            <ModelTable models={found} />
          ) : (
            <div className="grid gap-4 lg:grid-cols-2 2xl:grid-cols-3">
              {found.map((model) => (
                <ModelCard key={model.model_id} model={model} />
              ))}
            </div>
          );
        }}
      </QueryState>
    </Page>
  );
}

export { CatalogPage };
