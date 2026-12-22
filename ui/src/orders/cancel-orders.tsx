/* Cancels orders, once the user has read which. The API cancels all of them or none. */

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  ErrorAlert,
  toast,
} from "@basis/ui";
import type { ReactElement } from "react";

import { getCancelOrdersMutationKey, useCancelOrders } from "#api/client.ts";
import type { Order } from "#api/client.ts";
import { useOnePress } from "#api/one-press.ts";
import { plural } from "#format/labels.ts";
import { valueText } from "#format/value-text.ts";

import { useOrdersChanged } from "./changed.ts";

/** How many orders the question names before it counts the rest. */
const named = 5;

interface CancelOrdersProps {
  /** The orders to ask about; none keeps the question closed. */
  readonly orders: readonly Order[];
  readonly onClose: () => void;
  readonly onCancelled: () => void;
}

function CancelOrders({ orders, onClose, onCancelled }: CancelOrdersProps): ReactElement {
  const ordersChanged = useOrdersChanged();
  const press = useOnePress(getCancelOrdersMutationKey());
  const cancel = useCancelOrders({
    mutation: {
      meta: { errorToast: false },
      onSuccess: ({ data: receipt }) => {
        toast.add({
          title: `${String(receipt.cancelled_count)} ${plural("order", receipt.cancelled_count)} cancelled`,
          type: "success",
        });
        onCancelled();
        void ordersChanged();
      },
    },
  });
  const count = orders.length;
  return (
    <AlertDialog
      onOpenChange={(open) => {
        if (!open) {
          cancel.reset();
          onClose();
        }
      }}
      open={count > 0}
    >
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            Cancel {count} {plural("order", count)}?
          </AlertDialogTitle>
          <AlertDialogDescription>
            They stay on record as cancelled, and their proposals can be ordered again.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <ul className="flex flex-col gap-1 text-sm">
          {orders.slice(0, named).map((order) => (
            <li className="flex justify-between gap-4" key={order.id}>
              <span>
                {order.side} {order.bond_id} for {order.portfolio_id}
              </span>
              <span className="tabular-nums">
                {valueText(order.face_usd, { decimals: 0, kind: "currency" })}
              </span>
            </li>
          ))}
          {count > named ? (
            <li className="text-muted-foreground">and {count - named} more</li>
          ) : null}
        </ul>
        <ErrorAlert error={cancel.error} />
        <AlertDialogFooter>
          <AlertDialogCancel>Keep {count === 1 ? "it" : "them"}</AlertDialogCancel>
          <AlertDialogAction
            disabled={cancel.isPending}
            onClick={() => {
              press(() => {
                cancel.mutate({ data: { order_ids: orders.map(({ id }) => id) } });
              });
            }}
            variant="destructive-solid"
          >
            Cancel {count} {plural("order", count)}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

export { CancelOrders };
