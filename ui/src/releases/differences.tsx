/* Only the results that differ, each opened side by side and marked as expected or as a problem. */

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Checkbox,
  Label,
  QueryState,
  SearchInput,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@basis/ui";
import { useState } from "react";
import type { ReactElement } from "react";

import {
  getReviewDifferencesMutationKey,
  useGetCandidateModel,
  useGetDifference,
  useReviewDifferences,
} from "#api/client.ts";
import type { DifferenceDecision, ReleaseCheck, ReleaseDifference } from "#api/client.ts";
import { useOnePress } from "#api/one-press.ts";
import { plural, portfolioLabels, portfolioTones } from "#format/labels.ts";

import { Decide, DecideDialog } from "./decide.tsx";
import { DifferenceDetail } from "./difference-detail.tsx";
import { useCheckChanged } from "./queries.ts";
import { decisionWords } from "./words.ts";

/** How many differences the page draws before it asks for the rest. */
const firstShown = 100;

const choices = [
  { decision: "expected", label: "Mark expected" },
  { decision: "problem", label: "Mark a problem" },
] as const;

const nothing: ReadonlySet<string> = new Set();

/** The difference an address names. */
interface Opened {
  readonly run: number;
  readonly portfolio: string;
}

function keyOf({ run_id: run, portfolio_id: portfolio }: ReleaseDifference): string {
  return `${String(run)} ${portfolio}`;
}

function Statuses({ item }: { readonly item: ReleaseDifference }): ReactElement {
  const { before_status: before, after_status: after } = item;
  const last = after ?? before;
  if (item.outcome === "failed") {
    return (
      <Badge dot variant="destructive">
        Failed to solve
      </Badge>
    );
  }
  return last === null ? (
    <Badge variant="neutral">No result</Badge>
  ) : before === after ? (
    <Badge dot variant={portfolioTones[last]}>
      {portfolioLabels[last]}
    </Badge>
  ) : (
    <span className="flex flex-wrap items-center gap-1 text-xs">
      {before === null ? "Not there" : portfolioLabels[before]} then
      <Badge dot variant={after === null ? "neutral" : portfolioTones[after]}>
        {after === null ? "Not there" : portfolioLabels[after]}
      </Badge>
    </span>
  );
}

function Mark({ item }: { readonly item: ReleaseDifference }): ReactElement {
  if (item.review === null) {
    return <Badge variant="outline">Not reviewed</Badge>;
  }
  const { label, tone } = decisionWords[item.review.decision];
  return (
    <span className="flex flex-col items-start gap-0.5">
      <Badge dot variant={tone}>
        {label}
      </Badge>
      <span className="text-xs text-muted-foreground">
        {item.review.by}: {item.review.note}
      </span>
    </span>
  );
}

interface DifferenceTableProps {
  readonly items: readonly ReleaseDifference[];
  readonly onOpen?: ((item: ReleaseDifference) => void) | undefined;
  readonly chosen?: ReadonlySet<string> | undefined;
  readonly onChoose?: ((chosen: ReadonlySet<string>) => void) | undefined;
}

