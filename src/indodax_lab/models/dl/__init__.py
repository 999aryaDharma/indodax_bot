"""Optional deep learning training and checkpointing framework (DL-01).

Exports load lazily (PEP 562): importing `indodax_lab.models.dl.checkpoint` (needed by the registry on a
runtime host) must not import every trainer and with it scikit-learn.
"""

from __future__ import annotations

import importlib
from typing import Any

_EXPORTS = {
    "BidirectionalLeakageError": "indodax_lab.models.dl.d03_resnet_lstm",
    "CausalSequenceBatch": "indodax_lab.models.dl.dataset",
    "CausalSequenceBuilder": "indodax_lab.models.dl.dataset",
    "CausalSequenceConfig": "indodax_lab.models.dl.dataset",
    "CausalTCNConfig": "indodax_lab.models.dl.d02_tcn",
    "CausalTCNModel": "indodax_lab.models.dl.d02_tcn",
    "CausalTCNTrainedBundle": "indodax_lab.models.dl.d02_tcn",
    "CausalTCNTrainer": "indodax_lab.models.dl.d02_tcn",
    "CompactITransformer": "indodax_lab.models.dl.d04_itransformer",
    "CompactITransformerConfig": "indodax_lab.models.dl.d04_itransformer",
    "D01FinalistEvaluation": "indodax_lab.models.dl.d01_mlp",
    "D01MLPConfig": "indodax_lab.models.dl.d01_mlp",
    "D01MLPFittedBundle": "indodax_lab.models.dl.d01_mlp",
    "D01MLPTrainer": "indodax_lab.models.dl.d01_mlp",
    "D01MultiSeedEvaluator": "indodax_lab.models.dl.d01_mlp",
    "EarlyStoppingTracker": "indodax_lab.models.dl.training",
    "FutureUniverseError": "indodax_lab.models.dl.d04_itransformer",
    "ITransformerComputeBudgetSummary": "indodax_lab.models.dl.d04_itransformer",
    "InvertedDimensionError": "indodax_lab.models.dl.d04_itransformer",
    "NeuralTrainer": "indodax_lab.models.dl.training",
    "NeuralTrainingCheckpoint": "indodax_lab.models.dl.checkpoint",
    "NeuralTrainingConfig": "indodax_lab.models.dl.training",
    "PointInTimePanelSnapshot": "indodax_lab.models.dl.d04_itransformer",
    "PointInTimeUniverseGate": "indodax_lab.models.dl.d04_itransformer",
    "ResNetLSTMComputeBudgetSummary": "indodax_lab.models.dl.d03_resnet_lstm",
    "ResNetLSTMConfig": "indodax_lab.models.dl.d03_resnet_lstm",
    "ResNetLSTMModel": "indodax_lab.models.dl.d03_resnet_lstm",
    "ResNetLSTMTrainedBundle": "indodax_lab.models.dl.d03_resnet_lstm",
    "ResNetLSTMTrainer": "indodax_lab.models.dl.d03_resnet_lstm",
    "ResNetLSTMUtilityComparison": "indodax_lab.models.dl.d03_resnet_lstm",
    "ResumeInputMismatchError": "indodax_lab.models.dl.checkpoint",
    "SameSampleComparator": "indodax_lab.models.dl.d01_mlp",
    "SameSampleComparisonResult": "indodax_lab.models.dl.d01_mlp",
    "SampleComparatorMismatchError": "indodax_lab.models.dl.d01_mlp",
    "SearchBudgetExceededError": "indodax_lab.models.dl.d01_mlp",
    "SessionGapBrokenWindowError": "indodax_lab.models.dl.dataset",
    "TCNComputeBudgetSummary": "indodax_lab.models.dl.d02_tcn",
    "TargetLeakageForbiddenError": "indodax_lab.models.dl.dataset",
    "TorchNotAvailableError": "indodax_lab.models.dl.checkpoint",
    "check_torch_availability": "indodax_lab.models.dl.checkpoint",
    "load_checkpoint": "indodax_lab.models.dl.checkpoint",
    "require_torch": "indodax_lab.models.dl.checkpoint",
    "save_checkpoint": "indodax_lab.models.dl.checkpoint",
}


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module), name)
    globals()[name] = value
    return value


__all__ = [
    "BidirectionalLeakageError",
    "CausalSequenceBatch",
    "CausalSequenceBuilder",
    "CausalSequenceConfig",
    "CausalTCNConfig",
    "CausalTCNModel",
    "CausalTCNTrainedBundle",
    "CausalTCNTrainer",
    "CompactITransformer",
    "CompactITransformerConfig",
    "D01FinalistEvaluation",
    "D01MLPConfig",
    "D01MLPFittedBundle",
    "D01MLPTrainer",
    "D01MultiSeedEvaluator",
    "EarlyStoppingTracker",
    "FutureUniverseError",
    "ITransformerComputeBudgetSummary",
    "InvertedDimensionError",
    "NeuralTrainer",
    "NeuralTrainingCheckpoint",
    "NeuralTrainingConfig",
    "PointInTimePanelSnapshot",
    "PointInTimeUniverseGate",
    "ResumeInputMismatchError",
    "ResNetLSTMComputeBudgetSummary",
    "ResNetLSTMConfig",
    "ResNetLSTMModel",
    "ResNetLSTMTrainedBundle",
    "ResNetLSTMTrainer",
    "ResNetLSTMUtilityComparison",
    "SameSampleComparator",
    "SameSampleComparisonResult",
    "SampleComparatorMismatchError",
    "SearchBudgetExceededError",
    "SessionGapBrokenWindowError",
    "TargetLeakageForbiddenError",
    "TCNComputeBudgetSummary",
    "TorchNotAvailableError",
    "check_torch_availability",
    "load_checkpoint",
    "require_torch",
    "save_checkpoint",
]

