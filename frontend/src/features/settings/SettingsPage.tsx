import { useEffect, useState } from "react";
import { ControlPlaneError, getProductionSession } from "../../api/client";
import { SelectField, TabStrip } from "../../components/primitives";
import type { SessionView } from "../../api/types";
import { routes } from "../../app/context";
import { isLandingPath, type Preferences } from "../../app/preferences";

export const SETTINGS_SECTIONS = [
  { key: "operator-profile", label: "Operator profile" },
  { key: "notifications", label: "Notifications" },
  { key: "console", label: "Console" },
  { key: "api-access", label: "API access" },
  { key: "security", label: "Security" },
  { key: "platform", label: "Platform" },
] as const;
export type SettingsSection = (typeof SETTINGS_SECTIONS)[number]["key"];
export const isSettingsSection = (value: string | null): value is SettingsSection =>
  SETTINGS_SECTIONS.some((section) => section.key === value);

const UNREPORTED = "UNAVAILABLE";

export function SettingsTabs({
  active,
  onChange,
}: {
  active: SettingsSection;
  onChange: (section: SettingsSection) => void;
}) {
  return (
    <TabStrip
      label="Settings sections"
      value={active}
      options={SETTINGS_SECTIONS.map((section) => ({ value: section.key, label: section.label }))}
      onChange={(next) => onChange(next as SettingsSection)}
    />
  );
}

function Fact({ label, value, note }: { label: string; value: string | null; note?: string }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>
        {value ?? UNREPORTED}
        {value === null && note ? <span className="muted"> · {note}</span> : null}
      </dd>
    </>
  );
}

function OperatorProfile() {
  const [state, setState] = useState<
    { status: "loading" } | { status: "ready"; session: SessionView } | { status: "error"; message: string }
  >({ status: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    getProductionSession(controller.signal)
      .then((envelope) => {
        if (!controller.signal.aborted) setState({ status: "ready", session: envelope.data });
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        setState({
          status: "error",
          message: error instanceof ControlPlaneError ? `${error.message} (${error.code})` : "The identity source did not answer.",
        });
      });
    return () => controller.abort();
  }, []);

  const session = state.status === "ready" ? state.session : null;
  const known = session !== null && session.evidence.status === "AVAILABLE";
  const missing = "not provided by the identity source";
  return (
    <section className="settings-section" aria-label="Operator profile">
      <h2>Operator profile</h2>
      <p className="muted">
        Operator identity and authorities are resolved by the backend on every request. This console displays them and cannot change them.
      </p>
      {state.status === "loading" && <p className="muted">Resolving identity…</p>}
      {state.status === "error" && (
        <p className="read-notice is-critical" role="alert">
          <strong>Identity could not be read</strong> · {state.message}
        </p>
      )}
      {state.status === "ready" && !known && (
        <p className="read-notice" role="status">
          <strong>Identity unavailable</strong> · {session?.evidence.reason ?? "no reason reported"}
        </p>
      )}
      {session && (
        <dl className="kv">
          <Fact label="Operator" value={session.subject} />
          <Fact label="Role" value={session.actor_class} />
          <Fact label="Authorities" value={session.capabilities.length ? session.capabilities.join(", ") : null} />
          <Fact label="Operator ID" value={null} note={missing} />
          <Fact label="Last sign-in" value={null} note={missing} />
          <Fact label="Session assurance" value={null} note={missing} />
          <Fact label="Display name" value={null} note={missing} />
          <Fact label="Language" value={null} note={missing} />
          <Fact label="Alert email" value={null} note={missing} />
        </dl>
      )}
    </section>
  );
}

function Notifications() {
  return (
    <section className="settings-section" aria-label="Notifications">
      <h2>Notifications</h2>
      <p className="read-notice" role="status">
        <strong>No notification service is configured on this console.</strong> Delivery channels and escalation rules appear here once a backend source provides them.
      </p>
      <dl className="kv">
        <Fact label="Telegram" value={null} note="no delivery source" />
        <Fact label="Email" value={null} note="no delivery source" />
        <Fact label="In-app console" value={null} note="no alert feed source" />
        <Fact label="Escalation" value={null} note="no escalation policy source" />
      </dl>
    </section>
  );
}

function ApiAccess() {
  return (
    <section className="settings-section" aria-label="API access">
      <h2>API access</h2>
      <p className="muted">
        Key issuance and rotation are not provided by this console. It never lists, reveals or rotates a key.
      </p>
      <h3>Access policy</h3>
      <p className="muted">Properties of this API surface, not preferences.</p>
      <dl className="kv">
        <Fact label="Order submission" value="NOT OFFERED · this API has no order-submission route" />
        <Fact label="Withdrawal" value="NOT OFFERED · this API has no withdrawal route" />
        <Fact label="Production reads" value="signed backend identity, see Operator profile" />
        <Fact label="Keys" value={null} note="no key registry source" />
      </dl>
    </section>
  );
}

