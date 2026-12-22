/* What every panel of a tab is given. */

import type { PanelSpec, RunDetail, ViewSpec, ViewTabSpec } from "#api/client.ts";

import type { CrossFilter } from "./cross-filter.ts";

interface PanelContext {
  /** Opens the launch sheet on the run's own params, for a panel its results left empty. */
  readonly onTweak: () => void;
  readonly spec: ViewSpec;
  readonly run: RunDetail;
  readonly tab: ViewTabSpec;
  readonly filters: readonly CrossFilter[];
  /** Counts the filters taken off by their chips, so a chart whose mark was chosen draws it unchosen again. */
  readonly resets: number;
  readonly onFilter: (chosen: CrossFilter) => void;
  /** Takes off the filters a panel's own choice made, once that choice is cleared there. */
  readonly onUnfilter: (source: string) => void;
}

interface PanelProps<TPanel extends PanelSpec> extends PanelContext {
  readonly panel: TPanel;
}

export type { PanelContext, PanelProps };
