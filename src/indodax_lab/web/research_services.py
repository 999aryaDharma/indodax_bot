"""Thin Research HTTP adapters over canonical durable owners (APP-01)."""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from base64 import urlsafe_b64encode
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from indodax_lab.contracts.identity import ArtifactRef, manifest_digest
from indodax_lab.contracts.workbench import AgentManifest, CandidateManifest, PipelineManifest
from indodax_lab.evaluation.candidates import (
    CandidateRegistry,
    ExperimentEvidence,
)
from indodax_lab.evaluation.experiment_service import (
    ExperimentManifest,
    ExperimentRecord,
    ExperimentService,
    ExperimentStatus,
)
from indodax_lab.evaluation.promotion_requests import (
    PromotionRequest,
    PromotionService,
)
from indodax_lab.paper.agents import (
    AgentError,
    AgentFactory,
    AgentRecord,
)
from indodax_lab.paper.portfolio_shadow import (
    OverlappingPairOwnerError,
    PortfolioRun,
    PortfolioShadowError,
    PortfolioShadowManifest,
    PortfolioShadowService,
)
from indodax_lab.paper.tournament_service import (
    CohortManifest,
    CohortNotFoundError,
    DuplicateCandidateCohortError,
    TournamentService,
)
from indodax_lab.pipelines.validation import PipelineValidationError, canonicalize

# Default job lease is 60 s; a run orphaned by a restart is resumable after it lapses.
STARTUP_RESWEEP_SECONDS = 75


def _lookup_id(ref: ArtifactRef) -> str:
    # Transport lookup only; ArtifactRef remains the domain identity.
    encoded = [urlsafe_b64encode(value.encode()).decode().rstrip("=")
               for value in (ref.id, ref.version)]
    return "@".join(["artifact", *encoded, ref.sha256])


def _row(ref: ArtifactRef, manifest: Any, *, status: str) -> dict[str, Any]:
    return {
        "id": _lookup_id(ref), "artifact_id": ref.id, "version": ref.version,
        "artifact_ref": ref.model_dump(), "status": status,
        "registered": True, "verified": True, "runtime_eligible": None,
        "manifest": manifest.model_dump(mode="json"),
    }


class ResearchCatalog:
    """Observe registry metadata; never load a model or start a runtime."""

    collections = frozenset({"datasets", "strategies", "models", "pipelines"})

    def __init__(self, datasets=None, strategies=None, models=None, pipelines=None):
        self.owners = dict(datasets=datasets, strategies=strategies,
                           models=models, pipelines=pipelines)

    def _items(self, collection: str) -> list[dict[str, Any]]:
        owner = self.owners[collection]
        if owner is None:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE")
        try:
            if collection == "models":
                rows = []
                for entry in owner.list_models():
                    row = asdict(entry)
                    ref = entry.manifest_ref
                    row["manifest_ref"] = ref.model_dump() if ref is not None else None
                    row["artifact_ref"] = row["manifest_ref"]
                    row["id"] = (_lookup_id(ref) if ref is not None else
                        _lookup_id(ArtifactRef(kind="model", id=entry.model_id,
                            version=entry.version, sha256=entry.object_sha256)).replace(
                                "artifact@", "object@", 1))
                    row["status"] = "REGISTERED" if entry.registered else "UNREGISTERED"
                    # Domain reasons may contain host paths; publish only stable codes.
                    row["reason"] = entry.reason.split(":", 1)[0] if entry.reason else None
                    rows.append(row)
                return rows
            if collection == "datasets":
                return [_row(ref, owner.get(ref), status="REGISTERED") | {"verified": None}
                        for ref in owner.list_datasets()]
            if collection == "strategies":
                metadata = [item.model_dump(mode="json") for item in owner.component_metadata()]
                return [_row(ref, owner.get(ref), status="PUBLISHED") | {
                    "component_metadata": metadata,
                } for ref in owner.list_published()]
            rows = [_row(ref, owner.store.get_published(ref), status="PUBLISHED")
                    for ref in owner.store.list_published()]
            rows.extend(DurablePipelineDraftAdapter._record(ref, manifest) | {
                "id": f"draft@{ref.id}", "pipeline_id": manifest.pipeline_id,
                "version": manifest.version, "artifact_ref": None, "status": "DRAFT",
                "registered": False, "verified": None, "runtime_eligible": None,
            } for ref, manifest in owner.store.list_drafts())
            return rows
        except HTTPException:
            raise
        except Exception as error:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from error

    def list_collection(self, collection, limit=50, cursor=None):
        rows = sorted(self._items(collection), key=lambda row: row["id"])
        remaining = [row for row in rows if cursor is None or row["id"] > cursor]
        page = remaining[:limit]
        next_cursor = page[-1]["id"] if len(remaining) > limit else None
        return page, next_cursor, len(rows)

    def get_item(self, collection, item_id):
        return next((row for row in self._items(collection) if row["id"] == item_id), None)

    def coverage(self, item_id):
        item = self.get_item("datasets", item_id)
        if item is None:
            return None
        manifest = item["manifest"]
        return {
            "dataset_id": manifest["dataset_id"], "artifact_ref": item["artifact_ref"],
            "requested_start": manifest["requested_start"],
            "requested_end": manifest["requested_end"],
            "per_pair": {manifest["pair"]: {
                "actual_start": manifest["actual_start"], "actual_end": manifest["actual_end"],
                "bar_count": manifest["bar_count"],
                "duplicate_count": manifest["duplicate_count"],
                "missing_intervals": manifest["missing_intervals"],
                "quality_report_ref": manifest["quality_report_ref"],
            }}, "top_exclusions": None, "untracked_error_rate": None,
        }


