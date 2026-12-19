import { useState } from "react";
import { Moon } from "@phosphor-icons/react";
import { Notice } from "../../components/Notice";
import { Button } from "../../components/Button";
import { StatusBadge } from "../../components/primitives";
import { ControlPlaneError, postNightPermission } from "../../api/client";
import type { CommandStateView, NightPermissionView } from "../../api/types";
import { formatWitaTimestamp } from "../../app/time";
import { formatIdr } from "../../lib/format";
import { ConfirmationModal } from "./commands";

const witaTime = (iso: string) => formatWitaTimestamp(iso).slice(-8, -3);
const words = (code: string) => code.replaceAll("_", " ");
const idr = (value: string) => formatIdr(String(Math.ceil(Number(value))));

/** Tonight's entry permission: the same switch as the Telegram buttons (CR-20261219). */
export function NightPermission({ night, control, onChanged }: { night: NightPermissionView | null; control: CommandStateView | null; onChanged: () => void }) {
  const [asking, setAsking] = useState<{ active: boolean; requestId: string } | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!night) {
    return <p className="night-permission muted">Night permission: UNAVAILABLE. Every entry waits for your approval.</p>;
  }
  const on = night.status === "ACTIVE";
  const hours = `${witaTime(night.starts_at)}–${witaTime(night.ends_at)} WITA`;
  const limits = `up to ${night.max_entries} entries, total risk ≤ ${idr(night.max_risk_idr)} incl. fees if every stop is hit`;
  const reason = `Night permission ${asking?.active ? "on" : "off"}, from the Approvals page`;
  const canControl = control?.evidence.status === "AVAILABLE" && control.can_control;

  async function confirm() {
    if (!asking) return;
    setSubmitting(true);
    try {
      const receipt = await postNightPermission({ request_id: asking.requestId, reason, expected_revision: control?.command_revision ?? 0, active: asking.active });
      if (receipt.status !== "APPLIED") setError(`Not changed: ${receipt.validation_issues.map(words).join(", ") || receipt.status}.`);
    } catch (cause) {
      setError(cause instanceof ControlPlaneError ? cause.message : "The change could not be sent.");
    } finally {
      setSubmitting(false);
      setAsking(null);
      onChanged();
    }
  }

  return (
    <section className="night-permission" aria-label="Night permission">
      <Moon size={20} aria-hidden="true" />
      <div>
        <strong>Night permission</strong>{" "}
        <StatusBadge tone={on ? "info" : night.status === "LAPSED" ? "warn" : "neutral"}>{on ? "ON TONIGHT" : night.status === "LAPSED" ? "STOPPED" : "OFF"}</StatusBadge>
        <p>
          {on
            ? `${hours} · ${night.used_entries} of ${night.max_entries} entries used · risk ${idr(night.used_risk_idr)} of ${idr(night.max_risk_idr)} · turns itself off at ${witaTime(night.ends_at)}`
            : `${hours} · ${limits}, sent without waiting for your tap. Lasts one night.`}
        </p>
        {night.status === "LAPSED" && night.end_reason && <p>Stopped by {words(night.end_reason)}. New entries wait for your approval.</p>}
        {!on && night.blocked_reason && <p>Cannot be turned on now: {words(night.blocked_reason)}.</p>}
      </div>
      <Button
        variant="secondary"
        className="touch-target"
        disabled={!canControl || (!on && night.blocked_reason !== null)}
        onClick={() => {
          setError(null);
          setAsking({ active: !on, requestId: `cmd-${Date.now()}-${Math.random().toString(16).slice(2, 8)}` });
        }}
      >
        {on ? "Turn off" : "Turn on for tonight"}
      </Button>
      {error && (
        <Notice tone="critical" role="alert">
          {error}
        </Notice>
      )}
      <ConfirmationModal
        isOpen={asking !== null}
        title={asking?.active ? "Let the trader enter by itself tonight?" : "Turn the night permission off?"}
        commandType="night-permission"
        expectedRevision={control?.command_revision ?? 0}
        requestId={asking?.requestId ?? ""}
        reason={reason}
        impactDetails={
          asking?.active ? (
            <>
              <p>
                {hours}, tonight only: {limits}. A price that jumps past a stop can lose more.
              </p>
              <p>Price, liquidity, risk and reconciliation checks still apply. It stops on a restart, kill switch, UNKNOWN order or reconciliation problem.</p>
            </>
          ) : (
            <p>New entries wait for your approval again. Open positions stay open and their stop losses keep running.</p>
          )
        }
        onConfirm={() => void confirm()}
        onCancel={() => setAsking(null)}
        isSubmitting={submitting}
      />
    </section>
  );
}
