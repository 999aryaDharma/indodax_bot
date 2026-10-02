import { useState, type ReactNode } from "react";
import { Table } from "@cloudflare/kumo";
import { Notice } from "../../components/Notice";
import { ArrowClockwise, CaretDown, CaretRight, CheckCircle, HourglassMedium, Lock, MagnifyingGlass, Prohibit, Hand, Eye, CircleNotch } from "@phosphor-icons/react";
import { getProductionReadiness } from "../../api/client";
import type { GateRequirementView, GateStatus, GateView } from "../../api/types";
import { useApi } from "../../api/useApi";
import { Button } from "../../components/Button";
import { Panel, StatusBadge, type Tone } from "../../components/primitives";

const GATE_BADGE: Record<GateStatus, { tone: Tone; label: string; icon: ReactNode }> = {
  PASS: { tone: "good", label: "PASS", icon: <CheckCircle size={11} weight="bold" /> },
  IN_REVIEW: { tone: "info", label: "IN REVIEW", icon: <MagnifyingGlass size={11} weight="bold" /> },
  IN_PROGRESS: { tone: "info", label: "IN PROGRESS", icon: <CircleNotch size={11} weight="bold" /> },
  BLOCKED: { tone: "warn", label: "BLOCKED", icon: <Prohibit size={11} weight="bold" /> },
  NOT_STARTED: { tone: "neutral", label: "NOT STARTED", icon: <HourglassMedium size={11} weight="bold" /> },
  LOCKED: { tone: "neutral", label: "LOCKED", icon: <Lock size={11} weight="bold" /> },
};

function Badge({ status }: { status: GateStatus }) {
  const spec = GATE_BADGE[status];
  return <StatusBadge tone={spec.tone} icon={spec.icon}>{spec.label}</StatusBadge>;
}

const REQ_BADGE: Record<GateRequirementView["status"], { tone: Tone; label: string }> = {
  MET: { tone: "good", label: "MET" },
  IN_PROGRESS: { tone: "info", label: "IN PROGRESS" },
  NOT_EVALUATED: { tone: "neutral", label: "NOT EVALUATED" },
};

const value = (row: GateRequirementView, which: "current" | "target") => {
  const number = row[which];
  if (number === null) return which === "current" ? "—" : "";
  return `${number}${row.unit}`;
};

function GateRow({ gate, open, onToggle }: { gate: GateView; open: boolean; onToggle: () => void }) {
  return (
    <li className={`gate-row ${open ? "is-open" : ""}`}>
      <Button variant="ghost" type="button" className="gate-line" aria-expanded={open} onClick={onToggle}>
        {open ? <CaretDown size={12} aria-hidden="true" /> : <CaretRight size={12} aria-hidden="true" />}
        <span className="mono muted">{gate.id}</span>
        <strong>{gate.name}</strong>
        <span className="gate-note">
          {gate.status === "PASS" && gate.signed_off_by
            ? `signed off by ${gate.signed_off_by}${gate.signed_off_at ? ` · ${gate.signed_off_at}` : ""}`
            : (gate.note ?? gate.summary)}
        </span>
        <Badge status={gate.status} />
      </Button>
      {open && (
        <div className="gate-detail">
          <Table className="grid-table">
            <Table.Header>
              <Table.Row>
                <Table.Head>Requirement</Table.Head>
                <Table.Head className="num">Current</Table.Head>
                <Table.Head className="num">Target</Table.Head>
                <Table.Head>Basis</Table.Head>
                <Table.Head>Status</Table.Head>
              </Table.Row>
            </Table.Header>
            <Table.Body>
              {gate.requirements.map((row) => (
                <Table.Row key={row.key}>
                  <Table.Cell>{row.label}</Table.Cell>
                  <Table.Cell className="num">{value(row, "current")}</Table.Cell>
                  <Table.Cell className="num">{row.target === null ? "evidence" : value(row, "target")}</Table.Cell>
                  <Table.Cell className="muted">{row.source === "NONE" ? "not recorded" : row.source.toLowerCase()}{row.evidence ? ` · ${row.evidence}` : ""}</Table.Cell>
                  <Table.Cell><StatusBadge tone={REQ_BADGE[row.status].tone}>{REQ_BADGE[row.status].label}</StatusBadge></Table.Cell>
                </Table.Row>
              ))}
            </Table.Body>
          </Table>
          <p className="panel-note">
            Meeting every target makes the gate eligible for review. It does not promote anything: promotion requires operator sign-off, recorded in the audit trail.
          </p>
        </div>
      )}
    </li>
  );
}

