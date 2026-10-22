from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

from indodax_lab.mcp.server import QuantOpsReadServer, ReadCapabilities
from indodax_lab.mcp.stdio_server import MAX_MESSAGE_BYTES, handle, serve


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
