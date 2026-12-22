/* A run's plan as it was solved: its waves from first to last, the steps of each, and what each took of what the
 * portfolios share. A portfolio is a button: it opens what was left when its turn came. */

import { ArrowRightIcon } from "@basis/ui";
import { sumPrecise } from "@basis/ui/numbers";
import { Fragment } from "react";
import type { ReactElement } from "react";

import type { PlanStep, RunPlan, ValueFormat } from "#api/client.ts";
import { Figure } from "#format/figure.tsx";
import { plural } from "#format/labels.ts";

/** What a portfolio's step met and took, over everything shared. */
interface Usage {
  readonly before: number;
  readonly taken: number;
  readonly after: number;
}

interface WaveDiagramProps {
  readonly plan: RunPlan;
  readonly usage: ReadonlyMap<string, Usage>;
  readonly format: ValueFormat;
  readonly noun: string;
  readonly chosen: string;
  readonly onChoose: (portfolioId: string) => void;
}

/** A wave's use of what is shared. Its steps start from the same state, so any one of them says what that was. */
function usageOf(wave: readonly PlanStep[], usage: ReadonlyMap<string, Usage>): Usage | undefined {
  const held = wave.flatMap((step) =>
    step.portfolio_ids.flatMap((portfolio) => usage.get(portfolio) ?? []),
  );
  const [first] = held;
  return first === undefined
    ? undefined
    : { ...first, taken: sumPrecise(held.map(({ taken }) => taken)) };
}

function Step({
  step,
  usage,
  format,
  chosen,
  onChoose,
}: Omit<WaveDiagramProps, "noun" | "plan"> & { readonly step: PlanStep }): ReactElement {
  const grouped = step.group_id !== null;
  return (
    <div
      className={
        grouped
          ? "flex flex-col gap-1.5 rounded-lg border border-dashed border-primary p-2"
          : "flex flex-col gap-1.5"
      }
    >
      {grouped ? (
        <p className="text-xs text-muted-foreground">Decided together: {step.group_id}</p>
      ) : null}
      {step.portfolio_ids.map((portfolio) => (
        <button
          aria-pressed={portfolio === chosen}
          className="flex w-full cursor-pointer items-baseline justify-between gap-3 rounded-md border border-border bg-card px-2.5 py-1.5 text-left text-sm outline-none hover:bg-muted focus-visible:outline-solid focus-visible:outline focus-visible:outline-ring aria-pressed:bg-selection"
          key={portfolio}
          onClick={() => {
            onChoose(portfolio);
          }}
          type="button"
        >
          <span className="font-medium">{portfolio}</span>
          <span className="text-xs text-muted-foreground">
            took <Figure format={format} value={usage.get(portfolio)?.taken} />
          </span>
        </button>
      ))}
    </div>
  );
}

function Meter({ used }: { readonly used: number }): ReactElement {
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
      <div
        className="h-full w-(--fill) rounded-full bg-primary"
        style={{ "--fill": `${String(used * 100)}%` }}
      />
    </div>
  );
}

function WaveDiagram(props: WaveDiagramProps): ReactElement {
  const { plan, usage, format, noun } = props;
  return (
    <ol className="flex items-stretch gap-3 overflow-x-auto pb-1">
      {plan.waves.map((wave, index) => {
        const total = usageOf(wave, usage);
        const count = wave.reduce((sum, step) => sum + step.portfolio_ids.length, 0);
        const name = `Wave ${String(index + 1)}`;
        return (
          <Fragment key={name}>
            {index === 0 ? null : (
              <li aria-hidden="true" className="flex items-center text-muted-foreground">
                <ArrowRightIcon className="size-4" />
              </li>
            )}
            <li className="flex min-w-60 flex-1 flex-col gap-2.5 rounded-lg border border-border bg-muted p-3">
              <div className="flex items-baseline justify-between gap-2">
                <h2 className="text-sm font-semibold">{name}</h2>
                <span className="text-xs text-muted-foreground">
                  {count} {plural(noun, count)}
                </span>
              </div>
              {total === undefined ? null : (
                <div className="flex flex-col gap-1">
                  <Meter used={total.before === 0 ? 0 : total.taken / total.before} />
                  <p className="flex flex-wrap justify-between gap-x-3 text-xs text-muted-foreground">
                    <span>
                      Found <Figure format={format} value={total.before} />
                    </span>
                    <span className="text-foreground">
                      took <Figure format={format} value={total.taken} />
                    </span>
                    <span>
                      left <Figure format={format} value={total.after} />
                    </span>
                  </p>
                </div>
              )}
              {wave.map((step) => (
                <Step {...props} key={step.portfolio_ids.join(" ")} step={step} />
              ))}
            </li>
          </Fragment>
        );
      })}
    </ol>
  );
}

export { WaveDiagram };
export type { Usage };
