/* What a portfolio's step found when its turn came: every shared resource, as the run began and as the steps before
 * left it. The API rebuilds it from the saved run, so it is what the model saw and not what it said it saw. */

import {
  Badge,
  Label,
  NativeSelect,
  NativeSelectOption,
  QueryState,
  Switch,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@basis/ui";
import { keepPreviousData } from "@tanstack/react-query";
import { useId, useState } from "react";
import type { ReactElement } from "react";

import { useGetStateBefore } from "#api/client.ts";
import type { SharedResource, StateBefore, ValueFormat } from "#api/client.ts";
import { Figure } from "#format/figure.tsx";
import { missing } from "#format/value-text.ts";

interface ResourcesProps {
  readonly resources: readonly SharedResource[];
  readonly format: ValueFormat;
}

function Resources({ resources, format }: ResourcesProps): ReactElement {
  return (
    <div className="max-h-80 overflow-y-auto rounded-md border border-border">
      <Table density="condensed" striped>
        <TableHeader>
          <TableRow>
            <TableHead>Resource</TableHead>
            <TableHead variant="numeric">Start</TableHead>
            <TableHead variant="numeric">Taken</TableHead>
            <TableHead variant="numeric">Left</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {resources.map((resource) => {
            const taken = resource.at_start - resource.left;
            return (
              <TableRow key={resource.id}>
                <TableCell>
                  <span className="block font-medium">{resource.id}</span>
                  <span className="block text-xs text-muted-foreground">{resource.label}</span>
                </TableCell>
                <TableCell variant="numeric">
                  <Figure format={format} value={resource.at_start} />
                </TableCell>
                <TableCell variant="numeric">
                  {taken === 0 ? (
                    <span className="text-muted-foreground">{missing}</span>
                  ) : (
                    <Figure format={format} value={taken} />
                  )}
                </TableCell>
                <TableCell variant="numeric">
                  {resource.left === 0 ? (
                    <Badge variant="warning">None</Badge>
                  ) : (
                    <Figure format={format} value={resource.left} />
                  )}
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </div>
  );
}

function State({
  state,
  format,
}: {
  readonly state: StateBefore;
  readonly format: ValueFormat;
}): ReactElement {
  const switchId = useId();
  const touched = state.resources.filter(({ at_start: start, left }) => start !== left);
  const [onlyTouched, setOnlyTouched] = useState(false);
  const only = onlyTouched && touched.length > 0;
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm">
        Wave {state.wave}.{" "}
        {state.decided_before.length === 0 ? (
          "Nothing had been decided: it found everything the run began with."
        ) : (
          <>
            Decided before it: <strong>{state.decided_before.join(", ")}</strong>, which drew on{" "}
            {touched.length} of {state.resources.length}.
          </>
        )}
      </p>
      <div className="flex items-center gap-2">
        <Switch
          checked={only}
          disabled={touched.length === 0}
          id={switchId}
          onCheckedChange={setOnlyTouched}
        />
        <Label htmlFor={switchId}>Only what had been drawn on</Label>
      </div>
      <Resources format={format} resources={only ? touched : state.resources} />
    </div>
  );
}

interface StateInspectorProps {
  readonly runId: number;
  /** How an amount of what is shared is written. */
  readonly format: ValueFormat;
  readonly portfolios: readonly string[];
  readonly chosen: string;
  readonly onChoose: (portfolioId: string) => void;
}

function StateInspector({
  runId,
  format,
  portfolios,
  chosen,
  onChoose,
}: StateInspectorProps): ReactElement {
  const selectId = useId();
  const state = useGetStateBefore(runId, chosen, {
    query: { placeholderData: keepPreviousData },
  });
  return (
    <section
      aria-label="State before a portfolio"
      className="flex min-w-0 flex-col gap-3 xl:col-span-4"
    >
      <div className="flex flex-wrap items-center gap-2">
        <Label htmlFor={selectId}>What was left for</Label>
        <NativeSelect
          id={selectId}
          onChange={(event) => {
            onChoose(event.currentTarget.value);
          }}
          size="sm"
          value={chosen}
        >
          {portfolios.map((portfolio) => (
            <NativeSelectOption key={portfolio} value={portfolio}>
              {portfolio}
            </NativeSelectOption>
          ))}
        </NativeSelect>
      </div>
      <QueryState query={state}>{(data) => <State format={format} state={data} />}</QueryState>
    </section>
  );
}

export { StateInspector };
