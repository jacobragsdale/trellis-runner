# UI design

How the studio looks and behaves, and the rule behind each choice. The app draws all ten models from their `ViewSpec`s, so
most of these rules are kept by the contract and its validator rather than by the page. For what a spec says, read
[the view contract](models-and-views.md#the-view-contract).

- [Ground rules](#ground-rules)
- [Color](#color)
- [Type, spacing and size](#type-spacing-and-size)
- [Numbers](#numbers)
- [Cards and panels](#cards-and-panels)
- [Charts](#charts)
- [Tables](#tables)
- [Cross-filters](#cross-filters)
- [Forms and orders](#forms-and-orders)
- [Empty, rejected and failed](#empty-rejected-and-failed)
- [Keyboard](#keyboard)
- [Accessibility](#accessibility)
- [Check a change](#check-a-change)

## Ground rules

1. **Nothing is cut off at 1440 × 900.** With the sidebar open, every tab shows its columns, names and titles whole. A
   table with more to say opens on its key columns and offers the rest.
2. **A number reads in one unit everywhere.** A yield is a percentage on its card, in a sweep and in a comparison, and only
   its *change* is in basis points.
3. **Color means one thing.** A hue is a series, a tone is good or bad, and neither is decoration.
4. **Nothing moves under the pointer.** Choosing a row, a filter or a bad value never changes the height of what is below.
5. **The page names no model.** What one model needs becomes a field of the contract that every model can use.

## Color

The studio uses `@basis/ui`'s Ink theme in its light and dark modes, and adds no color of its own. A component names a
token, never a hex value, so both modes come from the same markup. `vp check` refuses a class outside the theme and a
restyled kit component.

| Token | Use |
| --- | --- |
| `background`, `card` | The page, and what sits on it |
| `foreground` | Values and titles |
| `muted-foreground` | Labels, help and units |
| `input` | The edge of a control, and points that are context |
| `primary` | The one main action of a view, and a sweep's frontier |
| `ring` | Keyboard focus, and the panel a filter was chosen in |
| `success`, `warning`, `destructive`, `info` | Tones: a rule's status, a change for better or worse, a notice |
| `chart-1` to `chart-8` | Series, in order |

A tone always comes with a word, a sign or an icon. A change has a tone only where the spec's `good` says which way is
better; a `neutral` metric's change stays gray however far it moved.

## Type, spacing and size

The kit sets both. Its compact density makes a spacing step 3px, so `h-6` is 18px. Headings are Barlow, text is Inter, and
grids and axes are monospaced so that digits line up.

A headline card is a label with its help beside it, the value, and one line for what it is read against. The strip fits as
many as it can of at least 9.25rem each, which is seven across at 1440px, and all are one height.

## Numbers

Write a number with `Figure`, `Num` or `valueText`, and never with `toFixed`.

| Kind | Reads | Changes by |
| --- | --- | --- |
| Yield or return level | `4.58%` | `-31.1 bp` |
| Share, ratio of a whole | `20.2%` | `+1.7 pp` |
| Spread, cost, tracking error | `33.6 bp` | `-31.0 bp` |
| Money | `$993.92M`, `-$6.3K` | `+$0.07M` |
| Duration | `4.22 yrs` | `-0.05 yrs` |
| Ratio | `1.33x` | `+0.26x` |

`b.yields()` in a spec says the first kind and `b.percent()` the second; that is `ValueFormat.change_in`. The minus sign
touches the number, before any currency sign.

**What a number is read against** depends on the reference's `comparison`.

| Comparison | Reads | Drawn as |
| --- | --- | --- |
| `at_most`, `at_least` | `Cap ≤ 40.0%`, `Floor ≥ 4.60%` | A badge in the tone of its status |
| `equal` | `Glide path 77.4%` | A badge, with a tone only where the metric has a good direction |
| `was` | `Before 33.6 bp  -31.0 bp` | Plain text, with the change in its tone |

A baseline never wears `≤` or `≥`: what an account was is not a limit on it.

## Cards and panels

- A tab is a twelve-column grid. A panel's `span` and `height` are its spec's, and cards in a row are as tall as the tallest.
- The band at the top holds the title, how the panel filters, what to look for, and the panel's own controls. The subtitle
  says what to *notice* in one sentence.
- A panel that names each of its rows, such as a heatmap or bars that run across, grows until every name shows.
- A rule table and a plan take the height they need.
- In the catalog, three numbers stand in three equal columns at the foot of a card, so a row of cards lines up.
- A run's page has two rows of actions. The header has what to do next: trade it, replay it, start another. The run's own bar
  has what else to look at: sweep, compare, download.

## Charts

The job picks the chart.

| Question | Chart | Example |
| --- | --- | --- |
| Did it move toward the target? | Grouped bars: Before, After, then the target | Key-rate exposure |
| Where did the total come from? | Waterfall, green up and red down by what is good | From losses to tax alpha |
| How do two measures of many things relate? | Scatter, sized by dollars | Yield against duration |
| Who took how much of what? | Heatmap in one hue | Allocator fills by issuer |
| How is one measure spread? | Histogram | Clients' yields |
| What share is each of a few parts? | Donut, of eight parts at most | Sales by state |
| Which are the largest? | Bars that run across, largest first | Most-used issuers |

Rules the validator keeps, in `fi_core/views/validate.py` and `fi_core/views/fit.py`:

- **Eight series at most.** Parallax has eight series colors and draws a ninth gray. Past that, use a heatmap or a coarser
  column: the ladder's thousand clients are colored by tax band, not by state.
- **A name keeps its color.** Colors follow the order in `orders`, so every chart of a spec that is colored by one column
  gives it the same order. Before is always first, After second, and the target or policies third.
- **No name is cut.** A chart's labels are measured against the card they are in.

A sweep's frontier is in `primary` and drawn last. What it dominates is in `input`, a gray at 3.8:1 on a card. The axis runs 8% past the first
and last points, so no dot touches the edge. Where one dot covers another, the chart's description names both.

## Tables

- `b.PANELS.grid(..., brief=(...))` opens on *Key columns*, chosen to fit the card, with *Every column* a click away.
- A column gets the width of the longest value it is likely to hold, from `fi_core/views/fit.py`. The validator adds the widths up and
  refuses a table that runs past its card.
- Titles are short (`TE before`, `Dur. gap`) and come from `SHORT` in `fi_core/views/builders.py`, so that a term is shortened one way.
- Money in a table is in thousands or millions, by one format for each column.
- A comparison's trades say once what does not change, such as the issuer, and write `A → B` where it does. Each number has its
  base and compare columns side by side, the face first. It opens on what changed and its face, which fit the card; *Every
  column* adds the rest, and scrolls sideways.

## Cross-filters

A choice in one panel narrows the others in its tab. `cross_filter_column` says which column.

- **How to choose is written on the card.** A pointer icon and *Click a bar to filter* where the marks can be clicked; a funnel
  and *Filter by state from the menu* where only the menu works, as in a pivot or heatmap. A panel that filters nothing says
  nothing. The validator refuses a click that could choose nothing.
- **The bar under the tabs** says what is chosen and how many panels it narrows, with a chip to drop each and *Clear all*. It
  keeps its height when empty.
- **The panel chosen in is ringed and keeps showing everything**, with the choice picked out. The others say *Filtered*.
- A column has one filter at a time. Choosing the same thing again lets it go, and so does Escape.
- Rings and bars fade in under `motion-safe:` only.

## Forms and orders

- A param is a slider and a field that agree. The field shows its unit in the value, `3.00%` or `$ 25,000`, and nothing repeats
  it below. It takes what people type: `3`, `3%`, `25k`.
- Help is a sentence of plain words. A spec's test refuses a backtick in it.
- In the blotter a chosen row's fields take the place of its numbers at the same height, and a refused price says the range it
  must be in, in the row, where the estimated money was.

## Empty, rejected and failed

Each says what happened, then offers the way on.

- **Some or all rejected.** An amber banner groups the rules' reasons, counts each and names a few portfolios, with *Inspect
  the rejected* and *Tweak params & replay*. The second opens the launch sheet on the run's own params and inputs.
- **Faults** are the model's code failing. They have their own banner and count, and are never added to rejections.
- **A panel with no rows** keeps its place, says that nobody was accepted when that is why, and offers the same button.
- **Loading.** A panel keeps its card and its height, so nothing moves when its rows arrive.

## Keyboard

| Key | Does |
| --- | --- |
| `Ctrl+K` or `⌘K` | Opens the palette: every page, all ten models, and the page's own commands |
| `/` | Goes to the page's search box, where it has one, or in a workspace the first table's |
| `Escape` | Closes the open sheet, dialog or menu; with none open, clears the tab's filters |
| `Tab` | Reaches every control, in reading order |

A shortcut may be registered once at a time. Tabs overlap for a moment as they switch, so one that belongs to a tab is
registered by what holds the tabs.

## Accessibility

- **Contrast**, measured on the kit's tokens: text in `muted-foreground` is at least 6.5:1 on the page and on a card in both
  modes; the focus ring is at least 3.6:1; every series color is at least 3.4:1 on a card.
- A chart's series are named in its legend, and most tabs end in a table of the rows their charts draw.
- A change says *better* or *worse* to a screen reader, which cannot see its tone.
- An `aria-label` contains the words on its control.
- `vp test run` opens every route on its fixtures, and fails on what axe finds.

## Check a change

1. `uv run pytest tests/test_views.py` says what a spec would cut off, recolor or restate.
2. `npx vp check && npx vp build && npx vp test run`, from `ui/`, then `npx playwright test` for the app as it is served.
3. Open the page at 1440 × 900 in both modes, and look at it. No check sees two labels that touch.
