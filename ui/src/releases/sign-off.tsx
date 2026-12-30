/* The reviewer's signature, which waits until nothing is open, and cannot be taken back. */

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  Button,
  ButtonLink,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  ErrorAlert,
} from "@basis/ui";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import type { ReactElement } from "react";

import { getSignOffReleaseMutationKey, useSignOffRelease } from "#api/client.ts";
import type { ReleaseCheck } from "#api/client.ts";
import { useOnePress } from "#api/one-press.ts";

import { NoteField } from "./decide.tsx";
import { useCheckChanged } from "./queries.ts";

function Signing({ check }: { readonly check: ReleaseCheck }): ReactElement {
  const [note, setNote] = useState("");
  const [asking, setAsking] = useState(false);
  const changed = useCheckChanged(check.id);
  const press = useOnePress(getSignOffReleaseMutationKey());
  const sign = useSignOffRelease({
    mutation: {
      meta: { errorToast: false },
      onSettled: async () => {
        await changed();
        setAsking(false);
      },
    },
  });
  const reason =
    check.verdict === "ready"
      ? note.trim() === ""
        ? "Write a note first."
        : undefined
      : check.blockers.join(" ");
  return (
    <div className="flex max-w-2xl flex-col gap-3">
      <NoteField label="Note for the record" note={note} onChange={setNote} />
      <ErrorAlert error={sign.error} />
      <div>
        <Button
          disabled={reason !== undefined}
          disabledReason={reason}
          onClick={() => {
            setAsking(true);
          }}
        >
          Sign off {check.candidate.version}
        </Button>
      </div>
      {check.verdict === "ready" ? null : (
        <p className="text-sm text-muted-foreground">
          You can sign once every check passes and every difference is marked expected.
        </p>
      )}
      <AlertDialog onOpenChange={setAsking} open={asking}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Sign off {check.candidate.version}?</AlertDialogTitle>
            <AlertDialogDescription>
              The record cannot be changed afterwards. It deploys nothing.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Not yet</AlertDialogCancel>
            <AlertDialogAction
              disabled={sign.isPending}
              onClick={() => {
                press(() => {
                  sign.mutate({ checkId: check.id, data: { note } });
                });
              }}
            >
              Sign off
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

function SignOff({ check }: { readonly check: ReleaseCheck }): ReactElement {
  return (
    <Card size="sm">
      <CardHeader variant="band">
        <CardTitle>Sign-off</CardTitle>
        <CardDescription>
          {check.sign_off === null
            ? `${check.reviewer} signs this check. Signing records a decision and deploys nothing.`
            : "This check is closed. A different candidate needs a new one."}
        </CardDescription>
      </CardHeader>
      <CardContent>
        {check.sign_off !== null ? (
          <ButtonLink
            render={<Link params={{ checkId: check.id }} to="/release-checks/$checkId/record" />}
          >
            Open the signed record
          </ButtonLink>
        ) : check.can_review ? (
          <Signing check={check} />
        ) : (
          <p className="text-sm text-muted-foreground">Waiting for {check.reviewer}.</p>
        )}
      </CardContent>
    </Card>
  );
}

export { SignOff };
