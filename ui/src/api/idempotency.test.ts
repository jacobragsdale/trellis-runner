import { expect, test } from "vite-plus/test";

import { submissionHeaders } from "./idempotency.ts";

test("retries share a key and a new submission gets a fresh key", () => {
  const request = { params: {} };
  const first = submissionHeaders(request);
  expect(submissionHeaders(request)).toEqual(first);
  expect(submissionHeaders({ ...request })).not.toEqual(first);
});
