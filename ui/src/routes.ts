/* The runner's routes. Four pages stand on their own: the catalogue, every run, every order, and
 * the release checks. The rest are pages of
 * a model, whichever it is: `$modelId` is all they are told, and the model's spec says what they draw. They sit under
 * one layout, which starts Parallax's engine. */

import { CheckCircleIcon, LayoutDashboardIcon, PenSquareIcon, TableIcon } from "@basis/ui";
import {
  createRootRoute,
  createRoute,
  lazyRouteComponent,
  notFound,
  redirect,
} from "@tanstack/react-router";
import { z } from "zod";

import { getGetRunQueryOptions, getGetSweepQueryOptions } from "#api/client.ts";
import { Shell } from "#shell/shell.tsx";

import { queryClient } from "./query-client.ts";

const rootRoute = createRootRoute({ component: Shell });

/** A record's id in an address: a whole number from 1. */
const recordId = z.coerce.number().int().positive();

/** The record an address names. One that is no id at all names no page. */
function recordIn(text: string): number {
  const { data: id } = recordId.safeParse(text);
  if (id === undefined) {
    // The router reads what a parser throws; without it the page would show the parser's own words.
    notFound({ throw: true });
  }
  return id ?? Number.NaN;
}

/** The model a run is of, or undefined for a run that cannot be read, which the page itself says. */
async function modelOfRun(runId: number | undefined): Promise<string | undefined> {
  if (runId === undefined) {
    return undefined;
  }
  try {
    const { data: run } = await queryClient.query({
      ...getGetRunQueryOptions(runId),
      staleTime: "static",
    });
    return run.model_id;
  } catch {
    return undefined;
  }
}

async function modelOfSweep(sweepId: number): Promise<string | undefined> {
  try {
    const { data: sweep } = await queryClient.query({
      ...getGetSweepQueryOptions(sweepId),
      staleTime: "static",
    });
    return sweep.model_id;
  } catch {
    return undefined;
  }
}

const catalogRoute = createRoute({
  component: lazyRouteComponent(async () => import("./pages/catalog.tsx"), "CatalogPage"),
  getParentRoute: () => rootRoute,
  path: "/",
  staticData: { group: "Runner", icon: LayoutDashboardIcon, title: "Models" },
  validateSearch: z.object({
    direction: z.enum(["buy_only", "mixed", "sell_only"]).optional().catch(undefined),
    mandate: z
      .enum(["muni_sma", "taxable_sma", "institutional", "insurance"])
      .optional()
      .catch(undefined),
    q: z.string().optional().catch(undefined),
    view: z.enum(["cards", "table"]).optional().catch(undefined),
  }),
});

const runsRoute = createRoute({
  component: lazyRouteComponent(async () => import("./pages/runs.tsx"), "RunsPage"),
  getParentRoute: () => rootRoute,
  path: "/runs",
  staticData: { group: "Runner", icon: TableIcon, title: "Runs" },
  validateSearch: z.object({
    model: z.string().optional().catch(undefined),
    page: recordId.optional().catch(undefined),
    q: z.string().optional().catch(undefined),
    status: z
      .enum(["Queued", "Running", "Completed", "Partial", "Rejected", "Failed"])
      .optional()
      .catch(undefined),
  }),
});

const ordersRoute = createRoute({
  component: lazyRouteComponent(async () => import("./pages/orders.tsx"), "OrdersPage"),
  getParentRoute: () => rootRoute,
  path: "/orders",
  staticData: { group: "Runner", icon: PenSquareIcon, title: "Orders" },
  validateSearch: z.object({
    model: z.string().optional().catch(undefined),
    page: recordId.optional().catch(undefined),
    q: z.string().optional().catch(undefined),
    side: z.enum(["Buy", "Sell"]).optional().catch(undefined),
    status: z.enum(["Active", "Cancelled"]).optional().catch(undefined),
  }),
});

/** What the loader of a route named by a record gives its breadcrumb. */
const named = z.object({ shortTitle: z.string() });

/** The breadcrumb of a route that a record names. An id is a number once parsed, which a breadcrumb is not given, so
 * each such route's loader says its name. */
