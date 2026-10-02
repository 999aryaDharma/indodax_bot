"""Quantile risk regression model for interval forecasts (M04-01).

Contract: Registered return volatility or tail quantile target -> interval forecast.

Guarantees:
1. M04-01-AC0: Train separate quantile models; predict returns (lower, upper) intervals.
2. M04-01-AC1: Quantile crossing handled explicitly (lower <= upper validated in config and enforced on predictions).
3. M04-01-AC2: Out-of-sample coverage recorded (nominal vs actual coverage in QuantileCoverageReport).
4. M04-01-AC3: Tail target leakage prevented fail-closed (TailTargetLeakageError).
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sklearn.ensemble import GradientBoostingRegressor

# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class QuantileCrossingError(ValueError):
    """Raised when lower quantile is greater than or equal to upper quantile."""


class TailTargetLeakageError(ValueError):
    """Raised when target or tail-target columns are passed as input features."""


# ---------------------------------------------------------------------------
# Domain models
# ---------------------------------------------------------------------------

# M04-01-AC3: causal leakage prevention. These are matched as *substrings* of the
# lower-cased column name, so derived spellings (fwd_target_vol, label_win,
# next_return, outcome_up) are caught too. Exact set membership only refused a column
# literally named "target" or "label" and let every realistic derived name through.
FORBIDDEN_FEATURE_KEYWORDS = (
    "tail_target",
    "target",
    "label",
    "return",
    "realized",
    "future",
    "forward",
    "outcome",
    "y_true",
    "y_pred",
)


class M04Config(BaseModel):
    """Configuration for M04 Quantile Risk Regression."""

    model_config = ConfigDict(frozen=True, extra="forbid", protected_namespaces=())

    model_id: str = "M04"
    version: str = "1.0.0"
    lower_quantile: float = 0.10
    upper_quantile: float = 0.90
    n_estimators: int = 50
    max_depth: int = 3
    seed: int = 42

    @model_validator(mode="after")
    def validate_quantiles(self) -> "M04Config":
        if self.lower_quantile >= self.upper_quantile:
            raise QuantileCrossingError(
                f"QUANTILE_CROSSING_DETECTED: lower_quantile ({self.lower_quantile}) "
                f"must be strictly less than upper_quantile ({self.upper_quantile})."
            )
        if not (0.0 < self.lower_quantile < 1.0) or not (0.0 < self.upper_quantile < 1.0):
            raise QuantileCrossingError(
                f"INVALID_QUANTILES: Quantiles must be in (0, 1). Got "
                f"lower={self.lower_quantile}, upper={self.upper_quantile}."
            )
        return self


class M04FittedBundle(BaseModel):
    """Immutable bundle containing metadata and hashes for fitted M04 models."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    config: M04Config
    feature_names: list[str]
    training_data_hash: str
    fitted_state_hash: str
    bundle_hash: str
    fitted_at_utc: datetime = Field(default_factory=lambda: datetime.now(UTC))


