/* A decision of the reviewer's, with the note that explains it. */

import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  ErrorAlert,
  Label,
  Textarea,
} from "@basis/ui";
import { useId, useState } from "react";
import type { ReactElement } from "react";

const longestNote = 2000;

interface NoteFieldProps {
  readonly label: string;
  readonly note: string;
  readonly onChange: (note: string) => void;
}

function NoteField({ label, note, onChange }: NoteFieldProps): ReactElement {
  const id = useId();
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Textarea
        id={id}
        maxLength={longestNote}
        onChange={(event) => {
          onChange(event.currentTarget.value);
        }}
        value={note}
      />
    </div>
  );
}

interface DecideProps<Decision extends string> {
  /** The two answers: the one that lets the release go on, then the one that stops it. */
  readonly choices: readonly [
    { readonly decision: Decision; readonly label: string },
    { readonly decision: Decision; readonly label: string },
  ];
  readonly note?: string | undefined;
  readonly pending: boolean;
  readonly error: unknown;
  readonly onDecide: (decision: Decision, note: string) => void;
}

function Decide<Decision extends string>({
  choices: [onward, stop],
  note: held = "",
  pending,
  error,
  onDecide,
}: DecideProps<Decision>): ReactElement {
  const [note, setNote] = useState(held);
  const reason = note.trim() === "" ? "Write a note first." : undefined;
  return (
    <div className="flex flex-col gap-3">
      <NoteField label="Your note" note={note} onChange={setNote} />
      <ErrorAlert error={error} />
      <div className="flex flex-wrap gap-2">
        {[onward, stop].map(({ decision, label }) => (
          <Button
            disabled={reason !== undefined || pending}
            disabledReason={reason}
            key={decision}
            onClick={() => {
              onDecide(decision, note);
            }}
            variant={decision === onward.decision ? "default" : "destructive"}
          >
            {label}
          </Button>
        ))}
      </div>
    </div>
  );
}

interface DecideDialogProps<Decision extends string> extends DecideProps<Decision> {
  readonly title: string;
  readonly description: string;
  readonly open: boolean;
  readonly onClose: () => void;
}

function DecideDialog<Decision extends string>({
  title,
  description,
  open,
  onClose,
  ...decide
}: DecideDialogProps<Decision>): ReactElement {
  return (
    <Dialog
      onOpenChange={(next) => {
        if (!next) {
          onClose();
        }
      }}
      open={open}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <Decide {...decide} />
        <DialogFooter>
          <Button onClick={onClose} variant="outline">
            Close
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export { Decide, DecideDialog, NoteField };
