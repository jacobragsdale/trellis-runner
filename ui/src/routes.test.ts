/* Every route of the studio, on its fixtures in fixtures/: one test each, which fails on a request nothing answers, an
 * error the page reports or logs, and what axe finds. `scripts/record_fixtures.py` records them. */

import { checkRoutes } from "@basis/ui/testing";

import { routeTree } from "#routes.ts";

import runFixture from "../fixtures/run.json";
import sweepFixture from "../fixtures/sweep.json";

const run = {
  modelId: runFixture.response.body.model_id,
  runId: String(runFixture.response.body.id),
};

checkRoutes(routeTree, {
  params: {
    "/models/$modelId/runs/$runId": run,
    "/models/$modelId/runs/$runId/blotter": run,
    "/models/$modelId/sweeps/$sweepId": {
      modelId: run.modelId,
      sweepId: String(sweepFixture.response.body.id),
    },
  },
});
