"""Machine learning models, preprocessing, calibration, tuning, baseline and challenger models subsystem.

Exports load lazily (PEP 562): the runtime host that only RUNS registered models imports
`indodax_lab.models.registry` without pulling in the trainers (scikit-learn, scipy, XGBoost training),
which it neither needs nor installs, and a model worker stays small.
"""

from __future__ import annotations

import importlib
from typing import Any

_EXPORTS = {
    "AnomalyDecision": "indodax_lab.models.m06_anomaly_gate",
    "BoundedTrialSearch": "indodax_lab.models.tuning",
    "BundleChecksumMismatchError": "indodax_lab.models.artifacts",
    "BundleFeatureMismatchError": "indodax_lab.models.artifacts",
    "CalibrationSegmentError": "indodax_lab.models.calibration",
    "ClassImbalanceError": "indodax_lab.models.m01_logistic",
    "CostAwareExecutionMapper": "indodax_lab.models.execution_mapper",
    "CostBasis": "indodax_lab.models.execution_mapper",
    "DecisionAction": "indodax_lab.models.execution_mapper",
    "DirectionalClaimForbiddenError": "indodax_lab.models.m06_anomaly_gate",
    "ExecutionDecision": "indodax_lab.models.execution_mapper",
    "FeatureAlignmentError": "indodax_lab.models.preprocessing",
    "FittedCalibratorArtifact": "indodax_lab.models.calibration",
    "FittedPreprocessorArtifact": "indodax_lab.models.preprocessing",
    "ForecastKind": "indodax_lab.models.execution_mapper",
    "ForecastPayload": "indodax_lab.models.execution_mapper",
    "HeldOutCalibrator": "indodax_lab.models.calibration",
    "InsufficientCalibrationDataError": "indodax_lab.models.calibration",
    "InvalidSolverPenaltyError": "indodax_lab.models.m01_logistic",
    "M01Config": "indodax_lab.models.m01_logistic",
    "M01FittedBundle": "indodax_lab.models.m01_logistic",
    "M01LogisticTrainer": "indodax_lab.models.m01_logistic",
    "M02Config": "indodax_lab.models.m02_xgboost",
    "M02FittedBundle": "indodax_lab.models.m02_xgboost",
    "M02MultiSeedAudit": "indodax_lab.models.m02_xgboost",
    "M02SeedResult": "indodax_lab.models.m02_xgboost",
    "M02XGBoostTrainer": "indodax_lab.models.m02_xgboost",
    "M03Config": "indodax_lab.models.m03_rf_regime",
    "M03FittedBundle": "indodax_lab.models.m03_rf_regime",
    "M03RFRegimeTrainer": "indodax_lab.models.m03_rf_regime",
    "M04Config": "indodax_lab.models.m04_quantile_risk",
    "M04FittedBundle": "indodax_lab.models.m04_quantile_risk",
    "M04QuantileTrainer": "indodax_lab.models.m04_quantile_risk",
    "M05Config": "indodax_lab.models.m05_meta_label",
    "M05FittedBundle": "indodax_lab.models.m05_meta_label",
    "M05MetaLabelTrainer": "indodax_lab.models.m05_meta_label",
    "M06AnomalyGate": "indodax_lab.models.m06_anomaly_gate",
    "M06Config": "indodax_lab.models.m06_anomaly_gate",
    "M06FittedBundle": "indodax_lab.models.m06_anomaly_gate",
    "ManualLabelForbiddenError": "indodax_lab.models.m05_meta_label",
    "MetaFilterComparisonReport": "indodax_lab.models.m05_meta_label",
    "MetaTradeSample": "indodax_lab.models.m05_meta_label",
    "MissingCalibrationMetadataError": "indodax_lab.models.artifacts",
    "MissingDataDistinctFromAnomalyError": "indodax_lab.models.m06_anomaly_gate",
    "ModelUtilityComparison": "indodax_lab.models.m01_logistic",
    "NotFittedError": "indodax_lab.models.preprocessing",
    "PayoffStructure": "indodax_lab.models.execution_mapper",
    "PortableBundle": "indodax_lab.models.artifacts",
    "PortableBundleLoader": "indodax_lab.models.artifacts",
    "PreprocessorConfig": "indodax_lab.models.preprocessing",
    "QuantileCoverageReport": "indodax_lab.models.m04_quantile_risk",
    "QuantileCrossingError": "indodax_lab.models.m04_quantile_risk",
    "RegimeAbstainError": "indodax_lab.models.m03_rf_regime",
    "RegimeLabel": "indodax_lab.models.m03_rf_regime",
    "RegimeUtilityReport": "indodax_lab.models.m03_rf_regime",
    "ResumeConfigMismatchError": "indodax_lab.models.tuning",
    "RevisionBudgetExhaustedError": "indodax_lab.models.tuning",
    "SealedPartitionLeakageError": "indodax_lab.models.m02_xgboost",
    "SealedTestObjectiveForbiddenError": "indodax_lab.models.tuning",
    "SearchSpace": "indodax_lab.models.tuning",
    "TabularPreprocessor": "indodax_lab.models.preprocessing",
    "TailTargetLeakageError": "indodax_lab.models.m04_quantile_risk",
    "TrialBudget": "indodax_lab.models.tuning",
    "TrialBudgetExhaustedError": "indodax_lab.models.tuning",
    "TrialOutcome": "indodax_lab.models.tuning",
    "TrialStatus": "indodax_lab.models.tuning",
    "purge_overlapping_trades": "indodax_lab.models.m05_meta_label",
}


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module), name)
    globals()[name] = value
    return value


