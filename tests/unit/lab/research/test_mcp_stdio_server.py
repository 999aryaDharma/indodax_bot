from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from indodax_lab.contracts.identity import ArtifactRef
from indodax_lab.evaluation.experiment_service import (
    ExperimentManifest,
    ExperimentReader,
    ExperimentRecord,
    ExperimentStatus,
    ExperimentStore,
    ResultArtifact,
)
from indodax_lab.mcp.read_tools import ToolError, execute
from indodax_lab.mcp.server import QuantOpsReadServer, ReadCapabilities
from indodax_lab.mcp.stdio_server import (
    MAX_MESSAGE_BYTES,
    handle,
    research_capabilities,
    serve,
)


def _rpc(method: str, rid: int | None = 1, **params) -> str:
    message = {"jsonrpc": "2.0", "method": method, "params": params}
    if rid is not None:
        message["id"] = rid
    return json.dumps(message)


def _server() -> QuantOpsReadServer:
    return QuantOpsReadServer(ReadCapabilities(pairs=("btc_idr",), timeframes=("1h",)))


def test_initialize_list_and_call_map_onto_the_read_dispatcher(tmp_path: Path) -> None:
    out = io.StringIO()
    audit = tmp_path / "audit.jsonl"
    serve(_server(), [
        _rpc("initialize", 1, protocolVersion="2024-11-05"),
        _rpc("notifications/initialized", None),
        _rpc("tools/list", 2),
        _rpc("tools/call", 3, name="list_pairs", arguments={}),
    ], out, audit)
    replies = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [r["id"] for r in replies] == [1, 2, 3]  # the notification got no reply
    assert replies[0]["result"]["capabilities"] == {"tools": {"listChanged": False}}
    names = {t["name"] for t in replies[1]["result"]["tools"]}
    assert "list_pairs" in names and "submit_real_order" not in names
    envelope = json.loads(replies[2]["result"]["content"][0]["text"])
    assert replies[2]["result"]["isError"] is False and envelope["request_id"] == "3"
    assert [json.loads(x)["tool"] for x in audit.read_text(encoding="utf-8").splitlines()] == [
        "list_pairs"
    ]


def test_forbidden_and_unknown_tools_are_errors_not_actions() -> None:
    for name in ("submit_real_order", "withdraw", "direct_promote_live", "nope"):
        reply = handle(_server(), _rpc("tools/call", 7, name=name, arguments={}))
        envelope = json.loads(reply["result"]["content"][0]["text"])
        assert reply["result"]["isError"] is True and envelope["error"]["code"] == "TOOL_UNKNOWN"


def test_protocol_errors_are_named() -> None:
    assert handle(_server(), "{")["error"]["code"] == -32700
    assert handle(_server(), json.dumps({"id": 1, "method": "x"}))["error"]["code"] == -32600
    assert handle(_server(), _rpc("resources/list"))["error"]["code"] == -32601
    big = _rpc("tools/call", name="list_pairs", arguments={"x": "a" * MAX_MESSAGE_BYTES})
    assert handle(_server(), big)["error"]["message"] == "MESSAGE_TOO_LARGE"


def test_unwired_services_answer_unavailable_never_invented() -> None:
    reply = handle(_server(), _rpc("tools/call", name="get_backtest_status",
                                   arguments={"experiment_id": "exp_1"}))
    envelope = json.loads(reply["result"]["content"][0]["text"])
    assert envelope["error"]["code"] == "SERVICE_UNAVAILABLE"


def test_the_module_runs_as_a_stdio_process(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[4]
    proc = subprocess.run(
        [sys.executable, "-m", "indodax_lab.mcp.stdio_server", "--research-root", str(tmp_path)],
        input=_rpc("tools/list") + "\n", capture_output=True, text=True, timeout=120,
        cwd=root, env={"PYTHONPATH": str(root / "src"), "SYSTEMROOT": __import__("os").environ.get(
            "SYSTEMROOT", "")},
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout.splitlines()[0])["result"]["tools"]


def _record(root: Path, experiment_id: str, *, done: bool) -> ExperimentRecord:
    ref = ArtifactRef(kind="dataset", id="ds1", version="v1", sha256="cd" * 32)
    manifest = ExperimentManifest(
        name="mcp-probe", dataset_ref=ref,
        pipeline_ref=ArtifactRef(kind="pipeline", id="p1", version="v1", sha256="cd" * 32),
        policy_version="1.0.0", seed=7, pairs=("btc_idr",), capital=Decimal("1000000"),
    )
    result = None
    if done:
        artifact = root / experiment_id / "results" / "result.json"
        artifact.parent.mkdir(parents=True)
        artifact.write_bytes(b'{"net_return": "0.01"}')
        result = ResultArtifact(
            experiment_id=experiment_id, status="SUCCESS", result_digest="ee" * 32,
            runtime_plan_digest="ab" * 32, artifact_path=str(artifact),
            artifact_sha256=hashlib.sha256(artifact.read_bytes()).hexdigest(),
        )
    return ExperimentRecord(
        experiment_id=experiment_id, manifest=manifest,
        status=ExperimentStatus.SUCCESS if done else ExperimentStatus.DRAFT, result=result,
    )


def test_backtest_tools_read_experiments_without_writing(tmp_path: Path) -> None:
    runs = tmp_path / "experiments"
    store = ExperimentStore(runs / "experiments.sqlite")
    at = datetime(2026, 12, 11, tzinfo=UTC)
    for experiment_id, done in (("exp-a", True), ("exp-b", True), ("exp-draft", False)):
        store.insert(_record(runs, experiment_id, done=done), at)
    caps = research_capabilities(tmp_path)
    assert isinstance(caps.experiment_service, ExperimentReader)

    status = execute("get_backtest_status", {"experiment_id": "exp-a"}, caps)
    assert status["status"] == "SUCCESS"
    result = execute("get_backtest_result", {"experiment_id": "exp-a"}, caps)["result"]
    assert result["result_digest"] == "ee" * 32
    summary = execute("get_backtest_result", {"experiment_id": "exp-a"}, caps)["trade_summary"]
    assert summary["closed_trades"] == 0 and summary["win_rate"] is None  # unknown, not zero
    assert summary["fee_status"] == "FEES_UNKNOWN"
    comparison = execute("compare_experiments", {"experiment_ids": ["exp-a", "exp-b"]}, caps)
    assert comparison["comparison"]["equal"] is True
    with pytest.raises(ToolError) as not_terminal:
        execute("get_backtest_result", {"experiment_id": "exp-draft"}, caps)
    assert not_terminal.value.code == "DATA_INVALID"
    assert "NOT_TERMINAL" in not_terminal.value.message
    with pytest.raises(ToolError) as missing:
        execute("get_backtest_status", {"experiment_id": "exp-missing"}, caps)
    assert missing.value.code == "NOT_FOUND"
    with pytest.raises(sqlite3.OperationalError):  # the reader's connection is read-only
        caps.experiment_service._experiments._conn.execute("DELETE FROM experiments")


def test_backtest_tools_stay_unavailable_without_an_experiment_store(tmp_path: Path) -> None:
    caps = research_capabilities(tmp_path)
    assert caps.experiment_service is None
    assert not (tmp_path / "experiments").exists()  # reading never creates the store
