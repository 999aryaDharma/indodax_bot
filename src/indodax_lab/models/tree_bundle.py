"""`tree_ensemble_json_v1`: scikit-learn tree ensembles as plain JSON, evaluated with numpy (ADR-015).

The training host exports the fitted trees (`tree_export`); every other host evaluates them with
deterministic numpy traversal and needs neither scikit-learn nor any native library. Three model
kinds share the format:

* `rf_classifier`   - RandomForestClassifier (M03 regime, M05 meta-label). The veto score is the
  probability mass of the declared positive classes.
* `isolation_forest` - IsolationForest (M06 anomaly gate). The veto score is 1 when the anomaly score
  is within the frozen training threshold and 0 when it is not; "normal" passes, "anomalous" vetoes.
* `gbr_quantile`    - lower/upper GradientBoostingRegressor pair (M04 quantile risk). Not an entry
  veto input: it feeds risk and sizing policies, so asking it for a veto score is refused.

Loading verifies the document hash, then the structure of every tree (array lengths, child and
feature indices in range, no cycles), then replays the reference vectors shipped with the bundle and
refuses on drift (`PARITY_FAILED`). Inputs are cast to float32 before comparison, as scikit-learn does.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

FORMAT_ID = "tree_ensemble_json_v1"
SCHEMA_VERSION = "1.0.0"
KINDS = ("rf_classifier", "isolation_forest", "gbr_quantile")
DEFAULT_PARITY_TOLERANCE = 1e-9
_MAX_TREES = 2000
_MAX_NODES = 5_000_000
_MAX_TOTAL_NODES = 20_000_000
_EULER = 0.5772156649


class TreeBundleIntegrityError(ValueError):
    """The document is malformed, tampered with or not the declared format."""


class TreeParityFailedError(ValueError):
    """The loaded trees do not reproduce the reference vectors shipped with them."""


class NotAVetoInputError(ValueError):
    """This model kind does not produce an entry-veto score."""


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("utf-8")


def _content_hash(doc: Mapping[str, Any]) -> str:
    return hashlib.sha256(_canonical({k: v for k, v in doc.items() if k != "bundle_hash"})).hexdigest()


def seal(doc: Mapping[str, Any]) -> bytes:
    body = {k: v for k, v in doc.items() if k != "bundle_hash"}
    body["bundle_hash"] = _content_hash(body)
    return _canonical(body)


def _average_path_length(n: np.ndarray) -> np.ndarray:
    """scikit-learn's expected path length of an unsuccessful BST search (isolation forest)."""
    n = np.asarray(n, dtype=np.float64)
    out = np.zeros_like(n)
    out[n == 2] = 1.0
    big = n > 2
    out[big] = 2.0 * (np.log(n[big] - 1.0) + _EULER) - 2.0 * (n[big] - 1.0) / n[big]
    return out


