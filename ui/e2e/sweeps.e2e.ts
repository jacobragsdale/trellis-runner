/* A sweep of one param: its frontier, how many accepted at each point, and a point made a run of its own. */

import { drawn, expect, runOf, test } from "./runner.ts";

test("a sweep draws its frontier, and a point of it becomes a run", async ({ page, request }) => {
  await page.goto("/models/ins_new_money/sweeps");
  await page.getByRole("button", { name: /^Sweep \d variants$/u }).click();
  await expect(page).toHaveURL(/\/sweeps\/\d+$/u);
  const sweep = Number(/\d+$/u.exec(page.url())?.[0]);
  const points = page.locator("[data-point]");
  await expect(page.getByRole("main")).toContainText("Completed", { timeout: 60_000 });
  await expect(points).toHaveCount(5);
  await expect(page.getByRole("columnheader", { name: "Accepted" })).toBeVisible();
  for (const text of await points.allInnerTexts()) {
    expect(text).toMatch(/\b[0-5] \/ 5\b/u);
  }
  // The tightest charge turns an insurer down, and its point must say so beside its yield.
  await expect(points.first()).toContainText("4 / 5");
  await expect(points.filter({ hasText: "Frontier" }).first()).toBeVisible();
  await expect(page.getByRole("main")).toContainText(/sweep-\d+\s*5 dots/u);

  await points
    .first()
    .getByRole("button", { name: /^Promote to run/u })
    .click();
  await expect(page).toHaveURL(/\/models\/ins_new_money\/runs\/\d+$/u);
  await expect(page.getByRole("region", { name: "The run shown" })).toContainText(
    `Promoted from sweep ${String(sweep)}`,
  );
  await drawn(page);
  const run = await runOf(request, Number(/\d+$/u.exec(page.url())?.[0]));
  expect(run.accepted_count).toBe(4);
  expect(run.rejected_count).toBe(1);

  await page.getByRole("link", { name: `sweep ${String(sweep)}` }).click();
  await expect(points.first().getByRole("link")).toBeVisible();
});
