/* One portfolio of a run to show the proposals of. The API searches, so a book of a thousand is never sent whole. */

import {
  Combobox,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxItem,
  ComboboxList,
} from "@basis/ui";
import { keepPreviousData } from "@tanstack/react-query";
import { useState } from "react";
import type { ReactElement } from "react";

import { useListRunPortfolios } from "#api/client.ts";
import { useDebounced } from "#format/debounced.ts";

const listed = 50;

interface PortfolioFilterProps {
  readonly runId: number;
  /** What the desk calls a portfolio. */
  readonly noun: string;
  readonly value: string | undefined;
  readonly onChange: (portfolio: string | undefined) => void;
}

function PortfolioFilter({ runId, noun, value, onChange }: PortfolioFilterProps): ReactElement {
  const [typed, setTyped] = useState("");
  // What the box holds once one is chosen is its name, which is no search.
  const settled = useDebounced(typed === value ? "" : typed.trim());
  const portfolios = useListRunPortfolios(
    runId,
    { limit: listed, status: "accepted", ...(settled === "" ? {} : { search: settled }) },
    { query: { placeholderData: keepPreviousData } },
  );
  const items = portfolios.data?.data.items.map(({ portfolio_id: id }) => id) ?? [];
  return (
    <Combobox
      filter={null}
      items={items}
      onInputValueChange={setTyped}
      onValueChange={(chosen: string | null) => {
        onChange(chosen ?? undefined);
      }}
      value={value ?? null}
    >
      <ComboboxInput
        aria-label={`Show one ${noun}`}
        className="w-52"
        placeholder={`Every ${noun}`}
        showClear
      />
      <ComboboxContent>
        <ComboboxEmpty>None with a proposal matches.</ComboboxEmpty>
        <ComboboxList>
          {(id: string) => (
            <ComboboxItem key={id} value={id}>
              {id}
            </ComboboxItem>
          )}
        </ComboboxList>
      </ComboboxContent>
    </Combobox>
  );
}

export { PortfolioFilter };
