/* The book of a thousand clients, from the catalogue to its orders and back. */

import { readFile } from "node:fs/promises";

import { ProposalPage } from "./answers.ts";

import { ask, drawn, expect, seededRun, test } from "./studio.ts";

const clients = "1,000";
const proposals = 8281;

test("the catalogue narrows to the ladder and opens it", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("searchbox", { name: "Search models" }).fill("ladder builder");
  await expect(page.locator("[data-model]")).toHaveCount(1);
  await expect(page).toHaveURL(/q=ladder/u);
  await page
    .locator("[data-model=muni_ladder]")
    .getByRole("link", { name: "Ladder" })
    .first()
    .click();
  await expect(page).toHaveURL(/\/models\/muni_ladder$/u);
  await drawn(page);
  await expect(page.getByRole("region", { name: "The run shown" })).toContainText(
    `of ${clients} clients accepted`,
  );
});

test("a click on a rung narrows the tab, and Escape widens it", async ({ page, request }) => {
  const run = await seededRun(request, "muni_ladder");
  await page.goto(`/models/muni_ladder/runs/${String(run.id)}?tab=ladder`);
  await drawn(page);
  const bar = page.getByRole("region", { name: "Filters of this tab" });
  const states = page.locator("[data-panel=state_rung]");
  const orders = page.locator("[data-panel=trade_grid]");
  await expect(orders).toContainText("8,281 rows");
  const height = (await bar.boundingBox())?.height;

  const canvas = page.locator("[data-panel=rungs] canvas").first();
  const box = await canvas.boundingBox();
  if (box === null) {
    throw new Error("The chart of the rungs has no box.");
  }
  await canvas.click({ position: { x: box.width * 0.22, y: box.height * 0.7 } });
  await expect(bar).toContainText(/narrows \d+ panels/u);
  await expect(orders).not.toContainText("8,281 rows");
  await drawn(page);
  await expect(states).toBeVisible();
  expect((await bar.boundingBox())?.height).toBe(height);

  await page.keyboard.press("Escape");
  await expect(bar).not.toContainText("narrows");
  await expect(orders).toContainText("8,281 rows");
});

test("a yield floor turns 187 clients down, each with a reason", async ({ page }) => {
  await page.goto("/models/muni_ladder?launch=new");
  const sheet = page.getByRole("dialog");
  await sheet.getByRole("button", { name: /^Yield floor/u }).click();
  await expect(sheet).toContainText("It is tight enough to turn some portfolios down, by design.");
  await sheet.getByRole("button", { name: `Run ${clients} clients` }).click();
  await expect(page).toHaveURL(/\/models\/muni_ladder\/runs\/\d+$/u);
  await expect(page.getByRole("alert").filter({ hasText: "turned down" })).toContainText(
    `The rules turned down 187 of ${clients} clients`,
    { timeout: 60_000 },
  );
  await drawn(page);
  await expect(page.getByText("The model's code failed")).toHaveCount(0);

  await page.getByRole("button", { name: "Inspect the rejected" }).click();
  const inspector = page.getByRole("dialog");
  await expect(inspector.getByRole("button", { name: "Rejected (187)" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  const rows = inspector.locator("tbody tr");
  await expect(rows.first()).toContainText(/tax-equivalent yield/iu);
  for (const text of await rows.allInnerTexts()) {
    expect(text).toContain("Rejected");
    expect(text).not.toMatch(/Error|nan|undefined/u);
    // A reason that gives two numbers gives two that differ.
    const [is, asked] = /is ([\d.]+)%, under the ([\d.]+)%/u.exec(text)?.slice(1) ?? ["", "-"];
    expect(is).not.toBe(asked);
  }
  await page.keyboard.press("Escape");
  await expect(inspector).toHaveCount(0);
});

test("the blotter of 8,281 rows searches, turns its pages and exports what it shows", async ({
  page,
  request,
}) => {
  const run = await seededRun(request, "muni_ladder");
  expect(run.proposal_count).toBe(proposals);
  await page.goto(`/models/muni_ladder/runs/${String(run.id)}/blotter`);
  const rows = page.locator("[data-proposal]");
  await expect(rows.first()).toBeVisible();
  const main = page.getByRole("main");
  await expect(main).toContainText("of 8,281");
  const first = await rows.first().getAttribute("data-proposal");

  await page.getByRole("button", { name: /next/iu }).click();
  await expect(page).toHaveURL(/page=2/u);
  await expect(rows.first()).not.toHaveAttribute("data-proposal", first ?? "");

  await page.getByRole("searchbox", { name: "Search proposals" }).fill("water");
  await expect(page).not.toHaveURL(/page=2/u);
  await expect(main).not.toContainText("of 8,281");
  await expect(rows.first()).toContainText(/water/iu);
  const { filtered_count: found } = await ask(
    request,
    `/api/runs/${String(run.id)}/proposals?search=water&limit=1`,
    ProposalPage,
  );
  expect(found).toBeGreaterThan(0);
  expect(found).toBeLessThan(proposals);

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name: "Export CSV of these proposals" }).click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/\.csv$/u);
  const csv = await readFile(await download.path(), "utf8");
  const lines = csv.trimEnd().split(/\r?\n/u);
  expect(lines[0]).toContain("proposal_id");
  expect(lines).toHaveLength(found + 1);
});

test("orders from the big book are placed, listed and cancelled", async ({ page, request }) => {
  const run = await seededRun(request, "muni_ladder");
  await page.goto(`/models/muni_ladder/runs/${String(run.id)}/blotter`);
  const rows = page.locator("[data-proposal]");
  for (const place of [0, 1, 2]) {
    await rows.nth(place).getByRole("checkbox").click();
  }
  const batch = page.getByRole("region", { name: "The batch" });
  await batch.getByRole("button", { name: "Send ladder orders" }).click();
  await expect(page.getByText("3 orders placed")).toBeVisible();
  await expect(rows.first()).toContainText(/Order \d+:/u);

  await page.goto("/orders?model=muni_ladder");
  await page.getByRole("checkbox", { name: "Choose every active order on this page" }).click();
  await page.getByRole("button", { name: "Cancel selected" }).click();
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: /^Cancel 3 orders/u })
    .click();
  await expect(page.getByText("3 orders cancelled")).toBeVisible();
  await expect(page.getByRole("tab", { name: "Cancelled (3)" })).toBeVisible();
});
