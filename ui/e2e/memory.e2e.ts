/* The engine is one WebAssembly module in one worker, and its memory can grow but never shrink. A page left behind must
 * give its rows back, or a day of moving between models would end with the tab. */

import type { Page } from "@playwright/test";

import { drawn, expect, modelIds, test } from "./runner.ts";
import type { ModelId } from "./runner.ts";

declare global {
  /** The memories the worker's modules made, which the page's own script cannot see. */
  var engineMemories: WebAssembly.Memory[] | undefined;
}

/** Runs before the worker's own script: keeps hold of the memory of each module it starts. */
const keepMemory = `
globalThis.engineMemories = [];
for (const name of ["instantiate", "instantiateStreaming"]) {
  const start = WebAssembly[name];
  WebAssembly[name] = async (...given) => {
    const started = await start.apply(WebAssembly, given);
    const { exports } = started.instance ?? started;
    for (const each of Object.values(exports)) {
      if (each instanceof WebAssembly.Memory) globalThis.engineMemories.push(each);
    }
    return started;
  };
}
`;

/** The memory of every module the page's workers run, in kilobytes. */
async function engineSize(page: Page): Promise<number> {
  const sizes = await Promise.all(
    page
      .workers()
      .map(async (worker) =>
        worker.evaluate(() =>
          (globalThis.engineMemories ?? []).map((memory) => memory.buffer.byteLength),
        ),
      ),
  );
  return sizes.flat().reduce((sum, size) => sum + size, 0) / 1024;
}

test("tour after tour of every model, the engine keeps to the memory it needs", async ({
  page,
}) => {
  await page.route(/\/assets\/worker-[\w-]+\.js$/u, async (route) => {
    const answer = await route.fetch();
    await route.fulfill({ body: `${keepMemory}${await answer.text()}`, response: answer });
  });
  let started = 0;
  page.on("worker", () => {
    started += 1;
  });
  await page.goto("/models/muni_ladder");
  await drawn(page);
  const open = async (model: ModelId): Promise<void> => {
    // A link of the sidebar, since a new address would start a new engine.
    await page.locator(`[data-slot=sidebar-menu-button][href="/models/${model}"]`).click();
    await expect(page).toHaveURL(new RegExp(`/models/${model}$`, "u"));
    for (const tab of await page.getByRole("tab").all()) {
      await tab.click();
      await drawn(page);
    }
  };
  const sizes = [await engineSize(page)];
  for (let tour = 0; tour < 5; tour += 1) {
    for (const model of [...modelIds.slice(1), modelIds[0]]) {
      await open(model);
    }
    sizes.push(await engineSize(page));
  }
  test.info().annotations.push({
    description: sizes.join(", "),
    type: "engine memory in KB, at the start and after each tour",
  });
  const [start = 0, first = 0, ...later] = sizes;
  // An engine that ran out of memory would have been replaced by another.
  expect(page.workers()).toHaveLength(1);
  expect(started).toBe(1);
  expect(start).toBeGreaterThan(0);
  // The memory steps up when two pages' rows are held at once, then stays. A tour loads about 2.7 MB of rows, most of
  // them the ladder's, which it began with: four tours that kept even a quarter of theirs would pass this.
  expect(Math.max(...later) - first).toBeLessThan(start);
});
