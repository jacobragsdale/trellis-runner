/* A release reviewed in the browser: a faulty candidate that cannot be signed, and the corrected one, from its open
 * differences to its signed record. */

import type { Page } from "@playwright/test";

import { ReleaseCheckList, ReleaseRecord } from "./answers.ts";
import { ask, expect, idle, sideways, test } from "./runner.ts";

/** The check the demo started on a candidate. */
async function openCheck(page: Page, version: string): Promise<void> {
  await page.goto("/release-checks");
  await page.getByRole("link", { name: new RegExp(`${version}$`, "u") }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(version);
}

test("a candidate with a fault is not ready, and shows why", async ({ page, request }) => {
  await idle(request);
  await openCheck(page, "1.5.0-rc1");
  await expect(page.getByText("1.5.0-rc1 is not ready")).toBeVisible();
  await expect(page.locator("[data-check=newly_rejected]")).toContainText("Fails");
  await expect(page.locator("[data-difference]")).toHaveCount(7);
  await page.getByRole("button", { name: "Open LIFE-02 on 2026-10-14" }).click();
  const sheet = page.getByRole("dialog");
  await expect(sheet).toContainText("Accepted");
  await expect(sheet).toContainText("duration gap to policies is 0.602 yrs");
  await expect(sheet.getByRole("cell", { name: "Duration gap" })).toBeVisible();
  // The address opens the same difference for whoever it is sent to.
  await expect(page).toHaveURL(/portfolio=LIFE-02/u);
  await page.reload();
  await expect(sheet).toContainText("duration gap to policies is 0.602 yrs");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Sign off 1.5.0-rc1" })).toBeDisabled();
  expect(await sideways(page)).toBe(0);
});

test("a reviewer marks the differences, tries a change and signs the candidate off", async ({
  page,
  request,
}) => {
  await idle(request);
  await openCheck(page, "1.5.0-rc2");
  await expect(page.getByText("1.5.0-rc2 needs review")).toBeVisible();
  const sign = page.getByRole("button", { name: "Sign off 1.5.0-rc2" });
  await expect(sign).toBeDisabled();

  await page.getByRole("button", { name: "Open LIFE-05 on 2026-10-14" }).click();
  await page.getByRole("dialog").getByLabel("Your note").fill("Is this inflow large?");
  await page.getByRole("button", { name: "Mark a problem" }).click();
  await expect(page.getByText("1.5.0-rc2 is not ready")).toBeVisible();
  await page.keyboard.press("Escape");

  await page.getByLabel("Choose every difference shown").click();
  await page.getByRole("button", { name: "Mark 7 chosen" }).click();
  await page.getByRole("dialog").getByLabel("Your note").fill("Fewer, larger purchases.");
  await page.getByRole("button", { name: "Mark expected" }).click();
  await expect(page.locator("[data-difference]").filter({ hasText: "Expected" })).toHaveCount(7);

  await page.getByLabel("Portfolio", { exact: true }).selectOption("LIFE-02");
  const cap = page.locator("[data-param=max_naic2_pct]").getByRole("textbox");
  await cap.fill("20%");
  await cap.blur();
  await page.getByRole("button", { name: "Run on 1.5.0-rc2" }).click();
  await expect(page.getByRole("region", { name: "Trial result" })).toContainText(
    "NAIC 2 cap from 45% to 20%",
    { timeout: 30_000 },
  );

  for (const label of ["Few results change", "The release note explains", "The purchases look"]) {
    await page.getByRole("button", { name: new RegExp(`^Answer: ${label}`, "u") }).click();
    await page.getByRole("dialog").getByLabel("Your note").fill("Read and agreed.");
    await page.getByRole("button", { name: "Yes, it passes" }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
  }
  await expect(page.getByText("1.5.0-rc2 is ready to sign off")).toBeVisible();
  await page.getByLabel("Note for the record").fill("Ready for the next release window.");
  await sign.click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Sign off" }).click();
  await expect(page.getByText("1.5.0-rc2 is signed off by demo")).toBeVisible();
  // Nothing is left to change.
  await expect(
    page.getByRole("button", { name: /^(?:Mark|Change|Answer|Sign off|Run on)/u }),
  ).toHaveCount(0);

  await page.getByRole("link", { name: "Open the signed record" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("signed off");
  await expect(page.getByRole("main")).toContainText("Ready for the next release window.");
  const { items } = await ask(request, "/api/release-checks", ReleaseCheckList);
  const signed = items.find(({ sign_off: held }) => held !== null);
  const record = await ask(
    request,
    `/api/release-checks/${String(signed?.id)}/record`,
    ReleaseRecord,
  );
  expect(record.candidate.version).toBe("1.5.0-rc2");
  await expect(page.getByRole("main")).toContainText(record.candidate.image);
});

test("a check of fewer days starts from the form", async ({ page }) => {
  await page.goto("/release-checks");
  await expect(page.getByLabel(/^Candidate, against live/u)).toHaveValue("1.5.0-rc2");
  // Other tests run the latest day too, so this one leaves it out.
  for (const day of [/2026-10-12/u, /2026-10-16/u]) {
    await page.getByRole("checkbox", { checked: true, name: day }).click();
  }
  await page.getByRole("button", { name: "Check 3 saved runs" }).click();
  await expect(page).toHaveURL(/\/release-checks\/\d+$/u);
  await expect(page.getByText("1.5.0-rc2 needs review")).toBeVisible({ timeout: 60_000 });
  await expect(page.locator("[data-difference]")).toHaveCount(4);
});