function DifferenceTable({
  items,
  onOpen,
  chosen = nothing,
  onChoose,
}: DifferenceTableProps): ReactElement {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          {onChoose === undefined ? null : (
            <TableHead>
              <Checkbox
                aria-label="Choose every difference shown"
                checked={items.length > 0 && items.every((item) => chosen.has(keyOf(item)))}
                onCheckedChange={(checked) => {
                  onChoose(new Set(checked ? items.map(keyOf) : []));
                }}
              />
            </TableHead>
          )}
          <TableHead>Day</TableHead>
          <TableHead>Portfolio</TableHead>
          <TableHead>Result</TableHead>
          <TableHead>What differs</TableHead>
          <TableHead>Review</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {items.map((item) => (
          <TableRow data-difference={keyOf(item)} key={keyOf(item)}>
            {onChoose === undefined ? null : (
              <TableCell>
                <Checkbox
                  aria-label={`Choose ${item.portfolio_id} on ${item.as_of_date}`}
                  checked={chosen.has(keyOf(item))}
                  onCheckedChange={(checked) => {
                    const next = new Set(chosen);
                    if (checked) {
                      next.add(keyOf(item));
                    } else {
                      next.delete(keyOf(item));
                    }
                    onChoose(next);
                  }}
                />
              </TableCell>
            )}
            <TableCell>{item.as_of_date}</TableCell>
            <TableCell>
              {onOpen === undefined ? (
                item.portfolio_id
              ) : (
                <Button
                  aria-label={`Open ${item.portfolio_id} on ${item.as_of_date}`}
                  onClick={() => {
                    onOpen(item);
                  }}
                  size="sm"
                  variant="link"
                >
                  {item.portfolio_id}
                </Button>
              )}
            </TableCell>
            <TableCell>
              <Statuses item={item} />
            </TableCell>
            <TableCell className="max-w-md" variant="prose">
              {item.headline}
            </TableCell>
            <TableCell className="max-w-sm" variant="prose">
              <Mark item={item} />
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function Detail({
  checkId,
  item,
}: {
  readonly checkId: number;
  readonly item: ReleaseDifference;
}): ReactElement {
  const model = useGetCandidateModel(checkId, { query: { staleTime: "static" } });
  const detail = useGetDifference(checkId, item.run_id, item.portfolio_id, {
    query: { staleTime: "static" },
  });
  return (
    <QueryState query={model}>
      {({ view_spec: spec }) => (
        <QueryState query={detail}>
          {(held) => <DifferenceDetail detail={held} spec={spec} />}
        </QueryState>
      )}
    </QueryState>
  );
}

interface DifferencesProps {
  readonly check: ReleaseCheck;
  readonly opened: Opened | undefined;
  readonly onOpen: (opened: Opened | undefined) => void;
}

function Differences({ check, opened, onOpen }: DifferencesProps): ReactElement {
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set());
  const [marking, setMarking] = useState(false);
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState(false);
  const [limit, setLimit] = useState(firstShown);
  const changed = useCheckChanged(check.id);
  const press = useOnePress(getReviewDifferencesMutationKey());
  const review = useReviewDifferences({
    mutation: {
      meta: { errorToast: false },
      onSuccess: async () => {
        await changed();
        setMarking(false);
        setChosen(new Set());
      },
    },
  });
  const decide =
    (items: readonly ReleaseDifference[]) =>
    (decision: DifferenceDecision, note: string): void => {
      press(() => {
        review.mutate({
          checkId: check.id,
          data: {
            decision,
            items: items.map(({ run_id, portfolio_id }) => ({ portfolio_id, run_id })),
            note,
          },
        });
      });
    };
  const all = check.differences;
  const wanted = all.filter(
    (item) =>
      (!open || item.review === null) &&
      item.portfolio_id.toLowerCase().includes(search.trim().toLowerCase()),
  );
  const shown = wanted.slice(0, limit);
  const picked = shown.filter((item) => chosen.has(keyOf(item)));
  const current = all.find(
    (item) => item.run_id === opened?.run && item.portfolio_id === opened.portfolio,
  );
  return (
    <Card size="sm">
      <CardHeader variant="band">
        <CardTitle>Differences</CardTitle>
        <CardDescription>
          {all.length === 0
            ? "Every result matches the live version."
            : "Changed does not mean wrong. Open each one, then say if the release meant it."}
        </CardDescription>
      </CardHeader>
      {all.length === 0 ? null : (
        <CardContent>
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-4">
              <SearchInput
                aria-label="Find a portfolio"
                className="w-56"
                onValueChange={setSearch}
                placeholder="Find a portfolio"
                value={search}
              />
              <Label>
                <Checkbox checked={open} onCheckedChange={setOpen} />
                Only those not reviewed
              </Label>
              {check.can_review ? (
                <Button
                  disabled={picked.length === 0}
                  disabledReason={picked.length === 0 ? "Choose differences first." : undefined}
                  onClick={() => {
                    review.reset();
                    setMarking(true);
                  }}
                  size="sm"
                  variant="outline"
                >
                  Mark {picked.length} chosen
                </Button>
              ) : null}
            </div>
            <DifferenceTable
              chosen={chosen}
              items={shown}
              onChoose={check.can_review ? setChosen : undefined}
              onOpen={(item) => {
                review.reset();
                onOpen({ portfolio: item.portfolio_id, run: item.run_id });
              }}
            />
            {shown.length < wanted.length ? (
              <Button
                onClick={() => {
                  setLimit(limit + firstShown);
                }}
                variant="outline"
              >
                Show more of {wanted.length}
              </Button>
            ) : null}
          </div>
        </CardContent>
      )}
      <DecideDialog
        choices={choices}
        description="The same note goes on each of them."
        error={review.error}
        key={String(marking)}
        onClose={() => {
          setMarking(false);
        }}
        onDecide={decide(picked)}
        open={marking}
        pending={review.isPending}
        title={`Mark ${String(picked.length)} ${plural("difference", picked.length)}`}
      />
      <Sheet
        onOpenChange={(next) => {
          if (!next) {
            onOpen(undefined);
          }
        }}
        open={current !== undefined}
      >
        <SheetContent className="data-[side=right]:sm:max-w-3xl">
          <SheetHeader>
            <SheetTitle>
              {current?.portfolio_id ?? "Difference"} on {current?.as_of_date ?? ""}
            </SheetTitle>
            <SheetDescription>{current?.headline ?? ""}</SheetDescription>
          </SheetHeader>
          {current === undefined ? null : (
            <div className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-4 pb-4">
              <div className="flex items-center gap-2">
                <Mark item={current} />
              </div>
              {check.can_review ? (
                <Decide
                  choices={choices}
                  error={review.error}
                  key={keyOf(current)}
                  note={current.review?.note}
                  onDecide={decide([current])}
                  pending={review.isPending}
                />
              ) : null}
              <Detail checkId={check.id} item={current} />
            </div>
          )}
        </SheetContent>
      </Sheet>
    </Card>
  );
}

export { DifferenceTable, Differences };
export type { Opened };
