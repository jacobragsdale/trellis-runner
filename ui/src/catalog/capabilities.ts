/* What a model can do that most cannot, as its badges say it. */

import type { ModelSummary } from "#api/client.ts";

/** A model with a plan solves its portfolios in waves; one with state shows each wave what the last one left. */
function capabilitiesOf(
  model: Pick<ModelSummary, "tags" | "uses_plan" | "uses_state">,
): readonly string[] {
  return [
    ...(model.uses_state ? ["Stateful waves"] : model.uses_plan ? ["Planned waves"] : []),
    ...model.tags.filter((tag) => tag !== "Waves"),
  ];
}

export { capabilitiesOf };