function namedBy({ loaderData }: { readonly loaderData?: unknown }): string | undefined {
  return named.safeParse(loaderData).data?.shortTitle;
}

const releaseChecksRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/release-checks",
  staticData: { group: "Runner", icon: CheckCircleIcon, title: "Release checks" },
});

const releaseChecksIndexRoute = createRoute({
  component: lazyRouteComponent(
    async () => import("./pages/release-checks.tsx"),
    "ReleaseChecksPage",
  ),
  getParentRoute: () => releaseChecksRoute,
  path: "/",
});

const releaseCheckRoute = createRoute({
  getParentRoute: () => releaseChecksRoute,
  params: {
    parse: ({ checkId }) => ({ checkId: recordIn(checkId) }),
    stringify: ({ checkId }) => ({ checkId: String(checkId) }),
  },
  loader: ({ params }) => ({ shortTitle: `Check ${String(params.checkId)}` }),
  path: "$checkId",
  staticData: { breadcrumb: namedBy, title: "Release check" },
});

const releaseCheckIndexRoute = createRoute({
  component: lazyRouteComponent(
    async () => import("./pages/release-check.tsx"),
    "ReleaseCheckPage",
  ),
  getParentRoute: () => releaseCheckRoute,
  path: "/",
  validateSearch: z.object({
    /** The difference that is open: its saved run and its portfolio. */
    portfolio: z.string().optional().catch(undefined),
    run: recordId.optional().catch(undefined),
  }),
});

const releaseRecordRoute = createRoute({
  component: lazyRouteComponent(
    async () => import("./pages/release-record.tsx"),
    "ReleaseRecordPage",
  ),
  getParentRoute: () => releaseCheckRoute,
  path: "record",
  staticData: { title: "Signed record" },
});

const dataRoute = createRoute({
  component: lazyRouteComponent(async () => import("./shell/data-layout.tsx"), "DataLayout"),
  getParentRoute: () => rootRoute,
  id: "data",
});

/** The parent of a model's pages, for their breadcrumb. The catalogue itself is at `/`. */
const modelsRoute = createRoute({
  getParentRoute: () => dataRoute,
  path: "/models",
  staticData: { inNavigation: false, title: "Models" },
});

const modelsIndexRoute = createRoute({
  beforeLoad: () => {
    // The router reads a thrown redirect; nothing failed.
    redirect({ throw: true, to: "/" });
  },
  getParentRoute: () => modelsRoute,
  path: "/",
});

const modelRoute = createRoute({
  getParentRoute: () => modelsRoute,
  loader: async ({ params }) => {
    // A historical run may belong to a retired model.
    return { shortTitle: params.modelId };
  },
  path: "$modelId",
  staticData: {
    breadcrumb: namedBy,
  },
});

const workspaceSearch = z.object({
  /** The sheet that starts a run, when it is open, and what it starts from. */
  launch: z.enum(["new", "clone", "replay"]).optional().catch(undefined),
  tab: z.string().optional().catch(undefined),
});

/** The model's latest run. */
const modelIndexRoute = createRoute({
  component: lazyRouteComponent(async () => import("./pages/workspace.tsx"), "ModelPage"),
  getParentRoute: () => modelRoute,
  path: "/",
  validateSearch: workspaceSearch,
});

const runRoute = createRoute({
  getParentRoute: () => modelRoute,
  params: {
    parse: ({ runId }) => ({ runId: recordIn(runId) }),
    stringify: ({ runId }) => ({ runId: String(runId) }),
  },
  loader: ({ params }) => ({ shortTitle: `Run ${String(params.runId)}` }),
  path: "runs/$runId",
  staticData: { breadcrumb: namedBy, title: "Run" },
});

/* A record under another model's address would be drawn with that model's views, and ordered under its guardrails. Each
 * page of a record goes to the record's own model instead. */

const runIndexRoute = createRoute({
  beforeLoad: async ({ params: { modelId, runId } }) => {
    const owner = await modelOfRun(runId);
    if (owner !== undefined && owner !== modelId) {
      redirect({
        params: { modelId: owner, runId },
        replace: true,
        throw: true,
        to: "/models/$modelId/runs/$runId",
      });
    }
  },
  component: lazyRouteComponent(async () => import("./pages/workspace.tsx"), "RunPage"),
  getParentRoute: () => runRoute,
  path: "/",
  validateSearch: workspaceSearch,
});

