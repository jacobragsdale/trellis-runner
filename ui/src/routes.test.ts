/* Every route of the studio, on its fixtures in fixtures/: one test each, which fails on a request nothing answers, an
 * error the page reports or logs, and what axe finds. `scripts/record_fixtures.py` records them. */

import { checkRoutes } from "@basis/ui/testing";

import { routeTree } from "#routes.ts";

/** The run and the sweep the recorder leaves on a studio that started empty: its seeds always have the same ids. */
const run = { modelId: "inst_allocator", runId: "13" };

checkRoutes(routeTree, {
  params: {
    "/models/$modelId/runs/$runId": run,
    "/models/$modelId/runs/$runId/blotter": run,
    "/models/$modelId/sweeps/$sweepId": { modelId: run.modelId, sweepId: "1" },
  },
});
