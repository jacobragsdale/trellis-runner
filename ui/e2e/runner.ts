/* What every browser test starts from: a page that fails its test on any error nobody expected, and the few things the
 * tests ask of the runner in common. */

import { test as base, expect } from "@playwright/test";
import type { APIRequestContext, Locator, Page } from "@playwright/test";
import type { z } from "zod";

import { Health, ModelDetail, RunDetail, RunPage, RunReceipt } from "./answers.ts";
import type { ModelDetailOutput, RunDetailOutput, RunRequest } from "./answers.ts";

/** The runner's models, in the order it lists them. A test holds the catalogue to this list. */
const modelIds = [
  "muni_ladder",
  "muni_tlh",
  "muni_liquidity",
  "taxable_cash",
  "taxable_rebalance",
  "taxable_liquidation",
  "inst_allocator",
  "inst_ldi",
  "ins_new_money",
  "ins_alm_rebal",
] as const;

type ModelId = (typeof modelIds)[number];

/** An answer the test provokes on purpose: the path it comes from, and its status. */
interface Refusal {
  readonly path: RegExp;
  readonly status: number;
}

interface Watched {
  /** Says that an answer is meant to be refused, before the test provokes it. */
  readonly expectRefusal: (path: RegExp, status: number) => void;
}

/** A line the engine shows in place of a panel it could not draw. */
const engineErrors = (page: Page): Locator => page.getByText(/\bERROR\b/u);

/** Fails the test on what a user would never report: an error in the console, an uncaught exception, a refused call or
 * a panel that says `ERROR`. */
const test = base.extend<{ watched: Watched }, { seeded: undefined }>({
  seeded: [
    async ({ playwright }, use, { project }) => {
      const request = await playwright.request.newContext({
        baseURL: project.use.baseURL ?? "",
      });
      await expect
        .poll(async () => (await ask(request, "/api/runs?limit=1", RunPage)).total_count, {
          timeout: 30000,
        })
        .toBeGreaterThanOrEqual(12);
      await idle(request);
      await request.dispose();
      await use(undefined);
    },
    { auto: true, scope: "worker", timeout: 120_000 },
  ],
  watched: [
    async ({ page }, use) => {
      const refusals: Refusal[] = [];
      const problems: string[] = [];
      const meant = (url: string, status?: number): boolean =>
        refusals.some(
          (refusal) =>
            refusal.path.test(new URL(url).pathname) &&
            (status === undefined || refusal.status === status),
        );
      page.on("console", (message) => {
        const { url } = message.location();
        // The browser logs a refused call as an error of its own; the answer is judged below.
        const refused = message.text().startsWith("Failed to load resource") && url !== "";
        // The router and the kit's telemetry each write the refusal too.
        const told =
          /^(?:\[telemetry\] error )?ApiError\b/u.test(message.text()) && refusals.length > 0;
        if (message.type() === "error" && !told && !(refused && meant(url))) {
          problems.push(`console: ${message.text()} (${url})`);
        }
      });
      page.on("pageerror", (error) => {
        problems.push(`exception: ${error.stack ?? error.message}`);
      });
      page.on("response", (response) => {
        const url = response.url();
        if (
          response.status() >= 400 &&
          new URL(url).pathname.startsWith("/api/") &&
          !meant(url, response.status())
        ) {
          problems.push(`${String(response.status())}: ${response.request().method()} ${url}`);
        }
      });
      await use({
        expectRefusal: (path, status) => {
          refusals.push({ path, status });
        },
      });
      if (!page.isClosed()) {
        problems.push(...(await engineErrors(page).allTextContents()));
      }
      expect(problems, "nothing went wrong that the test did not provoke").toEqual([]);
    },
    { auto: true },
  ],
});

/** What the API answers, held to the schema its document gives. */
async function ask<Schema extends z.ZodType>(
  request: APIRequestContext,
  path: string,
  schema: Schema,
): Promise<z.output<Schema>> {
  const answer = await request.get(path);
  expect(answer.status(), path).toBe(200);
  return schema.parse(await answer.json());
}