const blotterRoute = createRoute({
  beforeLoad: async ({ params: { modelId, runId } }) => {
    const owner = await modelOfRun(runId);
    if (owner !== undefined && owner !== modelId) {
      redirect({
        params: { modelId: owner, runId },
        replace: true,
        throw: true,
        to: "/models/$modelId/runs/$runId/blotter",
      });
    }
  },
  component: lazyRouteComponent(async () => import("./pages/blotter.tsx"), "BlotterPage"),
  getParentRoute: () => runRoute,
  path: "blotter",
  staticData: { title: "Blotter" },
  validateSearch: z.object({
    page: recordId.optional().catch(undefined),
    portfolio: z.string().optional().catch(undefined),
    q: z.string().optional().catch(undefined),
    side: z.enum(["Buy", "Sell"]).optional().catch(undefined),
    sort: z.string().optional().catch(undefined),
    state: z.enum(["ordered", "unordered"]).optional().catch(undefined),
  }),
});

const sweepsRoute = createRoute({
  getParentRoute: () => modelRoute,
  path: "sweeps",
  staticData: { title: "Sweeps" },
});

const sweepsIndexRoute = createRoute({
  component: lazyRouteComponent(async () => import("./pages/sweeps.tsx"), "SweepsPage"),
  getParentRoute: () => sweepsRoute,
  path: "/",
  validateSearch: z.object({ base: recordId.optional().catch(undefined) }),
});

const sweepRoute = createRoute({
  component: lazyRouteComponent(async () => import("./pages/sweep.tsx"), "SweepPage"),
  getParentRoute: () => sweepsRoute,
  params: {
    parse: ({ sweepId }) => ({ sweepId: recordIn(sweepId) }),
    stringify: ({ sweepId }) => ({ sweepId: String(sweepId) }),
  },
  beforeLoad: async ({ params: { modelId, sweepId } }) => {
    const owner = await modelOfSweep(sweepId);
    if (owner !== undefined && owner !== modelId) {
      redirect({
        params: { modelId: owner, sweepId },
        replace: true,
        throw: true,
        to: "/models/$modelId/sweeps/$sweepId",
      });
    }
  },
  loader: ({ params }) => ({ shortTitle: `Sweep ${String(params.sweepId)}` }),
  path: "$sweepId",
  staticData: { breadcrumb: namedBy, title: "Sweep" },
});

const diffRoute = createRoute({
  beforeLoad: async ({ params: { modelId }, search }) => {
    // Two runs of different models cannot be compared, which the page says in the API's words.
    const owner = await modelOfRun(search.base ?? search.compare);
    if (owner !== undefined && owner !== modelId) {
      redirect({
        params: { modelId: owner },
        replace: true,
        search,
        throw: true,
        to: "/models/$modelId/diff",
      });
    }
  },
  component: lazyRouteComponent(async () => import("./pages/diff.tsx"), "DiffPage"),
  getParentRoute: () => modelRoute,
  path: "diff",
  staticData: { title: "Compare" },
  validateSearch: z.object({
    base: recordId.optional().catch(undefined),
    compare: recordId.optional().catch(undefined),
  }),
});

const routeTree = rootRoute.addChildren([
  catalogRoute,
  runsRoute,
  ordersRoute,
  releaseChecksRoute.addChildren([
    releaseChecksIndexRoute,
    releaseCheckRoute.addChildren([releaseCheckIndexRoute, releaseRecordRoute]),
  ]),
  dataRoute.addChildren([
    modelsRoute.addChildren([
      modelsIndexRoute,
      modelRoute.addChildren([
        modelIndexRoute,
        runRoute.addChildren([runIndexRoute, blotterRoute]),
        sweepsRoute.addChildren([sweepsIndexRoute, sweepRoute]),
        diffRoute,
      ]),
    ]),
  ]),
]);

export { routeTree };