function Security({ onNavigate }: { onNavigate: (path: string) => void }) {
  const linkTo = (label: string, path: string) =>
    routes.some((route) => route.path === path) ? (
      <button type="button" className="link-button" onClick={() => onNavigate(path)}>
        {label}
      </button>
    ) : null;
  return (
    <section className="settings-section" aria-label="Security">
      <h2>Security</h2>
      <p className="muted">
        Authentication factors and sessions belong to the identity provider. Production authority is not granted here.
      </p>
      <dl className="kv">
        <Fact label="Two-factor method" value={null} note="owned by the identity provider" />
        <Fact label="Session timeout" value={null} note="owned by the identity provider" />
        <Fact label="Active sessions" value={null} note="owned by the identity provider" />
      </dl>
      <h3>Governed elsewhere</h3>
      <p className="muted">These actions carry production authority. They are confirmed on the surface that owns them, not here.</p>
      <dl className="kv">
        <dt>Kill switch reset</dt>
        <dd>{linkTo("Risk Monitor", "/production/risk")}</dd>
        <dt>Candidate promotion</dt>
        <dd>{linkTo("Research governance", "/research/promotions")}</dd>
      </dl>
    </section>
  );
}

function ConsolePreferences({
  preferences,
  onChange,
  saved,
}: {
  preferences: Preferences;
  onChange: (next: Preferences) => void;
  saved: boolean;
}) {
  const landingRoutes = routes.filter((route) => isLandingPath(route.path));
  return (
    <section className="settings-section" aria-label="Console">
      <h2>Console</h2>
      <p className="muted">
        Presentation preferences for this console. These values affect what is rendered here and never what is stored, exchanged, or recorded. They are stored in this browser only.
      </p>
      {!saved && (
        <p className="read-notice is-critical" role="alert">
          Preferences could not be saved in this browser; they apply to this session only.
        </p>
      )}
      <h3>Display</h3>
      <dl className="kv">
        <Fact label="Time zone" value="Asia/Makassar · WITA (UTC+8), fixed" />
      </dl>
      <fieldset className="field-row">
        <legend>Table density</legend>
        {(["comfortable", "compact"] as const).map((density) => (
          <label key={density}>
            <input
              type="radio"
              name="density"
              aria-label={`Table density: ${density === "compact" ? "Compact" : "Comfortable"}`}
              checked={preferences.density === density}
              onChange={() => onChange({ ...preferences, density })}
            />{" "}
            {density === "compact" ? "Compact" : "Comfortable"}
          </label>
        ))}
      </fieldset>
      <label className="field-row">
        <input
          type="checkbox"
          aria-label="Reduce motion"
          checked={preferences.reduceMotion}
          onChange={(event) => onChange({ ...preferences, reduceMotion: event.target.checked })}
        />{" "}
        Reduce motion
      </label>
      <label className="field-row">
        <input
          type="checkbox"
          aria-label="Collapse sidebar on load"
          checked={preferences.collapseSidebar}
          onChange={(event) => onChange({ ...preferences, collapseSidebar: event.target.checked })}
        />{" "}
        Collapse sidebar on load
      </label>
      <h3>Defaults</h3>
      <SelectField
        label="Landing page"
        value={preferences.landingPath}
        onChange={(next) => onChange({ ...preferences, landingPath: next })}
        options={landingRoutes.map((route) => ({ value: route.path, label: `${route.context} · ${route.label}` }))}
      />
      <SelectField
        label="Default pair scope (System Overview)"
        value={preferences.defaultScope}
        onChange={(next) => onChange({ ...preferences, defaultScope: next as Preferences["defaultScope"] })}
        options={[
          { value: "all", label: "All pairs" },
          { value: "btc_idr", label: "BTC/IDR" },
          { value: "eth_idr", label: "ETH/IDR" },
        ]}
      />
    </section>
  );
}

export function SettingsPage({
  section,
  onSectionChange,
  preferences,
  onPreferencesChange,
  saved,
  onNavigate,
}: {
  section: string | null;
  onSectionChange: (section: SettingsSection) => void;
  preferences: Preferences;
  onPreferencesChange: (next: Preferences) => void;
  saved: boolean;
  onNavigate: (path: string) => void;
}) {
  const active: SettingsSection = isSettingsSection(section) ? section : "console";
  return (
    <main className="workspace">
      <header className="page-heading">
        <div>
          <h1>Settings</h1>
          <p>
            Console preferences and the identity this session runs as. Strategy parameters, risk limits and venue credentials are not managed here.
          </p>
        </div>
      </header>
      <SettingsTabs active={active} onChange={onSectionChange} />
      {active === "operator-profile" && <OperatorProfile />}
      {active === "notifications" && <Notifications />}
      {active === "console" && (
        <ConsolePreferences preferences={preferences} onChange={onPreferencesChange} saved={saved} />
      )}
      {active === "api-access" && <ApiAccess />}
      {active === "security" && <Security onNavigate={onNavigate} />}
    </main>
  );
}