class DurablePipelineDraftAdapter:
    """Use the owning service for validation, transactions and canonical hashes."""

    def __init__(self, service):
        self.service = service

    def validate(self, payload):
        try:
            if set(payload) == {"yaml"} and isinstance(payload["yaml"], str):
                manifest = self.service.import_yaml(payload["yaml"])
            elif set(payload) == {"manifest"}:
                manifest = PipelineManifest.model_validate(payload["manifest"])
            else:
                raise ValueError("INVALID_MANIFEST")
            manifest = canonicalize(manifest)
            digest = manifest_digest(manifest)
        except Exception as error:
            raise HTTPException(400, "PIPELINE_MANIFEST_INVALID") from error
        try:
            report = self.service.validate(manifest).model_dump(mode="json")
        except Exception as error:
            raise HTTPException(503, "RESEARCH_SOURCE_UNAVAILABLE") from error
        # Component resolvers may embed private exception text in their messages.
        for issue in report["errors"]:
            if issue["code"] in {"PIPELINE_COMPONENT_REF_UNRESOLVED",
                                 "PIPELINE_ABSTAIN_MISSING_MODEL_OUTPUT"}:
                issue["message"] = issue["code"]
        return report | {"manifest": manifest.model_dump(mode="json"),
                         "digest": digest}

    def draft_operation(self, draft_id, operation, expected_revision=None):
        try:
            ref, manifest = self.service.store.get_draft(draft_id)
            if operation == "yaml":
                return {"draft_id": ref.id, "revision": ref.revision,
                        "digest": ref.digest, "yaml": self.service.export_yaml(manifest)}
            if ref.revision != expected_revision:
                raise ValueError("STALE_DRAFT_REVISION")
            if operation == "clone":
                cloned = self.service.clone(ref)
                return self._record(cloned, manifest)
            published = self.service.publish(draft_id, expected_revision)
            return {"artifact_ref": published.model_dump(mode="json")}
        except KeyError as error:
            if error.args == ("PIPELINE_DRAFT_NOT_FOUND",):
                raise HTTPException(404, "DRAFT_NOT_FOUND") from error
            raise HTTPException(503, "RESEARCH_SOURCE_UNAVAILABLE") from error
        except PipelineValidationError as error:
            raise HTTPException(400, "PIPELINE_MANIFEST_INVALID") from error
        except ValueError as error:
            code = str(error)
            if code in {"STALE_DRAFT_REVISION", "IMMUTABLE_VERSION_CONFLICT",
                        "PIPELINE_DRAFT_REF_MISMATCH"}:
                raise HTTPException(409, code) from error
            raise HTTPException(503, "RESEARCH_SOURCE_UNAVAILABLE") from error
        except Exception as error:
            raise HTTPException(503, "RESEARCH_SOURCE_UNAVAILABLE") from error

    @staticmethod
    def _record(ref, manifest):
        return {"draft_id": ref.id, "revision": ref.revision, "digest": ref.digest,
                "manifest": manifest.model_dump(mode="json")}

    def get_draft(self, draft_id):
        try:
            ref, manifest = self.service.store.get_draft(draft_id)
        except KeyError:
            return None
        except Exception as error:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from error
        return self._record(ref, manifest)

    def create_draft(self, manifest):
        manifest = PipelineManifest.model_validate(manifest)
        try:
            ref = self.service.create(manifest)
        except PipelineValidationError:
            raise
        except Exception as error:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from error
        return self._record(ref, canonicalize(manifest))

    def update_draft(self, draft_id, expected_revision, manifest):
        manifest = PipelineManifest.model_validate(manifest)
        try:
            ref = self.service.update(draft_id, expected_revision, manifest)
        except PipelineValidationError:
            raise
        except KeyError as error:
            if error.args == ("PIPELINE_DRAFT_NOT_FOUND",):
                raise
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from error
        except ValueError as error:
            if str(error) in {"STALE_DRAFT_REVISION", "PIPELINE_DRAFT_ALREADY_PUBLISHED"}:
                raise
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from error
        except Exception as error:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from error
        return self._record(ref, canonicalize(manifest))


