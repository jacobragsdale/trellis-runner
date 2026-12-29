/* Addresses, the keyboard, a narrow window and a reader who asked for less motion. */

import { drawn, expect, modelIds, seededRun, sideways, test } from "./runner.ts";

test("an address opens its tab, survives a reload, and Back and Forward retrace the way", async ({
  page,
  request,
}) => {
  const run = await seededRun(request, "muni_ladder");
  const workspace = `/models/muni_ladder/runs/${String(run.id)}`;
  await page.goto(`${workspace}?tab=ladder`);
  const tab = page.getByRole("tab", { name: "Ladder and rungs" });
  await expect(tab).toHaveAttribute("aria-selected", "true");
  await drawn(page);
  await page.reload();
  await expect(tab).toHaveAttribute("aria-selected", "true");
  await drawn(page);

  await page.getByRole("link", { name: "Blotter (8,281)" }).click();
  await expect(page.locator("[data-proposal]").first()).toBeVisible();
  await page.getByRole("link", { name: "Runs" }).click();
  await expect(page).toHaveURL(/\/runs$/u);
  await page.goBack();
  await expect(page).toHaveURL(/\/blotter$/u);
  await expect(page.locator("[data-proposal]").first()).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL(/tab=ladder$/u);
  await expect(tab).toHaveAttribute("aria-selected", "true");
  await drawn(page);
  await page.goForward();
  await expect(page).toHaveURL(/\/blotter$/u);
  await expect(page.locator("[data-proposal]").first()).toBeVisible();
});

test("a filtered blotter is an address of its own", async ({ page, request }) => {
  const run = await seededRun(request, "muni_tlh");
  await page.goto(`/models/muni_tlh/runs/${String(run.id)}/blotter?side=Sell&q=tlh-03`);
  const rows = page.locator("[data-proposal]");
  await expect(rows.first()).toBeVisible();
  for (const text of await rows.allInnerTexts()) {
    expect(text).toMatch(/\bSell\b/u);
    expect(text).toContain("TLH-03");
  }
  await page.reload();
  await expect(page.getByRole("searchbox", { name: "Search proposals" })).toHaveValue("tlh-03");
});

for (const [what, address, refused] of [
  ["a model", "/models/no_such_model", /^\/api\/models\/no_such_model/u],
  ["a run", "/models/muni_ladder/runs/999999", /^\/api\/runs\/999999/u],
  ["a sweep", "/models/ins_new_money/sweeps/999999", /^\/api\/sweeps\/999999/u],
  ["a blotter", "/models/muni_ladder/runs/999999/blotter", /^\/api\/runs\/999999/u],
] as const) {
  test(`the address of ${what} that is not there says so`, async ({ page, watched }) => {
    watched.expectRefusal(refused, 404);
    watched.expectRefusal(refused, 422);
    await page.goto(address);
    await expect(page.getByRole("main")).toContainText(/no .*(model|run|sweep)|not found/iu);
    await expect(page.getByRole("link", { name: "Runs" })).toBeVisible();
    await expect(page.getByRole("main")).not.toContainText(/undefined|\[object|TypeError/u);
  });
}

for (const address of [
  "/nowhere",
  "/models/muni_ladder/runs/abc",
  "/models/muni_ladder/runs/-1",
  "/models/muni_ladder/runs/1.5/blotter",
  "/models/muni_ladder/runs/99999999999999999999",
  "/models/ins_new_money/sweeps/first",
]) {
  test(`${address} is no page, and says so in words`, async ({ page }) => {
    await page.goto(address);
    await expect(page.getByRole("main")).toContainText("Page not found");
    await page.getByRole("link", { name: "Go to the start page" }).click();
    await expect(page.locator("[data-model]")).toHaveCount(modelIds.length);
  });
}

test("a record under another model's address opens under its own", async ({ page, request }) => {
  const base = await seededRun(request, "muni_ladder");
  const compare = await seededRun(request, "muni_ladder", "high_quality");
  const run = `runs/${String(base.id)}`;
  const pair = `diff?base=${String(base.id)}&compare=${String(compare.id)}`;
  for (const [address, heading] of [
    [`${run}?tab=ladder`, "Ladder Builder"],
    [`${run}/blotter?side=Buy`, "Muni Ladder blotter"],
    [pair, "Compare Muni Ladder runs"],
  ] as const) {
    await page.goto(`/models/muni_tlh/${address}`);
    await expect(page.getByRole("heading", { level: 1 })).toContainText(heading);
    await expect(page).toHaveURL((url) => url.pathname.startsWith("/models/muni_ladder/"));
  }
  await expect(page.locator("[data-metric]").first()).toBeVisible();
});

test("the keyboard opens the palette, a model and a search, and Escape leaves them", async ({
  page,
}) => {
  await page.goto("/");
  await expect(page.locator("[data-model]")).toHaveCount(modelIds.length);
  await page.keyboard.press("/");
  await expect(page.getByRole("searchbox", { name: "Search models" })).toBeFocused();
  await page.keyboard.press("Control+k");
  const palette = page.getByRole("dialog");
  await expect(palette).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(palette).toHaveCount(0);
  await page.keyboard.press("Control+k");
  // It takes the focus within a frame, which a script can type ahead of and a person cannot.
  await expect(palette.getByRole("combobox")).toBeFocused();
  await page.keyboard.type("LDI");
  await expect(palette.getByRole("option").first()).toContainText("LDI Hedge");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/models\/inst_ldi$/u);
  await expect(palette).toHaveCount(0);
  await drawn(page);

  await page.keyboard.press("/");
  const focused = page.locator(":focus");
  await expect(focused).toHaveAttribute("type", "search");
  expect(await focused.evaluate((box) => box.closest("[data-panel]") !== null)).toBe(true);
  // In a search a slash is a letter.
  await page.keyboard.type("a/b");
  await expect(focused).toHaveValue("a/b");

  await page.getByRole("button", { name: "New run" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "New run" })).toBeFocused();
});

