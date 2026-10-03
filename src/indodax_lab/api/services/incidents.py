"""Incidents observed by the console: condition transitions with a durable event timeline.

An incident is a condition (reconciliation mismatch, venue degraded, ...) that the console saw
turn on and later turn off. Nothing is inferred about causes and nothing happens before the
first observation; the UI labels the history accordingly.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any

SEVERITIES = ("INFO", "CONTROL", "WARN", "CRITICAL", "HALT")
SOURCE = "console.observed_incidents"


@dataclass(frozen=True)
class Condition:
    key: str
    severity: str
    title: str
    subsystem: str
    detail: Mapping[str, Any]


class IncidentStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS incidents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL,
                    severity TEXT NOT NULL, title TEXT NOT NULL, subsystem TEXT NOT NULL,
                    started_at TEXT NOT NULL, resolved_at TEXT);
                CREATE TABLE IF NOT EXISTS incident_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, incident_id INTEGER,
                    at_utc TEXT NOT NULL, severity TEXT NOT NULL, subsystem TEXT NOT NULL,
                    message TEXT NOT NULL, payload_json TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS idx_events_incident ON incident_events(incident_id);
                CREATE TABLE IF NOT EXISTS incident_notifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, incident_id INTEGER NOT NULL,
                    channel TEXT NOT NULL, chat_ref TEXT NOT NULL, kind TEXT NOT NULL,
                    sent_at TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS idx_notif_incident
                    ON incident_notifications(incident_id);
                CREATE TABLE IF NOT EXISTS incident_acks (
                    incident_id INTEGER PRIMARY KEY, acked_by TEXT NOT NULL,
                    acked_at TEXT NOT NULL);
                """
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    # -- writes -----------------------------------------------------------------------------
    def open_incident(self, condition: Condition, at: datetime) -> int:
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO incidents (key, severity, title, subsystem, started_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    condition.key,
                    condition.severity,
                    condition.title,
                    condition.subsystem,
                    at.isoformat(),
                ),
            )
            incident_id = int(cursor.lastrowid)
            self._event(
                conn,
                incident_id,
                at,
                condition.severity,
                condition.subsystem,
                f"{condition.title} · observed",
                dict(condition.detail),
            )
        return incident_id

    def close_incident(self, incident_id: int, at: datetime, detail: Mapping[str, Any]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE incidents SET resolved_at = ? WHERE id = ?", (at.isoformat(), incident_id)
            )
            row = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
            self._event(
                conn,
                incident_id,
                at,
                "INFO",
                row["subsystem"],
                f"{row['title']} · condition cleared",
                dict(detail),
            )

    def add_event(
        self,
        at: datetime,
        severity: str,
        subsystem: str,
        message: str,
        payload: Mapping[str, Any],
        incident_id: int | None = None,
    ) -> None:
        with self._lock, self._connect() as conn:
            self._event(conn, incident_id, at, severity, subsystem, message, dict(payload))

    @staticmethod
    def _event(
        conn: sqlite3.Connection,
        incident_id: int | None,
        at: datetime,
        severity: str,
        subsystem: str,
        message: str,
        payload: dict[str, Any],
    ) -> None:
        conn.execute(
            "INSERT INTO incident_events (incident_id, at_utc, severity, subsystem, message,"
            " payload_json) VALUES (?, ?, ?, ?, ?, ?)",
            (
                incident_id,
                at.isoformat(),
                severity,
                subsystem,
                message,
                json.dumps(payload, default=str, sort_keys=True),
            ),
        )

    # -- escalation evidence ----------------------------------------------------------------
    def record_notification(
        self, incident_id: int, channel: str, chat_ref: str, kind: str, at: datetime
    ) -> None:
        """One row per message actually delivered (kind: FIRST, ESCALATION or RESOLVED)."""
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO incident_notifications (incident_id, channel, chat_ref, kind, sent_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (incident_id, channel, chat_ref, kind, at.isoformat()),
            )

    def notifications(self, incident_id: int) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM incident_notifications WHERE incident_id = ? ORDER BY id",
                (incident_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def acknowledge(self, incident_id: int, by: str, at: datetime) -> bool:
        """First acknowledgement wins; returns False when the incident was already acknowledged."""
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO incident_acks (incident_id, acked_by, acked_at)"
                " VALUES (?, ?, ?)",
                (incident_id, by, at.isoformat()),
            )
            return cursor.rowcount == 1

    def acknowledgement(self, incident_id: int) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM incident_acks WHERE incident_id = ?", (incident_id,)
            ).fetchone()
        return dict(row) if row else None

    def get(self, incident_id: int) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        return dict(row) if row else None

    # -- reads ------------------------------------------------------------------------------
    def open_by_key(self) -> dict[str, int]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, key FROM incidents WHERE resolved_at IS NULL"
            ).fetchall()
        return {row["key"]: int(row["id"]) for row in rows}

    def first_observation(self) -> datetime | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT MIN(at_utc) AS t FROM incident_events").fetchone()
        return datetime.fromisoformat(row["t"]) if row["t"] else None

    def incidents(self, since: datetime, limit: int = 200) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM incidents WHERE started_at >= ? OR resolved_at IS NULL"
                " ORDER BY id DESC LIMIT ?",
                (since.isoformat(), limit),
            ).fetchall()
            out = []
            for row in rows:
                events = conn.execute(
                    "SELECT * FROM incident_events WHERE incident_id = ? ORDER BY id LIMIT 100",
                    (row["id"],),
                ).fetchall()
                out.append({"row": dict(row), "events": [dict(e) for e in events]})
        return out

    def loose_events(self, since: datetime, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM incident_events WHERE incident_id IS NULL AND at_utc >= ?"
                " ORDER BY id DESC LIMIT ?",
                (since.isoformat(), limit),
            ).fetchall()
        return [dict(row) for row in rows]


