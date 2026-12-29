/** Run after the API smoke against the same instance. Exercise the real Studio build. */
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
const studio = createRequire(new URL("../../trellis-studio/ui/package.json", import.meta.url));
const { chromium, expect } = studio("@playwright/test");
const [, , baseURL = "http://127.0.0.1:8821", token] = process.argv.filter((x) => x !== "--all");
const browser = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
try {
  const page = await browser.newPage({
    baseURL,
    viewport: { width: 1580, height: 1090 },
    httpCredentials: token
      ? { username: "demo", password: readFileSync(token, "utf8").trim() }
      : undefined,
  });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("response", (r) => {
    if (r.status() >= 400 && r.status() !== 401) errors.push([r.status(), r.url()]);
  });
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Orders", exact: true })).toHaveCount(0);
  const response = await page.request.get("/api/runs?limit=200");
  const { items } = await response.json();
  const run = items.find(
    (r) => r.model_id === "inst_allocator" && r.status === "Completed" && r.parent_run_id === null,
  );
  assert(run);
  await page.goto("/models/inst_allocator/runs/" + run.id);
  await expect(page.locator("[data-panel=waves]")).toContainText("Wave 3", { timeout: 20000 });
  await page.getByText("Run log", { exact: true }).click();
  await expect(page.getByText(/finished\s+Completed/).first()).toBeVisible();
  await page.getByText("Snapshot and results", { exact: true }).click();
  await expect(page.locator("a[download]").filter({ hasText: "analysis/proposals" })).toBeVisible();
  await page.getByRole("tab", { name: "Benchmark fit" }).click();
  await expect(page.getByRole("tab", { name: "Benchmark fit" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await page.getByRole("button", { name: "New run" }).click();
  const submission = page.waitForResponse(
    (r) => r.url().endsWith("/api/runs") && r.request().method() === "POST",
  );
  await page.getByRole("button", { name: /^Run 4 / }).click({ timeout: 8000 });
  const accepted = await submission;
  assert.equal(accepted.status(), 202, await accepted.text());
  const { id } = await accepted.json();
  await expect(page).toHaveURL(new RegExp("/runs/" + id + "(\\?|$)"));
  await expect(page.locator("[data-panel=waves]")).toContainText("Wave 3", { timeout: 60000 });
  console.log(
    "Pinned allocator panels, logs, results, tab change, browser launch and polling passed",
    id,
  );
  const failed = items.find(
    (r) =>
      r.model_id === "muni_ladder" && r.status === "Failed" && r.message.includes("parameters"),
  );
  if (failed) {
    await page.goto("/models/muni_ladder/runs/" + failed.id);
    await expect(page.getByText(/bonds_per_rung/).first()).toBeVisible();
    console.log("Invalid parameter details passed", failed.id);
  }
  const sweeps = (await (await page.request.get("/api/sweeps?model_id=inst_allocator")).json())
    .items;
  const completed = sweeps.find((s) => s.status === "Completed");
  assert(completed);
  await page.goto("/models/inst_allocator/sweeps/" + completed.id);
  await expect(page.locator("[data-point]")).toHaveCount(completed.variant_count);
  console.log("Sweep points passed", completed.id);
  if (process.argv.includes("--all")) {
    const models = await (await page.request.get("/api/models")).json();
    let count = 0;
    for (const model of models) {
      const current = items.find((x) => x.model_id === model.model_id && x.status === "Completed");
      assert(current);
      const spec = (await (await page.request.get("/api/runs/" + current.id + "/model")).json())
        .view_spec;
      await page.goto("/models/" + current.model_id + "/runs/" + current.id);
      for (const tab of spec.views) {
        const trigger = page.getByRole("tab", { name: tab.title, exact: true });
        await trigger.click({ timeout: 15000 });
        await expect(trigger).toHaveAttribute("aria-selected", "true");
        await expect(page.locator("[data-panel]:visible").first()).toBeVisible({ timeout: 15000 });
        count++;
      }
    }
    console.log("Mounted", count, "tabs across", models.length, "models");
  }
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
