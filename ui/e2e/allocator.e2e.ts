/* The model whose accounts share one inventory: its plan, what each account found, and what another plan changes. */

import { StateBefore } from "./answers.ts";

import { ask, drawn, expect, seededRun, tabsOf, test } from "./studio.ts";

test("the plan runs in three waves, and the last account finds what the others left", async ({
  page,
  request,
}) => {
  const run = await seededRun(request, "inst_allocator");
  await page.goto(`/models/inst_allocator/runs/${String(run.id)}`);
  await drawn(page);
  const plan = page.locator("[data-panel=waves]");
  await expect(plan.getByRole("heading", { name: /^Wave \d$/u })).toHaveText([
    "Wave 1",
    "Wave 2",
    "Wave 3",
  ]);

  const state = plan.getByRole("region", { name: "State before a portfolio" });
  const chosen = state.getByRole("combobox", { name: "What was left for" });
  await expect(chosen).toHaveValue("SHORT-DUR");
  const drawnOn = state.locator("tbody tr");
  await expect(drawnOn.first()).toBeVisible();
  const { resources } = await ask(
    request,
    `/api/runs/${String(run.id)}/state-before/SHORT-DUR`,
    StateBefore,
  );
  const depleted = resources.filter(({ at_start: start, left }) => left < start);
  expect(depleted.length).toBeGreaterThan(0);
  expect(resources.every(({ at_start: start, left }) => left >= 0 && left <= start)).toBe(true);
  await expect(drawnOn).toHaveCount(resources.length);
  const only = state.getByRole("switch", { name: "Only what had been drawn on" });
  await only.click();
  await expect(drawnOn).toHaveCount(depleted.length);

  // The first wave found everything as the run began.
  const first = (await chosen.locator("option").first().textContent()) ?? "";
  await plan.getByRole("button", { name: new RegExp(`^${first}`, "u") }).click();
  await expect(chosen).toHaveValue(first);
  await expect(state).toContainText("Nothing had been decided");
  await expect(only).toBeDisabled();
});

test("one pool against waves, trade by trade, without a sideways scroll", async ({
  page,
  request,
}) => {
  const base = await seededRun(request, "inst_allocator");
  const compare = await seededRun(request, "inst_allocator", "pooled");
  await page.goto(
    `/models/inst_allocator/diff?base=${String(base.id)}&compare=${String(compare.id)}`,
  );
  await expect(page.locator("[data-metric]").first()).toBeVisible();
  await expect(page.getByRole("main")).toContainText("Waves by priority");
  await expect(page.getByRole("main")).toContainText("One pool, pro rata");

  const trades = page.locator("[data-slot=card]").filter({ hasText: "Every change (" });
  await expect(trades).toContainText(/diff-\d+-\d+-trades\s*[\d,]+ rows/u);
  const scrolls = async (): Promise<number> =>
    trades.evaluate((card) =>
      Math.max(
        0,
        ...[...card.querySelectorAll("*")]
          .filter((each) => /auto|scroll/u.test(getComputedStyle(each).overflowX))
          .map((each) => each.scrollWidth - each.clientWidth),
      ),
    );
  expect(await scrolls()).toBeLessThanOrEqual(1);
  await trades.getByRole("button", { name: "Every column" }).click();
  await expect.poll(scrolls).toBeGreaterThan(1);
  await trades.getByRole("button", { name: "Key columns" }).click();
  await expect.poll(scrolls).toBeLessThanOrEqual(1);

  await page.getByRole("button", { name: "Swap" }).click();
  await expect(page).toHaveURL(
    new RegExp(`base=${String(compare.id)}&compare=${String(base.id)}`, "u"),
  );
  await expect(page.locator("[data-metric]").first()).toBeVisible();
});

test("a filter on one tab does not follow to another", async ({ page, request }) => {
  const run = await seededRun(request, "inst_allocator");
  const [, fit, orders] = await tabsOf(request, "inst_allocator");
  await page.goto(`/models/inst_allocator/runs/${String(run.id)}?tab=fit`);
  await drawn(page);
  const bar = page.getByRole("region", { name: "Filters of this tab" });
  await page
    .locator("[data-panel=accounts]")
    .getByRole("button", { name: /^Filter this tab by/u })
    .click();
  await page.getByRole("dialog").getByRole("button", { exact: true, name: "SHORT-DUR" }).click();
  await expect(bar.first()).toContainText("SHORT-DUR");
  await drawn(page);
  await page.getByRole("tab", { exact: true, name: orders?.title ?? "" }).click();
  await drawn(page);
  await expect(page.getByRole("main")).not.toContainText(/narrows \d+ panel/u);
  await page.getByRole("tab", { exact: true, name: fit?.title ?? "" }).click();
  await drawn(page);
});
