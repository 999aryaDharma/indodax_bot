import { useState } from "react";
import { formatAmount } from "../../lib/format";
import { Table } from "@cloudflare/kumo";
import { ArrowClockwise, Lock, Power, Prohibit } from "@phosphor-icons/react";
import {
  getProductionEquityHistory,
  getProductionOverview,
  getProductionPortfolio,
  getProductionRisk,
  getProductionRiskLimits,
  getProductionValuation,
} from "../../api/client";
import type { RiskLimitItemView } from "../../api/types";
import { useApi } from "../../api/useApi";
import { Button } from "../../components/Button";
import { DrawdownChart, LimitBar } from "../../components/charts";
import { Panel, Segmented, StatusBadge } from "../../components/primitives";
import { formatWitaTimestamp } from "../../app/time";

const RANGES = ["24h", "7d", "30d", "90d"] as const;
type Range = (typeof RANGES)[number];
const MODES = ["DISABLED", "READ_ONLY", "SHADOW", "MANUAL_APPROVAL", "AUTONOMOUS_LIMITED"] as const;

const pct = (value: string | null | undefined, digits = 1) =>
  value == null ? "—" : `${(Number(value) * 100).toFixed(digits)}%`;
const money = (value: string | null | undefined) =>
  value == null ? "—" : formatAmount(Number(value));

function Metric({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="plain-metric">
      <span>{label}</span>
      <strong>{value}</strong>
      {note && <small>{note}</small>}
    </div>
  );
}

function statusTone(status: RiskLimitItemView["status"]) {
  return status === "BREACH" ? "crit" : status === "WARN" ? "warn" : status === "WITHIN_LIMIT" ? "good" : "neutral";
}