def incident_label(incident_id: int) -> str:
    return f"INC-{incident_id:04d}"


class IncidentDetector:
    """Turns successive observations into opened/closed incidents and standalone events."""

    def __init__(
        self,
        store: IncidentStore,
        clock: Callable[[], datetime] | None = None,
        audit: Any = None,
    ) -> None:
        self._store = store
        self._audit = audit
        self._clock = clock or (lambda: datetime.now(UTC))
        self._last_mode: str | None = None

    @staticmethod
    def conditions(obs: Mapping[str, Any]) -> list[Condition]:
        found: list[Condition] = []
        if obs.get("reconciliation_healthy") is False:
            found.append(
                Condition(
                    "reconciliation_mismatch",
                    "CRITICAL",
                    "Reconciliation mismatch",
                    "reconciler",
                    {
                        "mismatches": obs.get("mismatch_count"),
                        "revision": obs.get("recon_revision"),
                    },
                )
            )
        if obs.get("kill_switch") is True:
            found.append(
                Condition(
                    "kill_switch_armed",
                    "HALT",
                    "Kill switch armed",
                    "control",
                    {"kill_switch": True},
                )
            )
        if obs.get("mode") == "HALTED":
            found.append(
                Condition("mode_halted", "HALT", "Execution halted", "control", {"mode": "HALTED"})
            )
        if (obs.get("unknown_orders") or 0) > 0:
            found.append(
                Condition(
                    "unknown_orders",
                    "CRITICAL",
                    "Orders with unresolved venue truth",
                    "oms",
                    {"unknown_orders": obs.get("unknown_orders")},
                )
            )
        venue = obs.get("venue_health")
        if venue in {"WARNING", "CRITICAL"}:
            found.append(
                Condition(
                    "venue_degraded",
                    "WARN" if venue == "WARNING" else "CRITICAL",
                    "Venue request health degraded",
                    "venue",
                    {"venue_health": venue},
                )
            )
        market = obs.get("market_health")
        if market in {"WARNING", "CRITICAL"}:
            found.append(
                Condition(
                    "market_data_degraded",
                    "WARN" if market == "WARNING" else "CRITICAL",
                    "Market data unavailable or stale",
                    "market",
                    {"market_health": market},
                )
            )
        risk = obs.get("risk_status")
        if risk in {"WARNING", "CRITICAL"}:
            found.append(
                Condition(
                    "risk_limit",
                    "WARN" if risk == "WARNING" else "CRITICAL",
                    "Risk limit utilization high" if risk == "WARNING" else "Risk limit breached",
                    "risk",
                    {"risk_status": risk},
                )
            )
        return found

    def _audit_entry(
        self, action: str, resource: str, reason: str, result: str, at: datetime
    ) -> None:
        if self._audit is None:
            return
        self._audit.append(
            actor="system",
            actor_class="system",
            action=action,
            resource=resource,
            reason=reason,
            result=result,
            source="console-observer",
            at=at,
        )

    def observe(self, obs: Mapping[str, Any]) -> None:
        now = self._clock().astimezone(UTC)
        active = {c.key: c for c in self.conditions(obs)}
        opened = self._store.open_by_key()
        for key, condition in active.items():
            if key not in opened:
                opened[key] = self._store.open_incident(condition, now)
                self._audit_entry(
                    "INCIDENT_OPENED",
                    incident_label(opened[key]),
                    condition.title,
                    "WARN" if condition.severity == "WARN" else "FAILED",
                    now,
                )
        for key, incident_id in list(opened.items()):
            if key not in active and key in self._store.open_by_key():
                self._store.close_incident(incident_id, now, {"observed": dict(obs)})
                self._audit_entry(
                    "INCIDENT_CLEARED", incident_label(incident_id), f"{key} cleared", "OK", now
                )
        mode = obs.get("mode")
        if mode and self._last_mode and mode != self._last_mode:
            self._store.add_event(
                now,
                "CONTROL",
                "control",
                f"Execution mode {self._last_mode} → {mode}",
                {"from": self._last_mode, "to": mode},
            )
            self._audit_entry(
                "MODE_TRANSITION", f"{self._last_mode} → {mode}", "Observed mode change", "OK", now
            )
        if mode:
            self._last_mode = str(mode)


