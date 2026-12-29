/* A page of the ledger: each order, the proposal it was cut from, and the run that proposed it. */

import {
  Badge,
  Button,
  Checkbox,
  Num,
  RelativeTime,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  TextLink,
} from "@basis/ui";
import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { Order } from "#api/client.ts";
import { missing, valueText } from "#format/value-text.ts";

const priceDecimals = 4;

interface OrderTableProps {
  readonly orders: readonly Order[];
  readonly modelName: (modelId: string) => string;
  /** The orders marked to cancel together. */
  readonly chosen: ReadonlyMap<number, Order>;
  readonly onChoose: (chosen: ReadonlyMap<number, Order>) => void;
  readonly onCancel: (orders: readonly Order[]) => void;
}

/** A number, and what was proposed when it is not the same. */
function Changed({
  value,
  proposed,
  decimals,
}: {
  readonly value: number;
  readonly proposed: number;
  readonly decimals: number;
}): ReactElement {
  return (
    <span className="flex flex-col items-end">
      <Num decimals={decimals} value={value} />
      {value === proposed ? null : (
        <span className="text-xs text-muted-foreground">
          of <Num decimals={decimals} value={proposed} />
        </span>
      )}
    </span>
  );
}

function OrderTable(props: OrderTableProps): ReactElement {
  const { orders, modelName, chosen, onChoose, onCancel } = props;
  const active = orders.filter(({ status }) => status === "Active");
  const marked = active.filter(({ id }) => chosen.has(id)).length;
  const mark = (changed: readonly Order[], on: boolean): void => {
    const next = new Map(chosen);
    for (const order of changed) {
      if (on) {
        next.set(order.id, order);
      } else {
        next.delete(order.id);
      }
    }
    onChoose(next);
  };
  return (
    <Table density="condensed">
      <TableHeader>
        <TableRow>
          <TableHead>
            <Checkbox
              aria-label="Choose every active order on this page"
              checked={marked > 0 && marked === active.length}
              disabled={active.length === 0}
              indeterminate={marked > 0 && marked < active.length}
              onCheckedChange={(on) => {
                mark(active, on);
              }}
            />
          </TableHead>
          <TableHead variant="numeric">Order</TableHead>
          <TableHead>Model and run</TableHead>
          <TableHead>Portfolio</TableHead>
          <TableHead>Bond</TableHead>
          <TableHead>Side</TableHead>
          <TableHead variant="numeric">Face</TableHead>
          <TableHead variant="numeric">Limit</TableHead>
          <TableHead variant="numeric">Est. net cash</TableHead>
          <TableHead>Status</TableHead>
          <TableHead>Placed</TableHead>
          <TableHead>
            <span className="sr-only">Actions</span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {orders.map((order) => (
          <TableRow data-order={order.id} key={order.id} selected={chosen.has(order.id)}>
            <TableCell>
              <Checkbox
                aria-label={`Choose order ${String(order.id)}`}
                checked={chosen.has(order.id)}
                disabled={order.status !== "Active"}
                onCheckedChange={(on) => {
                  mark([order], on);
                }}
              />
            </TableCell>
            <TableCell variant="numeric">{order.id}</TableCell>
            <TableCell>
              <span className="flex flex-col">
                <span>{modelName(order.model_id)}</span>
                <span className="text-xs">
                  <TextLink
                    render={
                      <Link
                        params={{ modelId: order.model_id, runId: order.run_id }}
                        to="/models/$modelId/runs/$runId"
                      />
                    }
                  >
                    {order.run_code}
                  </TextLink>
                </span>
              </span>
            </TableCell>
            <TableCell>{order.portfolio_id}</TableCell>
            <TableCell>
              <span className="flex flex-col">
                <span className="font-medium">{order.bond_id}</span>
                <span className="text-xs text-muted-foreground">
                  {order.issuer_name ?? missing}
                </span>
              </span>
            </TableCell>
            <TableCell>
              <Badge variant={order.side === "Buy" ? "info" : "neutral"}>{order.side}</Badge>
            </TableCell>
            <TableCell variant="numeric">
              <Changed decimals={0} proposed={order.proposed_face_usd} value={order.face_usd} />
            </TableCell>
            <TableCell variant="numeric">
              <Changed
                decimals={priceDecimals}
                proposed={order.proposed_price}
                value={order.limit_price}
              />
            </TableCell>
            <TableCell variant="numeric">
              {valueText(order.est_net_usd, { decimals: 0, kind: "currency", signed: true })}
            </TableCell>
            <TableCell>
              <Badge dot variant={order.status === "Active" ? "success" : "neutral"}>
                {order.status}
              </Badge>
            </TableCell>
            <TableCell>
              <span className="text-xs text-muted-foreground">
                <RelativeTime value={order.submitted_at} />
              </span>
            </TableCell>
            <TableCell>
              {order.status === "Active" ? (
                <Button
                  aria-label={`Cancel order ${String(order.id)}`}
                  onClick={() => {
                    onCancel([order]);
                  }}
                  size="xs"
                  variant="ghost"
                >
                  Cancel
                </Button>
              ) : null}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

export { OrderTable };