__all__ = [
    # ML-01 Preprocessing
    "FeatureAlignmentError",
    "FittedPreprocessorArtifact",
    "NotFittedError",
    "PreprocessorConfig",
    "TabularPreprocessor",
    # ML-02 Calibration & Execution Mapping
    "CalibrationSegmentError",
    "CostAwareExecutionMapper",
    "CostBasis",
    "DecisionAction",
    "ExecutionDecision",
    "FittedCalibratorArtifact",
    "ForecastKind",
    "ForecastPayload",
    "HeldOutCalibrator",
    "InsufficientCalibrationDataError",
    "PayoffStructure",
    # ML-03 Bounded Trial Search
    "BoundedTrialSearch",
    "ResumeConfigMismatchError",
    "RevisionBudgetExhaustedError",
    "SealedTestObjectiveForbiddenError",
    "SearchSpace",
    "TrialBudget",
    "TrialBudgetExhaustedError",
    "TrialOutcome",
    "TrialStatus",
    # M01-01 Calibrated Logistic Baseline
    "ClassImbalanceError",
    "InvalidSolverPenaltyError",
    "M01Config",
    "M01FittedBundle",
    "M01LogisticTrainer",
    "ModelUtilityComparison",
    # M02-01 XGBoost Challenger
    "M02Config",
    "M02FittedBundle",
    "M02MultiSeedAudit",
    "M02SeedResult",
    "M02XGBoostTrainer",
    "SealedPartitionLeakageError",
    # ML-04 Portable Model Bundles and Replay
    "BundleChecksumMismatchError",
    "BundleFeatureMismatchError",
    "MissingCalibrationMetadataError",
    "PortableBundle",
    "PortableBundleLoader",
    # M03-01 Random Forest Regime Gate
    "M03Config",
    "M03FittedBundle",
    "M03RFRegimeTrainer",
    "RegimeAbstainError",
    "RegimeLabel",
    "RegimeUtilityReport",
    # M04-01 Quantile Risk Regression
    "M04Config",
    "M04FittedBundle",
    "M04QuantileTrainer",
    "QuantileCoverageReport",
    "QuantileCrossingError",
    "TailTargetLeakageError",
    # M05-01 Meta-Label Signal Filter
    "M05Config",
    "M05FittedBundle",
    "M05MetaLabelTrainer",
    "ManualLabelForbiddenError",
    "MetaFilterComparisonReport",
    "MetaTradeSample",
    "purge_overlapping_trades",
    # M06-01 Market Anomaly Risk Gate
    "AnomalyDecision",
    "DirectionalClaimForbiddenError",
    "M06AnomalyGate",
    "M06Config",
    "M06FittedBundle",
    "MissingDataDistinctFromAnomalyError",
]
