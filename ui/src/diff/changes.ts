/* What a comparison's numbers mean: which way each moved, whether that is good, and the layouts of its two tables. */

import type { LayoutFormat, LayoutInput } from "@basis/ui/analytics";

import type { ChangeType, KpiDiff, RunSummary, ViewSpec } from "#api/client.ts";
import { changeLabels, changeTone } from "#format/labels.ts";
import type { StatusTone } from "#format/labels.ts";
import { valueText } from "#format/value-text.ts";
import { columnLabel, datasetOf } from "#spec/layouts.ts";

/** The trades of either run, by what became of each; the four the API marks, and every one that changed. */
type TradeView = ChangeType | "all" | "changed";

const magnitude = (value: number): number => (value < 0 ? -value : value);

/** The tone of a number's move, by which way its spec says is good. One that should be nothing is better nearer to it. */
function moveTone({ base, compare, delta, good }: KpiDiff): StatusTone {
  if (good === "target_zero" && base !== null && compare !== null && delta !== 0) {
    return magnitude(compare) < magnitude(base) ? "success" : "destructive";
  }
  return changeTone(delta, good);
}

/** A change, with its sign. A percentage's change is in points of it, which is not a percentage of what it was. */
function moveText({ delta, format }: Pick<KpiDiff, "delta" | "format">): string {
  const text = valueText(delta, format, true);
  return format.kind === "percent" ? text.replace("%", " pp") : text;
}

/** How a run is named in a heading. */
function runName({ code, label }: Pick<RunSummary, "code" | "label">): string {
  return `${code}, ${label}`;
}

/** The two runs' breakdown, side by side or as the difference. Its order and its number format are the spec's own. */
function breakdownLayout(
  spec: ViewSpec,
  runs: { readonly base: RunSummary; readonly compare: RunSummary },
  asDelta: boolean,
): LayoutInput {
  const {
    dimension_column: dimension,
    before_after_layout: declared,
    metric_label: metric,
  } = spec.diff;
  const [measure] = declared.measures ?? [];
  const format: Partial<LayoutFormat> = {
    abbreviate: measure?.format?.abbreviate ?? null,
    decimals: measure?.format?.decimals ?? 1,
    percent: measure?.format?.percent ?? false,
  };
  const order = declared.orders?.[dimension];
  const values =
    order !== undefined && typeof order === "object" && "values" in order
      ? order.values
      : undefined;
  const measureOf = (
    column: string,
    title: string,
  ): NonNullable<LayoutInput["measures"]>[number] => ({ aggregate: "sum", column, format, title });
  return {
    chart: { kind: "bar", ...(asDelta ? { rising: "gain" as const } : {}) },
    group_by: [dimension],
    measures: asDelta
      ? [measureOf("delta", `${metric}, change`)]
      : [
          measureOf("base_value", runName(runs.base)),
          measureOf("compare_value", runName(runs.compare)),
        ],
    titles: { [dimension]: columnLabel(spec, spec.diff.breakdown_dataset, dimension) },
    ...(values === undefined
      ? order === "tenor"
        ? { orders: { [dimension]: "tenor" as const } }
        : {}
      : { orders: { [dimension]: { values } } }),
  };
}

/** Every trade of either run, the changed ones first, each number beside what it was. */
function tradesLayout(
  spec: ViewSpec,
  runs: { readonly base: RunSummary; readonly compare: RunSummary },
): LayoutInput {
  const {
    trade_key: keys = [],
    trade_diff_columns: also,
    trade_dataset: dataset = "proposals",
  } = spec.diff;
  const compared = [...new Set(["face_usd", "limit_price", "net_money_usd", ...also])].filter(
    (name) => !keys.includes(name),
  );
  const isText = (name: string): boolean =>
    datasetOf(spec, dataset)?.columns.find((column) => column.name === name)?.dtype === "string";
  // Numbers are read against each other, so they come first; what a bond is called is there to identify it.
  const ordered = [
    ...compared.filter((name) => !isText(name)),
    ...compared.filter((name) => isText(name)),
  ];
  const pairs = ordered.flatMap((name) => [`base_${name}`, `compare_${name}`]);
  return {
    cells: {
      change_type: {
        kind: "badge",
        values: {
          added: "positive",
          modified: "warning",
          removed: "negative",
          unchanged: "neutral",
        },
      },
    },
    columns: ["change_type", ...keys, "delta_face_usd", ...pairs],
    orders: { change_type: { values: ["added", "removed", "modified", "unchanged"] } },
    pinned: ["change_type"],
    sort: [{ column: "change_type" }],
    titles: {
      change_type: "Change",
      delta_face_usd: "Face, change",
      ...Object.fromEntries(keys.map((name) => [name, columnLabel(spec, dataset, name)])),
      ...Object.fromEntries(
        ordered.flatMap((name) => {
          const label = columnLabel(spec, dataset, name);
          return [
            [`base_${name}`, `${label}, ${runs.base.code}`],
            [`compare_${name}`, `${label}, ${runs.compare.code}`],
          ];
        }),
      ),
    },
  };
}

/** What the grid's filter keeps for each view. */
function tradeFilters(view: TradeView): NonNullable<LayoutInput["filters"]> {
  if (view === "all") {
    return [];
  }
  return view === "changed"
    ? [{ column: "change_type", op: "ne", value: "unchanged" }]
    : [{ column: "change_type", op: "eq", value: view }];
}

const tradeViews: Readonly<Record<TradeView, string>> = {
  ...changeLabels,
  all: "All",
  changed: "Every change",
};

export { breakdownLayout, moveText, moveTone, runName, tradeFilters, tradeViews, tradesLayout };
export type { TradeView };
