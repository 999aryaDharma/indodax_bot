import { useEffect, useState } from "react";
import { ArrowClockwise, Pause, Play } from "@phosphor-icons/react";
import { getProductionAuditLog, getProductionPositions, getProductionReconciliation, getProductionValuation } from "../../api/client";
import { useApi } from "../../api/useApi";
import { formatAge, formatWitaTimestamp } from "../../app/time";
import { Button } from "../../components/Button";
import { Notice } from "../../components/Notice";
import { GridTable, MetricStrip, Panel, StatusBadge, type Tone } from "../../components/primitives";

const REFRESH_MS = 10_000;
const pair = (value: string) => value.toUpperCase().replace("_", "/");
const number = (value: number | null, digits = 0) => (value == null ? "—" : value.toLocaleString("en-US", { maximumFractionDigits: digits }));
const clock = (iso: string) => formatWitaTimestamp(iso).slice(-8);

const RESULT_TONE: Record<string, Tone> = { OK: "good", FAILED: "crit", WARN: "warn", BLOCKED: "crit" };

/**
 * Live Operations (frame 11), built only from sources this console really has: the reconciliation
 * heartbeat, the mark-to-market of held positions and the append-only audit trail as the live feed.
 * The signal scan loop belongs to the legacy flat bot and has no API, so its panels say so.
 */
export function LiveOperations({ now }: { now: Date }) {
  const reconciliation = useApi((signal) => getProductionReconciliation(signal), []);
  const positions = useApi((signal) => getProductionPositions(signal), []);
  const valuation = useApi((signal) => getProductionValuation(signal), []);
  const feed = useApi((signal) => getProductionAuditLog({ limit: 25, offset: 0, hours: 24 }, signal), []);
  const [paused, setPaused] = useState(false);

  const reloadAll = () => [reconciliation, positions, valuation, feed].forEach((state) => state.reload());
  useEffect(() => {
    if (paused) return undefined;
    const timer = window.setInterval(reloadAll, REFRESH_MS);
    return () => window.clearInterval(timer);
  });

  const recon = reconciliation.data?.data;
  const heartbeat = recon?.evidence.as_of ?? null;
  const loopState = !recon ? "UNKNOWN" : recon.evidence.freshness === "FRESH" ? "RUNNING" : recon.evidence.freshness === "STALE" ? "STALE" : "UNKNOWN";
  const loopTone: Tone = loopState === "RUNNING" ? "good" : loopState === "STALE" ? "warn" : "neutral";

  const marks = new Map(
    (valuation.data?.data.evidence.status === "AVAILABLE" ? valuation.data.data.assets : []).map((asset) => [asset.currency, asset.mark_price == null ? null : Number(asset.mark_price)]),
  );
  const held = (positions.data?.data.data ?? [])
    .map((position) => {
      const base = position.pair.split("_")[0];
      const qty = Number(position.base_qty);
      const cost = Number(position.cost_basis);
      const mark = marks.get(base) ?? null;
      const value = mark == null ? null : qty * mark;
      return { pair: position.pair, qty, entry: qty > 0 ? cost / qty : null, mark, pnl: value == null ? null : value - cost, pnlFraction: value == null || cost === 0 ? null : (value - cost) / cost };
    })
    .filter((row) => row.qty > 0);

  const entries = feed.data?.data.entries ?? [];
  const failed = feed.data?.data.summary_failed ?? null;
  const error = reconciliation.error ?? positions.error ?? feed.error;

  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Live operations</h1>
          <p>What the running system is doing now: heartbeat, held positions and the audit trail as it is written. Refreshes every {REFRESH_MS / 1000} seconds.</p>
        </div>
        <div className="heading-tools">
          <Button size="sm" onClick={() => setPaused(!paused)} aria-pressed={paused}>
            {paused ? <Play size={15} /> : <Pause size={15} />} {paused ? "Resume feed" : "Pause feed"}
          </Button>
          <Button size="sm" onClick={reloadAll}>
            <ArrowClockwise size={15} /> Refresh
          </Button>
        </div>
      </header>
      {error && (
        <Notice tone="critical" role="alert">
          <strong>Could not read live operations</strong>
          <p>{error}</p>
        </Notice>
      )}
      <MetricStrip
        label="Live operations summary"
        items={[
          { label: "Loop state", value: <StatusBadge tone={loopTone}>{loopState}</StatusBadge>, note: "from the reconciliation heartbeat" },
          { label: "Last reconcile", value: heartbeat ? `${formatAge(heartbeat, now)} ago` : "UNAVAILABLE", note: heartbeat ? `${formatWitaTimestamp(heartbeat)} WITA` : undefined },
          { label: "Held positions", value: held.length },
          { label: "Audit events (24h)", value: feed.data ? feed.data.data.summary_entries : "UNAVAILABLE" },
          { label: "Failed actions", value: failed ?? "UNAVAILABLE", tone: failed ? "crit" : undefined },
        ]}
      />
      <div className="live-grid">
        <Panel title="Monitored positions" meta="marked to the public ticker each cycle">
          <GridTable
            rows={held}
            rowKey={(row) => row.pair}
            empty="No open position."
            columns={[
              { label: "Pair", align: "mono", cell: (row) => pair(row.pair) },
              { label: "Quantity", align: "num", cell: (row) => number(row.qty, 8) },
              { label: "Entry", align: "num", cell: (row) => number(row.entry) },
              { label: "Mark", align: "num", cell: (row) => (row.mark == null ? "UNAVAILABLE" : number(row.mark)) },
              { label: "P&L", align: "num", cell: (row) => (row.pnl == null ? "UNAVAILABLE" : `${row.pnl >= 0 ? "+" : "−"}${number(Math.abs(row.pnl))} (${((row.pnlFraction ?? 0) * 100).toFixed(1)}%)`) },
            ]}
          />
        </Panel>
        <Panel title="Live feed" meta={paused ? "paused" : "newest first · auto-refresh"}>
          <GridTable
            rows={entries}
            rowKey={(entry) => String(entry.seq)}
            empty={feed.data?.data.evidence.status === "UNAVAILABLE" ? "Audit trail unavailable." : "No audit events in the last 24 hours."}
            columns={[
              { label: "Time (WITA)", align: "mono", cell: (entry) => clock(entry.at) },
              { label: "Actor", align: "muted", cell: (entry) => entry.actor },
              { label: "Action", align: "mono", cell: (entry) => entry.action },
              { label: "Detail", cell: (entry) => `${entry.resource} · ${entry.reason}` },
              { label: "Result", cell: (entry) => <StatusBadge tone={RESULT_TONE[entry.result] ?? "neutral"}>{entry.result}</StatusBadge> },
            ]}
          />
        </Panel>
      </div>
      <Panel title="Signal scan loop" meta="UNAVAILABLE">
        <Notice tone="info" role="note">
          <strong>Pair scan status and shadow signals are not available here.</strong>
          <p>The per-pair scan, scoring and signal notification loop belongs to the legacy flat bot and exposes no API. Nothing on this page is simulated in its place; candidates are tracked in the Research tournament.</p>
        </Notice>
      </Panel>
    </main>
  );
}
