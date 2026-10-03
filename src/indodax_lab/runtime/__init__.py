"""Shared candidate runtime: verified plan/candidate evaluation (RP-02).

Exports load lazily (PEP 562): a model sandbox worker imports `indodax_lab.runtime.model_sandbox` and must
not drag in the candidate runtime, the feature and data stacks (pyarrow) with it.
"""

from __future__ import annotations

import importlib
from typing import Any

_EXPORTS = {
    "CandidateRuntime": "indodax_lab.runtime.candidate",
    "CandidateRuntimeError": "indodax_lab.runtime.candidate",
    "CanonicalMarketEvent": "indodax_lab.runtime.candidate",
    "ExitDecision": "indodax_lab.runtime.exits",
    "ExitState": "indodax_lab.runtime.exits",
    "FeatureState": "indodax_lab.runtime.candidate",
    "KernelBlockedError": "indodax_lab.runtime.kernel",
    "KernelNotWiredError": "indodax_lab.runtime.kernel",
    "MarketCursor": "indodax_lab.runtime.candidate",
    "PortfolioSnapshot": "indodax_lab.runtime.candidate",
    "PositionExitState": "indodax_lab.runtime.exits",
    "PositionSnapshot": "indodax_lab.runtime.candidate",
    "ResearchBoundaryError": "indodax_lab.runtime.composition",
    "RuntimeKernel": "indodax_lab.runtime.kernel",
    "RuntimeState": "indodax_lab.runtime.candidate",
    "advance_exit_state": "indodax_lab.runtime.exits",
    "build_research_runtime": "indodax_lab.runtime.composition",
    "deny_all_stage": "indodax_lab.runtime.kernel",
    "exit_decisions": "indodax_lab.runtime.exits",
    "feature_state_digest": "indodax_lab.runtime.candidate",
    "intent_id": "indodax_lab.runtime.candidate",
    "open_position": "indodax_lab.runtime.exits",
}


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module), name)
    globals()[name] = value
    return value


__all__ = [
    "CandidateRuntime",
    "CandidateRuntimeError",
    "CanonicalMarketEvent",
    "ExitDecision",
    "ExitState",
    "FeatureState",
    "KernelBlockedError",
    "KernelNotWiredError",
    "MarketCursor",
    "PortfolioSnapshot",
    "PositionExitState",
    "PositionSnapshot",
    "ResearchBoundaryError",
    "RuntimeKernel",
    "RuntimeState",
    "advance_exit_state",
    "build_research_runtime",
    "deny_all_stage",
    "exit_decisions",
    "feature_state_digest",
    "intent_id",
    "open_position",
]
