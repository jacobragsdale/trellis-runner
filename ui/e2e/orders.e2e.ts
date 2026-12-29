/* Paper orders: what the blotter refuses, what a double click does, and what a cancel gives back. */

import type { Locator, Page } from "@playwright/test";

import { OrderPage, ProposalPage } from "./answers.ts";
import type { RunDetailOutput } from "./answers.ts";

import { ask, expect, newRun, test } from "./runner.ts";

async function openBlotter(page: Page, run: RunDetailOutput): Promise<Locator> {
  await page.goto(`/models/${run.model_id}/runs/${String(run.id)}/blotter`);
  const rows = page.locator("[data-proposal]");
  await expect(rows.first()).toBeVisible();
  return rows;
}

const heights = async (rows: Locator): Promise<number[]> =>
  rows.evaluateAll((all) => all.map((row) => row.getBoundingClientRect().height));

test("a limit outside the guardrails is refused in its row, which keeps its height", async ({
  page,
  request,
}) => {
  const rows = await openBlotter(page, await newRun(request, "taxable_cash"));
  const batch = page.getByRole("region", { name: "The batch" });
  const send = batch.getByRole("button", { name: "Send purchases" });
  const before = await heights(rows);
  await rows.nth(0).getByRole("checkbox").click();
  await rows.nth(1).getByRole("checkbox").click();
  await expect(send).toBeEnabled();
  const limit = rows.nth(1).getByRole("textbox", { name: /^Limit of/u });
  const asked = await limit.inputValue();
  for (const [wrong, says] of [
    ["1", /^From [\d.]+ to [\d.]+\.$/u],
    ["", "Give a limit."],
    ["cheap", "This is not a price."],
  ] as const) {
    await limit.fill(wrong);
    await limit.blur();
    await expect(rows.nth(1).getByRole("alert")).toHaveText(says);
    await expect(limit).toHaveAttribute("aria-invalid", "true");
    await expect(send).toHaveAttribute("aria-disabled", "true");
    expect(await heights(rows)).toEqual(before);
  }
  await limit.fill(asked);
  await limit.blur();
  await expect(rows.nth(1).getByRole("alert")).toHaveCount(0);
  await expect(send).toBeEnabled();
  const size = rows.nth(0).getByRole("textbox", { name: /^Size of/u });
  await size.fill("999999999999");
  await size.blur();
  await expect(rows.nth(0).getByRole("alert")).toContainText("No more than the $");
  expect(await heights(rows)).toEqual(before);
});

test("a batch pressed twice is placed once, and a cancel gives its proposal back", async ({
  page,
  request,
}) => {
  const run = await newRun(request, "taxable_cash");
  const rows = await openBlotter(page, run);
  const proposal = await rows.nth(1).getAttribute("data-proposal");
  for (const place of [0, 1, 2]) {
    await rows.nth(place).getByRole("checkbox").click();
  }
  const sent: string[] = [];
  page.on("request", (each) => {
    if (each.method() === "POST" && new URL(each.url()).pathname === "/api/orders") {
      sent.push(each.postData() ?? "");
    }
  });
  const send = page.getByRole("button", { name: "Send purchases" });
  // Both presses land before the page has drawn the first: the fastest double click there is.
  await send.evaluate((button: HTMLButtonElement) => {
    button.click();
    button.click();
  });
  await expect(page.getByText("3 orders placed")).toBeVisible();
  await expect(rows.nth(1)).toContainText(/Order \d+:/u);
  await expect(page.getByText("Nothing was ordered")).toHaveCount(0);
  expect(sent).toHaveLength(1);
  const { items } = await ask(request, `/api/orders?run_id=${String(run.id)}&limit=100`, OrderPage);
  expect(items).toHaveLength(3);
  const order = items.find((each) => each.proposal_id === proposal);

  await page.getByRole("link", { name: "Orders" }).click();
  await expect(page).toHaveURL(/\/orders$/u);
  await page.getByRole("button", { name: `Cancel order ${String(order?.id)}` }).click();
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: /^Cancel 1 order/u })
    .click();
  await expect(page.getByText("1 order cancelled")).toBeVisible();

  await openBlotter(page, run);
  const freed = page.locator(`[data-proposal="${proposal ?? ""}"]`);
  await expect(freed).toContainText("Cancelled");
  await freed.getByRole("checkbox").click();
  await send.dblclick();
  await expect(page.getByText("1 order placed")).toBeVisible();
  await expect(freed).toContainText(/Order \d+:/u);
  expect(sent).toHaveLength(2);
});

test("a proposal ordered elsewhere refuses the whole batch, and the batch is kept", async ({
  page,
  request,
  watched,
}) => {
  watched.expectRefusal(/^\/api\/orders$/u, 409);
  const run = await newRun(request, "taxable_cash");
  const rows = await openBlotter(page, run);
  await rows.nth(0).getByRole("checkbox").click();
  await rows.nth(1).getByRole("checkbox").click();
  const { items } = await ask(
    request,
    `/api/runs/${String(run.id)}/proposals?limit=1`,
    ProposalPage,
  );
  const [first] = items;
  expect(first?.proposal_id).toBe(await rows.nth(0).getAttribute("data-proposal"));
  const taken = await request.post("/api/orders", {
    data: {
      idempotency_key: crypto.randomUUID(),
      run_id: run.id,
      tickets: [
        {
          face_usd: first?.face_usd,
          limit_price: first?.limit_price,
          portfolio_id: first?.portfolio_id,
          proposal_id: first?.proposal_id,
          side: first?.side,
        },
      ],
    },
  });
  expect(taken.status()).toBe(201);
  await page.getByRole("button", { name: "Send purchases" }).click();
  await expect(page.getByRole("alert").first()).toContainText(/Nothing was ordered|already/u);
  await expect(page.getByRole("region", { name: "The batch" })).toContainText("Tickets2");
  const held = await ask(request, `/api/orders?run_id=${String(run.id)}`, OrderPage);
  expect(held.items).toHaveLength(1);
});

test("everything unordered goes in at once, all of it or none", async ({ page, request }) => {
  const run = await newRun(request, "taxable_cash");
  await openBlotter(page, run);
  await page
    .getByRole("button", { name: `Order all ${String(run.proposal_count)} unordered` })
    .click();
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: `Place ${String(run.proposal_count)} orders` })
    .dblclick();
  await expect(page.getByText(`${String(run.proposal_count)} orders placed`)).toBeVisible();
  const { filtered_count: count } = await ask(
    request,
    `/api/orders?run_id=${String(run.id)}&limit=1`,
    OrderPage,
  );
  expect(count).toBe(run.proposal_count);
  await expect(page.getByRole("button", { name: /^Order all 0 unordered/u })).toBeDisabled();
});
