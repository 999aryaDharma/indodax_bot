"""Append-only, hash-chained G0-G7 sign-off journal (K4).

The console never writes it. An operator CLI (``cli/signoff.py``) appends two kinds of entry:

- ``requirement``: one recorded fact for a gate requirement (yes/no or a numeric counter) with an
  evidence reference and who recorded it;
- ``gate``: a status for a gate. ``PASS`` is accepted only when the previous gate is PASS, every
  requirement of the gate is recorded as met, and the reviewer is a different person than the
  work owner.

Each line carries ``seq``, ``prev`` (hash of the previous line) and its own ``hash``, so an edit,
deletion in the middle or reorder is detected on load. Truncating the tail cannot be detected from
the file alone: publish ``journal_head`` somewhere the file owner cannot rewrite.

A recorded PASS is history, not authority: the derived registry demotes it to BLOCKED when a later
entry makes a requirement unmet or the previous gate stops passing. A broken chain makes the
registry read as absent, so nothing passes on a tampered file.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from indodax_lab.api.services.readiness import GATES, STATUSES, Requirement, _met

JOURNAL_FILE = "readiness-signoffs.jsonl"
GENESIS = "0" * 64
_REQUIREMENTS: dict[str, tuple[str, Requirement]] = {
    r.key: (g.id, r) for g in GATES for r in g.requirements
}
_GATE_ORDER = [g.id for g in GATES]


class SignoffError(ValueError):
    """A sign-off was refused or the journal failed verification; the message is the reason."""


def _digest(entry: dict[str, Any]) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def load_journal(root: Path) -> list[dict[str, Any]]:
    """Read and verify the whole chain; raise ``SIGNOFF_CHAIN_BROKEN:<line>`` on any mismatch."""
    path = Path(root) / JOURNAL_FILE
    if not path.is_file():
        return []
    entries: list[dict[str, Any]] = []
    previous = GENESIS
    for index, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
        try:
            entry = json.loads(line)
        except ValueError as exc:
            raise SignoffError(f"SIGNOFF_CHAIN_BROKEN:{index}") from exc
        if (
            not isinstance(entry, dict)
            or entry.get("seq") != index
            or entry.get("prev") != previous
            or entry.get("hash") != _digest(entry)
        ):
            raise SignoffError(f"SIGNOFF_CHAIN_BROKEN:{index}")
        previous = entry["hash"]
        entries.append(entry)
    return entries


def _latest(entries: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    requirements: dict[str, Any] = {}
    gates: dict[str, Any] = {}
    for entry in entries:
        if entry["kind"] == "requirement":
            requirements[entry["key"]] = entry
        else:
            gates[entry["gate"]] = entry
    return requirements, gates


def _unmet(gate: str, requirements: dict[str, Any]) -> list[str]:
    definition = next(g for g in GATES if g.id == gate)
    missing = []
    for requirement in definition.requirements:
        record = requirements.get(requirement.key)
        if record is None:
            missing.append(requirement.key)
        elif requirement.target is None:
            if record.get("met") is not True:
                missing.append(requirement.key)
        elif _met(requirement, record.get("current"), None) != "MET":
            missing.append(requirement.key)
    return missing


def derive_registry(root: Path) -> dict[str, Any]:
    """Registry dict in the shape ``build_readiness`` reads, derived from the verified journal."""
    entries = load_journal(root)
    requirements, gates = _latest(entries)
    registry: dict[str, Any] = {
        "gates": {},
        "requirements": {},
        "journal_head": entries[-1]["hash"] if entries else GENESIS,
        "source": "signoff_journal",
    }
    for key, record in requirements.items():
        value = {"met": record["met"]} if "met" in record else {"current": record["current"]}
        registry["requirements"][key] = {**value, "evidence": record["evidence_ref"]}
    previous_pass = True
    for gate in _GATE_ORDER:
        record = gates.get(gate)
        if record is None:
            previous_pass = False
            continue
        status, note = record["status"], record.get("note", "")
        if status == "PASS":
            unmet = _unmet(gate, requirements)
            if unmet:
                status = "BLOCKED"
                note = f"PASS demoted: requirement(s) no longer met: {', '.join(unmet)}"
            elif not previous_pass and gate != _GATE_ORDER[0]:
                status, note = "BLOCKED", "PASS demoted: the previous gate is not PASS"
        registry["gates"][gate] = {
            "status": status,
            "signed_off_by": record.get("reviewer"),
            "signed_off_at": record["at"],
            "work_owner": record.get("work_owner"),
            "note": note,
        }
        previous_pass = status == "PASS"
    return registry


def _append(root: Path, fields: dict[str, Any]) -> dict[str, Any]:
    entries = load_journal(root)  # refuse to extend a broken chain
    entry = {
        **fields,
        "seq": len(entries),
        "prev": entries[-1]["hash"] if entries else GENESIS,
    }
    entry["hash"] = _digest(entry)
    path = Path(root) / JOURNAL_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line)
        handle.flush()
        os.fsync(handle.fileno())
    return entry


def _stamp(at: datetime | None) -> str:
    moment = at or datetime.now(UTC)
    if moment.tzinfo is None:
        raise SignoffError("SIGNOFF_TIMESTAMP_MUST_BE_UTC")
    return moment.astimezone(UTC).isoformat()


def append_requirement(
    root: Path,
    *,
    key: str,
    evidence_ref: str,
    recorded_by: str,
    met: bool | None = None,
    current: float | None = None,
    at: datetime | None = None,
) -> dict[str, Any]:
    """Record one requirement fact. Yes/no requirements take ``met``; counters take ``current``."""
    if key not in _REQUIREMENTS:
        raise SignoffError(f"SIGNOFF_UNKNOWN_REQUIREMENT:{key}")
    if not recorded_by.strip():
        raise SignoffError("SIGNOFF_RECORDER_REQUIRED")
    if not evidence_ref.strip():
        raise SignoffError("SIGNOFF_EVIDENCE_REQUIRED")
    requirement = _REQUIREMENTS[key][1]
    yes_no = requirement.target is None
    if yes_no and (met is None or current is not None):
        raise SignoffError(f"SIGNOFF_VALUE_KIND_MISMATCH:{key} takes met=true/false")
    if not yes_no and (current is None or met is not None):
        raise SignoffError(f"SIGNOFF_VALUE_KIND_MISMATCH:{key} takes a numeric current")
    fields: dict[str, Any] = {
        "kind": "requirement",
        "key": key,
        "evidence_ref": evidence_ref.strip(),
        "recorded_by": recorded_by.strip(),
        "at": _stamp(at),
    }
    if yes_no:
        fields["met"] = bool(met)
    else:
        value = float(current)  # type: ignore[arg-type]
        if not math.isfinite(value) or value < 0:
            raise SignoffError(f"SIGNOFF_VALUE_INVALID:{key}")
        fields["current"] = value
    return _append(root, fields)


def append_gate(
    root: Path,
    *,
    gate: str,
    status: str,
    work_owner: str = "",
    reviewer: str = "",
    note: str = "",
    at: datetime | None = None,
) -> dict[str, Any]:
    """Record a gate status.

    PASS needs ordered gates, met requirements and an independent reviewer.
    """
    if gate not in _GATE_ORDER:
        raise SignoffError(f"SIGNOFF_UNKNOWN_GATE:{gate}")
    if status not in STATUSES:
        raise SignoffError(f"SIGNOFF_UNKNOWN_STATUS:{status}")
    if status == "PASS":
        if not reviewer.strip():
            raise SignoffError("SIGNOFF_REVIEWER_REQUIRED")
        if not work_owner.strip():
            raise SignoffError("SIGNOFF_WORK_OWNER_REQUIRED")
        if reviewer.strip().casefold() == work_owner.strip().casefold():
            raise SignoffError("SIGNOFF_REVIEWER_NOT_INDEPENDENT")
        entries = load_journal(root)
        requirements, _ = _latest(entries)
        index = _GATE_ORDER.index(gate)
        if index > 0:
            earlier = _GATE_ORDER[index - 1]
            derived = derive_registry(root)["gates"].get(earlier, {})
            if derived.get("status") != "PASS":
                raise SignoffError(f"SIGNOFF_PREVIOUS_GATE_NOT_PASS:{earlier}")
        unmet = _unmet(gate, requirements)
        if unmet:
            raise SignoffError(f"SIGNOFF_REQUIREMENTS_NOT_MET:{gate}:{','.join(unmet)}")
    return _append(
        root,
        {
            "kind": "gate",
            "gate": gate,
            "status": status,
            "work_owner": work_owner.strip(),
            "reviewer": reviewer.strip(),
            "note": note.strip(),
            "at": _stamp(at),
        },
    )


__all__ = [
    "GENESIS",
    "JOURNAL_FILE",
    "SignoffError",
    "append_gate",
    "append_requirement",
    "derive_registry",
    "load_journal",
]