test.describe("with less motion", () => {
  test.use({ contextOptions: { reducedMotion: "reduce" } });

  test("nothing slides or fades, and everything still opens", async ({ page, request }) => {
    const run = await seededRun(request, "muni_ladder");
    await page.goto(`/models/muni_ladder/runs/${String(run.id)}`);
    await drawn(page);
    const moving = async (): Promise<string[]> =>
      page.evaluate(() =>
        document
          .getAnimations()
          .filter(({ effect, playState }) => {
            const { duration, iterations } = effect?.getTiming() ?? {};
            return playState === "running" && Number(duration) > 50 && iterations !== Infinity;
          })
          .map(({ effect }) =>
            effect instanceof KeyframeEffect ? (effect.target?.outerHTML.slice(0, 160) ?? "") : "",
          ),
      );
    await page.getByRole("button", { name: "New run" }).click();
    expect(await moving()).toEqual([]);
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.keyboard.press("Escape");
    expect(await moving()).toEqual([]);
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await page.getByRole("tab", { name: "Rules" }).click();
    expect(await moving()).toEqual([]);
    await drawn(page);
  });
});

test.describe("at 1280 by 800", () => {
  test.use({ viewport: { height: 800, width: 1280 } });

  test("no page scrolls sideways, and its actions stay in the window", async ({
    page,
    request,
  }) => {
    const ladder = await seededRun(request, "muni_ladder");
    const base = await seededRun(request, "inst_allocator");
    const compare = await seededRun(request, "inst_allocator", "pooled");
    const run = `/models/muni_ladder/runs/${String(ladder.id)}`;
    const diff = `/models/inst_allocator/diff?base=${String(base.id)}&compare=${String(compare.id)}`;
    for (const address of [
      "/",
      "/?view=table",
      "/runs",
      "/orders",
      run,
      `${run}/blotter`,
      diff,
      "/models/ins_new_money/sweeps",
      ...modelIds.map((model) => `/models/${model}`),
    ]) {
      await page.goto(address);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      if (/^\/models\/\w+$/u.test(address)) {
        await drawn(page);
      }
      expect(await sideways(page), address).toBe(0);
      const outside = await page
        .locator("h1:visible, [role=main] button:visible, main button:visible")
        .evaluateAll((all) =>
          all
            .filter((each) => {
              const { left, right, width } = each.getBoundingClientRect();
              return width > 0 && (left < 0 || right > window.innerWidth);
            })
            .map((each) => each.textContent),
        );
      expect(outside, address).toEqual([]);
    }
    await page.goto(`${run}?launch=new`);
    const start = page.getByRole("dialog").getByRole("button", { name: "Run 1,000 clients" });
    await expect(start).toBeInViewport({ ratio: 1 });
    await page.goto(`${run}/blotter`);
    const batch = page.getByRole("region", { name: "The batch" });
    await expect(batch.getByRole("button", { name: "Send ladder orders" })).toBeInViewport({
      ratio: 1,
    });
  });
});
