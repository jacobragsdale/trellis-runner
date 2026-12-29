/* What a user has set in the sheet that starts a run, before it is asked for: every param's value, by its name. */

import type { ParamFieldSpec, ParamPreset, ParamsCandidate, ViewSpec } from "#api/client.ts";
import { isParamInput } from "#format/value-text.ts";
import type { ParamInput } from "#format/value-text.ts";

/** Where a run starts from: the model's own presets, a saved run's params on today's data, or a saved run whole, on the
 * data it had. */
type LaunchMode = "clone" | "new" | "replay";

/** A param's value in the form. Null is a field the user has emptied. */
type DraftValue = ParamInput | null;

type DraftParams = Readonly<Record<string, DraftValue>>;

function fieldsOf(spec: ViewSpec): readonly ParamFieldSpec[] {
  return spec.params_ui.flatMap((group) => group.fields);
}

/** What `params` holds at a dotted path. */
function atPath(params: Readonly<Record<string, unknown>>, path: string): unknown {
  let held: unknown = params;
  for (const name of path.split(".")) {
    if (typeof held !== "object" || held === null) {
      return undefined;
    }
    held = Object.entries(held).find(([key]) => key === name)?.[1];
  }
  return held;
}

/** Every param's value: `given` where it holds one, and the model's default where it does not. */
function draftOf(spec: ViewSpec, given: Readonly<Record<string, unknown>>): DraftParams {
  return Object.fromEntries(
    fieldsOf(spec).map((field) => {
      // A preset names a nested param by its path, and a saved run holds it within its group.
      const held = given[field.name] ?? atPath(given, field.name);
      return [field.name, isParamInput(held) ? held : field.default];
    }),
  );
}

/** The preset whose params these are, if they are one's. */
function presetOf(spec: ViewSpec, params: DraftParams): ParamPreset | undefined {
  return spec.presets.find((preset) => {
    const whole = draftOf(spec, preset.params);
    return fieldsOf(spec).every(({ name }) => whole[name] === params[name]);
  });
}

/** The names of the params that differ between two drafts. */
function changedBetween(before: DraftParams, after: DraftParams): readonly string[] {
  return Object.keys(after).filter((name) => before[name] !== after[name]);
}

/** The draft as the API takes it. An emptied field is sent as null, for the API to refuse by name. */
function candidateOf(params: DraftParams): ParamsCandidate {
  return { params: { ...params } };
}

export { atPath, candidateOf, changedBetween, draftOf, fieldsOf, presetOf };
export type { DraftParams, DraftValue, LaunchMode };
