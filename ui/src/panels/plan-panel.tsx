import { runnerMode } from "#runner.ts";
/* A planned run: its waves, what each took of what the portfolios share, step by step, and the state any of them
 * started from. */

import { Alert, AlertTitle } from "@basis/ui";
import { Grid, useView } from "@basis/ui/analytics";
import type { LayoutInput, View } from "@basis/ui/analytics";
import { useState } from "react";
import type { ReactElement } from "react";

import type { ColumnSpec, PlanPanelSpec, RunPlan, ValueFormat, ViewSpec } from "#api/client.ts";
import { columnLabel, datasetOf } from "#spec/layouts.ts";

import { PanelCard } from "./panel-card.tsx";
import { useRunDataset } from "./run-dataset.ts";
import { StateInspector } from "./state-inspector.tsx";
import type { PanelProps } from "./types.ts";
import { WaveDiagram } from "./wave-diagram.tsx";
import type { Usage } from "./wave-diagram.tsx";

/** The most portfolios whose use is added up for the diagram. */
const mostPortfolios = 1_000;

/** A row for each time a portfolio took something, by wave, with what it found and what it left. Dollars are in
 * millions, so that the row reads across its card without a scroll. */
function takenLayout(spec: ViewSpec, panel: PlanPanelSpec): LayoutInput {
  const { portfolio_column: portfolio = "portfolio_id", before_column: before } = panel;
  const { wave_column: wave, resource_column: resource } = panel;
  const { taken_column: taken, after_column: after } = panel;
  const amounts = [before, taken, after];
  const format = { abbreviate: "millions", decimals: 1 } as const;
  const sums = { aggregate: "sum", column: taken } as const;
  const inDollars = taken.endsWith("_usd");
  return {
    // A header of each, with the mark of its sort: the names of what was shared take the rest.
    column_widths: { [after]: 84, [before]: 84, [portfolio]: 116, [taken]: 100, [wave]: 100 },
    columns: [wave, portfolio, resource, ...amounts],
    ...(inDollars ? { formats: Object.fromEntries(amounts.map((name) => [name, format])) } : {}),
    sort: [{ column: wave }, { column: taken, descending: true }],
    titles: {
      [after]: "Left",
      [before]: "Found",
      [portfolio]: columnLabel(spec, panel.dataset, portfolio),
      [resource]: columnLabel(spec, panel.dataset, resource),
      [taken]: "Took",
      [wave]: columnLabel(spec, panel.dataset, wave),
    },
    totals: [inDollars ? { ...sums, format } : sums],
  };
}

/** Leaves out what a portfolio met and took nothing of. The panel asks for it, so it is no chip the user could lose. */
function tookSome({ taken_column: taken }: PlanPanelSpec): NonNullable<LayoutInput["filters"]> {
  return [{ column: taken, op: "ne", value: 0 }];
}

/** What each portfolio met, took and left, added over everything it shares with the others. */
function usageLayout(panel: PlanPanelSpec): LayoutInput {
  const columns = [panel.before_column, panel.taken_column, panel.after_column];
  return {
    group_by: [panel.portfolio_column ?? "portfolio_id"],
    measures: columns.map((column) => ({ aggregate: "sum", column })),
  };
}

function usageIn({ frame }: View): ReadonlyMap<string, Usage> {
  const found = new Map<string, Usage>();
  const portfolios = frame?.groups[0];
  if (frame === null || portfolios === undefined) {
    return found;
  }
  const number = (column: number, row: number): number => {
    const cell = frame.columns[column]?.value(row);
    return cell?.kind === "number" ? cell.value : Number(cell?.kind === "integer" ? cell.value : 0);
  };
  for (let row = 0; row < frame.rowCount; row += 1) {
    const portfolio = portfolios.value(row);
    if (portfolio.kind === "text") {
      found.set(portfolio.value, {
        after: number(2, row),
        before: number(0, row),
        taken: number(1, row),
      });
    }
  }
  return found;
}

/** The format of an amount added over many resources, from the format of one: dollars shorten to millions. */
function sharedFormat(column: ColumnSpec | undefined): ValueFormat {
  return column?.name.endsWith("_usd") === true
    ? { abbreviate: "millions", decimals: 1, kind: "currency" }
    : { decimals: 0, kind: "number" };
}

function Planned({
  spec,
  run,
  panel,
  plan,
}: PanelProps<PlanPanelSpec> & { readonly plan: RunPlan }): ReactElement {
  const dataset = useRunDataset(run.id, panel.dataset);
  const usage = useView(dataset, usageLayout(panel), {
    viewport: { columnCount: 3, firstColumn: 0, firstRow: 0, rowCount: mostPortfolios },
  });
  const portfolios = plan.waves.flatMap((wave) => wave.flatMap((step) => step.portfolio_ids));
  const [picked, setPicked] = useState<string>();
  // The last to be decided is the one the plan did the most to.
  const chosen = picked ?? portfolios.at(-1) ?? "";
  const taken = datasetOf(spec, panel.dataset)?.columns.find(
    ({ name }) => name === panel.taken_column,
  );
  return (
    <div className="flex flex-col gap-5">
      <WaveDiagram
        chosen={chosen}
        format={sharedFormat(taken)}
        noun={spec.portfolio_noun ?? "portfolio"}
        onChoose={setPicked}
        plan={plan}
        usage={usageIn(usage)}
      />
      <div className="grid gap-5 xl:grid-cols-12">
        <section
          aria-label="What each step took"
          className={
            runnerMode
              ? "flex min-w-0 flex-col gap-2 xl:col-span-12"
              : "flex min-w-0 flex-col gap-2 xl:col-span-8"
          }
        >
          <h2 className="text-sm font-semibold">What each step took, wave by wave</h2>
          <div className="h-96">
            <Grid
              asOf={run.as_of_date}
              dataset={dataset}
              defaultLayout={takenLayout(spec, panel)}
              externalFilters={tookSome(panel)}
              label="What each step took, wave by wave"
              toolbar={{ group: false }}
            />
          </div>
        </section>
        {!runnerMode && spec.uses_state === true ? (
          <StateInspector
            chosen={chosen}
            format={sharedFormat(taken)}
            onChoose={setPicked}
            portfolios={portfolios}
            runId={run.id}
          />
        ) : null}
      </div>
    </div>
  );
}

function PlanPanel(props: PanelProps<PlanPanelSpec>): ReactElement {
  const { plan } = props.run;
  return (
    <PanelCard grows panel={props.panel}>
      {plan === null ? (
        <Alert variant="info">
          <AlertTitle>This run had no plan: each portfolio was solved on its own.</AlertTitle>
        </Alert>
      ) : (
        <Planned {...props} plan={plan} />
      )}
    </PanelCard>
  );
}

export { PlanPanel };
