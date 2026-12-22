/* Orders every proposal the filters match that has no active order, once the user has read how many and what they come
 * to. The count is sent with the request, so the API refuses if it has changed since. */

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
  Button,
  DescriptionList,
  ErrorAlert,
  Num,
  toast,
} from "@basis/ui";
import { useState } from "react";
import type { ReactElement } from "react";

import { getCreateOrdersFromFilterMutationKey, useCreateOrdersFromFilter } from "#api/client.ts";
import type { ProposalPage, Side } from "#api/client.ts";
import { useOnePress } from "#api/one-press.ts";
import { idempotencyKey } from "#blotter/idempotency-key.ts";
import { plural } from "#format/labels.ts";
import { valueText } from "#format/value-text.ts";
import { useOrdersChanged } from "#orders/changed.ts";

/** The filters both the list and the order take. */
interface ProposalFilters {
  readonly portfolio_id?: string;
  readonly side?: Side;
  readonly search?: string;
}

interface OrderEverythingProps {
  readonly runId: number;
  readonly filters: ProposalFilters;
  /** The page of what the filters match that has no order, for its count and its totals. */
  readonly open: ProposalPage | undefined;
}

/** The filters in words, so that nobody orders more than they meant to. */
function scopeOf({ portfolio_id: portfolio, side, search }: ProposalFilters): string {
  const parts = [
    ...(portfolio === undefined ? [] : [`for ${portfolio}`]),
    ...(side === undefined ? [] : [`${side.toLowerCase()}s only`]),
    ...(search === undefined ? [] : [`matching “${search}”`]),
  ];
  return parts.length === 0 ? "the whole run" : parts.join(", ");
}

function OrderEverything({ runId, filters, open }: OrderEverythingProps): ReactElement {
  const [asking, setAsking] = useState(false);
  const ordersChanged = useOrdersChanged();
  const press = useOnePress(getCreateOrdersFromFilterMutationKey());
  const send = useCreateOrdersFromFilter({
    mutation: {
      meta: { errorToast: false },
      onSuccess: ({ data: receipt }) => {
        setAsking(false);
        toast.add({
          description: `Batch ${String(receipt.batch_id)}, ${valueText(receipt.gross_face_usd, { decimals: 0, kind: "currency" })} of face.`,
          title: `${valueText(receipt.ticket_count, { kind: "integer" })} ${plural("order", receipt.ticket_count)} placed`,
          type: "success",
        });
        void ordersChanged();
      },
    },
  });
  const count = open?.filtered_count ?? 0;
  return (
    <AlertDialog
      onOpenChange={(next) => {
        setAsking(next);
        send.reset();
      }}
      open={asking}
    >
      <AlertDialogTrigger render={<Button disabled={count === 0} variant="outline" />}>
        <span>
          Order all <Num value={count} /> unordered
        </span>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            Order <Num value={count} /> {plural("proposal", count)} as they stand?
          </AlertDialogTitle>
          <AlertDialogDescription>
            Every proposal without an active order: {scopeOf(filters)}. Each goes in at its proposed
            size and limit, all of them or none.
          </AlertDialogDescription>
        </AlertDialogHeader>
        {open === undefined ? null : (
          <DescriptionList
            items={[
              { description: <Num decimals={0} value={open.buy_face_usd} />, term: "Buy face" },
              { description: <Num decimals={0} value={open.sell_face_usd} />, term: "Sell face" },
              {
                description: valueText(open.est_net_usd, {
                  decimals: 0,
                  kind: "currency",
                  signed: true,
                }),
                term: "Estimated net cash",
              },
            ]}
          />
        )}
        <ErrorAlert error={send.error} />
        <AlertDialogFooter>
          <AlertDialogCancel>Go back</AlertDialogCancel>
          <AlertDialogAction
            disabled={send.isPending || count === 0}
            onClick={() => {
              press(() => {
                send.mutate({
                  data: {
                    ...filters,
                    expected_count: count,
                    idempotency_key: idempotencyKey(),
                    run_id: runId,
                  },
                });
              });
            }}
          >
            Place {valueText(count, { kind: "integer" })} {plural("order", count)}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

export { OrderEverything };
export type { ProposalFilters };
