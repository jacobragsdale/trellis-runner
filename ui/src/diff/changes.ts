/* What a comparison's numbers mean: which way each moved, whether that is good, and the layouts of its two tables. */

import type { LayoutFormat, LayoutInput } from "@basis/ui/analytics";

import type { ChangeType, RunSummary, ViewSpec } from "#api/client.ts";
import { changeLabels } from "#format/labels.ts";
import { columnLabel, datasetOf } from "#spec/layouts.ts";

/** The trades of either run, by what became of each; the four the API marks, and every one that changed. */
type TradeView = ChangeType | "all" | "changed";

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
    bps: measure?.format?.bps ?? false,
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

/** How wide a column is, in pixels: its title with its marks, and at least a number or an id. */
const leastWidth = 92;
const leastWidths: Readonly<Record<string, number>> = { change_type: 136, side: 76 };
function headed(title: string): number {
  return title.length * 8 + 42;
}

/** What the grid of trades can open on: the columns that say which trade changed and by how much, or every one. */
type TradeColumns = "every" | "key";

/** Every trade of either run, the changed ones first: what it is, then each number beside what it was. The API writes
 * text once, as `A → B` where the runs differ, so what a bond is called takes one column and not two. Its key columns are
 * the trade, its issuer and its two faces, which a laptop shows at once. */
function tradesLayout(spec: ViewSpec, shown: TradeColumns = "every"): LayoutInput {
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
  const texts = compared.filter((name) => isText(name));
  const numbers = compared.filter((name) => !isText(name));
  const every = numbers.flatMap((name) => [`base_${name}`, `compare_${name}`]);
  const pairs = shown === "key" ? every.slice(0, 2) : every;
  const named = shown === "key" ? texts.filter((name) => name === "issuer_name") : texts;
  const moved = shown === "key" ? [] : ["delta_face_usd"];
  const titles: Readonly<Record<string, string>> = {
    change_type: "Change",
    delta_face_usd: "Face change",
    ...Object.fromEntries(
      [...keys, ...texts].map((name) => [name, columnLabel(spec, dataset, name)]),
    ),
    ...Object.fromEntries(
      numbers.flatMap((name) => {
        const label = columnLabel(spec, dataset, name);
        return [
          [`base_${name}`, `${label}, base`],
          [`compare_${name}`, `${label}, compare`],
        ];
      }),
    ),
  };
  return {
    column_widths: Object.fromEntries(
      ["change_type", ...keys, ...moved, ...pairs].map((name) => [
        name,
        Math.max(leastWidths[name] ?? leastWidth, headed(titles[name] ?? name)),
      ]),
    ),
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
    columns: ["change_type", ...keys, ...named, ...moved, ...pairs],
    formats: Object.fromEntries(
      [...moved, ...pairs]
        .filter((name) => name.endsWith("_usd"))
        .map((name) => [
          name,
          { abbreviate: "thousands", decimals: /(?:face|net_money)_usd$/u.test(name) ? 0 : 1 },
        ]),
    ),
    orders: { change_type: { values: ["added", "removed", "modified", "unchanged"] } },
    pinned: ["change_type"],
    sort: [{ column: "change_type" }],
    titles,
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

export { breakdownLayout, runName, tradeFilters, tradeViews, tradesLayout };
export type { TradeColumns, TradeView };
