/* The sheet that starts a run: what it refuses as it is typed, and a run watched from the queue to its page. */

import { RunDetail, RunPage } from "./answers.ts";
import { ask, drawn, expect, idle, runOf, seededRun, startRun, test } from "./studio.ts";

test("a param out of its range is refused as it is typed, and put right", async ({ page }) => {
  await page.goto("/models/taxable_cash?launch=new");
  const sheet = page.getByRole("dialog");
  const run = sheet.getByRole("button", { name: /^Run \d+ accounts?$/u });
  await expect(run).toBeEnabled();
  const param = sheet
    .locator("[data-param]")
    .filter({ has: page.getByRole("textbox") })
    .first();
  const field = param.getByRole("textbox");
  const was = await field.inputValue();
  for (const wrong of ["-5", "999999999", "lots"]) {
    await field.fill(wrong);
    await field.blur();
    await expect(field).toHaveAttribute("aria-invalid", "true");
    await expect(param.getByRole("alert")).not.toBeEmpty();
    await expect(run).toHaveAttribute("aria-disabled", "true");
  }
  await param.getByRole("button", { name: /^Put .* back to/u }).click();
  await expect(field).toHaveValue(was);
  await expect(field).not.toHaveAttribute("aria-invalid", "true");
  await expect(run).toBeEnabled();
  await page.keyboard.press("Escape");
  await expect(sheet).toHaveCount(0);
  await expect(page).not.toHaveURL(/launch/u);
});

test("a run waits its turn, is solved, and fills its page in by itself", async ({
  page,
  request,
}) => {
  const base = await seededRun(request, "taxable_cash");
  await page.goto(`/models/taxable_cash/runs/${String(base.id)}?launch=new`);
  const sheet = page.getByRole("dialog");
  await sheet.getByRole("button", { name: "Reach for carry" }).click();
  await sheet.getByRole("textbox", { name: "Label, if you want one" }).fill("Carry, watched");
  // A book of a thousand goes ahead of it, so that there is a queue to wait in.
  await startRun(request, { model_id: "muni_ladder", params: {} });
  await sheet.getByRole("button", { name: /^Run \d+ accounts$/u }).click();
  await expect(page).toHaveURL(/\/models\/taxable_cash\/runs\/\d+$/u);
  await expect(page.getByText("is waiting its turn")).toBeVisible();
  await expect(page.getByRole("region", { name: "The run shown" })).toContainText("Queued");

  await expect(page.getByRole("region", { name: "The run shown" })).toContainText("Completed", {
    timeout: 60_000,
  });
  await expect(page.getByText("is waiting its turn")).toHaveCount(0);
  await expect(page.getByRole("main")).toContainText("Carry, watched");
  await drawn(page);
});

test("a running book says so, and its blotter says there is nothing yet", async ({
  page,
  request,
}) => {
  const id = await startRun(request, { model_id: "muni_ladder", params: {} });
  await page.goto(`/models/muni_ladder/runs/${String(id)}`);
  await expect(page.getByText("Solving 1,000 clients")).toBeVisible();
  await expect(page.getByRole("region", { name: "The run shown" })).toContainText("Running");
  await page.goto(`/models/muni_ladder/runs/${String(id)}/blotter`);
  await expect(page.getByText("No proposals yet")).toBeVisible();
  await expect(page.locator("[data-proposal]").first()).toBeVisible({ timeout: 60_000 });
});

test("a run that turned clients down is replayed with looser params, on its own inputs", async ({
  page,
  request,
}) => {
  const strict = await startRun(request, {
    model_id: "ins_new_money",
    params: { max_new_c1_pct: 0.003 },
  });
  await idle(request);
  await page.goto(`/models/ins_new_money/runs/${String(strict)}`);
  await expect(page.getByRole("alert")).toContainText("The rules turned down");
  await page.getByRole("button", { name: "Tweak params & replay" }).first().click();
  const sheet = page.getByRole("dialog");
  await expect(sheet).toContainText("A replay solves the same 5 insurers");
  const ceiling = sheet.locator("[data-param=max_new_c1_pct]").getByRole("textbox");
  await ceiling.fill("0.9%");
  await ceiling.blur();
  await sheet.getByRole("button", { name: "Replay 5 insurers" }).click();
  await expect(page).toHaveURL(
    (url) => /\/runs\/\d+$/u.test(url.pathname) && !url.pathname.endsWith(`/${String(strict)}`),
  );
  await expect(page.getByRole("region", { name: "The run shown" })).toContainText(
    /5 of 5 insurers accepted.*Replay of TS-/u,
  );
  await drawn(page);
  const replay = await runOf(request, Number(/\d+$/u.exec(page.url())?.[0]));
  expect(replay.parent_run_id).toBe(strict);
  expect(replay.params["max_new_c1_pct"]).toBe(0.009);
});

