/* A sweep as a user sets it up: a saved run, and either one param over several values or several of the presets. */

import type { GridSweep, ParamFieldSpec, PresetSweep, ViewSpec } from "#api/client.ts";
import type { DraftValue } from "#launch/draft.ts";
import { fieldsOf } from "#launch/draft.ts";

const fewestValues = 2;
const mostVariants = 15;

interface SweepPlan {
  readonly mode: "grid" | "presets";
  readonly param: string;
  /** Each value has an id of its own, so that a row keeps its text while others are added and taken away. */
  readonly values: readonly { readonly id: number; readonly value: DraftValue }[];
  readonly presets: readonly string[];
}

function sweepable(spec: ViewSpec): readonly ParamFieldSpec[] {
  return fieldsOf(spec).filter((field) => field.sweepable === true);
}

/** The values a param starts with: those its spec suggests. */
function valuesOf(field: ParamFieldSpec | undefined): SweepPlan["values"] {
  return (field?.default_sweep_values ?? []).map((value, id) => ({ id, value }));
}

function planFor(spec: ViewSpec): SweepPlan {
  const fields = sweepable(spec);
  const first = fields.find(({ name }) => name === spec.sweep.default_param) ?? fields[0];
  return {
    mode: "grid",
    param: first?.name ?? "",
    presets: spec.presets.map(({ id }) => id),
    values: valuesOf(first),
  };
}

/** Why the plan cannot be sent, when it cannot. */
function heldBack(
  spec: ViewSpec,
  plan: SweepPlan,
  baseRunId: number | undefined,
): string | undefined {
  if (baseRunId === undefined) {
    return "Choose a run to start from.";
  }
  if (plan.mode === "presets") {
    return plan.presets.length === 0 ? "Choose at least one preset." : undefined;
  }
  const values = plan.values.map(({ value }) => value);
  if (values.length < fewestValues || values.length > mostVariants) {
    return `Give ${String(fewestValues)} to ${String(mostVariants)} values.`;
  }
  if (values.includes(null)) {
    return "Fill in every value, or take the empty ones away.";
  }
  const named = sweepable(spec).find(({ name }) => name === plan.param)?.control === "select";
  if (!named && values.some((value) => typeof value === "string")) {
    return "Put the value that is no number right first.";
  }
  return new Set(values).size === values.length ? undefined : "Two of the values are the same.";
}

function sweepRequestOf(plan: SweepPlan, baseRunId: number): GridSweep | PresetSweep {
  return plan.mode === "grid"
    ? {
        base_run_id: baseRunId,
        mode: "grid",
        param_name: plan.param,
        values: plan.values.map(({ value }) => value),
      }
    : { base_run_id: baseRunId, mode: "presets", preset_ids: [...plan.presets] };
}

export { heldBack, mostVariants, planFor, sweepable, sweepRequestOf, valuesOf };
export type { SweepPlan };