export function ReadinessGates({ now }: { now: Date }) {
  const state = useApi((signal) => getProductionReadiness(signal), []);
  const view = state.data?.data;
  const [openId, setOpenId] = useState<string | null>(null);
  const focus = openId ?? view?.gates.find((gate) => gate.status === "IN_PROGRESS")?.id ?? null;

  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Production Readiness</h1>
          <p>Eight gates between shadow observation and limited autonomy. A gate is passed by evidence and operator sign-off, never by elapsed time alone.</p>
        </div>
        <div className="heading-tools">
          {view?.next_review && <StatusBadge tone="info" icon={<MagnifyingGlass size={11} weight="bold" />}>NEXT: {view.next_review} REVIEW</StatusBadge>}
          <Button variant="secondary" size="sm" onClick={state.reload}>
            <ArrowClockwise size={15} /> Refresh
          </Button>
        </div>
      </header>
      {state.error && (
        <Notice tone="critical" role="alert">
          <strong>Could not read readiness</strong>
          <p>{state.error}</p>
        </Notice>
      )}
      {view && !view.registry_present && (
        <Notice tone="info" role="status">
          <strong>No sign-off registry</strong>
          <p>
            No gate has a recorded sign-off, so none is shown as passed. Requirement definitions come from the frozen SOP; recorded evidence is read from <code>readiness.json</code> in the Production state directory.
          </p>
        </Notice>
      )}
      {view && (
        <>
          <Panel title="Promotion path">
            <ol className="gate-path" aria-label="Gate progression">
              {view.gates.map((gate) => (
                <li key={gate.id} className={focus === gate.id ? "is-focus" : undefined}>
                  <Button variant="ghost" type="button" onClick={() => setOpenId(gate.id)}>
                    <span className="mono muted">{gate.id}</span>
                    <strong>{gate.name}</strong>
                    <Badge status={gate.status} />
                  </Button>
                </li>
              ))}
            </ol>
          </Panel>
          <div className="risk-mid readiness-split">
            <Panel title="Gate requirements">
              <ul className="gate-list">
                {view.gates.map((gate) => (
                  <GateRow key={gate.id} gate={gate} open={focus === gate.id} onToggle={() => setOpenId(focus === gate.id ? "" : gate.id)} />
                ))}
              </ul>
            </Panel>
            <Panel title="Mode eligibility">
              <div className="panel-body">
                <h4 className="eyebrow-free">Current mode</h4>
                {view.current_mode ? <StatusBadge tone="info" icon={<Eye size={11} weight="bold" />}>{view.current_mode}</StatusBadge> : <span className="muted">UNAVAILABLE</span>}
                <h4 className="eyebrow-free">Next eligible mode</h4>
                {view.next_mode ? <StatusBadge tone="research" icon={<Hand size={11} weight="bold" />}>{view.next_mode.replace("_", " ")}</StatusBadge> : <span className="muted">none from this state</span>}
                {view.unmet_gates.length > 0 && (
                  <>
                    <h4 className="eyebrow-free">Unmet gates</h4>
                    <ul className="unmet-list">
                      {view.unmet_gates.map((id) => {
                        const gate = view.gates.find((g) => g.id === id);
                        return (
                          <li key={id}>
                            <Lock size={12} aria-hidden="true" />
                            <span className="mono">{id}</span> {gate?.name} · {GATE_BADGE[gate?.status ?? "LOCKED"].label.toLowerCase()}
                          </li>
                        );
                      })}
                    </ul>
                  </>
                )}
                <p className="panel-note">Modes cannot be skipped. AUTONOMOUS LIMITED is not selectable from {view.current_mode ?? "the current mode"}; transitions follow the backend's legal transitions.</p>
              </div>
            </Panel>
          </div>
        </>
      )}
      <footer className="workspace-foot">Passing metrics does not equal authorization. Observed {now.toISOString().slice(11, 19)} UTC.</footer>
    </main>
  );
}
