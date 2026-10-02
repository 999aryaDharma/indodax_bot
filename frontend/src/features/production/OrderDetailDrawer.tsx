import { IconButton } from "../../components/primitives";
import { Table } from "@cloudflare/kumo";
import { Notice } from "../../components/Notice";
import { useEffect, useState } from "react";
import { X } from "@phosphor-icons/react";
import { ControlPlaneError, getProductionFillsPage } from "../../api/client";
import type { FillView, FillsView, OrderView } from "../../api/types";
import { formatWitaTimestamp } from "../../app/time";

const UNREPORTED = "UNAVAILABLE";
const FILL_PAGE = 200;

type FillState =
  | { status: "loading" }
  | { status: "ready"; fills: FillView[]; searched: number; total: number | null }
  | { status: "unavailable"; reason: string }
  | { status: "error"; message: string };

/** Read-only order lifecycle detail. Only fields the OMS snapshot really carries are shown. */
export function OrderDetailDrawer({ order, onClose }: { order: OrderView; onClose: () => void }) {
  const [fills, setFills] = useState<FillState>({ status: "loading" });

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    const controller = new AbortController();
    setFills({ status: "loading" });
    getProductionFillsPage(0, FILL_PAGE, controller.signal)
      .then((envelope) => {
        if (controller.signal.aborted) return;
        const view: FillsView = envelope.data;
        if (view.evidence.status === "UNAVAILABLE" || view.evidence.status === "UNKNOWN") {
          setFills({ status: "unavailable", reason: view.evidence.reason ?? "no reason reported" });
          return;
        }
        setFills({
          status: "ready",
          fills: view.data.filter((fill) => fill.order_id === order.internal_order_id),
          searched: view.data.length,
          total: view.total ?? null,
        });
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        setFills({
          status: "error",
          message:
            error instanceof ControlPlaneError
              ? `${error.message} (${error.code})`
              : "The fill history could not be read.",
        });
      });
    return () => controller.abort();
  }, [order.internal_order_id]);

  const fact = (label: string, value: string | null) => (
    <>
      <dt>{label}</dt>
      <dd>{value ?? UNREPORTED}</dd>
    </>
  );

  return (
    <aside className="order-drawer" role="dialog" aria-label={`Order ${order.internal_order_id}`}>
      <header className="drawer-head">
        <div>
          <h2>{order.internal_order_id}</h2>
          <p className="muted">Order lifecycle from the OMS. Backend state is authoritative; this console does not modify it.</p>
        </div>
        <IconButton label="Close order detail" onClick={onClose}>
          <X size={16} />
        </IconButton>
      </header>
      <dl className="kv">
        {fact("OMS order", order.internal_order_id)}
        {fact("Client order ID", order.client_order_id ?? null)}
        {fact("Venue order ID", order.venue_order_id)}
        {fact("Pair", order.pair.toUpperCase())}
        {fact("Side", order.side.toUpperCase())}
        {fact("State", order.state)}
        {fact("Quantity", order.desired_qty)}
        {fact("Filled", order.filled_qty)}
        {fact("Limit price", null)}
        {fact("Average fill price", null)}
        {fact("Created / age", null)}
      </dl>
      <p className="muted">
        Limit price, average fill price and age are not part of the Production order read model yet, so they are not shown rather than estimated.
      </p>
      <h3>Fills</h3>
      {fills.status === "loading" && <p className="muted">Loading fill history…</p>}
      {fills.status === "unavailable" && (
        <Notice tone="info" role="status">
          <strong>Fill history unavailable</strong> · {fills.reason}
        </Notice>
      )}
      {fills.status === "error" && (
        <Notice tone="critical" role="alert">
          <strong>Fill history could not be read</strong> · {fills.message}
        </Notice>
      )}
      {fills.status === "ready" && fills.fills.length === 0 && (
        <p className="muted">No fills for this order in the current fill history.</p>
      )}
      {fills.status === "ready" && fills.fills.length > 0 && (
        <div className="table-scroll">
          <Table className="read-table">
            <Table.Header>
              <Table.Row>
                <Table.Head>Fill</Table.Head>
                <Table.Head className="numeric">Price</Table.Head>
                <Table.Head className="numeric">Quantity</Table.Head>
                <Table.Head className="numeric">Fee</Table.Head>
                <Table.Head>Filled · WITA</Table.Head>
              </Table.Row>
            </Table.Header>
            <Table.Body>
              {fills.fills.map((fill, index) => (
                <Table.Row key={fill.fill_id ?? index}>
                  <Table.Cell>{fill.fill_id ?? UNREPORTED}</Table.Cell>
                  <Table.Cell className="numeric">{fill.price ?? UNREPORTED}</Table.Cell>
                  <Table.Cell className="numeric">{fill.qty ?? UNREPORTED}</Table.Cell>
                  <Table.Cell className="numeric">
                    {fill.fee === undefined
                      ? UNREPORTED
                      : `${fill.fee}${fill.fee_currency ? ` ${fill.fee_currency.toUpperCase()}` : ""}`}
                  </Table.Cell>
                  <Table.Cell>{fill.filled_at ? formatWitaTimestamp(fill.filled_at) : UNREPORTED}</Table.Cell>
                </Table.Row>
              ))}
            </Table.Body>
          </Table>
        </div>
      )}
      {fills.status === "ready" && fills.total !== null && fills.total > fills.searched && (
        <p className="muted">Searched the latest {fills.searched} of {fills.total} fills only.</p>
      )}
    </aside>
  );
}
