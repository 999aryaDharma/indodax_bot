"""Thin Research HTTP adapters over canonical durable owners (APP-01)."""

from base64 import urlsafe_b64encode
from dataclasses import asdict
from typing import Any

from fastapi import HTTPException

from indodax_lab.contracts.identity import ArtifactRef, manifest_digest
from indodax_lab.contracts.workbench import PipelineManifest
from indodax_lab.pipelines.validation import PipelineValidationError, canonicalize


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