class DurableExperimentAdapter:
    """Binds durable ExperimentService and storage to HTTP routers (APP-12)."""

    def __init__(self, service: ExperimentService) -> None:
        self.service = service
        self._candles: dict[tuple[str, str, str], dict[str, list[tuple[Any, ...]]]] = {}

    @staticmethod
    def _without_host_path(result: dict[str, Any]) -> dict[str, Any]:
        """Results are addressed by checksum; the server-side file path stays server-side."""
        return {key: value for key, value in result.items() if key != "artifact_path"}

    @classmethod
    def _record_to_dict(cls, record: ExperimentRecord) -> dict[str, Any]:
        data = record.model_dump(mode="json")
        data["id"] = record.experiment_id
        if isinstance(data.get("result"), dict):
            data["result"] = cls._without_host_path(data["result"])
        return data

    def candidate_evidence(self, experiment_id: str) -> ExperimentEvidence:
        """Packaging evidence read from this server's own experiment record.

        The plan is re-resolved and must still be the one the run used, so a candidate always
        freezes exactly the plan its result came from.
        """
        try:
            record = self.service.get(experiment_id)
        except KeyError as err:
            raise HTTPException(
                status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}"
            ) from err
        if record.status != ExperimentStatus.SUCCESS or record.result is None:
            raise HTTPException(
                status_code=400, detail=f"EXPERIMENT_NOT_SUCCESSFUL:{record.status}"
            )
        plan = self.service._pipeline_resolver(record.manifest.pipeline_ref)
        if plan.plan_digest != record.result.runtime_plan_digest:
            raise HTTPException(status_code=400, detail="EXPERIMENT_PLAN_CHANGED_SINCE_RUN")
        return ExperimentEvidence(
            experiment_id=experiment_id,
            status=str(record.status),
            plan=plan,
            result_digest=record.result.result_digest,
            artifact_path=record.result.artifact_path,
        )

    def create(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            raw = payload.get("manifest", payload)
            if not isinstance(raw, dict):
                raise ValueError("INVALID_MANIFEST_PAYLOAD")

            manifest_data = dict(raw)
            if isinstance(manifest_data.get("dataset_ref"), dict):
                manifest_data["dataset_ref"] = ArtifactRef.model_validate(
                    manifest_data["dataset_ref"]
                )
            if isinstance(manifest_data.get("pipeline_ref"), dict):
                manifest_data["pipeline_ref"] = ArtifactRef.model_validate(
                    manifest_data["pipeline_ref"]
                )
            if isinstance(manifest_data.get("capital"), (int, float, str)):
                manifest_data["capital"] = Decimal(str(manifest_data["capital"]))
            if isinstance(manifest_data.get("pairs"), list):
                manifest_data["pairs"] = tuple(manifest_data["pairs"])

            manifest = ExperimentManifest.model_validate(manifest_data)
            record = self.service.create(manifest)
            return self._record_to_dict(record)
        except HTTPException:
            raise
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(
                status_code=400, detail=f"EXPERIMENT_MANIFEST_INVALID:{err}"
            ) from err

    def get(self, experiment_id: str) -> dict[str, Any] | None:
        try:
            record = self.service.get(experiment_id)
            return self._record_to_dict(record)
        except KeyError:
            return None
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def list(
        self,
        limit: int = 50,
        cursor: str | None = None,
        status: ExperimentStatus | str | None = None,
    ) -> tuple[list[dict[str, Any]], str | None, int]:
        try:
            records = self.service.list_experiments(status=status)
            rows = [self._record_to_dict(r) for r in sorted(records, key=lambda r: r.experiment_id)]
            remaining = [row for row in rows if cursor is None or row["experiment_id"] > cursor]
            page = remaining[:limit]
            next_cursor = page[-1]["experiment_id"] if len(remaining) > limit else None
            return page, next_cursor, len(rows)
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def validate(self, experiment_id: str) -> dict[str, Any]:
        try:
            self.service.validate(experiment_id)
            record = self.service.get(experiment_id)
            return self._record_to_dict(record)
        except KeyError as err:
            raise HTTPException(
                status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}"
            ) from err
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def run_in_background(self, experiment_id: str) -> dict[str, Any]:
        """Start the run on a worker thread and return at once (a long replay must not hold a request).

        The record is read back after the worker has claimed the job, so the caller sees RUNNING
        (or an immediate refusal); the final state arrives by reading the experiment again.
        """
        record = self.service.get(experiment_id)  # KeyError -> 404 below
        if getattr(record.status, "value", record.status) != "VALIDATED":
            raise HTTPException(
                status_code=400, detail=f"RUN_NOT_VALIDATED:{getattr(record.status, 'value', record.status)}"
            )

        def work() -> None:
            try:
                self.service.run_backtest(experiment_id)
            except Exception:  # the service records FAILED; keep the reason in the server log
                logging.getLogger(__name__).exception("experiment %s failed", experiment_id)

        threading.Thread(target=work, name=f"experiment-{experiment_id}", daemon=True).start()
        return self._record_to_dict(self.service.get(experiment_id))

    def recover(self, experiment_id: str) -> dict[str, Any]:
        """Resume a RUNNING experiment whose worker is gone; a live lease is left alone."""
        record = self.service.get(experiment_id)  # KeyError -> 404 at the router
        status = getattr(record.status, "value", record.status)
        if status != "RUNNING":
            raise HTTPException(status_code=400, detail=f"RECOVER_NOT_RUNNING:{status}")

        def work() -> None:
            try:
                self.service.recover_stale(experiment_id)
            except Exception:
                logging.getLogger(__name__).exception("recover %s failed", experiment_id)

        threading.Thread(target=work, name=f"recover-{experiment_id}", daemon=True).start()
        return self._record_to_dict(self.service.get(experiment_id))

    def recover_all_in_background(self) -> None:
        """Startup sweep: runs orphaned by a previous process are resumed once their lease lapses."""

        def work() -> None:
            # A deploy kills a run whose lease is still live for up to 60 s, so a sweep at startup
            # alone skipped it and it stayed RUNNING with no worker (2026-12-09): sweep again later.
            for delay in (0, STARTUP_RESWEEP_SECONDS):
                time.sleep(delay)
                try:
                    self.service.recover_stale()
                except Exception:
                    logging.getLogger(__name__).exception("stale experiment recovery failed")

        threading.Thread(target=work, name="experiment-recover-all", daemon=True).start()

    def run(self, experiment_id: str) -> dict[str, Any]:
        try:
            self.service.run_backtest(experiment_id)
            record = self.service.get(experiment_id)
            return self._record_to_dict(record)
        except KeyError as err:
            raise HTTPException(
                status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}"
            ) from err
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def clone(self, experiment_id: str, changes: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            cloned = self.service.clone(experiment_id, changes or {})
            return self._record_to_dict(cloned)
        except KeyError as err:
            raise HTTPException(
                status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}"
            ) from err
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def cancel(self, experiment_id: str, reason: str = "OPERATOR_CANCEL") -> dict[str, Any]:
        try:
            cancelled = self.service.cancel(experiment_id, request_id=reason)
            return self._record_to_dict(cancelled)
        except KeyError as err:
            raise HTTPException(
                status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}"
            ) from err
        except ValueError as err:
            if "TERMINAL_CANCEL_REJECTED" in str(err) or "REQUEST_ID_CONFLICT" in str(err):
                raise HTTPException(status_code=409, detail=str(err)) from err
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def results(self, experiment_id: str) -> dict[str, Any]:
        try:
            res = self.service.result(experiment_id)
            return self._without_host_path(res.model_dump(mode="json"))
        except KeyError as err:
            raise HTTPException(
                status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}"
            ) from err
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def download(self, experiment_id: str) -> dict[str, Any]:
        try:
            res = self.service.result(experiment_id)
            content = Path(res.artifact_path).read_bytes()
            return json.loads(content.decode("utf-8"))
        except KeyError as err:
            raise HTTPException(
                status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}"
            ) from err
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def trade_report(self, experiment_id: str) -> dict[str, Any]:
        """FIFO-matched fills and closed trades of a finished experiment (no host paths)."""
        try:
            return self.service.trade_report(experiment_id).model_dump(mode="json")
        except KeyError as err:
            raise HTTPException(
                status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{experiment_id}"
            ) from err
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def dataset_candles(self, experiment_id: str) -> dict[str, list[tuple[Any, ...]]]:
        """(close_time, close, low, high) of each verified candle in the run's dataset, per pair.

        Raises ValueError with the reason when the dataset cannot be read here.
        """
        from indodax_lab.data.dataset_candles import read_dataset_candles

        registry = getattr(self.service, "_dataset_registry", None)
        if registry is None:
            raise ValueError("PRICE_BARS_UNAVAILABLE:no dataset registry on this server")
        ref = self.service.get(experiment_id).manifest.dataset_ref
        key = (ref.id, ref.version, ref.sha256)  # immutable: same bytes for every run on it
        cache = self._candles
        if key in cache:
            return cache[key]
        by_pair: dict[str, list[tuple[Any, ...]]] = {}
        try:
            parsed = read_dataset_candles(registry, ref)
        except Exception as err:
            raise ValueError(f"PRICE_BARS_UNAVAILABLE:{type(err).__name__}") from err
        for item in parsed:
            c = item.candle
            by_pair.setdefault(c.pair.pair, []).append((c.close_time, c.close, c.low, c.high))
        if len(cache) >= 3:  # ~5 MB per 2-year hourly dataset; a few pairs fit, not every one
            cache.pop(next(iter(cache)))
        cache[key] = by_pair
        return by_pair

    def compare(self, experiment_ids: list[str]) -> dict[str, Any]:
        try:
            comparison = self.service.compare(experiment_ids)
            experiments = [self.get(eid) for eid in experiment_ids]
            return {
                "comparison": comparison.model_dump(mode="json"),
                "equal": comparison.equal,
                "digests": list(comparison.digests),
                "assumptions": [dict(a) for a in comparison.assumptions],
                "reasons": list(comparison.reasons),
                "experiments": experiments,
                "evidence": self.compare_evidence(experiment_ids),
            }
        except KeyError as err:
            raise HTTPException(status_code=404, detail=f"EXPERIMENT_NOT_FOUND:{err}") from err
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def compare_evidence(self, experiment_ids: list[str]) -> dict[str, Any]:
        """Per-experiment gross performance + realized-equity curve, or why not.

        Reuses `compare_evidence` from the research API; a missing or unreadable
        report is UNAVAILABLE with its reason, never raised and never zero-filled.
        """
        from indodax_lab.web.research_api import compare_evidence as build_evidence

        def unavailable(reason: str) -> dict[str, Any]:
            return {
                "performance": {"status": "UNAVAILABLE", "reason": reason},
                "equity_curve": {"status": "UNAVAILABLE", "reason": reason, "points": []},
            }

        def load(experiment_id: str) -> dict[str, Any]:
            report = self.service.trade_report(experiment_id)
            payload = (
                report.model_dump(mode="json") if hasattr(report, "model_dump") else report
            )
            if not isinstance(payload, dict):
                raise ValueError("EXPERIMENT_REPORT_UNREADABLE")
            return payload

        evidence: dict[str, Any] = {}
        for experiment_id in experiment_ids:
            try:
                capital = str(self.service.get(experiment_id).manifest.capital)
            except Exception:
                evidence[experiment_id] = unavailable("EXPERIMENT_NOT_READABLE")
                continue
            try:
                evidence[experiment_id] = build_evidence(experiment_id, capital, load)
            except Exception:
                evidence[experiment_id] = unavailable("EXPERIMENT_REPORT_UNREADABLE")
        return evidence


