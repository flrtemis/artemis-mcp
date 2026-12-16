import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import mcp_server  # noqa: E402


def test_no_proxy_enforced_and_banned_port_8000():
    merged = mcp_server.enforce_no_proxy()
    for req in ("127.0.0.1", "localhost", "172.16.0.0/12"):
        assert req in merged
        assert req in os.environ["no_proxy"]

    with pytest.raises(ValueError, match="PdaNet"):
        mcp_server.validate_port(8000)
    assert mcp_server.validate_port(9090) == 9090
    assert mcp_server.main(["--transport", "sse", "--port", "8000"]) == 2


def test_wsl_ip_parsing_and_origin_guard():
    ips = mcp_server.parse_wsl_hostname_ips("127.0.0.1 fe80::1 192.168.1.50 172.24.192.1 169.254.1.2")
    assert ips == ["172.24.192.1", "192.168.1.50"]

    assert mcp_server._is_origin_allowed("", "127.0.0.1:9090") is True
    assert mcp_server._is_origin_allowed("http://127.0.0.1:3000", "172.24.192.1:9090") is True
    assert mcp_server._is_origin_allowed("http://172.24.192.1:9090", "172.24.192.1:9090") is True
    assert mcp_server._is_origin_allowed("https://evil.example", "127.0.0.1:9090") is False


def test_catalog_counts_and_agents_md():
    assert mcp_server.ECOSYSTEM_CATALOG["repo_count"] == 23
    assert mcp_server.ECOSYSTEM_CATALOG["branch_count"] == 47
    assert mcp_server.ECOSYSTEM_CATALOG["hf_space_count"] == 12

    md = mcp_server.resource_agents_md()
    assert "⩘Ꝛ𝘛𝕰𝘔𝘐Ⲋ™" in md
    for repo in mcp_server.REPOS_CATALOG:
        assert f"`{repo}`" in md
    for sp in mcp_server.HF_SPACES:
        assert sp["url"] in md

    hits = mcp_server.search_capabilities("webgpu")
    assert any(b["branch"] == "arena/694f85d5-neural-sim" for b in hits["branches"])
    brs = mcp_server.list_repo_branches("gemma-avatar")
    assert len(brs["branches"]) == 12
    assert any(b["name"] == "arena/efce1c23-gemma-avatar" for b in brs["branches"])


def test_offline_graceful_degradation(monkeypatch):
    monkeypatch.setenv("ARTEMIS_OFFLINE", "1")
    spaces = asyncio.run(mcp_server.probe_hf_spaces())
    assert spaces["status"] == "offline_mode" and spaces["total"] == 12

    monkeypatch.setenv("ARTEMIS_SAGE_URL", "http://127.0.0.1:1")
    sage = asyncio.run(mcp_server.sage_status())
    assert sage["status"] == "standby"


def test_agent_create_tool_guards_and_write(tmp_path, monkeypatch):
    monkeypatch.setenv("ARTEMIS_AGENT_DIR", str(tmp_path))
    monkeypatch.delenv("ARTEMIS_ALLOW_TOOL_WRITE", raising=False)

    bad_name = mcp_server.agent_create_tool("../evil", "nope", "def run(): pass")
    assert bad_name["status"] == "error"

    bad_syntax = mcp_server.agent_create_tool("demo_tool", "nope", "def broken(:\n")
    assert bad_syntax["status"] == "error"

    blocked = mcp_server.agent_create_tool("demo_tool", "ok", "def run(): return 1\n")
    assert blocked["status"] == "blocked" and blocked["validated"] is True

    monkeypatch.setenv("ARTEMIS_ALLOW_TOOL_WRITE", "1")
    created = mcp_server.agent_create_tool("demo_tool", "returns 1", "def run(): return 1\n")
    assert created["status"] == "created"
    assert (tmp_path / "tools" / "demo_tool.py").is_file()
    assert (tmp_path / "tools" / "demo_tool.json").is_file()
    listed = mcp_server.agent_list_tools()
    assert listed["count"] == 1 and listed["tools"][0]["name"] == "demo_tool"


def test_stdio_handshake():
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "mcp_server.py"), "--transport", "stdio"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        init_req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "0.1"},
            },
        }
        assert proc.stdin and proc.stdout
        proc.stdin.write(json.dumps(init_req) + "\n")
        proc.stdin.flush()
        line = proc.stdout.readline()
        resp = json.loads(line)
        assert resp["id"] == 1 and "result" in resp
        assert resp["result"]["serverInfo"]["name"] == "artemis-mcp"

        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}) + "\n")
        proc.stdin.flush()
        tools_resp = json.loads(proc.stdout.readline())
        names = {t["name"] for t in tools_resp["result"]["tools"]}
        assert {"artemis_ecosystem_status", "ollama_status", "forge_speak", "agent_create_tool", "probe_hf_spaces", "search_capabilities"}.issubset(names)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_hybrid_daemon_health_sse_and_csrf():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])

    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "mcp_server.py"), "--transport", "hybrid", "--host", "127.0.0.1", "--port", str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        base = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 10.0
        health = None
        while time.monotonic() < deadline:
            try:
                r = httpx.get(f"{base}/health", timeout=1.0, trust_env=False)
                if r.status_code == 200:
                    health = r.json()
                    break
            except Exception:
                time.sleep(0.15)
        assert health and health["status"] == "ok" and health["repos"] == 23 and health["branches"] == 47

        # Cross-origin browser request must be blocked with 403
        r_evil = httpx.get(f"{base}/health", headers={"Origin": "https://evil.example"}, timeout=2.0, trust_env=False)
        assert r_evil.status_code == 403

        # SSE endpoint responds with text/event-stream
        with httpx.stream("GET", f"{base}/sse", timeout=2.0, trust_env=False) as r_sse:
            assert r_sse.status_code == 200
            assert "text/event-stream" in r_sse.headers.get("content-type", "")

        # Streamable HTTP /mcp accepts JSON-RPC initialize
        r_mcp = httpx.post(
            f"{base}/mcp",
            headers={"Accept": "application/json, text/event-stream"},
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "pytest", "version": "0.1"}},
            },
            timeout=3.0,
            trust_env=False,
        )
        assert r_mcp.status_code == 200 and "artemis-mcp" in r_mcp.text
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