test("a full queue refuses a run, and the sheet says why and keeps what was set", async ({
  page,
  request,
  watched,
}) => {
  watched.expectRefusal(/^\/api\/runs$/u, 429);
  await page.goto("/models/taxable_cash?launch=new");
  const sheet = page.getByRole("dialog");
  await sheet.getByRole("button", { name: "Reach for carry" }).click();
  await startRun(request, { model_id: "muni_ladder", params: {} });
  const small = { model_id: "taxable_cash", params: {} };
  let status = 202;
  for (let sent = 0; status === 202 && sent < 12; sent += 1) {
    status = (await request.post("/api/runs", { data: small })).status();
  }
  expect(status).toBe(429);
  await sheet.getByRole("button", { name: /^Run \d+ accounts$/u }).click();
  await expect(sheet.getByRole("alert")).toContainText(/queue|waiting/iu);
  await expect(sheet.getByRole("button", { name: "Reach for carry" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await idle(request);
  await sheet.getByRole("button", { name: /^Run \d+ accounts$/u }).click();
  await expect(page).toHaveURL(/\/runs\/\d+$/u);
  await drawn(page);
});

test("a double click on Run starts one run", async ({ page, request }) => {
  await page.goto("/models/ins_new_money?launch=new");
  const count = async (): Promise<number> =>
    (await ask(request, "/api/runs?model_id=ins_new_money&limit=1", RunPage)).filtered_count;
  const before = await count();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: /^Run \d+ insurers$/u })
    .evaluate((button: HTMLButtonElement) => {
      button.click();
      button.click();
    });
  await expect(page).toHaveURL(/\/runs\/\d+$/u);
  await idle(request);
  await drawn(page);
  expect(await count()).toBe(before + 1);
});

test("a fault in a model's code is told apart from a decision", async ({ page, request }) => {
  const run = await seededRun(request, "taxable_cash");
  // No model has a fault to show, so the API's answer is given one on its way to the page.
  await page.route(`**/api/runs/${String(run.id)}`, async (route) => {
    const answer = await route.fetch();
    const changed = RunDetail.parse(await answer.json());
    await route.fulfill({
      json: {
        ...changed,
        accepted_count: run.accepted_count - 2,
        fault_count: 1,
        rejected_count: 1,
        status: "Partial",
        top_rejection_reasons: [
          {
            count: 1,
            example: "ZeroDivisionError: division by zero",
            is_fault: true,
            portfolio_ids: ["CASH-01"],
            reason: "ZeroDivisionError: division by zero",
          },
          {
            count: 1,
            example: "duration is off its benchmark",
            is_fault: false,
            portfolio_ids: ["CASH-02"],
            reason: "duration is off its benchmark",
          },
        ],
      },
      response: answer,
    });
  });
  await page.goto(`/models/taxable_cash/runs/${String(run.id)}`);
  const fault = page.getByRole("alert").filter({ hasText: "The model's code failed on 1 account" });
  await expect(fault).toContainText("This is a fault to fix, not a decision.");
  await expect(fault).toContainText("ZeroDivisionError: division by zero: CASH-01");
  const decision = page.getByRole("alert").filter({ hasText: "The rules turned down 1 of" });
  await expect(decision).toContainText("CASH-02");
  await expect(decision).not.toContainText("ZeroDivisionError");
  await fault.getByRole("button", { name: "Inspect the faults" }).click();
  await expect(
    page.getByRole("dialog").getByRole("button", { name: /\(1\)$/u, pressed: true }),
  ).toBeVisible();
});