class _Tree:
    """One decision tree as flat arrays."""

    def __init__(self, raw: Mapping[str, Any], n_features: int) -> None:
        try:
            self.left = np.asarray(raw["left"], dtype=np.int64)
            self.right = np.asarray(raw["right"], dtype=np.int64)
            self.feature = np.asarray(raw["feature"], dtype=np.int64)
            self.threshold = np.asarray(raw["threshold"], dtype=np.float64)
            self.value = np.asarray(raw["value"], dtype=np.float64)
            self.n_node_samples = np.asarray(raw.get("n_node_samples", []), dtype=np.float64)
        except (KeyError, TypeError, ValueError) as exc:
            raise TreeBundleIntegrityError(f"TREE_FIELDS_INVALID: {exc}") from exc
        n = len(self.left)
        if not 0 < n <= _MAX_NODES or not (len(self.right) == len(self.feature) == len(self.threshold) == n):
            raise TreeBundleIntegrityError("TREE_ARRAY_LENGTH_MISMATCH")
        if len(self.value) != n:
            raise TreeBundleIntegrityError("TREE_VALUE_LENGTH_MISMATCH")
        if not np.isfinite(self.threshold[self.left >= 0]).all() or not np.isfinite(self.value).all():
            raise TreeBundleIntegrityError("FINITE_VALUE_REQUIRED:tree")
        leaf = self.left < 0
        if (self.right < 0).tolist() != leaf.tolist():
            raise TreeBundleIntegrityError("TREE_LEAF_MARKERS_INCONSISTENT")
        inner = ~leaf
        if inner.any():
            if (
                (self.left[inner] >= n).any()
                or (self.right[inner] >= n).any()
                or (self.feature[inner] < 0).any()
                or (self.feature[inner] >= n_features).any()
            ):
                raise TreeBundleIntegrityError("TREE_INDEX_OUT_OF_RANGE")
            # Children always come after their parent in scikit-learn's layout: this rules out cycles.
            idx = np.arange(n)
            if (self.left[inner] <= idx[inner]).any() or (self.right[inner] <= idx[inner]).any():
                raise TreeBundleIntegrityError("TREE_CYCLE_OR_BACK_EDGE")
        self.is_leaf = leaf

    def leaves(self, x32: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Leaf index and number of edges walked for each row."""
        rows = np.arange(len(x32))
        node = np.zeros(len(x32), dtype=np.int64)
        edges = np.zeros(len(x32), dtype=np.int64)
        active = ~self.is_leaf[node]
        while active.any():
            current = node[active]
            go_left = x32[rows[active], self.feature[current]] <= self.threshold[current]
            node[active] = np.where(go_left, self.left[current], self.right[current])
            edges[active] += 1
            active = ~self.is_leaf[node]
        return node, edges


class TreeEnsembleBundle:
    """A verified, loaded tree ensemble."""

    # The loader replays reference vectors shipped inside the bundle before returning it.
    parity_checked = True

    def __init__(self, doc: Mapping[str, Any]) -> None:
        self.model_id: str = doc["model_id"]
        self.version: str = doc["version"]
        self.kind: str = doc["kind"]
        self.feature_names: list[str] = list(doc["feature_names"])
        self.feature_set: str = doc["feature_set"]
        self.provenance: dict[str, Any] = dict(doc["provenance"])
        self.bundle_hash: str = doc["bundle_hash"]
        self._n = len(self.feature_names)
        self.veto_capable = self.kind != "gbr_quantile"
        self._output: dict[str, Any] = dict(doc["output"])
        self._trees = [_Tree(t, self._n) for t in doc["trees"]]
        if sum(len(t.left) for t in self._trees) > _MAX_TOTAL_NODES:
            raise TreeBundleIntegrityError("TREE_TOTAL_NODES_EXCEEDED")
        if self.kind != "gbr_quantile" and not 0 < len(self._trees) <= _MAX_TREES:
            raise TreeBundleIntegrityError("TREE_COUNT_INVALID")
        if len(self._trees) > _MAX_TREES:
            raise TreeBundleIntegrityError("TREE_COUNT_INVALID")
        if self.kind == "rf_classifier":
            classes = self._output.get("classes")
            positive = self._output.get("positive_classes")
            if not (isinstance(classes, list) and isinstance(positive, list) and positive):
                raise TreeBundleIntegrityError("RF_OUTPUT_SPEC_INVALID")
            if not set(positive) <= set(classes):
                raise TreeBundleIntegrityError("RF_POSITIVE_CLASSES_UNKNOWN")
            self._classes = list(classes)
            self._positive_idx = [self._classes.index(c) for c in positive]
            width = len(self._classes)
            if any(t.value.ndim != 2 or t.value.shape[1] != width for t in self._trees):
                raise TreeBundleIntegrityError("RF_VALUE_SHAPE_INVALID")
            for tree in self._trees:
                leaf_values = tree.value[tree.is_leaf]
                if (leaf_values < 0).any() or not (leaf_values.sum(axis=1) > 0).all():
                    raise TreeBundleIntegrityError("RF_LEAF_VALUES_INVALID")
        elif self.kind == "isolation_forest":
            iso = doc["isolation"]
            self._max_samples = float(iso["max_samples"])
            self._threshold = float(iso["anomaly_threshold"])
            self._tree_features = [np.asarray(f, dtype=np.int64) for f in iso["features"]]
            if len(self._tree_features) != len(self._trees):
                raise TreeBundleIntegrityError("ISOLATION_FEATURE_MAP_MISMATCH")
            for tree, feats in zip(self._trees, self._tree_features, strict=True):
                if len(tree.n_node_samples) != len(tree.left):
                    raise TreeBundleIntegrityError("ISOLATION_NODE_SAMPLES_REQUIRED")
                if ((feats < 0) | (feats >= self._n)).any():
                    raise TreeBundleIntegrityError("ISOLATION_FEATURE_INDEX_INVALID")
            if not math.isfinite(self._max_samples) or self._max_samples < 2 or not math.isfinite(self._threshold):
                raise TreeBundleIntegrityError("ISOLATION_PARAMETERS_INVALID")
        else:
            gbr = doc["gbr"]
            self._lr = float(gbr["learning_rate"])
            self._members = {
                name: (float(m["init"]), [_Tree(t, self._n) for t in m["trees"]])
                for name, m in gbr["members"].items()
            }
            if any(not 0 < len(trees) <= _MAX_TREES for _, trees in self._members.values()):
                raise TreeBundleIntegrityError("TREE_COUNT_INVALID")
            if set(self._members) != {"lower", "upper"} or not math.isfinite(self._lr):
                raise TreeBundleIntegrityError("GBR_MEMBERS_INVALID")

    # -- inputs ---------------------------------------------------------------------------

    def _matrix(self, X: pd.DataFrame) -> np.ndarray:
        missing = [f for f in self.feature_names if f not in X.columns]
        if missing:
            raise ValueError(f"MISSING_FEATURES: Input DataFrame is missing: {missing}")
        rows = X[self.feature_names].to_numpy(dtype=np.float64)
        if not np.isfinite(rows).all():
            raise ValueError("NON_FINITE_VALUE_REQUIRED: feature values must be finite")
        return rows.astype(np.float32)

    # -- outputs ----------------------------------------------------------------------------

    def class_probabilities(self, X: pd.DataFrame) -> np.ndarray:
        if self.kind != "rf_classifier":
            raise ValueError("NOT_A_CLASSIFIER")
        x32 = self._matrix(X)
        acc = np.zeros((len(x32), len(self._classes)))
        for tree in self._trees:
            leaf, _ = tree.leaves(x32)
            value = tree.value[leaf]
            acc += value / value.sum(axis=1, keepdims=True)
        return acc / len(self._trees)

    def anomaly_score(self, X: pd.DataFrame) -> np.ndarray:
        """Higher means more anomalous (the negative of scikit-learn's `score_samples`)."""
        if self.kind != "isolation_forest":
            raise ValueError("NOT_AN_ISOLATION_FOREST")
        x32 = self._matrix(X)
        depths = np.zeros(len(x32))
        for tree, feats in zip(self._trees, self._tree_features, strict=True):
            leaf, edges = tree.leaves(x32[:, feats])
            depths += edges + _average_path_length(tree.n_node_samples[leaf])
        denominator = len(self._trees) * float(_average_path_length(np.array([self._max_samples]))[0])
        return 2.0 ** (-depths / denominator)

    def predict_interval(self, X: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        if self.kind != "gbr_quantile":
            raise ValueError("NOT_A_QUANTILE_MODEL")
        x32 = self._matrix(X)
        out = {}
        for name, (init, trees) in self._members.items():
            raw = np.full(len(x32), init)
            for tree in trees:
                leaf, _ = tree.leaves(x32)
                raw += self._lr * tree.value[leaf, 0]
            out[name] = raw
        return np.minimum(out["lower"], out["upper"]), np.maximum(out["lower"], out["upper"])

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        """Veto score in [0, 1]: higher means the entry may pass."""
        if not self.veto_capable:
            raise NotAVetoInputError(
                f"NOT_A_VETO_INPUT: {self.kind} feeds risk/sizing policies, not entry vetoes"
            )
        if self.kind == "rf_classifier":
            return self.class_probabilities(X)[:, self._positive_idx].sum(axis=1)
        return (self.anomaly_score(X) <= self._threshold).astype(np.float64)

    def primary(self, X: pd.DataFrame) -> np.ndarray:
        """The raw output the parity vectors pin (probabilities, anomaly score, or the interval)."""
        if self.kind == "rf_classifier":
            return self.class_probabilities(X)
        if self.kind == "isolation_forest":
            return self.anomaly_score(X).reshape(-1, 1)
        lower, upper = self.predict_interval(X)
        return np.column_stack([lower, upper])


def build_bundle(
    *,
    model_id: str,
    version: str,
    kind: str,
    feature_names: Sequence[str],
    feature_set: str,
    trees: list[dict[str, Any]],
    output: Mapping[str, Any],
    extra: Mapping[str, Any],
    parity_rows: Sequence[Sequence[float]],
    reference: np.ndarray,
    provenance: Mapping[str, Any],
    parity_tolerance: float = DEFAULT_PARITY_TOLERANCE,
) -> bytes:
    """Seal a bundle. ``reference`` is the SOURCE model's own output on ``parity_rows`` (computed by
    the exporter from scikit-learn), so every load proves the numpy evaluator still agrees with it."""
    rows = np.asarray(parity_rows, dtype=np.float64)
    doc: dict[str, Any] = {
        "format": FORMAT_ID,
        "schema_version": SCHEMA_VERSION,
        "model_id": model_id,
        "version": version,
        "kind": kind,
        "feature_names": list(feature_names),
        "feature_set": feature_set,
        "trees": trees,
        "output": dict(output),
        "provenance": dict(provenance),
        **dict(extra),
        "parity": {
            "rows": rows.tolist(),
            "expected": np.asarray(reference, dtype=np.float64).tolist(),
            "tolerance": float(parity_tolerance),
        },
    }
    return seal(doc)


class TreeEnsembleLoader:
    def load_from_bytes(self, data: bytes) -> TreeEnsembleBundle:
        try:
            doc = json.loads(
                data.decode("utf-8"),
                parse_constant=lambda value: (_ for _ in ()).throw(
                    ValueError(f"FINITE_VALUE_REQUIRED: invalid JSON constant {value}")
                ),
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise TreeBundleIntegrityError(f"BUNDLE_NOT_JSON: {exc}") from exc
        if not isinstance(doc, dict):
            raise TreeBundleIntegrityError("BUNDLE_OBJECT_REQUIRED")
        if doc.get("format") != FORMAT_ID:
            raise TreeBundleIntegrityError(f"BUNDLE_FORMAT_UNSUPPORTED: {doc.get('format')!r}")
        if doc.get("schema_version") != SCHEMA_VERSION:
            raise TreeBundleIntegrityError(f"SCHEMA_VERSION_UNSUPPORTED: {doc.get('schema_version')!r}")
        if doc.get("bundle_hash") != _content_hash(doc):
            raise TreeBundleIntegrityError("BUNDLE_CHECKSUM_MISMATCH: document hash does not match")
        if doc.get("kind") not in KINDS:
            raise TreeBundleIntegrityError(f"MODEL_KIND_UNSUPPORTED: {doc.get('kind')!r}")
        names = doc.get("feature_names")
        if (
            not isinstance(names, list)
            or not names
            or len(set(names)) != len(names)
            or not all(isinstance(n, str) and n for n in names)
        ):
            raise TreeBundleIntegrityError("FEATURE_SCHEMA_INVALID: names must be unique, non-empty strings")
        if not isinstance(doc.get("feature_set"), str) or not doc["feature_set"]:
            raise TreeBundleIntegrityError("FEATURE_SET_REQUIRED")
        if not isinstance(doc.get("trees"), list) or not isinstance(doc.get("output"), dict):
            raise TreeBundleIntegrityError("TREES_AND_OUTPUT_REQUIRED")
        try:
            bundle = TreeEnsembleBundle(doc)
        except TreeBundleIntegrityError:
            raise
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise TreeBundleIntegrityError(f"BUNDLE_STRUCTURE_INVALID: {exc}") from exc

        parity = doc.get("parity") or {}
        rows = np.asarray(parity.get("rows") or [], dtype=np.float64)
        expected = np.asarray(parity.get("expected") or [], dtype=np.float64)
        tolerance = parity.get("tolerance")
        if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or not math.isfinite(tolerance):
            raise TreeBundleIntegrityError("PARITY_TOLERANCE_INVALID")
        if rows.ndim != 2 or rows.shape[0] == 0 or rows.shape[1] != len(names) or len(expected) != len(rows):
            raise TreeBundleIntegrityError("PARITY_VECTORS_REQUIRED: reference vectors are missing or malformed")
        got = bundle.primary(pd.DataFrame(rows, columns=names))
        if got.shape != expected.shape:
            raise TreeBundleIntegrityError("PARITY_VECTORS_REQUIRED: reference vectors have the wrong shape")
        worst = float(np.max(np.abs(got - expected)))
        if not worst <= tolerance:
            raise TreeParityFailedError(
                f"PARITY_FAILED: reference vectors differ by {worst:.3e} (tolerance {tolerance:.1e})"
            )
        return bundle