class DurableCandidateAdapter:
    """Binds durable CandidateRegistry to HTTP routers (APP-13)."""

    def __init__(self, registry: CandidateRegistry) -> None:
        self.registry = registry

    def _manifest_to_dict(self, manifest: CandidateManifest) -> dict[str, Any]:
        digest = manifest_digest(manifest)
        try:
            record = self.registry.record(manifest.candidate_id, manifest.version)
            lifecycle = record.lifecycle
            events = [dict(e) for e in record.events]
        except Exception:
            lifecycle = "REGISTERED"
            events = []
        return {
            "id": f"{manifest.candidate_id}@{manifest.version}",
            "candidate_id": manifest.candidate_id,
            "version": manifest.version,
            "status": lifecycle,
            "name": f"Candidate {manifest.candidate_id}",
            "digest": digest,
            "candidate_digest": digest,
            "runtime_plan_ref": manifest.runtime_plan_ref.model_dump(),
            "pipeline_ref": manifest.pipeline_ref.model_dump(),
            "completed_experiment_ref": manifest.completed_experiment_ref.model_dump(),
            "manifest": manifest.model_dump(mode="json"),
            "events": events,
            # Lifecycle is not qualification. Decisions live per agent in the tournament store and
            # have no reader here, so a candidate is never reported qualified (fail closed).
            "is_qualified": False,
        }

    def list(
        self, limit: int = 50, cursor: str | None = None
    ) -> tuple[list[dict[str, Any]], str | None, int]:
        try:
            manifests = self.registry.list_candidates()
            rows = [self._manifest_to_dict(m) for m in manifests]
            remaining = [r for r in rows if cursor is None or r["id"] > cursor]
            page = remaining[:limit]
            next_cursor = page[-1]["id"] if len(remaining) > limit else None
            return page, next_cursor, len(rows)
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def get(self, candidate_id: str, version: str | None = None) -> dict[str, Any] | None:
        try:
            if "@" in candidate_id and version is None:
                cid, ver = candidate_id.split("@", 1)
            else:
                cid = candidate_id
                ver = version or self.registry._latest_version(cid)
            manifest = self.registry._load_manifest(cid, ver)
            return self._manifest_to_dict(manifest)
        except KeyError:
            return None
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def package(
        self,
        experiment_id: str,
        review_ref: str,
        experiment: ExperimentEvidence | dict[str, Any],
    ) -> dict[str, Any]:
        try:
            if isinstance(experiment, dict):
                evidence = ExperimentEvidence.model_validate(experiment)
            else:
                evidence = experiment
            manifest = self.registry.package(
                experiment_id, review_ref, experiment=evidence
            )
            return self._manifest_to_dict(manifest)
        except HTTPException:
            raise
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def transition(
        self,
        candidate_id: str,
        event: str,
        evidence_refs: tuple[ArtifactRef, ...] | list[dict[str, Any]] = (),
        note: str = "",
    ) -> dict[str, Any]:
        try:
            refs = tuple(
                ArtifactRef.model_validate(r) if isinstance(r, dict) else r
                for r in evidence_refs
            )
            record = self.registry.transition(
                candidate_id, event, evidence_refs=refs, note=note
            )
            return record.model_dump(mode="json")
        except KeyError as err:
            raise HTTPException(
                status_code=404, detail=f"CANDIDATE_NOT_FOUND:{candidate_id}"
            ) from err
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err


