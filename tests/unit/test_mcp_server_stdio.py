"""Subprocess smoke test for the stdio MCP server entry point."""
from __future__ import annotations

import json
import queue
import subprocess
import sys
import threading
from pathlib import Path

from mcp.types import LATEST_PROTOCOL_VERSION

from tests.unit.mcp_fixtures import smc_payload

REPO_ROOT = Path(__file__).resolve().parents[2]
_READ_TIMEOUT = 30


def _reader(stream, messages: "queue.Queue[str]") -> None:
    for line in stream:
        messages.put(line)


def _run_stdio(messages: list[dict]) -> tuple[list[dict], str]:
    process = subprocess.Popen(
        [sys.executable, "-m", "aeigis.mcp"],
        cwd=REPO_ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    assert process.stdin is not None
    assert process.stdout is not None
    assert process.stderr is not None

    lines: "queue.Queue[str]" = queue.Queue()
    reader = threading.Thread(target=_reader, args=(process.stdout, lines), daemon=True)
    reader.start()

    responses: list[dict] = []

    def read_response(request_id: int) -> dict:
        while True:
            try:
                line = lines.get(timeout=_READ_TIMEOUT)
            except queue.Empty:
                process.kill()
                raise AssertionError(
                    f"timed out waiting for MCP response id={request_id}"
                )
            if not line.strip():
                continue
            response = json.loads(line)
            if response.get("id") == request_id:
                return response

    try:
        for message in messages:
            process.stdin.write(json.dumps(message) + "\n")
            process.stdin.flush()
            if "id" in message:
                responses.append(read_response(message["id"]))
        process.stdin.close()
        process.wait(timeout=_READ_TIMEOUT)
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
        stderr = process.stderr.read()
    return responses, stderr


def test_stdio_server_lists_tools_and_calls_smc_analyze() -> None:
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": LATEST_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "pytest-smoke", "version": "0"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "smc_analyze", "arguments": {"payload": smc_payload()}},
        },
    ]

    responses, stderr = _run_stdio(messages)
    by_id = {response.get("id"): response for response in responses}

    assert by_id[1]["result"]["serverInfo"]["name"] == "aeigis"
    listed = {tool["name"] for tool in by_id[2]["result"]["tools"]}
    assert listed == {
        "market_data_get",
        "smc_analyze",
        "risk_evaluate",
        "backtest_run",
    }
    call = by_id[3]["result"]
    assert call["isError"] is False
    body = json.loads(call["content"][0]["text"])
    assert body["tool"] == "smc_analyze"
    assert body["bias"] in {"BULLISH", "BEARISH", "NEUTRAL"}
    assert body["bundle"]["engine_version"] == "aeigis-smc-1.0"
    assert stderr.strip() == ""


def test_stdio_server_returns_tool_error_for_forbidden_field() -> None:
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": LATEST_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "pytest-smoke", "version": "0"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "risk_evaluate",
                "arguments": {"payload": {"approved": True}},
            },
        },
    ]

    responses, _ = _run_stdio(messages)
    by_id = {response.get("id"): response for response in responses}

    assert by_id[2]["result"]["isError"] is True
    assert "approved" in by_id[2]["result"]["content"][0]["text"]
