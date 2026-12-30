/* The model's own checks: what each found, and the answers only a person can give. */

import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@basis/ui";
import { useState } from "react";
import type { ReactElement } from "react";

import { getAnswerCheckMutationKey, useAnswerCheck } from "#api/client.ts";
import type { ReleaseCheck, ReleaseCheckItem, ReleaseTolerance } from "#api/client.ts";
import { useOnePress } from "#api/one-press.ts";

import { DecideDialog } from "./decide.tsx";
import { useCheckChanged } from "./queries.ts";
import { checkWords } from "./words.ts";

function toleranceText({ absolute, relative }: ReleaseTolerance): string {
  return absolute === 0 && relative === 0
    ? "Two numbers match only when they are identical."
    : `Two numbers match within ${String(absolute)} plus ${String(relative)} times the larger one.`;
}

interface ChecklistProps {
  readonly checks: readonly ReleaseCheckItem[];
  readonly onAnswer?: ((item: ReleaseCheckItem) => void) | undefined;
}

function ChecklistTable({ checks, onAnswer }: ChecklistProps): ReactElement {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Check</TableHead>
          <TableHead>Result</TableHead>
          <TableHead>What it found</TableHead>
          {onAnswer === undefined ? null : (
            <TableHead>
              <span className="sr-only">Answer</span>
            </TableHead>
          )}
        </TableRow>
      </TableHeader>
      <TableBody>
        {checks.map((item) => (
          <TableRow data-check={item.id} key={item.id}>
            <TableCell variant="prose">
              <p className="font-medium">{item.label}</p>
              {item.help === "" ? null : (
                <p className="max-w-prose text-xs text-muted-foreground">{item.help}</p>
              )}
            </TableCell>
            <TableCell>
              <Badge dot variant={checkWords[item.status].tone}>
                {checkWords[item.status].label}
              </Badge>
            </TableCell>
            <TableCell variant="prose">
              {item.answer === null ? (
                item.detail || "Waiting for an answer."
              ) : (
                <>
                  <p>{item.answer.note}</p>
                  <p className="text-xs text-muted-foreground">
                    Answered by {item.answer.by}. {item.detail}
                  </p>
                </>
              )}
            </TableCell>
            {onAnswer === undefined ? null : (
              <TableCell>
                {item.asks ? (
                  <Button
                    aria-label={`Answer: ${item.label}`}
                    onClick={() => {
                      onAnswer(item);
                    }}
                    size="sm"
                    variant="outline"
                  >
                    {item.answer === null ? "Answer" : "Change"}
                  </Button>
                ) : null}
              </TableCell>
            )}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function Checklist({ check }: { readonly check: ReleaseCheck }): ReactElement {
  const [asked, setAsked] = useState<ReleaseCheckItem>();
  const changed = useCheckChanged(check.id);
  const press = useOnePress(getAnswerCheckMutationKey());
  const answer = useAnswerCheck({
    mutation: {
      meta: { errorToast: false },
      onSuccess: async () => {
        await changed();
        setAsked(undefined);
      },
    },
  });
  return (
    <Card size="sm">
      <CardHeader variant="band">
        <CardTitle>Checklist</CardTitle>
        <CardDescription>
          Declared by the {check.rules_from} version of the model. {toleranceText(check.tolerance)}
          {check.rules_differ
            ? " The candidate declares different checks, which apply once it is live."
            : ""}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <ChecklistTable
          checks={check.checks}
          onAnswer={
            check.can_review
              ? (item) => {
                  answer.reset();
                  setAsked(item);
                }
              : undefined
          }
        />
      </CardContent>
      <DecideDialog
        choices={[
          { decision: "pass", label: "Yes, it passes" },
          { decision: "fail", label: "No, it fails" },
        ]}
        description={
          asked === undefined || asked.help === ""
            ? "Your answer is kept with your name."
            : asked.help
        }
        error={answer.error}
        key={asked?.id ?? "none"}
        note={asked?.answer?.note}
        onClose={() => {
          setAsked(undefined);
        }}
        onDecide={(decision, note) => {
          if (asked !== undefined) {
            press(() => {
              answer.mutate({ checkId: check.id, data: { check_id: asked.id, decision, note } });
            });
          }
        }}
        open={asked !== undefined}
        pending={answer.isPending}
        title={asked?.label ?? "Check"}
      />
    </Card>
  );
}

export { Checklist, ChecklistTable, toleranceText };
