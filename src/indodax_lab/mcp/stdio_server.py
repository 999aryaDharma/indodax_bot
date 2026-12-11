"""QuantOps MCP over stdio (CR-20261007 §1, approved in CR-20261022 §5): read tools only.

One local process started by an MCP client: newline-delimited JSON-RPC 2.0 on stdin/stdout, no
socket, no HTTP. ``tools/list`` and ``tools/call`` map onto the existing allowlisted read
dispatcher; nothing here adds a tool, loosens the allowlist or reaches Production. Every call is
audited (redacted) to ``<research_root>/mcp/audit.jsonl``.

    python -m indodax_lab.mcp.stdio_server --research-root .local-app/research
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any, TextIO

from indodax_lab.mcp.server import QuantOpsReadServer, ReadCapabilities

PROTOCOL_VERSION = "2024-11-05"
MAX_MESSAGE_BYTES = 256 * 1024

_REF = {
    "type": "object",
    "properties": {k: {"type": "string"} for k in ("kind", "id", "version", "sha256")},
    "required": ["kind", "id", "version", "sha256"],
}
_TOOLS: dict[str, tuple[str, dict[str, Any]]] = {
    "list_pairs": ("Pairs the research collector supports.", {}),
    "find_dataset": ("Registered dataset covering a pair/timeframe window.", {
        "venue": {"type": "string"}, "pair": {"type": "string"},
        "timeframe": {"type": "string"}, "start": {"type": "string"}, "end": {"type": "string"},
    }),
    "list_datasets": ("Registered datasets, optionally filtered.", {
        "venue": {"type": "string"}, "pair": {"type": "string"}, "timeframe": {"type": "string"},
    }),
    "get_dataset": ("One dataset by artifact ref.", {"ref": _REF}),
    "list_strategies": ("Published strategy manifests.", {}),
    "get_strategy": ("One strategy manifest by ref.", {"ref": _REF}),
    "list_models": ("Registered models.", {}),
    "get_model": ("One model by ref.", {"ref": _REF}),
    "get_pipeline": ("One published pipeline by ref.", {"ref": _REF}),
    "get_backtest_status": ("Experiment status.", {"experiment_id": {"type": "string"}}),
    "get_backtest_result": ("Experiment result.", {"experiment_id": {"type": "string"}}),
    "compare_experiments": ("Compare experiments.", {
        "experiment_ids": {"type": "array", "items": {"type": "string"}},
    }),
}


def tool_list(server: QuantOpsReadServer) -> list[dict[str, Any]]:
    return [
        {"name": name, "description": _TOOLS[name][0],
         "inputSchema": {"type": "object", "properties": _TOOLS[name][1],
                         "additionalProperties": False}}
        for name in server.list_tools()
    ]


def _error(rid: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def handle(server: QuantOpsReadServer, line: str) -> dict[str, Any] | None:
    """One JSON-RPC message -> one response (None for notifications)."""
    if len(line.encode("utf-8")) > MAX_MESSAGE_BYTES:
        return _error(None, -32600, "MESSAGE_TOO_LARGE")
    try:
        message = json.loads(line)
    except ValueError:
        return _error(None, -32700, "PARSE_ERROR")
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error(None, -32600, "INVALID_REQUEST")
    method, rid = message.get("method"), message.get("id")
    if rid is None:
        return None  # notification (e.g. notifications/initialized): no reply by protocol
    if method == "initialize":
        result: Any = {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "indodax-quantops-read", "version": "1"},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": tool_list(server)}
    elif method == "tools/call":
        params = message.get("params") or {}
        envelope = server.call(params.get("name"), params.get("arguments") or {}, str(rid))
        result = {
            "content": [{"type": "text", "text": json.dumps(envelope, sort_keys=True)}],
            "isError": envelope["error"] is not None,
        }
    else:
        return _error(rid, -32601, f"METHOD_NOT_FOUND:{method}")
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def serve(server: QuantOpsReadServer, lines: Iterable[str], out: TextIO,
          audit_path: Path | None = None) -> None:
    """Concurrency 1: each line is answered before the next one is read."""
    written = len(server.audit)
    for line in lines:
        if not line.strip():
            continue
        response = handle(server, line)
        if response is not None:
            out.write(json.dumps(response, separators=(",", ":")) + "\n")
            out.flush()
        if audit_path is not None and len(server.audit) != written:
            with audit_path.open("a", encoding="utf-8") as handle_:
                for record in server.audit[written:]:
                    handle_.write(json.dumps(record, sort_keys=True) + "\n")
            written = len(server.audit)


def research_capabilities(root: Path) -> ReadCapabilities:
    from indodax_lab.data.dataset_registry import DatasetRegistry
    from indodax_lab.evaluation.experiment_service import ExperimentReader
    from indodax_lab.models.registry import ModelRegistry
    from indodax_lab.pipelines.registry import PipelineService
    from indodax_lab.strategies.store import StrategyService, StrategyStore

    strategies = StrategyService(StrategyStore(root / "strategies.sqlite"))
    models = ModelRegistry(root / "models")
    experiments = root / "experiments"
    return ReadCapabilities(
        dataset_registry=DatasetRegistry(root / "datasets"),
        strategy_service=strategies,
        model_registry=models,
        pipeline_service=PipelineService(root / "pipelines.sqlite", strategies, models),
        # No experiment store yet: the backtest tools answer SERVICE_UNAVAILABLE.
        experiment_service=(
            ExperimentReader(experiments)
            if (experiments / "experiments.sqlite").is_file() else None
        ),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QuantOps MCP (read tools) over stdio")
    parser.add_argument("--research-root", type=Path, required=True)
    args = parser.parse_args(argv)
    root = args.research_root.resolve()
    if not root.is_dir():
        print(f"RESEARCH_ROOT_MISSING:{root}", file=sys.stderr)
        return 2
    audit = root / "mcp" / "audit.jsonl"
    audit.parent.mkdir(parents=True, exist_ok=True)
    serve(QuantOpsReadServer(research_capabilities(root)), sys.stdin, sys.stdout, audit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