/** Waits until the runner has nothing left to solve. */
async function idle(request: APIRequestContext): Promise<void> {
  await expect
    .poll(
      async () => {
        const health = await ask(request, "/api/health", Health);
        return health.active_jobs + health.queued_jobs;
      },
      { timeout: 110_000 },
    )
    .toBe(0);
}

async function runOf(request: APIRequestContext, id: number): Promise<RunDetailOutput> {
  return ask(request, `/api/runs/${String(id)}`, RunDetail);
}

/** The run the runner seeded with a preset. */
async function seededRun(
  request: APIRequestContext,
  model: ModelId,
  preset = "default",
): Promise<RunDetailOutput> {
  const { items } = await ask(request, `/api/runs?model_id=${model}&limit=100`, RunPage);
  const run = items.findLast((each) => each.preset_id === preset && each.status === "Completed");
  if (run === undefined) {
    throw new Error(`The runner has no ${preset} run of ${model}.`);
  }
  return runOf(request, run.id);
}

/** Queues a run, and gives its id without waiting for it. */
async function startRun(request: APIRequestContext, data: RunRequest): Promise<number> {
  const answer = await request.post("/api/runs", {
    data,
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(answer.status()).toBe(202);
  return RunReceipt.parse(await answer.json()).id;
}

/** A run of its own for a test that orders from it, so that no other test's orders are in its way. */
async function newRun(request: APIRequestContext, model: ModelId): Promise<RunDetailOutput> {
  const id = await startRun(request, { model_id: model, params: {} });
  await idle(request);
  return runOf(request, id);
}

/** The panels in view that still have something to draw: a canvas the engine has not painted or has no rows under, a
 * spinner, or a card with nothing in it. */
async function undrawn(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    // The engine writes under what it drew which rows it drew: `run-1-clients 1,000 dots`.
    const counted = /(?:run|diff|sweep)-\d[\w-]*?\s*[\d,]+ (?:bins|dots|groups|points|rows)/u;
    const names: string[] = [];
    const panels = [...document.querySelectorAll<HTMLElement>("[data-panel]")].filter(
      (panel) => panel.offsetParent !== null,
    );
    for (const panel of panels) {
      const canvases = [...panel.querySelectorAll("canvas")];
      const waits = panel.querySelector("[aria-busy=true], [role=status], [data-slot=skeleton]");
      const painted = canvases.some((canvas) => {
        const copy = document.createElement("canvas");
        copy.width = 64;
        copy.height = 64;
        const context = copy.getContext("2d");
        if (context === null || canvas.width === 0 || canvas.height === 0) {
          return false;
        }
        context.drawImage(canvas, 0, 0, 64, 64);
        const { data } = context.getImageData(0, 0, 64, 64);
        return data.some((value, index) => value !== data[index % 4]);
      });
      const isDrawn =
        canvases.length === 0
          ? waits === null && panel.querySelector("tbody tr, dl, ol, ul") !== null
          : painted && counted.test(panel.textContent);
      if (!isDrawn) {
        names.push(panel.dataset["panel"] ?? "");
      }
    }
    return panels.length === 0 ? ["no panel at all"] : names;
  });
}

/** Waits until every panel in view is drawn, and holds that none of them is an error. */
async function drawn(page: Page): Promise<void> {
  await expect.poll(async () => undrawn(page)).toEqual([]);
  await expect(engineErrors(page)).toHaveCount(0);
}

/** The tabs a model's spec asks for, each with its panels. */
async function tabsOf(
  request: APIRequestContext,
  model: ModelId,
): Promise<ModelDetailOutput["view_spec"]["views"]> {
  const { view_spec: spec } = await ask(request, `/api/models/${model}`, ModelDetail);
  return spec.views;
}

/** How far the page itself scrolls sideways, which it never should. */
async function sideways(page: Page): Promise<number> {
  return page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
}

export {
  ask,
  drawn,
  expect,
  idle,
  modelIds,
  newRun,
  runOf,
  seededRun,
  sideways,
  startRun,
  tabsOf,
  test,
};
export type { ModelId };
