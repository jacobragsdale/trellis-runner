/* Which portfolios a new run solves: all of them, or some found by name. The API searches, so a book of a thousand
 * accounts is never sent whole. */

import {
  Button,
  Checkbox,
  FilterChip,
  Num,
  QueryState,
  SearchInput,
  ToggleGroup,
  ToggleGroupItem,
} from "@basis/ui";
import { keepPreviousData } from "@tanstack/react-query";
import { useState } from "react";
import type { ReactElement } from "react";

import { useListModelPortfolios } from "#api/client.ts";
import type { Portfolio, ViewSpec } from "#api/client.ts";
import { useDebounced } from "#format/debounced.ts";
import { plural } from "#format/labels.ts";
import { valueText } from "#format/value-text.ts";

/** How many matches the list shows; a narrower search finds the rest. */
const listed = 50;

/** How many of the chosen are named before the rest are counted. */
const namedChips = 12;

interface PortfolioPickerProps {
  readonly spec: ViewSpec;
  readonly count: number;
  /** The portfolios chosen; null for every one. */
  readonly chosen: readonly string[] | null;
  readonly onChange: (chosen: readonly string[] | null) => void;
}

/** What the listing says of a portfolio besides its id, in a line. */
function about(portfolio: Portfolio): string {
  return Object.values(portfolio.attributes)
    .filter((value) => typeof value === "string" && value !== portfolio.portfolio_id)
    .join(" · ");
}

function Matches({
  spec,
  chosen,
  onChange,
}: {
  readonly spec: ViewSpec;
  readonly chosen: readonly string[];
  readonly onChange: (chosen: readonly string[]) => void;
}): ReactElement {
  const [search, setSearch] = useState("");
  const settled = useDebounced(search.trim());
  const portfolios = useListModelPortfolios(
    spec.model_id,
    settled === "" ? { limit: listed } : { limit: listed, search: settled },
    { query: { placeholderData: keepPreviousData } },
  );
  return (
    <div className="flex flex-col gap-2">
      <SearchInput
        aria-label={`Search ${spec.portfolio_noun ?? "portfolio"}s`}
        focusKey={null}
        onValueChange={setSearch}
        placeholder="Name, state, mandate…"
        size="sm"
        value={search}
      />
      <QueryState isEmpty={({ items }) => items.length === 0} query={portfolios}>
        {({ items, filtered_count: found }) => (
          <div className="flex flex-col gap-1">
            <ul className="flex max-h-56 flex-col overflow-y-auto rounded-md border border-border">
              {items.map((portfolio) => {
                const id = portfolio.portfolio_id;
                return (
                  <li className="border-b border-edge last:border-0" key={id}>
                    <label className="flex cursor-pointer items-center gap-2 px-2 py-1.5 text-sm hover:bg-muted">
                      <Checkbox
                        checked={chosen.includes(id)}
                        onCheckedChange={(checked) => {
                          onChange(
                            checked ? [...chosen, id] : chosen.filter((other) => other !== id),
                          );
                        }}
                      />
                      <span className="font-medium">{id}</span>
                      <span className="min-w-0 truncate text-xs text-muted-foreground">
                        {about(portfolio)}
                      </span>
                    </label>
                  </li>
                );
              })}
            </ul>
            {found > items.length ? (
              <p className="text-xs text-muted-foreground">
                The first <Num value={items.length} /> of <Num value={found} />. Search to find the
                rest.
              </p>
            ) : null}
          </div>
        )}
      </QueryState>
    </div>
  );
}

function PortfolioPicker({ spec, count, chosen, onChange }: PortfolioPickerProps): ReactElement {
  const nouns = plural(spec.portfolio_noun ?? "portfolio", count);
  return (
    <section aria-label="Portfolios" className="flex flex-col gap-2">
      <ToggleGroup
        aria-label="Which portfolios"
        onValueChange={(value) => {
          if (value !== null) {
            onChange(value === "all" ? null : []);
          }
        }}
        size="sm"
        value={chosen === null ? "all" : "some"}
        variant="outline"
      >
        <ToggleGroupItem value="all">
          Every {spec.portfolio_noun} ({valueText(count, { kind: "integer" })})
        </ToggleGroupItem>
        <ToggleGroupItem value="some">Some {nouns}</ToggleGroupItem>
      </ToggleGroup>
      {chosen === null ? null : (
        <>
          {chosen.length === 0 ? null : (
            <div className="flex flex-wrap items-center gap-1.5">
              {chosen.slice(0, namedChips).map((id) => (
                <FilterChip
                  key={id}
                  onRemove={() => {
                    onChange(chosen.filter((other) => other !== id));
                  }}
                >
                  {id}
                </FilterChip>
              ))}
              {chosen.length > namedChips ? (
                <span className="text-xs text-muted-foreground">
                  and <Num value={chosen.length - namedChips} /> more
                </span>
              ) : null}
              <Button
                onClick={() => {
                  onChange([]);
                }}
                size="xs"
                variant="ghost"
              >
                Clear
              </Button>
            </div>
          )}
          <Matches chosen={chosen} onChange={onChange} spec={spec} />
        </>
      )}
    </section>
  );
}

export { PortfolioPicker };