class _OneCallAtATime:
    """Serializes calls into an object that holds one SQLite connection (the agent registry)."""

    def __init__(self, target: Any) -> None:
        self._target = target
        self._lock = threading.RLock()

    def __getattr__(self, name: str) -> Any:
        attribute = getattr(self._target, name)
        if not callable(attribute):
            return attribute

        def call(*args: Any, **kwargs: Any) -> Any:
            with self._lock:
                return attribute(*args, **kwargs)

        return call


class DurableAgentAdapter:
    """Binds durable AgentFactory to HTTP routers (APP-13)."""

    def __init__(self, factory: AgentFactory) -> None:
        # FastAPI serves requests on a thread pool, and the registry shares one connection
        # across threads: parallel detail reads failed with "bad parameter or other API misuse".
        self.factory = _OneCallAtATime(factory)

    @staticmethod
    def _record_to_dict(record: AgentRecord) -> dict[str, Any]:
        return {
            "id": record.agent_id,
            "agent_id": record.agent_id,
            "version": record.version,
            "name": f"Agent {record.agent_id}",
            "status": record.lifecycle,
            "namespace": record.namespace,
            "cohort_id": record.cohort_id,
            "candidate_id": record.candidate_ref.id,
            "candidate_digest": record.candidate_ref.sha256,
            "artifact_ref": record.candidate_ref.model_dump(),
            "cursor": record.cursor,
            "coverage_gap": record.coverage_gap,
            "incident_refs": list(record.incident_refs),
            "recoveries": record.recoveries,
            "last_recovery": record.last_recovery,
            "initial_cash": str(record.initial_cash),
            "venue_name": record.venue_name,
            "is_qualified": False,  # Running / rank != qualification
        }

    def _results(self, record: AgentRecord) -> dict[str, Any]:
        """Forward performance and activity from the agent's own store (detail view only: the
        list stays cheap). An unreadable store is reported, never shown as zero."""
        from indodax_lab.paper.agent_evidence import agent_activity, forward_evidence

        store = self.factory._store_path(record.namespace)  # noqa: SLF001 - read-only open
        try:
            performance = forward_evidence(store, record.initial_cash)
            activity = agent_activity(store)
        except Exception as exc:  # noqa: BLE001 - the record itself is still worth showing
            reason = f"AGENT_RESULTS_UNREADABLE:{type(exc).__name__}"
            return {"performance": {"status": "UNAVAILABLE", "reason": reason}, "activity": None}
        if performance is not None:
            performance = {
                key: str(value) if isinstance(value, Decimal) else value
                for key, value in performance.items()
                if key in {"forward_days", "closed_trades_count", "net_return", "max_drawdown",
                           "win_rate", "marks_available", "missing_marks_reason",
                           "catch_up_bars", "catch_up_trades", "code_version", "code_segments",
                           "code_segments_unavailable"}
            }
        return {
            "performance": performance,
            "activity": activity,
            "qualification_evidence": self._qualification_evidence(record, store),
        }

    @staticmethod
    def _qualification_evidence(record: AgentRecord, store: Any) -> dict[str, Any]:
        """Fee samples, regime coverage and incident history from the agent's own forward
        trades (D2/G3); every section without a source stays UNAVAILABLE with its reason."""
        from indodax_lab.evaluation.qualification_producers import (
            agent_qualification_evidence,
            build_qualification_evidence,
        )

        candidate_id = record.candidate_ref.id
        try:
            return agent_qualification_evidence(store, candidate_id)
        except Exception as exc:  # noqa: BLE001 - a bad row must not hide the agent page
            evidence = build_qualification_evidence(candidate_id, closed_trades=[])
            evidence["forward_trades_source"] = {
                "status": "UNAVAILABLE", "reason": f"FORWARD_TRADES_UNKNOWN:{type(exc).__name__}"
            }
            return evidence

    def register_from_candidate(
        self, payload: dict[str, Any], candidates: CandidateRegistry
    ) -> dict[str, Any]:
        """Register a forward shadow agent for a candidate admitted to shadow (Research only)."""
        from indodax_lab.paper.live_feed import INTERVAL_SECONDS, feed_identity

        try:
            agent_id = str(payload["agent_id"]).strip()
            candidate_id = str(payload["candidate_id"]).strip()
            pair = str(payload["pair"]).strip().lower()
            interval = str(payload["interval"]).strip()
            cash = Decimal(str(payload["initial_virtual_cash"]))
            cohort_id = str(payload["cohort_id"]).strip()
        except (KeyError, ArithmeticError, ValueError) as err:
            raise HTTPException(status_code=400, detail="AGENT_REQUEST_INVALID") from err
        if not agent_id or not cohort_id or interval not in INTERVAL_SECONDS:
            raise HTTPException(status_code=400, detail="AGENT_REQUEST_INVALID")
        try:
            version = payload.get("candidate_version") or candidates._latest_version(candidate_id)
            manifest = candidates._load_manifest(candidate_id, version)
            record = candidates.record(candidate_id, version)
        except KeyError as err:
            raise HTTPException(
                status_code=404, detail=f"CANDIDATE_NOT_FOUND:{candidate_id}"
            ) from err
        if record.lifecycle != "SHADOW_REGISTER":
            raise HTTPException(
                status_code=400, detail=f"CANDIDATE_NOT_ADMITTED_TO_SHADOW:{record.lifecycle}"
            )
        if pair not in manifest.universe:
            raise HTTPException(status_code=400, detail=f"PAIR_OUTSIDE_CANDIDATE_UNIVERSE:{pair}")
        if interval != manifest.timeframe:
            raise HTTPException(
                status_code=400, detail=f"INTERVAL_NOT_CANDIDATE_TIMEFRAME:{manifest.timeframe}"
            )
        agent = AgentManifest(
            agent_id=agent_id,
            version="v1",
            candidate_ref=ArtifactRef(
                kind="candidate",
                id=candidate_id,
                version=version,
                sha256=manifest_digest(manifest),
            ),
            cohort_id=cohort_id,
            initial_virtual_cash=cash,
            runtime_policy_refs=(manifest.risk_policy_ref, manifest.execution_policy_ref),
            namespace_id=f"ns-{agent_id}",
            canonical_feed_identity=feed_identity(pair, interval),
        )
        try:
            created = self.factory.register(agent)
        except (AgentError, ValueError) as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        return {
            **self._record_to_dict(created),
            "canonical_feed_identity": agent.canonical_feed_identity,
        }

    def list(
        self, limit: int = 50, cursor: str | None = None
    ) -> tuple[list[dict[str, Any]], str | None, int]:
        try:
            # One row per agent, its current version: a retired v1 and its v2 share one id.
            ids = sorted({r.agent_id for r in self.factory.list_agents()})
            rows = [self._record_to_dict(self.factory.current(agent_id)) for agent_id in ids]
            remaining = [r for r in rows if cursor is None or r["id"] > cursor]
            page = remaining[:limit]
            next_cursor = page[-1]["id"] if len(remaining) > limit else None
            return page, next_cursor, len(rows)
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def get(self, agent_id: str, version: str | None = None) -> dict[str, Any] | None:
        try:
            record = (
                self.factory.current(agent_id) if version is None
                else self.factory.get(agent_id, version)
            )
            return {**self._record_to_dict(record), **self._results(record)}
        except AgentError as err:
            if "AGENT_NOT_FOUND" in str(err):
                return None
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def start(self, agent_id: str, version: str = "v1") -> dict[str, Any]:
        try:
            record = self.factory.start(agent_id, version)
            return self._record_to_dict(record)
        except AgentError as err:
            if "AGENT_NOT_FOUND" in str(err):
                raise HTTPException(status_code=404, detail=str(err)) from err
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def pause(self, agent_id: str, version: str = "v1") -> dict[str, Any]:
        try:
            record = self.factory.pause(agent_id, version)
            return self._record_to_dict(record)
        except AgentError as err:
            if "AGENT_NOT_FOUND" in str(err):
                raise HTTPException(status_code=404, detail=str(err)) from err
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def recover(self, agent_id: str, version: str = "v1") -> dict[str, Any]:
        try:
            report = self.factory.recover(agent_id, version)
            data = report.model_dump(mode="json")
            data["id"] = agent_id
            return data
        except AgentError as err:
            if "AGENT_NOT_FOUND" in str(err):
                raise HTTPException(status_code=404, detail=str(err)) from err
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def retire(self, agent_id: str, version: str = "v1") -> dict[str, Any]:
        try:
            record = self.factory.retire(agent_id, version)
            return self._record_to_dict(record)
        except AgentError as err:
            if "AGENT_NOT_FOUND" in str(err):
                raise HTTPException(status_code=404, detail=str(err)) from err
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err


