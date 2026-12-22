/* The studio's routes. Three pages stand on their own: the catalogue, every run, and every order. The rest are pages of
 * a model, whichever it is: `$modelId` is all they are told, and the model's spec says what they draw. They sit under
 * one layout, which starts Parallax's engine. */

import { LayoutDashboardIcon, PenSquareIcon, TableIcon } from "@basis/ui";
import { createRootRoute, createRoute, lazyRouteComponent, redirect } from "@tanstack/react-router";
import { z } from "zod";

import { getGetModelQueryOptions } from "#api/client.ts";
import { Shell } from "#shell/shell.tsx";

import { queryClient } from "./query-client.ts";

const rootRoute = createRootRoute({ component: Shell });

/** A record's id in an address: a whole number from 1. */
const recordId = z.coerce.number().int().positive();

const catalogRoute = createRoute({
  component: lazyRouteComponent(async () => import("./pages/catalog.tsx"), "CatalogPage"),
  getParentRoute: () => rootRoute,
  path: "/",
  staticData: { group: "Studio", icon: LayoutDashboardIcon, title: "Models" },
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
  staticData: { group: "Studio", icon: TableIcon, title: "Runs" },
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
  staticData: { group: "Studio", icon: PenSquareIcon, title: "Orders" },
  validateSearch: z.object({
    model: z.string().optional().catch(undefined),
    page: recordId.optional().catch(undefined),
    q: z.string().optional().catch(undefined),
    side: z.enum(["Buy", "Sell"]).optional().catch(undefined),
    status: z.enum(["Active", "Cancelled"]).optional().catch(undefined),
  }),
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

/** What the loader of a route named by a record gives its breadcrumb. */
const named = z.object({ shortTitle: z.string() });

/** The breadcrumb of a route that a record names. An id is a number once parsed, which a breadcrumb is not given, so
 * each such route's loader says its name. */
function namedBy({ loaderData }: { readonly loaderData?: unknown }): string | undefined {
  return named.safeParse(loaderData).data?.shortTitle;
}

const modelRoute = createRoute({
  getParentRoute: () => modelsRoute,
  loader: async ({ params }) => {
    const { data: model } = await queryClient.ensureQueryData(
      getGetModelQueryOptions(params.modelId),
    );
    return { shortTitle: model.view_spec.short_title };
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
    parse: ({ runId }) => ({ runId: recordId.parse(runId) }),
    stringify: ({ runId }) => ({ runId: String(runId) }),
  },
  loader: ({ params }) => ({ shortTitle: `Run ${String(params.runId)}` }),
  path: "runs/$runId",
  staticData: { breadcrumb: namedBy, title: "Run" },
});

const runIndexRoute = createRoute({
  component: lazyRouteComponent(async () => import("./pages/workspace.tsx"), "RunPage"),
  getParentRoute: () => runRoute,
  path: "/",
  validateSearch: workspaceSearch,
});

const blotterRoute = createRoute({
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
    parse: ({ sweepId }) => ({ sweepId: recordId.parse(sweepId) }),
    stringify: ({ sweepId }) => ({ sweepId: String(sweepId) }),
  },
  loader: ({ params }) => ({ shortTitle: `Sweep ${String(params.sweepId)}` }),
  path: "$sweepId",
  staticData: { breadcrumb: namedBy, title: "Sweep" },
});

const diffRoute = createRoute({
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