class QuantileCoverageReport(BaseModel):
    """Report evaluating empirical coverage against nominal prediction interval."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    nominal_coverage: float
    actual_coverage: float
    n_samples: int
    violations_count: int


# ---------------------------------------------------------------------------
# M04QuantileTrainer
# ---------------------------------------------------------------------------


class M04QuantileTrainer:
    """Trainer for dual quantile regressors providing interval forecasts."""

    def __init__(self, config: M04Config) -> None:
        self.config = config
        self._model_lower: GradientBoostingRegressor | None = None
        self._model_upper: GradientBoostingRegressor | None = None
        self._bundle: M04FittedBundle | None = None

    @property
    def bundle(self) -> M04FittedBundle:
        if self._bundle is None:
            raise RuntimeError("M04QuantileTrainer is not fitted yet. Call train() first.")
        return self._bundle

    def train(
        self,
        X_train: pd.DataFrame,
        y_train: np.ndarray | pd.Series,
        feature_names: list[str],
    ) -> M04FittedBundle:
        """Fit lower and upper quantile regressors on training split.

        Args:
            X_train: Training features DataFrame.
            y_train: Target values (returns, volatility, etc.).
            feature_names: Canonical list of feature column names.

        Returns:
            An immutable ``M04FittedBundle``.

        Raises:
            TailTargetLeakageError: If any feature name matches forbidden target keywords.
        """
        # AC3: Check for tail target or label leakage in features
        for col in feature_names:
            col_lower = col.strip().lower()
            hit = next((kw for kw in FORBIDDEN_FEATURE_KEYWORDS if kw in col_lower), None)
            if hit is not None:
                raise TailTargetLeakageError(
                    f"TAIL_TARGET_LEAKAGE: Feature '{col}' contains forbidden keyword "
                    f"'{hit}' (target or tail information). "
                    "Tail target must not be used as an input feature (M04-01-AC3)."
                )

        X_tr = X_train[feature_names]
        y_tr = np.asarray(y_train, dtype=np.float64)

        model_lower = GradientBoostingRegressor(
            loss="quantile",
            alpha=self.config.lower_quantile,
            n_estimators=self.config.n_estimators,
            max_depth=self.config.max_depth,
            random_state=self.config.seed,
        )
        model_upper = GradientBoostingRegressor(
            loss="quantile",
            alpha=self.config.upper_quantile,
            n_estimators=self.config.n_estimators,
            max_depth=self.config.max_depth,
            random_state=self.config.seed,
        )

        model_lower.fit(X_tr, y_tr)
        model_upper.fit(X_tr, y_tr)

        self._model_lower = model_lower
        self._model_upper = model_upper

        training_data_hash = _training_data_hash(X_tr, y_tr, feature_names)
        fitted_state_hash = _fitted_state_hash(model_lower, model_upper)
        hash_payload = {
            "config": self.config.model_dump(mode="json"),
            "feature_names": feature_names,
            "training_data_hash": training_data_hash,
            "fitted_state_hash": fitted_state_hash,
        }
        raw_hash = json.dumps(hash_payload, sort_keys=True).encode("utf-8")
        bundle_hash = hashlib.sha256(raw_hash).hexdigest()

        self._bundle = M04FittedBundle(
            config=self.config,
            feature_names=feature_names,
            training_data_hash=training_data_hash,
            fitted_state_hash=fitted_state_hash,
            bundle_hash=bundle_hash,
        )
        return self._bundle

    def predict_interval(self, X: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
        """Predict lower and upper quantile bounds for the input features.

        Quantile crossing is explicitly handled by ensuring lower <= upper on predictions.

        Args:
            X: Input DataFrame containing features.

        Returns:
            Tuple of (lower_bound, upper_bound) 1-D numpy arrays.
        """
        if self._model_lower is None or self._model_upper is None or self._bundle is None:
            raise RuntimeError("M04QuantileTrainer is not fitted yet. Call train() first.")

        X_ord = X[self._bundle.feature_names]
        raw_lower = self._model_lower.predict(X_ord)
        raw_upper = self._model_upper.predict(X_ord)

        # AC1: Explicit quantile crossing resolution (monotonic bounds)
        lower = np.minimum(raw_lower, raw_upper)
        upper = np.maximum(raw_lower, raw_upper)

        return lower, upper

    def export_portable(
        self,
        *,
        feature_set: str,
        parity_rows: list[list[float]],
        provenance: dict[str, Any],
    ) -> bytes:
        """Portable `tree_ensemble_json_v1` bundle of the quantile pair (risk/sizing use only)."""
        from indodax_lab.models.tree_export import export_gbr_quantile

        if self._model_lower is None or self._model_upper is None or self._bundle is None:
            raise RuntimeError("M04QuantileTrainer is not fitted yet. Call train() first.")
        return export_gbr_quantile(
            self._model_lower,
            self._model_upper,
            model_id=self.config.model_id,
            version=self.config.version,
            feature_names=self._bundle.feature_names,
            feature_set=feature_set,
            parity_rows=parity_rows,
            provenance={"bundle_hash": self._bundle.bundle_hash, **provenance},
        )

    def evaluate_coverage(
        self,
        X_val: pd.DataFrame,
        y_val: np.ndarray | pd.Series,
    ) -> QuantileCoverageReport:
        """Evaluate empirical out-of-sample coverage against nominal interval.

        Args:
            X_val: Validation feature DataFrame.
            y_val: True realized target values.

        Returns:
            A ``QuantileCoverageReport``.
        """
        y_arr = np.asarray(y_val, dtype=np.float64)
        if y_arr.ndim != 1:
            raise ValueError("COVERAGE_LABELS_MUST_BE_1D")
        if len(y_arr) != len(X_val):
            raise ValueError("COVERAGE_LABEL_COUNT_MISMATCH")
        if not np.isfinite(y_arr).all():
            raise ValueError("COVERAGE_LABELS_NON_FINITE")

        lower, upper = self.predict_interval(X_val)

        covered = (y_arr >= lower) & (y_arr <= upper)
        actual_cov = float(np.mean(covered))
        nominal_cov = float(self.config.upper_quantile - self.config.lower_quantile)
        violations = int(np.sum(~covered))

        return QuantileCoverageReport(
            nominal_coverage=nominal_cov,
            actual_coverage=actual_cov,
            n_samples=len(y_arr),
            violations_count=violations,
        )


def _training_data_hash(
    X: pd.DataFrame, y: np.ndarray, feature_names: list[str]
) -> str:
    digest = hashlib.sha256()
    header = json.dumps(
        {"feature_names": feature_names, "x_shape": X.shape, "y_shape": y.shape},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    digest.update(header)
    for values in (X.to_numpy(dtype="<f8"), y.astype("<f8", copy=False)):
        digest.update(np.ascontiguousarray(values).tobytes(order="C"))
    return digest.hexdigest()


def _fitted_state_hash(*models: GradientBoostingRegressor) -> str:
    digest = hashlib.sha256()
    tree_fields = (
        ("children_left", "<i8"),
        ("children_right", "<i8"),
        ("feature", "<i8"),
        ("threshold", "<f8"),
        ("value", "<f8"),
        ("impurity", "<f8"),
        ("n_node_samples", "<i8"),
        ("weighted_n_node_samples", "<f8"),
    )
    for model in models:
        digest.update(
            json.dumps(model.get_params(deep=True), sort_keys=True, separators=(",", ":")).encode(
                "utf-8"
            )
        )
        initial = np.ascontiguousarray(np.asarray(model.init_.constant_, dtype="<f8"))
        digest.update(initial.tobytes(order="C"))
        for estimator in model.estimators_.ravel():
            tree = estimator.tree_
            digest.update(str(tree.node_count).encode("ascii"))
            for field, dtype in tree_fields:
                values = np.ascontiguousarray(np.asarray(getattr(tree, field), dtype=dtype))
                digest.update(values.tobytes(order="C"))
    return digest.hexdigest()