class DurableTournamentAdapter:
    """Binds durable TournamentService to HTTP routers (APP-13)."""

    def __init__(self, service: TournamentService) -> None:
        self.service = service

    @staticmethod
    def _cohort_to_dict(manifest: CohortManifest) -> dict[str, Any]:
        digest = manifest_digest(manifest)
        return {
            "id": manifest.cohort_id,
            "cohort_id": manifest.cohort_id,
            "version": manifest.version,
            "name": f"Tournament Cohort {manifest.cohort_id}",
            "status": "ACTIVE",
            "digest": digest,
            "initial_virtual_cash": str(manifest.initial_virtual_cash),
            "max_drawdown_limit": str(manifest.max_drawdown_limit),
            "agent_ids": list(manifest.agent_ids),
            "is_qualified": False,  # Tournament rank != qualification
            "manifest": manifest.model_dump(mode="json"),
        }

    def list_cohorts(
        self, limit: int = 50, cursor: str | None = None
    ) -> tuple[list[dict[str, Any]], str | None, int]:
        try:
            cohorts = self.service.list_cohorts()
            rows = [self._cohort_to_dict(c) for c in cohorts]
            remaining = [r for r in rows if cursor is None or r["id"] > cursor]
            page = remaining[:limit]
            next_cursor = page[-1]["id"] if len(remaining) > limit else None
            return page, next_cursor, len(rows)
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def get_cohort(self, cohort_id: str) -> dict[str, Any] | None:
        try:
            cohort = self.service.get_cohort(cohort_id)
            if cohort is None:
                return None
            return self._cohort_to_dict(cohort)
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def create_cohort(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            data = dict(payload)
            if "initial_virtual_cash" in data:
                data["initial_virtual_cash"] = Decimal(str(data["initial_virtual_cash"]))
            if "max_drawdown_limit" in data:
                data["max_drawdown_limit"] = Decimal(str(data["max_drawdown_limit"]))
            manifest = CohortManifest.model_validate(data)
            record = self.service.create(manifest)
            return record.model_dump(mode="json")
        except DuplicateCandidateCohortError as err:
            raise HTTPException(status_code=409, detail=str(err)) from err
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def leaderboard(
        self, cohort_id: str, as_of: datetime | None = None
    ) -> dict[str, Any]:
        try:
            lb = self.service.leaderboard(cohort_id)
            return lb.model_dump(mode="json")
        except CohortNotFoundError as err:
            raise HTTPException(status_code=404, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def qualify(
        self,
        agent_id: str,
        policy_ref: ArtifactRef | dict | None = None,
        as_of: datetime | None = None,
    ) -> dict[str, Any]:
        try:
            ref = (
                ArtifactRef.model_validate(policy_ref)
                if isinstance(policy_ref, dict)
                else policy_ref
            )
            decision = self.service.qualify(agent_id, policy_ref=ref)
            return decision.model_dump(mode="json")
        except KeyError as err:
            raise HTTPException(status_code=404, detail=f"AGENT_NOT_FOUND:{agent_id}") from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err


class DurablePortfolioShadowAdapter:
    """Binds durable PortfolioShadowService to HTTP routers (APP-13)."""

    def __init__(self, service: PortfolioShadowService) -> None:
        self.service = service

    @staticmethod
    def _run_to_dict(run: PortfolioRun) -> dict[str, Any]:
        return {
            "id": run.run_id,
            "run_id": run.run_id,
            "manifest_id": run.manifest_id,
            "namespace_id": run.namespace_id,
            "name": f"Portfolio Shadow {run.manifest_id}",
            "status": "ACTIVE",
            "cash_balance": str(run.cash_balance),
            "reserved_cash": str(run.reserved_cash),
            "available_cash": str(run.available_cash),
            "realized_pnl": str(run.realized_pnl),
            "revision": run.revision,
            "candidate_set": list(run.candidate_set),
            "is_qualified": False,  # Simulated shadow is not production qualified
        }

    def list_runs(
        self, limit: int = 50, cursor: str | None = None
    ) -> tuple[list[dict[str, Any]], str | None, int]:
        try:
            runs = self.service.list_runs()
            rows = [self._run_to_dict(r) for r in runs]
            remaining = [r for r in rows if cursor is None or r["id"] > cursor]
            page = remaining[:limit]
            next_cursor = page[-1]["id"] if len(remaining) > limit else None
            return page, next_cursor, len(rows)
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        try:
            run = self.service.get_run(run_id)
            return self._run_to_dict(run)
        except KeyError:
            return None
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def create(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            manifest = PortfolioShadowManifest.model_validate(payload)
            run = self.service.create(manifest)
            return self._run_to_dict(run)
        except OverlappingPairOwnerError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except PortfolioShadowError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def reconcile(self, run_id: str) -> dict[str, Any]:
        try:
            report = self.service.reconcile(run_id)
            return report.model_dump(mode="json")
        except KeyError as err:
            raise HTTPException(status_code=404, detail=f"RUN_NOT_FOUND:{run_id}") from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err


class DurablePromotionAdapter:
    """Binds durable PromotionService to HTTP routers (APP-13)."""

    def __init__(self, service: PromotionService) -> None:
        self.service = service

    @staticmethod
    def _req_to_dict(req: PromotionRequest) -> dict[str, Any]:
        return {
            "id": req.request_id,
            "request_id": req.request_id,
            "candidate_id": req.candidate_ref.id,
            "candidate_version": req.candidate_ref.version,
            "candidate_digest": req.candidate_digest,
            "name": f"Promotion {req.candidate_ref.id}",
            "status": req.status,
            "actor": req.actor,
            "request_digest": manifest_digest(req),
            "created_at_utc": req.requested_at_utc.isoformat(),
            "candidate_ref": req.candidate_ref.model_dump(),
            "evidence_refs": [r.model_dump() for r in req.evidence_refs],
            "authority_disclaimer": req.authority_disclaimer,
            "is_qualified": False,  # Request is NOT deployed/activated
        }

    def list(
        self, limit: int = 50, cursor: str | None = None
    ) -> tuple[list[dict[str, Any]], str | None, int]:
        try:
            reqs = self.service.list_requests()
            rows = [self._req_to_dict(r) for r in reqs]
            remaining = [r for r in rows if cursor is None or r["id"] > cursor]
            page = remaining[:limit]
            next_cursor = page[-1]["id"] if len(remaining) > limit else None
            return page, next_cursor, len(rows)
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def get(self, request_id: str) -> dict[str, Any] | None:
        try:
            req = self.service.get_request(request_id)
            return self._req_to_dict(req)
        except KeyError:
            return None
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def submit(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            cand_ref = ArtifactRef.model_validate(payload["candidate_ref"])
            evidence_refs = tuple(
                ArtifactRef.model_validate(r) for r in payload.get("evidence_refs", ())
            )
            req_id = payload.get("request_id") or f"req_{uuid.uuid4().hex[:12]}"
            req = self.service.request(
                candidate_ref=cand_ref,
                evidence_refs=evidence_refs,
                actor=payload.get("actor", "operator"),
                reason=payload.get("reason", ""),
                request_id=req_id,
            )
            return self._req_to_dict(req)
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err

    def export(self, request_id: str, author: str = "research_operator") -> dict[str, Any]:
        try:
            artifact = self.service.export(request_id)
            return artifact.model_dump(mode="json")
        except KeyError as err:
            raise HTTPException(status_code=404, detail=f"REQUEST_NOT_FOUND:{request_id}") from err
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            raise HTTPException(status_code=503, detail="RESEARCH_SOURCE_UNAVAILABLE") from err
