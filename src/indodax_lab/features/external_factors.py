"""Fundamental and on-chain factor registry with a point-in-time observation store (CR-20261022 §5).

Definitions live in versioned YAML (``configs/factors/*.yaml``). Observations come from files the
owner provides (sources and licences are an owner gate, so nothing is fetched here) and are kept
immutable: every ingest is a new content-addressed partition, a correction is a later row, never
an edit. Reads are as-of: a value is visible only from ``available_at`` (never earlier than the
observation plus the factor's publication lag) and only while younger than ``max_staleness``;
otherwise the answer is ``None`` (UNAVAILABLE), never zero and never back-filled.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ExternalFactor(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    factor_id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    family: Literal["fundamental", "on_chain", "derivatives", "sentiment", "macro", "market"]
    unit: str
    description: str
    source: str
    licence: str
    source_status: Literal["UNVERIFIED", "VERIFIED"] = "UNVERIFIED"
    assets: tuple[str, ...] = Field(min_length=1)
    frequency: Literal["1h", "1d", "1w"]
    publication_lag_seconds: int = Field(ge=0)
    max_staleness_seconds: int = Field(gt=0)


class ExternalFactorRegistry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    registry_id: str
    version: str
    factors: tuple[ExternalFactor, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique(self) -> ExternalFactorRegistry:
        ids = [f.factor_id for f in self.factors]
        if len(set(ids)) != len(ids):
            raise ValueError("FACTOR_IDS_DUPLICATED")
        return self


def load_factor_registry(path: Path) -> tuple[ExternalFactorRegistry, str]:
    raw = Path(path).read_bytes()
    parsed = yaml.load(raw, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))  # libyaml: same rules, faster
    if not isinstance(parsed, dict):
        raise ValueError("FACTOR_REGISTRY_INVALID: root must be a mapping")
    source_id = "sha256:" + hashlib.sha256(raw).hexdigest()
    return ExternalFactorRegistry.model_validate(parsed), source_id


def load_factor_registries(directory: Path) -> dict[str, ExternalFactor]:
    factors: dict[str, ExternalFactor] = {}
    for path in sorted(Path(directory).glob("*.yaml")):
        registry, _source = load_factor_registry(path)
        for factor in registry.factors:
            if factor.factor_id in factors:
                raise ValueError(f"FACTOR_ID_IN_TWO_REGISTRIES:{factor.factor_id}")
            factors[factor.factor_id] = factor
    return factors


class FactorObservation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    factor_id: str
    asset: str
    observed_at: datetime
    available_at: datetime
    value: Decimal

    @field_validator("observed_at", "available_at")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != timedelta(0):
            raise ValueError("UTC_TIMEZONE_AWARE_REQUIRED")
        return value

    @field_validator("value")
    @classmethod
    def _finite(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("FACTOR_VALUE_NOT_FINITE")
        return value


def _parse_time(text: str, name: str) -> datetime:
    try:
        moment = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"FACTOR_ROW_{name.upper()}_INVALID:{text}") from exc
    if moment.tzinfo is None:
        raise ValueError(f"FACTOR_ROW_{name.upper()}_NOT_UTC:{text}")
    return moment.astimezone(UTC)


class FactorStore:
    """``<root>/<factor_id>/<sha256>.json`` partitions, append-only."""

    def __init__(self, root: Path, factors: Mapping[str, ExternalFactor]) -> None:
        self.root = Path(root)
        self.factors = dict(factors)

    def ingest_csv(self, text: str) -> list[str]:
        """Columns: factor_id, asset, observed_at, value[, available_at]. Returns new partitions."""
        reader = csv.DictReader(io.StringIO(text))
        required = {"factor_id", "asset", "observed_at", "value"}
        if not required <= set(reader.fieldnames or ()):
            raise ValueError(f"FACTOR_CSV_COLUMNS_REQUIRED:{sorted(required)}")
        rows: list[FactorObservation] = []
        for number, row in enumerate(reader, start=2):
            factor = self.factors.get((row.get("factor_id") or "").strip())
            if factor is None:
                raise ValueError(f"FACTOR_UNKNOWN:line {number}")
            asset = (row.get("asset") or "").strip()
            if asset not in factor.assets:
                raise ValueError(f"FACTOR_ASSET_NOT_REGISTERED:line {number}:{asset}")
            observed = _parse_time(row["observed_at"], "observed_at")
            earliest = observed + timedelta(seconds=factor.publication_lag_seconds)
            given = (row.get("available_at") or "").strip()
            available = _parse_time(given, "available_at") if given else earliest
            if available < earliest:
                raise ValueError(f"FACTOR_AVAILABLE_BEFORE_PUBLICATION_LAG:line {number}")
            try:
                value = Decimal(row["value"].strip())
            except (InvalidOperation, AttributeError) as exc:
                raise ValueError(f"FACTOR_VALUE_INVALID:line {number}") from exc
            rows.append(FactorObservation(factor_id=factor.factor_id, asset=asset,
                                          observed_at=observed, available_at=available,
                                          value=value))
        keys = [(r.factor_id, r.asset, r.observed_at, r.available_at) for r in rows]
        if len(set(keys)) != len(keys):
            raise ValueError("FACTOR_ROWS_DUPLICATED_IN_FILE")
        written = []
        for factor_id in sorted({r.factor_id for r in rows}):
            body = json.dumps(
                [json.loads(r.model_dump_json()) for r in rows if r.factor_id == factor_id],
                sort_keys=True, separators=(",", ":"),
            ).encode("utf-8")
            digest = hashlib.sha256(body).hexdigest()
            target = self.root / factor_id / f"{digest}.json"
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                temp = target.with_suffix(".tmp")
                temp.write_bytes(body)
                temp.replace(target)
                written.append(str(target))
        return written

    def observations(self, factor_id: str) -> list[FactorObservation]:
        out: list[FactorObservation] = []
        for path in sorted((self.root / factor_id).glob("*.json")):
            body = path.read_bytes()
            if hashlib.sha256(body).hexdigest() != path.stem:
                raise ValueError(f"FACTOR_PARTITION_CORRUPT:{path.name}")
            out.extend(FactorObservation.model_validate(item) for item in json.loads(body))
        return out

    def as_of(self, factor_id: str, asset: str, moment: datetime) -> Decimal | None:
        """Latest value known at ``moment``; corrections win only from their own availability."""
        factor = self.factors[factor_id]
        known = [o for o in self.observations(factor_id)
                 if o.asset == asset and o.available_at <= moment]
        if not known:
            return None
        latest = max(known, key=lambda o: (o.observed_at, o.available_at))
        if moment - latest.available_at > timedelta(seconds=factor.max_staleness_seconds):
            return None
        return latest.value

    def coverage(self, factor_id: str) -> dict[str, Any]:
        rows = self.observations(factor_id)
        if not rows:
            return {"status": "UNAVAILABLE", "reason": "NO_OBSERVATIONS_INGESTED"}
        return {
            "status": "AVAILABLE", "rows": len(rows),
            "assets": sorted({r.asset for r in rows}),
            "first_available_at": min(r.available_at for r in rows).isoformat(),
            "last_available_at": max(r.available_at for r in rows).isoformat(),
        }


def read_external_factor_sets(registry_dir: Path, store_root: Path) -> dict[str, Any]:
    """Factors page rows in the feature-set shape the console already renders."""
    sets: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    families: set[str] = set()
    for path in sorted(Path(registry_dir).glob("*.yaml")) if Path(registry_dir).is_dir() else []:
        try:
            registry, source_id = load_factor_registry(path)
        except Exception as exc:  # noqa: BLE001 - surfaced with its reason, others still shown
            rejected.append({"file": path.name, "reason": f"{type(exc).__name__}: {exc}"[:240]})
            continue
        store = FactorStore(store_root, {f.factor_id: f for f in registry.factors})
        families |= {f.family for f in registry.factors}
        sets.append({
            "feature_set_id": registry.registry_id, "version": registry.version,
            "decision_interval": "external", "source_id": source_id,
            "features": [{
                "name": f.factor_id, "family": f.family,
                "formula": f"external:{f.source} ({f.licence}; {f.source_status})",
                "source_columns": list(f.assets), "params": {"unit": f.unit},
                "lookback_bars": 0, "lag_bars": 0, "availability": "point_in_time",
                "missing_policy": "unavailable", "coverage": store.coverage(f.factor_id),
                "publication_lag_seconds": f.publication_lag_seconds,
                "max_staleness_seconds": f.max_staleness_seconds,
            } for f in registry.factors],
        })
    return {"feature_sets": sets, "rejected": rejected, "registered_families": sorted(families)}

