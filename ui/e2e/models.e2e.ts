/* Every tab of every model, drawn from real rows by the real engine, in both themes. */

import { drawn, expect, modelIds, seededRun, sideways, tabsOf, test } from "./studio.ts";

test("the catalogue lists every model, as cards and as a table", async ({ page }) => {
  for (const address of ["/", "/?view=table"]) {
    await page.goto(address);
    await expect(page.locator("[data-model]")).toHaveCount(modelIds.length);
    const listed = await page
      .locator("[data-model]")
      .evaluateAll((all) => all.map((each) => each.getAttribute("data-model")));
    expect(listed).toEqual(modelIds);
  }
});

for (const theme of ["light", "dark"] as const) {
  test.describe(theme, () => {
    test.use({ colorScheme: theme });

    for (const model of modelIds) {
      test(`${model} draws every tab`, async ({ page, request }) => {
        const run = await seededRun(request, model);
        await page.goto(`/models/${model}/runs/${String(run.id)}`);
        await expect(page.locator("html")).toHaveClass(theme === "dark" ? /dark/u : /^(?!.*dark)/u);
        const tabs = await tabsOf(request, model);
        await expect(page.getByRole("tab")).toHaveCount(tabs.length);
        for (const { title, panels } of tabs) {
          const tab = page.getByRole("tab", { exact: true, name: title });
          await tab.click();
          await expect(tab).toHaveAttribute("aria-selected", "true");
          const shown = page.locator("[data-panel]:visible");
          await expect(shown).toHaveCount(panels.length);
          await drawn(page);
          for (const { id, type } of panels) {
            const canvases = page.locator(`[data-panel="${id}"]:visible canvas`);
            // Parallax draws a chart, a pivot and a grid; the rules are a table of the page's own.
            expect((await canvases.count()) > 0, `${id} is on a canvas`).toBe(
              type !== "compliance",
            );
          }
          expect(await sideways(page)).toBe(0);
        }
        await expect(page.locator("[data-metric]").first()).toBeVisible();
        expect(run.fault_count).toBe(0);
      });
    }
  });
}