def _telegram_state(store: IncidentStore, incident_id: int) -> dict[str, Any]:
    from indodax_lab.control.incident_escalation import notification_status

    return notification_status(store.notifications(incident_id), store.acknowledgement(incident_id))


def build_incidents_view(store: IncidentStore, days: int, now: datetime) -> dict[str, Any]:
    """Plain dict mirroring `IncidentsView`; the router validates it through the contract."""
    since = now - timedelta(days=days)
    rows = store.incidents(since)
    incidents = []
    durations: list[float] = []
    last_halt: datetime | None = None
    for item in rows:
        row = item["row"]
        started = datetime.fromisoformat(row["started_at"])
        resolved = datetime.fromisoformat(row["resolved_at"]) if row["resolved_at"] else None
        if resolved:
            durations.append((resolved - started).total_seconds())
        if row["severity"] == "HALT" and (last_halt is None or started > last_halt):
            last_halt = started
        incidents.append(
            {
                "id": incident_label(row["id"]),
                "key": row["key"],
                "title": row["title"],
                "severity": row["severity"],
                "subsystem": row["subsystem"],
                "started_at": started,
                "resolved_at": resolved,
                "duration_seconds": int((resolved - started).total_seconds()) if resolved else None,
                "telegram": _telegram_state(store, row["id"]),
                "events": [
                    {
                        "at": datetime.fromisoformat(e["at_utc"]),
                        "severity": e["severity"],
                        "subsystem": e["subsystem"],
                        "message": e["message"],
                        "payload": json.loads(e["payload_json"]),
                    }
                    for e in item["events"]
                ],
            }
        )
    return {
        "incidents": incidents,
        "open": sum(1 for i in incidents if i["resolved_at"] is None),
        "last_24h": sum(1 for i in incidents if i["started_at"] >= now - timedelta(hours=24)),
        "window_count": len(incidents),
        "median_resolve_seconds": int(median(durations)) if durations else None,
        "last_halt_at": last_halt,
        "observed_since": store.first_observation(),
    }