export function RiskMonitor({ now, onNavigate }: { now: Date; onNavigate?: (path: string) => void }) {
  const [range, setRange] = useState<Range>("30d");
  const risk = useApi((signal) => getProductionRisk(signal), []);
  const limits = useApi((signal) => getProductionRiskLimits(signal), []);
  const history = useApi((signal) => getProductionEquityHistory(range, signal), [range]);
  const valuation = useApi((signal) => getProductionValuation(signal), []);
  const portfolio = useApi((signal) => getProductionPortfolio(signal), []);
  const overview = useApi((signal) => getProductionOverview(signal), []);
  const reloadAll = () => [risk, limits, history, valuation, portfolio, overview].forEach((state) => state.reload());

  const riskView = risk.data?.data;
  const limitsView = limits.data?.data.evidence.status === "UNAVAILABLE" ? undefined : limits.data?.data;
  const hist = history.data?.data.evidence.status === "AVAILABLE" ? history.data.data : undefined;
  const val = valuation.data?.data.evidence.status === "UNAVAILABLE" ? undefined : valuation.data?.data;
  const mode = overview.data?.data.mode ?? null;
  const items = limitsView?.items ?? [];
  const ranked = items.filter((item) => item.utilization != null).sort((a, b) => Number(b.utilization) - Number(a.utilization));
  const worst = ranked[0];
  const state =
    items.length === 0
      ? "UNKNOWN"
      : items.some((i) => i.status === "BREACH")
        ? "BREACH"
        : items.some((i) => i.status === "WARN")
          ? "WARN"
          : items.every((i) => i.status === "UNAVAILABLE")
            ? "UNKNOWN"
            : "NORMAL";
  const killActive = riskView?.kill_switch_active;
  const warnAt = Number(limitsView?.warn_at ?? "0.7");
  const find = (key: string) => items.find((item) => item.key === key);
  const quote = val?.quote_currency?.toUpperCase() ?? "IDR";
  const hold = portfolio.data?.data.quote_hold ?? null;
  const equityNum = val?.equity ? Number(val.equity) : null;
  const holdFraction = hold != null && equityNum ? Number(hold) / equityNum : null;
  const cashAvailable = portfolio.data?.data.quote_available ?? null;

  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Risk Monitor</h1>
          <p>Risk and mode are backend-owned. This view shows observed utilization against the policy; it cannot change a limit.</p>
        </div>
        <div className="heading-tools">
          <Segmented label="Risk history range" value={range} onChange={setRange} options={RANGES.map((value) => ({ value, label: value.toUpperCase() }))} />
          {limitsView?.policy_id && <StatusBadge tone="research">{limitsView.policy_id}</StatusBadge>}
          <Button variant="secondary" size="sm" onClick={reloadAll}>
            <ArrowClockwise size={15} /> Refresh
          </Button>
        </div>
      </header>

      <section className="risk-top">
        <Panel title="Risk State" actions={<StatusBadge tone={state === "NORMAL" ? "good" : state === "WARN" ? "warn" : state === "BREACH" ? "crit" : "neutral"}>{state}</StatusBadge>}>
          <div className="panel-body">
            <h3>
              {state === "NORMAL" ? "All limits within policy" : state === "WARN" ? "A limit passed its warning level" : state === "BREACH" ? "A limit is breached" : "Risk state not determinable"}
            </h3>
            <p>
              {limitsView
                ? "A breach of a hard limit is handled by the Production risk engine. Warnings start at 70% of each limit."
                : (limits.data?.data.evidence.reason ?? "No risk policy was provided to this console.").replaceAll("_", " ")}
            </p>
            <dl className="fact-rows">
              <div><dt>Nearest limit</dt><dd>{worst ? `${worst.label} · ${pct(worst.utilization, 1)} used` : "UNAVAILABLE"}</dd></div>
              <div><dt>Last breach</dt><dd title="Needs an incident history source">UNAVAILABLE</dd></div>
              <div><dt>Policy loaded</dt><dd>{limitsView?.evidence.as_of ? `${formatWitaTimestamp(limitsView.evidence.as_of)} WITA` : "UNAVAILABLE"}</dd></div>
            </dl>
          </div>
        </Panel>

        <Panel title="Kill Switch" actions={<StatusBadge tone={killActive ? "crit" : "neutral"} icon={<Power size={11} weight="bold" />}>{killActive == null ? "UNKNOWN" : killActive ? "ARMED" : "DISARMED"}</StatusBadge>}>
          <div className="panel-body">
            <h3>{killActive == null ? "Kill switch state unknown" : killActive ? "New orders are blocked" : "Accepting operations"}</h3>
            <p>
              {killActive == null
                ? "No kill-switch sentinel is visible to this console, so absence is not read as disarmed."
                : killActive
                  ? "Existing venue orders have not been modified. Reset is a guarded workflow in Operations."
                  : `System is accepting trading operations according to the current execution mode${mode ? ` (${mode})` : ""}.`}
            </p>
            <Button variant="destructive" size="sm" onClick={() => onNavigate?.("/production/operations")}>
              <Prohibit size={14} /> {killActive ? "Open guarded reset" : "Open guarded halt"}
            </Button>
            <p className="panel-note">Opens the guarded workflow in Operations. Blocks new orders only; it does not liquidate positions or cancel working orders.</p>
          </div>
        </Panel>

        <Panel title="Runtime mode · status only" actions={mode ? <StatusBadge tone="info">{mode}</StatusBadge> : undefined}>
          <ul className="mode-list">
            {MODES.map((name) => (
              <li key={name} className={name === mode ? "is-current" : undefined}>
                <span>{name.replace("_", " ")}</span>
                <em>
                  {name === mode ? "CURRENT" : mode ? <><Lock size={11} /> NOT VERIFIED HERE</> : "UNAVAILABLE"}
                </em>
              </li>
            ))}
          </ul>
          <p className="panel-note">
            Outside progression: HALTED, RECOVERY. Mode transitions follow backend legal transitions; promotion gates need operator and reviewer sign-off and are not evaluated by this console.
          </p>
        </Panel>
      </section>

      <section className="metric-grid" aria-label="Risk metrics">
        <Metric label="Current equity" value={val?.equity ? `${quote} ${money(val.equity)}` : "—"} note={hist?.peak && hist.drawdown && val?.equity ? `vs peak ${pct(String(-Number(hist.drawdown)), 1)}` : undefined} />
        <Metric label="Peak equity" value={hist ? `${quote} ${money(hist.peak)}` : "—"} note={hist?.peak_at ? `${formatWitaTimestamp(hist.peak_at)} WITA` : "Observed since first sample"} />
        <Metric label="Drawdown" value={pct(hist?.drawdown, 2)} note={find("drawdown")?.limit ? `limit ${pct(find("drawdown")?.limit, 0)}` : undefined} />
        <Metric label="Daily loss" value={find("daily_loss")?.used != null ? pct(find("daily_loss")?.used, 2) : "—"} note={find("daily_loss")?.limit ? `limit ${pct(find("daily_loss")?.limit, 0)}` : undefined} />
        <Metric label="Weekly loss" value={find("weekly_loss")?.used != null ? pct(find("weekly_loss")?.used, 2) : "—"} note={find("weekly_loss")?.limit ? `limit ${pct(find("weekly_loss")?.limit, 0)}` : undefined} />
        <Metric label="Gross exposure" value={pct(val?.exposure_fraction)} note={val?.exposure ? `${quote} ${money(val.exposure)}` : undefined} />
        <Metric label="Available capital" value={cashAvailable ? `${quote} ${money(cashAvailable)}` : "—"} note={cashAvailable && equityNum ? `${pct(String(Number(cashAvailable) / equityNum))} of equity` : undefined} />
        <Metric label="Orders / minute" value="UNAVAILABLE" note="Throttle history is private to the risk engine" />
      </section>

      <section className="risk-mid">
        <Panel title={`Drawdown · ${range.toUpperCase()}`} meta="Peak-to-trough, % of observed peak equity">
          {hist ? (
            <DrawdownChart points={hist.points} hardLimit={find("drawdown")?.limit ? Number(find("drawdown")?.limit) : null} warnAt={warnAt} />
          ) : (
            <p className="chart-empty" role="status">
              {(history.data?.data.evidence.reason ?? "History unavailable").replaceAll("_", " ")}
            </p>
          )}
        </Panel>
        <Panel title="Exposure & Capital">
          <div className="panel-body">
            <h4 className="eyebrow-free">Exposure by asset · % of equity</h4>
            {val && val.assets.length > 0 ? (
              <ul className="bar-rows">
                {val.assets.map((asset) => (
                  <li key={asset.currency}>
                    <span>{asset.currency.toUpperCase()}/{val.quote_currency?.toUpperCase()}</span>
                    <LimitBar utilization={asset.weight == null ? null : Number(asset.weight) / 0.4} warnAt={0.7} status="WITHIN_LIMIT" />
                    <b>{pct(asset.weight, 1)}</b>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="panel-note">No priced positions.</p>
            )}
            <p className="panel-note">Bar scale 0–40% of equity.</p>
            <h4 className="eyebrow-free">Capital utilization</h4>
            <ul className="bar-rows">
              <li><span>Positions</span><LimitBar utilization={val?.exposure_fraction ? Number(val.exposure_fraction) : null} warnAt={0.7} status="WITHIN_LIMIT" /><b>{pct(val?.exposure_fraction)}</b></li>
              <li><span>Working orders (reserved)</span><LimitBar utilization={holdFraction} warnAt={0.7} status="WITHIN_LIMIT" /><b>{pct(holdFraction == null ? null : String(holdFraction))}</b></li>
              <li><span>Available cash</span><LimitBar utilization={cashAvailable && equityNum ? Number(cashAvailable) / equityNum : null} warnAt={0.7} status="WITHIN_LIMIT" /><b>{cashAvailable && equityNum ? pct(String(Number(cashAvailable) / equityNum)) : "—"}</b></li>
            </ul>
          </div>
        </Panel>
      </section>

      <Panel title="Limits & thresholds" meta="Bar = usage · amber tick = warn at 70% · end of track = hard limit">
        <Table className="grid-table limits-table">
          <Table.Body>
            {items.length === 0 ? (
              <Table.Row className="empty-row"><Table.Cell>{(limits.data?.data.evidence.reason ?? "No limits to display").replaceAll("_", " ")}</Table.Cell></Table.Row>
            ) : (
              items.map((item) => (
                <Table.Row key={item.key}>
                  <Table.Cell>{item.label}</Table.Cell>
                  <Table.Cell className="bar-cell"><LimitBar utilization={item.utilization == null ? null : Number(item.utilization)} warnAt={warnAt} status={item.status} /></Table.Cell>
                  <Table.Cell className="num">
                    {item.status === "UNAVAILABLE" ? "UNAVAILABLE" : item.unit === "COUNT" ? `${Number(item.used)} / ${Number(item.limit)}` : `${pct(item.used, 1)} / ${pct(item.limit, 0)}`}
                  </Table.Cell>
                  <Table.Cell>
                    <StatusBadge tone={statusTone(item.status)}>
                      {item.status === "UNAVAILABLE" ? "UNAVAILABLE" : `${item.status.replace("_", " ")} · ${pct(item.utilization, 0)} used`}
                    </StatusBadge>
                  </Table.Cell>
                </Table.Row>
              ))
            )}
          </Table.Body>
        </Table>
      </Panel>
      <footer className="workspace-foot">
        Observed {now.toISOString().slice(11, 19)} UTC · limits come from the Production risk policy; utilization is computed from observed equity since this console began sampling.
      </footer>
    </main>
  );
}
