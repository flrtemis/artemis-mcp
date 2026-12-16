#!/usr/bin/env python3
"""
mcp_server.py — Lightweight, zero-clutter hybrid MCP server for ARTEMIS.

Dependencies: mcp[cli]>=2.0.0 and httpx>=0.27.0 only (+ Python 3.10+ stdlib).

Transport modes:
  - stdio (default): Zero-footprint on-demand JSON-RPC over stdin/stdout.
  - hybrid         : Silent background daemon on 0.0.0.0:9090 exposing SSE
                     (/sse + /messages/), Streamable HTTP (/mcp), and /health.
  - sse            : Pure MCP SSE server on 0.0.0.0:9090.
  - streamable-http: Pure MCP Streamable HTTP server on 0.0.0.0:9090.

Networking & safety invariants:
  - NEVER binds TCP port 8000 (collides with PdaNet).
  - Enforces NO_PROXY=127.0.0.1,localhost,172.16.0.0/12 (and trust_env=False
    on local/WSL2 httpx clients) while preserving system/PdaNet HTTPS proxy
    routing (trust_env=True) for remote Hugging Face Spaces.
  - Offline-first graceful degradation: unreachable organs or remote Spaces
    report "standby" / "offline" / "sleeping" without crashing.
  - Logs strictly to stderr so stdout remains clean for stdio MCP framing.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import base64
import ipaddress
import json
import logging
import os
import platform
import re
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

# ---------------------------------------------------------------------------
# Logging (stderr only — never pollute stdout in stdio MCP mode)
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=getattr(logging, os.environ.get("ARTEMIS_MCP_LOG_LEVEL", "WARNING").upper(), logging.WARNING),
    format="%(asctime)s [artemis-mcp] %(levelname)s %(message)s",
    stream=sys.stderr,
)
log = logging.getLogger("artemis-mcp")

ROOT_DIR = Path(__file__).resolve().parent
AGENTS_MD_PATH = ROOT_DIR / "AGENTS.md"
VERSION = "0.1.0"

BANNED_PORTS = frozenset({8000})  # PdaNet USB/Wi-Fi tether proxy collision
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 9090
REQUIRED_NO_PROXY = ("127.0.0.1", "localhost", "172.16.0.0/12")

DEFAULT_VOICE_DIR_WIN = r"C:\Users\l3ung\forge\voices\my-voice"
DEFAULT_VOICE_DIR_WSL = "/mnt/c/Users/l3ung/forge/voices/my-voice"
DEFAULT_SPEAK_PY_WIN = r"C:\Users\l3ung\Desktop\forge\use-my-voice\speak.py"
DEFAULT_SPEAK_PY_WSL = "/mnt/c/Users/l3ung/Desktop/forge/use-my-voice/speak.py"
DEFAULT_TOKEN_FILE_WIN = r"C:\Users\l3ung\forge\voices\bridge-token.txt"
DEFAULT_TOKEN_FILE_WSL = "/mnt/c/Users/l3ung/forge/voices/bridge-token.txt"

TOOL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
MAX_TOOL_CODE_BYTES = 64 * 1024
MAX_SPEAK_CHARS = 4000


def enforce_no_proxy() -> str:
    """Merge required local/WSL2 bypass entries into NO_PROXY and no_proxy."""
    existing = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or ""
    parts = [p.strip() for p in existing.split(",") if p.strip()]
    seen = {p.lower() for p in parts}
    for req in REQUIRED_NO_PROXY:
        if req.lower() not in seen:
            parts.append(req)
            seen.add(req.lower())
    merged = ",".join(parts)
    os.environ["NO_PROXY"] = merged
    os.environ["no_proxy"] = merged
    return merged


enforce_no_proxy()


def is_wsl() -> bool:
    if sys.platform != "linux":
        return False
    if os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"):
        return True
    try:
        return "microsoft" in Path("/proc/version").read_text(encoding="utf-8", errors="ignore").lower()
    except OSError:
        return False


def validate_port(port: int) -> int:
    if not isinstance(port, int) or not (1 <= port <= 65535):
        raise ValueError(f"Invalid TCP port: {port!r} (must be 1..65535).")
    if port in BANNED_PORTS:
        raise ValueError(
            f"Port {port} is forbidden (collides with PdaNet proxy). "
            f"Use --port {DEFAULT_PORT} or another non-8000 port."
        )
    return port


def _is_private_or_loopback_host(host: str) -> bool:
    h = (host or "").strip().lower().strip("[]")
    if h in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        ip = ipaddress.ip_address(h)
        return ip.is_loopback or ip.is_private or ip.is_link_local
    except ValueError:
        return False


def _is_origin_allowed(origin: str, host_header: str) -> bool:
    raw = (origin or "").strip()
    if not raw:
        return True  # Non-browser MCP/CLI client
    extra = {
        x.strip().rstrip("/").lower()
        for x in (os.environ.get("ARTEMIS_MCP_ALLOWED_ORIGINS") or "").split(",")
        if x.strip().lower().startswith(("http://", "https://"))
    }
    norm = raw.rstrip("/").lower()
    if norm in extra:
        return True
    try:
        parsed = urlparse(norm)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    o_host = parsed.hostname.lower()
    if _is_private_or_loopback_host(o_host):
        return True
    h_raw = (host_header or "").strip().lower()
    h_host = h_raw.split("]")[0].lstrip("[") if h_raw.startswith("[") else h_raw.split(":")[0]
    return bool(h_host and o_host == h_host)


def _normalize_base_url(raw: str, default_port: int = 11434) -> str:
    s = (raw or "").strip().rstrip("/")
    if not s:
        return ""
    if not s.startswith(("http://", "https://")):
        s = f"http://{s}"
    parsed = urlparse(s)
    if not parsed.hostname:
        return ""
    port = parsed.port or default_port
    host = parsed.hostname
    if host == "0.0.0.0":
        host = "127.0.0.1"
    return f"{parsed.scheme}://{host}:{port}"


def parse_wsl_hostname_ips(stdout: str) -> list[str]:
    """Extract valid non-loopback IPv4 addresses (preferring 172.16.0.0/12) from `hostname -I`."""
    wsl_net = ipaddress.ip_network("172.16.0.0/12")
    preferred: list[str] = []
    others: list[str] = []
    for tok in (stdout or "").split():
        try:
            ip = ipaddress.ip_address(tok.strip())
        except ValueError:
            continue
        if isinstance(ip, ipaddress.IPv4Address) and not ip.is_loopback and not ip.is_link_local:
            if ip in wsl_net:
                preferred.append(str(ip))
            else:
                others.append(str(ip))
    return preferred + others


def detect_wsl_ips(timeout_s: float = 1.5) -> list[str]:
    """Query live WSL2 IP(s) via `wsl hostname -I` (Windows) or `hostname -I` (WSL2)."""
    cmd = ["wsl", "hostname", "-I"] if sys.platform == "win32" else (["hostname", "-I"] if is_wsl() else None)
    if not cmd:
        return []
    try:
        kwargs: dict[str, Any] = {"capture_output": True, "text": True, "timeout": timeout_s}
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        res = subprocess.run(cmd, **kwargs)
        if res.returncode == 0:
            return parse_wsl_hostname_ips(res.stdout)
    except (OSError, subprocess.SubprocessError):
        pass
    return []


def detect_wsl_windows_host_ip(timeout_s: float = 1.0) -> str | None:
    """When inside WSL2 NAT, find the Windows host gateway IP via `ip route show default`."""
    if not is_wsl():
        return None
    try:
        res = subprocess.run(["ip", "route", "show", "default"], capture_output=True, text=True, timeout=timeout_s)
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 3 and parts[0] == "default" and parts[1] == "via":
                    ipaddress.ip_address(parts[2])
                    return parts[2]
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def resolve_ollama_candidates() -> list[str]:
    """Ordered unique candidate base URLs for dynamic WSL2 CUDA Ollama discovery."""
    out: list[str] = []
    seen: set[str] = set()

    def _add(url: str) -> None:
        if url and url not in seen:
            seen.add(url)
            out.append(url)

    env_host = os.environ.get("OLLAMA_HOST", "")
    if env_host.strip():
        _add(_normalize_base_url(env_host, 11434))
    for ip in detect_wsl_ips():
        _add(f"http://{ip}:11434")
    _add("http://127.0.0.1:11434")
    win_ip = detect_wsl_windows_host_ip()
    if win_ip:
        _add(f"http://{win_ip}:11434")
    return out


def _resolve_local_url(env_var: str, default_port: int, *, prefer_windows_host: bool = False) -> str:
    raw = (os.environ.get(env_var) or "").strip()
    if raw:
        return raw.rstrip("/")
    if prefer_windows_host:
        win_ip = detect_wsl_windows_host_ip()
        if win_ip:
            return f"http://{win_ip}:{default_port}"
    return f"http://127.0.0.1:{default_port}"


def _local_client(timeout_s: float = 2.5) -> httpx.AsyncClient:
    """HTTP client for local/WSL2 services — bypasses system/PdaNet proxy unconditionally."""
    return httpx.AsyncClient(timeout=timeout_s, trust_env=False, follow_redirects=False)


def _remote_client(timeout_s: float = 3.5) -> httpx.AsyncClient:
    """HTTP client for remote HF Spaces — honors system/PdaNet HTTPS_PROXY & NO_PROXY."""
    return httpx.AsyncClient(timeout=timeout_s, trust_env=True, follow_redirects=True)


# ---------------------------------------------------------------------------
# Ecosystem Catalog (synced with AGENTS.md — 23 repos, 47 branches, 12 Spaces)
# ---------------------------------------------------------------------------
def _br(name: str, sha: str, date: str, summary: str, entrypoint: str = "", port: int | None = None, *, ahead: int = 0, behind: int = 0, unique_files: list[str] | None = None, flagship: bool = False) -> dict[str, Any]:
    return {
        "name": name,
        "sha": sha,
        "date": date,
        "ahead_of_main": ahead,
        "behind_main": behind,
        "entrypoint": entrypoint,
        "port": port,
        "flagship": flagship,
        "summary": summary,
        "unique_files": unique_files or [],
    }


PORT_MAP: list[dict[str, Any]] = [
    {"port": 3000, "service": "gemma-avatar / atrium", "status": "shared", "notes": "Bun UI; run one at a time. Bridges /rt -> ws://127.0.0.1:8765/v1/realtime."},
    {"port": 5061, "service": "phone", "status": "dedicated", "notes": "PJSIP SIP over TLS + mandatory SRTP (arena/01a10cfa-phone)."},
    {"port": 7860, "service": "neural-sim v2", "status": "dedicated", "notes": "Observatory, /3d Command Center + File Galaxy v3, /audio-dream-lab."},
    {"port": 8000, "service": "PDANET (BANNED)", "status": "banned", "notes": "Collides with PdaNet proxy. NEVER bind. Override agent->8010, artemis->8020, 3d-kalidoface->8030."},
    {"port": 8010, "service": "agent (override)", "status": "recommended", "notes": "agent.py defaults to 8000; launch via uvicorn agent:app --port 8010."},
    {"port": 8020, "service": "artemis (override)", "status": "recommended", "notes": "artemis/run.py defaults to 8000; launch via bash start.sh --port 8020."},
    {"port": 8030, "service": "3d-kalidoface (override)", "status": "recommended", "notes": "offline/start.py defaults to 8000; launch via python3 offline/start.py --port 8030."},
    {"port": 8080, "service": "speech-to-speech UI", "status": "dedicated", "notes": "Orb UI (S2S_UI_PORT=8080, arena/50fd7e85-speech-to-speech)."},
    {"port": 8765, "service": "llm-bridge / S2S / local_ollama_arena_agent / command-center", "status": "shared", "notes": "Shared by 4 apps + legacy neural-sim@main; run one at a time or override."},
    {"port": 8770, "service": "Sage (awake)", "status": "dedicated", "notes": "Continuous overnight memory/heartbeat daemon (AWAKE_PORT=8770)."},
    {"port": 9000, "service": "artemis-command-center (local)", "status": "dedicated", "notes": "Legacy dashboard_server.py local port."},
    {"port": 9090, "service": "artemis-mcp", "status": "dedicated", "notes": "Silent background MCP daemon (0.0.0.0:9090: /sse, /mcp, /health)."},
    {"port": 9876, "service": "FORGE voice-bridge", "status": "dedicated", "notes": "Windows speak.py + XTTS-v2 HTTP bridge (POST /synthesize, bearer auth)."},
    {"port": 11434, "service": "Ollama (WSL2 CUDA)", "status": "dedicated", "notes": "Dynamically resolved via OLLAMA_HOST or `wsl hostname -I`."},
]

HF_SPACES: list[dict[str, Any]] = [
    {"slug": "artemis-command-center", "aliases": [], "url": "https://ftrtemis-artemis-command-center.hf.space", "sdk": "gradio", "snapshot_status": "running", "summary": "Workspace dashboard (Gradio 5.23), dashboard_3d.html, sage_avatar.js, NeuralSim.exe, tools/*_demo.py."},
    {"slug": "neural-sim", "aliases": [], "url": "https://ftrtemis-neural-sim.hf.space", "sdk": "static", "snapshot_status": "running", "summary": "Static dual-brain Neural Sim showcase."},
    {"slug": "file-galaxy", "aliases": [], "url": "https://ftrtemis-file-galaxy.hf.space", "sdk": "static", "snapshot_status": "running", "summary": "Standalone 3D File Galaxy viewer (1.7M-file showcase)."},
    {"slug": "semantic-galaxy", "aliases": [], "url": "https://ftrtemis-semantic-galaxy.hf.space", "sdk": "static", "snapshot_status": "running", "summary": "3D embedding visualizer powered by EmbeddingGemma-300M-ONNX (WASM)."},
    {"slug": "artemis-server", "aliases": [], "url": "https://ftrtemis-artemis-server.hf.space", "sdk": "static", "snapshot_status": "running", "summary": "Static UI for serving local files via a Cloudflare tunnel."},
    {"slug": "comms", "aliases": ["comms-platform"], "url": "https://ftrtemis-comms.hf.space", "sdk": "static", "snapshot_status": "running", "summary": "Comms Platform — encrypted real-time voice and text chat UI."},
    {"slug": "converter", "aliases": [], "url": "https://ftrtemis-converter.hf.space", "sdk": "static", "snapshot_status": "running", "summary": "Convert BAT/PS1/VBS/JS/PY scripts into Windows EXE files."},
    {"slug": "gateway", "aliases": ["gateway-router"], "url": "https://ftrtemis-gateway.hf.space", "sdk": "gradio", "snapshot_status": "runtime_error", "summary": "Gateway Router — dual-node WireGuard VPN config generator (Gradio 4.36.0; check runtime error logs)."},
    {"slug": "audio-orb", "aliases": [], "url": "https://ftrtemis-audio-orb.hf.space", "sdk": "docker", "snapshot_status": "sleeping", "summary": "Real-time mic transcription & 3D orb visualizer (contains .env.local in public listing — audit for keys)."},
    {"slug": "FPS", "aliases": ["fps"], "url": "https://ftrtemis-fps.hf.space", "sdk": "docker", "snapshot_status": "sleeping", "summary": "Neon-lit first-person shooter + archived sandbox ZIPs."},
    {"slug": "the-matrix-playground", "aliases": [], "url": "https://ftrtemis-the-matrix-playground.hf.space", "sdk": "static", "snapshot_status": "running", "summary": "Walkable 3D world generator with brunette.glb avatar asset."},
    {"slug": "the-matrix-walkable", "aliases": [], "url": "https://ftrtemis-the-matrix-walkable.hf.space", "sdk": "static", "snapshot_status": "running", "summary": "Minimal walkable static Matrix page."},
]

REPOS_CATALOG: dict[str, dict[str, Any]] = {
    "neural-sim": {
        "url": "https://github.com/flrtemis/neural-sim",
        "runtime": "Python 3.11 + FastAPI + NumPy (opt. PyTorch/PEFT) + offline Three.js r170",
        "branches": [
            _br("main", "b51dda7", "2026-09-26", "Original v1 Qwen3-8B / Izhikevich skeleton.", "python launch.py", 8765),
            _br("arena/6e522101-neural-sim", "7aedb3d", "2026-12-15", "Audio dream synchrony prototype + brain cloud + session export.", "audio_dream_lab.html", None, ahead=2, unique_files=["audio_dream_lab.html", "index.html"]),
            _br("arena/6295bd44-neural-sim", "10979d5", "2026-12-15", "Scaled brain clouds + hardened session restore validation.", "audio_dream_lab.html", None, ahead=3, unique_files=["session_validation.js", "tests/session_validation.test.cjs"]),
            _br("arena/694f85d5-neural-sim", "3b12fa9", "2026-12-16", "Neural-Sim v2 flagship: NumPy scratch Transformer (131K/517K/1.25M), residual dropout, val_loss, 10-bin ECE, LoRA prune, 1,090-neuron Izhikevich cortex, 7-tab Observatory, split /3d Command Center, File Galaxy v3 (WebGPU/WebGL2 up to 1.5M stars, loopback scandir NDJSON, Win32 COM folder picker), disk persistence, CORS/WS lockdown, standalone NeuralSim.exe (Release v2.0.0) with provenance attestation & headless Edge CI E2E.", "python launch.py / NeuralSim.exe", 7860, ahead=13, flagship=True, unique_files=["micro_transformer.py", "neuro_bridge.py", "persistence.py", "galaxy_local.py", "neural_sim.spec", "static/js/engine.js", "static/js/file_galaxy.js", "static/js/dashboard_3d.js", "static/css/dashboard_3d.css"]),
        ],
    },
    "gemma-avatar": {
        "url": "https://github.com/flrtemis/gemma-avatar",
        "runtime": "Bun (index.ts) + Three.js + Python S2S (nano_parakeet, Ollama, TTS)",
        "branches": [
            _br("main", "c4becc8", "2026-09-29", "Base 3D talking avatar repo.", "bash run-all-local.sh", 3000),
            _br("arena/0d21b051-gemma-avatar", "eeb9401", "2026-10-26", "Optional Coqui XTTS-v2 TTS engine for custom my-voice fine-tune.", "xtts_tts_handler.py", 8765, ahead=1, unique_files=["xtts_engine.py", "xtts_tts_handler.py", "check_xtts_voice.py", "TTS-XTTS.md"]),
            _br("arena/f832f055-gemma-avatar", "c9cc443", "2026-12-09", "Consented tab audio, silent Gesture Studio, honest engine body-state feedback.", "bash demo/start-shared-preview.sh", 3000, ahead=27),
            _br("arena/ad5ec374-gemma-avatar", "6ccb621", "2026-12-10", "Shared avatar controls, session recovery, pinned Bun bootstrap, presence controls.", "bash demo/start-shared-preview.sh", 3000, ahead=30),
            _br("arena/d8841874-gemma-avatar", "0fc4672", "2026-12-10", "Cryptographic IDs for HTTP tunnels.", "bash demo/start-shared-preview.sh", 3000, ahead=31, unique_files=["demo/tests/test-tunnel-identity.mjs"]),
            _br("arena/62ad5593-gemma-avatar", "c729d6c", "2026-12-10", "22% lossless avatar GLB shrink with sparse morph storage.", "python demo/optimize-avatar.py", 3000, ahead=31, unique_files=["AVATAR_ASSETS.md", "demo/optimize-avatar.py"]),
            _br("arena/4aaa8ffa-gemma-avatar", "7f90566", "2026-12-10", "Conversation history panel & evidence-based upload limits.", "bash demo/start-shared-preview.sh", 3000, ahead=31, unique_files=["src/transcript-history.js"]),
            _br("arena/1495817e-gemma-avatar", "7b7566d", "2026-12-10", "Strict typing fixes in server entrypoint index.ts.", "bun run index.ts", 3000, ahead=31),
            _br("arena/bf551fae-gemma-avatar", "63eaa32", "2026-12-10", "Single-flight guard preventing duplicate session startup requests.", "bash demo/start-shared-preview.sh", 3000, ahead=31, unique_files=["src/single-flight.js"]),
            _br("arena/ddb93a28-gemma-avatar", "60506e4", "2026-12-10", "Bounded S2S connection setup and readiness deadlines.", "bash demo/start-shared-preview.sh", 3000, ahead=31, unique_files=["demo/tests/test-client-connection-deadlines.mjs"]),
            _br("arena/264276cc-gemma-avatar", "ebf8d2b", "2026-12-10", "Integrated prior branch features + standalone Windows speak.py -> WSL voice bridge on :9876.", "bash voice-bridge/run-wsl.sh", 3000, ahead=40, unique_files=["voice-bridge/windows_server.py", "voice-bridge/wsl_launcher.py", "voice-bridge/run-wsl.sh"]),
            _br("arena/efce1c23-gemma-avatar", "fa1628d", "2026-12-14", "Newest integrated branch: pointer attention, upload guards, transcripts, XTTS, and voice-bridge (111 files; squashed +1/-10 vs 264276cc).", "bash demo/start-shared-preview.sh", 3000, ahead=31, flagship=True, unique_files=["src/attention.js", "src/upload-guards.js", "voice-bridge/windows_server.py"]),
        ],
    },
    "artemis": {
        "url": "https://github.com/flrtemis/artemis",
        "runtime": "Python + FastAPI + prebuilt UI",
        "branches": [
            _br("main", "b39062b", "2026-09-30", "Milestone 02 consolidated bundle + 7-repo analysis package.", "cd artemis && bash start.sh --port 8020", 8020),
            _br("arena/b4094b40-artemis", "0d8d997", "2026-10-19", "Hardened autonomous capability growth: capability contract, extension sandbox, generated tools, offline mode, Sage audio ownership, FORGE voice handoff.", "cd artemis && bash start.sh --port 8020 --offline", 8020, ahead=11, flagship=True, unique_files=["artemis/artemis_app/capability_contract.py", "artemis/artemis_app/extension_sandbox.py", "artemis/artemis_app/generated_tools.py", "artemis/contributions/forge/HANDOFF.md"]),
            _br("arena/9dfa62d6-artemis", "1d02c15", "2026-11-24", "Divergent 12-feature expansion (+17 files): web_search, benchmarks, sim memory, world_model, image/video_generation, nas, long_context, cost_analytics, model_registry, avatar, gemma_avatar.", "cd artemis && bash start.sh --port 8020", 8020, ahead=23, unique_files=["artemis/artemis_app/web_search/__init__.py", "artemis/artemis_app/world_model/__init__.py", "artemis/artemis_app/sim/__init__.py", "artemis/web/world-viewer.html"]),
        ],
    },
    "edge-chat-relay": {
        "url": "https://github.com/flrtemis/edge-chat-relay",
        "runtime": "C# / .NET WinForms + WebView2 (Windows .exe)",
        "branches": [
            _br("main", "4d79049", "2026-11-13", "Stub README only."),
            _br("arena/4c7333f7-edge-chat-relay", "d3ffa4b", "2026-11-14", "Edge Chat Relay v1.2: dual side-by-side WebView2 browser panels relaying chatbot turns through a human ConduitBox.", "EdgeChatRelay.exe", None, ahead=4, flagship=True, unique_files=["EdgeChatRelay/RelayEngine.cs", "EdgeChatRelay/ConduitBox.cs"]),
            _br("arena/63240f85-edge-chat-relay", "f99b675", "2026-12-10", "OpenDialogue: fixed transcript pane pairing local Ollama (/api/chat) directly with a WebView2 chat page.", "OpenDialogue.exe", None, ahead=5, flagship=True, unique_files=["OpenDialogue/OllamaClient.cs", "OpenDialogue/BrowserBridge.cs", "OpenDialogue/SiteProfileStore.cs"]),
        ],
    },
    "atrium": {
        "url": "https://github.com/flrtemis/atrium",
        "runtime": "Bun + Python S2S + Ollama vision (gemma4:26b)",
        "branches": [
            _br("main", "1d27ca4", "2026-10-05", "Empty tree (README deleted)."),
            _br("arena/01a1096b-atrium", "35a93e4", "2026-10-05", "gemma-avatar with real-time webcam vision ('eyes') for local Ollama models; camera lab at /lab.", "OLLAMA_MODEL=gemma4:26b ./run-all-local.sh", 3000, ahead=2, flagship=True, unique_files=["download_vision_assets.py", "index-lab.html", "HOW-TO-RUN-ATRIUM.txt"]),
        ],
    },
    "speech-to-speech": {
        "url": "https://github.com/flrtemis/speech-to-speech",
        "runtime": "Python CUDA (Silero VAD, Parakeet STT, Ollama LLM, Qwen3-TTS/GGUF)",
        "branches": [
            _br("main", "502763f", "2026-10-06", "Upstream backup (176 files).", "./start.sh", 8765),
            _br("arena/50fd7e85-speech-to-speech", "9aa12ba", "2026-10-07", "Offline-first fail-closed launcher, local VAD, GGUF TTS, local Qwen TTS HF-cache resolver, live Ollama model selector, latency fixes.", "./start.sh", 8765, ahead=12, flagship=True, unique_files=["src/speech_to_speech/utils/hf_cache.py", "scripts/ollama_model_list.py", "scripts/s2s_doctor.sh"]),
        ],
    },
    "phone": {
        "url": "https://github.com/flrtemis/phone",
        "runtime": "Linux (PJSIP/Asterisk, Python) + Kotlin Android app",
        "branches": [
            _br("main", "22afbaa", "2026-10-05", "Stub README only."),
            _br("arena/01a10cfa-phone", "9dfe38a", "2026-10-05", "Terminal-native SIP/TLS+SRTP voice, default-deny firewall, local Ollama voice agent on phone line, SMS daemon, Android companion app.", "bin/phone voice serve", 5061, ahead=4, flagship=True, unique_files=["bin/phone", "android/app/src/main/java/dev/phone/voice/MainActivity.kt", "docs/VOICE.md"]),
        ],
    },
    "3d-kalidoface": {
        "url": "https://github.com/flrtemis/3d-kalidoface",
        "runtime": "Python 3 static server + Kalidoface 3D assets",
        "branches": [
            _br("main", "28485c6", "2026-11-16", "Stub README only."),
            _br("arena/c6070cd1-3d-kalidoface", "d0263e1", "2026-11-16", "Offline Kalidoface 3D downloader & local runner (defaults to 8000 — override to 8030!).", "python3 offline/start.py --port 8030", 8030, ahead=2, flagship=True, unique_files=["offline/build_offline.py", "offline/start.py"]),
        ],
    },
    "eotr": {
        "url": "https://github.com/flrtemis/eotr",
        "runtime": "Archived Android & iOS project ZIPs",
        "branches": [
            _br("main", "196330c", "2026-11-17", "Stub README only."),
            _br("arena/13929559-eotr", "fe15de7", "2026-11-17", "Eyes On The Road ('Otter') Google Drive export (Android/iOS ZIPs + preview HTML).", "google_drive/eotr-preview.html", None, ahead=1, flagship=True, unique_files=["google_drive/EOTR_MASTER_HUB_v2.md", "google_drive/eotr-android-project.zip", "google_drive/eotr-ios-project.zip"]),
        ],
    },
    "YouTube": {
        "url": "https://github.com/flrtemis/YouTube",
        "runtime": "Static HTML/JS PWA + YouTube.bat",
        "branches": [
            _br("main", "e1653e4", "2026-12-07", "All My YouTube offline PWA dashboard (merged PR #1).", "index.html / YouTube.bat", None, flagship=True),
            _br("arena/0bf1036e-youtube", "50e37ad", "2026-12-07", "Fully merged into main (+0/-1).", "index.html", None, ahead=0, behind=1),
        ],
    },
    "agent": {
        "url": "https://github.com/flrtemis/agent",
        "runtime": "Python FastAPI + Ollama (gemma4:26b) + Piper TTS",
        "branches": [_br("main", "5aeaf0c", "2026-12-16", "Dynamic self-extending tool-calling agent with create_tool (writes tools/<name>.{py,json}), /api/chat, /api/tts, /api/debug/*, 10 bundled tools, genesis.py, read_aloud.py. Defaults to 8000 — override to 8010!", "uvicorn agent:app --port 8010", 8010, flagship=True)],
    },
    "Lumen": {
        "url": "https://github.com/flrtemis/Lumen",
        "runtime": "Native x64 Win32 C++ (MinGW-w64) + embedded WebView2Loader.dll",
        "branches": [_br("main", "050a683", "2026-12-09", "468,480 B ultra-light Windows browser (source lost); embeds 194,912 B WebView2Loader.dll in RCDATA/100/1033 + dark New Tab/error HTML.", "Lumen.exe", None, flagship=True)],
    },
    "llm-bridge": {
        "url": "https://github.com/flrtemis/llm-bridge",
        "runtime": "Python 3 stdlib + Three.js voxel scene (ZIP archives)",
        "branches": [_br("main", "6bdf8f2", "2026-11-28", "Common Ground: authoritative shared 3D voxel world (human browser polling + AI HTTP API) + recovery snapshot + eagler-llm-bridge.zip.", "python server.py", 8765, flagship=True)],
    },
    "Sage": {
        "url": "https://github.com/flrtemis/Sage",
        "runtime": "Python 3 stdlib (awake) + Ollama (gemma4:12b)",
        "branches": [_br("main", "701f917", "2026-09-29", "Persistent overnight continuity/memory daemon with /healthz and /api/{state,journal,memories,wants,letters,self,context,export,stream,say,wake}.", "./run.sh", 8770, flagship=True)],
    },
    "local_ollama_arena_agent": {
        "url": "https://github.com/flrtemis/local_ollama_arena_agent",
        "runtime": "Python + Ollama (gemma4:26b, multimodal)",
        "branches": [_br("main", "c95d307", "2026-09-29", "Arena-style local web UI & Python tool host wired to Ollama /api/chat.", "python run.py", 8765, flagship=True)],
    },
    "command-center": {
        "url": "https://github.com/flrtemis/command-center",
        "runtime": "Python + FastAPI + Three.js",
        "branches": [_br("main", "5226291", "2026-09-29", "Earlier 3D ARTEMIS Command Center backup (/may3 Pip-Boy fork); superseded for /3d + File Galaxy v3 by neural-sim@arena/694f85d5-neural-sim.", "python3 demo/demo_server.py", 8765)],
    },
    "shared-files": {
        "url": "https://github.com/flrtemis/shared-files",
        "runtime": "Static HTML / ZIP",
        "branches": [_br("main", "d06a8b8", "2026-11-27", "Visual showcases (minecraft-rtx-showcase-V2, ue5-showcase-V2) + eagler-llm-bridge.zip.", "Visual-Showcases/START-HERE.html")],
    },
    "exofs": {
        "url": "https://github.com/flrtemis/exofs",
        "runtime": "Static HTML / Markdown",
        "branches": [_br("main", "1f0feeb", "2026-10-27", "EXOFS ('Ghost Machine' / URL-backed disk) doctrine & architecture.", "index.html")],
    },
    "tv": {
        "url": "https://github.com/flrtemis/tv",
        "runtime": "Single-file HTML",
        "branches": [_br("main", "cb19040", "2026-10-27", "Standalone Perchance-based ARTEMIS HTML viewer (606 KB).", "index.html")],
    },
    "Common-Ground": {
        "url": "https://github.com/flrtemis/Common-Ground",
        "runtime": "Decompiled Android APK archive (Smali/DEX)",
        "branches": [_br("main", "3c7c87b", "2026-12-01", "Unpacked APK archive (com.vitotechnology.StarWalk2Free v2.22.0, 15,749 files).")],
    },
    "universe": {
        "url": "https://github.com/flrtemis/universe",
        "runtime": "Markdown / Text docs",
        "branches": [_br("main", "458915e", "2026-09-23", "Living avatar subjective experience blueprint v0.3.")],
    },
    "guardian": {
        "url": "https://github.com/flrtemis/guardian",
        "runtime": "Python + Windows .bat",
        "branches": [_br("main", "173848a", "2026-09-01", "Android background-data / dead-proxy traffic monitor & blocker scripts.", "android_data_guardian.py")],
    },
    "mobile-networking": {
        "url": "https://github.com/flrtemis/mobile-networking",
        "runtime": "Empty placeholder",
        "branches": [_br("main", "b2166d7", "2026-10-29", "Empty placeholder repo (emptyfile.txt).")],
    },
}

ECOSYSTEM_CATALOG: dict[str, Any] = {
    "name": "ARTEMIS (A Reality That Enhances My Integrated Services)",
    "snapshot_date": "2026-12-16",
    "github_owner": "flrtemis",
    "hf_owner": "ftrtemis",
    "repo_count": len(REPOS_CATALOG),
    "branch_count": sum(len(r["branches"]) for r in REPOS_CATALOG.values()),
    "hf_space_count": len(HF_SPACES),
    "banned_ports": sorted(BANNED_PORTS),
    "required_no_proxy": list(REQUIRED_NO_PROXY),
    "ports": PORT_MAP,
    "repos": REPOS_CATALOG,
    "hf_spaces": HF_SPACES,
}

# ---------------------------------------------------------------------------
# Runtime Discovery & Probing Helpers
# ---------------------------------------------------------------------------
_ollama_cache: dict[str, Any] = {"url": None, "models": [], "ts": 0.0}


async def discover_ollama(*, refresh: bool = False, timeout_s: float = 1.8) -> dict[str, Any]:
    now = time.monotonic()
    if not refresh and _ollama_cache["url"] and (now - _ollama_cache["ts"]) < 20.0:
        return {
            "status": "online",
            "url": _ollama_cache["url"],
            "models": _ollama_cache["models"],
            "cached": True,
        }
    candidates = resolve_ollama_candidates()
    errors: dict[str, str] = {}
    async with _local_client(timeout_s) as client:
        for base in candidates:
            try:
                resp = await client.get(f"{base}/api/tags")
                if resp.status_code == 200:
                    models = [m.get("name") for m in resp.json().get("models", []) if m.get("name")]
                    _ollama_cache.update({"url": base, "models": models, "ts": now})
                    return {"status": "online", "url": base, "models": models, "candidates": candidates}
                errors[base] = f"HTTP {resp.status_code}"
            except Exception as exc:
                errors[base] = type(exc).__name__
    _ollama_cache.update({"url": None, "models": [], "ts": now})
    return {
        "status": "standby",
        "url": None,
        "models": [],
        "candidates_tried": candidates,
        "errors": errors,
        "hint": "Start Ollama in WSL2 (e.g. `ollama serve`) or set OLLAMA_HOST=http://<wsl-ip>:11434.",
    }


async def _probe_json(url: str, timeout_s: float = 1.8) -> tuple[bool, int | None, Any]:
    async with _local_client(timeout_s) as client:
        try:
            r = await client.get(url)
            try:
                body = r.json()
            except Exception:
                body = r.text[:240]
            return (200 <= r.status_code < 400), r.status_code, body
        except Exception as exc:
            return False, None, type(exc).__name__


async def _probe_tcp(host: str, port: int, timeout_s: float = 1.0) -> bool:
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout_s)
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return True
    except Exception:
        return False


async def _probe_local_organs(timeout_s: float = 1.8) -> dict[str, Any]:
    ns_url = _resolve_local_url("ARTEMIS_NEURAL_SIM_URL", 7860)
    bridge_url = _resolve_local_url("ARTEMIS_LLM_BRIDGE_URL", 8765)
    avatar_url = _resolve_local_url("ARTEMIS_AVATAR_URL", 3000)
    sage_url = _resolve_local_url("ARTEMIS_SAGE_URL", 8770)
    artemis_url = _resolve_local_url("ARTEMIS_CORE_URL", 8020)
    dash_url = _resolve_local_url("ARTEMIS_DASHBOARD_URL", 9000)
    agent_url = _resolve_local_url("ARTEMIS_AGENT_URL", 8010)
    s2s_ui_url = _resolve_local_url("ARTEMIS_S2S_UI_URL", 8080)
    voice_url = _resolve_local_url("ARTEMIS_VOICE_BRIDGE_URL", 9876, prefer_windows_host=True)
    vp = urlparse(voice_url)

    checks = await asyncio.gather(
        _probe_json(f"{ns_url}/api/health", timeout_s),
        _probe_json(f"{bridge_url}/", timeout_s),
        _probe_json(f"{avatar_url}/api/config", timeout_s),
        _probe_json(f"{sage_url}/healthz", timeout_s),
        _probe_json(f"{artemis_url}/healthz", timeout_s),
        _probe_json(f"{dash_url}/api/status", timeout_s),
        _probe_json(f"{agent_url}/api/debug/status", timeout_s),
        _probe_json(f"{s2s_ui_url}/", timeout_s),
        _probe_tcp(vp.hostname or "127.0.0.1", vp.port or 9876, timeout_s),
    )

    def _entry(name: str, url: str, ok: bool, code: int | None, body: Any, note: str = "") -> dict[str, Any]:
        return {
            "name": name,
            "url": url,
            "status": "online" if ok else "standby",
            "http_status": code,
            "detail": body if ok else None,
            "note": note,
        }

    ns_ok, ns_code, ns_body = checks[0]
    br_ok, br_code, br_body = checks[1]
    br_guess = "standby"
    if br_ok:
        txt = str(br_body).lower()
        if "common ground" in txt or "voxel" in txt:
            br_guess = "llm-bridge (Common Ground)"
        elif "arena" in txt or "ollama" in txt:
            br_guess = "local_ollama_arena_agent"
        elif "artemis" in txt:
            br_guess = "command-center / legacy neural-sim"
        else:
            br_guess = "active listener on shared :8765 (likely speech-to-speech or llm-bridge)"

    return {
        "neural-sim": _entry("neural-sim", ns_url, ns_ok, ns_code, ns_body, "Observatory + /3d Command Center + File Galaxy v3"),
        "shared-8765": _entry("shared-8765 (llm-bridge / S2S)", bridge_url, br_ok, br_code, {"detected": br_guess} if br_ok else None, "Shared port across llm-bridge, S2S, gemma-avatar backend, local_ollama_arena_agent"),
        "gemma-avatar": _entry("gemma-avatar / atrium UI", avatar_url, *checks[2], "3D talking avatar Bun UI"),
        "sage-awake": _entry("Sage (awake)", sage_url, *checks[3], "Persistent overnight memory daemon"),
        "artemis-core": _entry("artemis-core", artemis_url, *checks[4], "Use --port 8020 (never 8000 — PdaNet)"),
        "artemis-dashboard": _entry("artemis-dashboard", dash_url, *checks[5], "Legacy dashboard_server.py"),
        "agent-host": _entry("agent (dynamic tools)", agent_url, *checks[6], "Use --port 8010 (never 8000 — PdaNet)"),
        "speech-to-speech-ui": _entry("speech-to-speech UI", s2s_ui_url, *checks[7], "Offline orb UI"),
        "forge-voice-bridge": {
            "name": "FORGE voice-bridge (speak.py)",
            "url": voice_url,
            "status": "online" if checks[8] else "standby",
            "note": "TCP check (POST /synthesize requires bearer token from bridge-token.txt).",
        },
    }


def _forge_paths() -> dict[str, Path]:
    use_wsl = is_wsl()
    voice_dir = Path(os.environ.get("ARTEMIS_VOICE_DIR") or os.environ.get("FORGE_VOICE_DIR") or (DEFAULT_VOICE_DIR_WSL if use_wsl else DEFAULT_VOICE_DIR_WIN))
    speak_py = Path(os.environ.get("ARTEMIS_SPEAK_PY") or os.environ.get("FORGE_SPEAK_PY") or (DEFAULT_SPEAK_PY_WSL if use_wsl else DEFAULT_SPEAK_PY_WIN))
    token_file = Path(os.environ.get("ARTEMIS_VOICE_TOKEN_FILE") or os.environ.get("MYVOICE_TOKEN_FILE") or (DEFAULT_TOKEN_FILE_WSL if use_wsl else DEFAULT_TOKEN_FILE_WIN))
    return {"voice_dir": voice_dir, "speak_py": speak_py, "token_file": token_file}


def _agent_tools_dir() -> Path | None:
    raw = (os.environ.get("ARTEMIS_AGENT_DIR") or "").strip()
    if raw:
        return Path(raw).expanduser().resolve() / "tools"
    for cand in (ROOT_DIR.parent / "agent", Path.home() / "agent"):
        if (cand / "agent.py").is_file():
            return cand / "tools"
    return None


async def _probe_single_space(client: httpx.AsyncClient, sp: dict[str, Any]) -> dict[str, Any]:
    t0 = time.monotonic()
    try:
        r = await client.get(sp["url"])
        ms = round((time.monotonic() - t0) * 1000)
        if 200 <= r.status_code < 400:
            state = "online"
        elif r.status_code in (404, 502, 503):
            state = "sleeping_or_error"
        else:
            state = "standby"
        return {
            "slug": sp["slug"],
            "url": sp["url"],
            "sdk": sp["sdk"],
            "status": state,
            "http_status": r.status_code,
            "latency_ms": ms,
            "snapshot_status": sp["snapshot_status"],
        }
    except Exception as exc:
        return {
            "slug": sp["slug"],
            "url": sp["url"],
            "sdk": sp["sdk"],
            "status": "offline",
            "http_status": None,
            "error": type(exc).__name__,
            "snapshot_status": sp["snapshot_status"],
        }


# ---------------------------------------------------------------------------
# MCP Server Definition
# ---------------------------------------------------------------------------
mcp = MCPServer(
    name="artemis-mcp",
    version=VERSION,
    instructions=(
        "ARTEMIS (A Reality That Enhances My Integrated Services) unified MCP control plane. "
        "Read artemis://agents or call search_capabilities / list_repo_branches to discover capabilities "
        "across all 23 GitHub repositories (47 branches, including arena/*) and 12 Hugging Face Spaces. "
        "Never bind port 8000 (PdaNet collision). Offline modules return status='standby' or 'offline'."
    ),
)


@mcp.resource("artemis://agents", mime_type="text/markdown")
def resource_agents_md() -> str:
    """Full unified multi-branch ecosystem blueprint (AGENTS.md)."""
    if AGENTS_MD_PATH.is_file():
        return AGENTS_MD_PATH.read_text(encoding="utf-8")
    return "AGENTS.md not found alongside mcp_server.py."


@mcp.resource("artemis://catalog", mime_type="application/json")
def resource_catalog() -> str:
    """Structured JSON catalog of all 23 repos, 47 branches, 12 HF Spaces, and port map."""
    return json.dumps(ECOSYSTEM_CATALOG, indent=2)


@mcp.resource("artemis://network-policy", mime_type="application/json")
def resource_network_policy() -> str:
    """Strict PdaNet, NO_PROXY, and dynamic WSL2 Ollama networking policy."""
    return json.dumps(
        {
            "banned_ports": sorted(BANNED_PORTS),
            "no_proxy": os.environ.get("NO_PROXY", ""),
            "http_proxy_configured": bool(os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy")),
            "https_proxy_configured": bool(os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")),
            "platform": sys.platform,
            "is_wsl": is_wsl(),
            "ollama_candidates": resolve_ollama_candidates(),
            "windows_host_from_wsl": detect_wsl_windows_host_ip(),
        },
        indent=2,
    )


@mcp.resource("artemis://status", mime_type="application/json")
async def resource_status() -> str:
    """Live ecosystem health snapshot (Ollama + local organs; HF Spaces skipped for speed)."""
    snap = await artemis_ecosystem_status(include_hf_spaces=False)
    return json.dumps(snap, indent=2)


@mcp.tool()
async def artemis_ecosystem_status(include_hf_spaces: bool = True, timeout_s: float = 2.5) -> dict[str, Any]:
    """Probe Ollama (WSL2 CUDA), all local PC/WSL2 organs, and optionally all 12 Hugging Face Spaces."""
    t_local = max(0.3, min(float(timeout_s), 10.0))
    t_remote = max(0.5, min(float(timeout_s) + 1.0, 15.0))
    ollama_task = discover_ollama(refresh=True, timeout_s=t_local)
    local_task = _probe_local_organs(timeout_s=t_local)
    if include_hf_spaces:
        ollama, local_organs, spaces = await asyncio.gather(
            ollama_task, local_task, probe_hf_spaces(timeout_s=t_remote)
        )
    else:
        ollama, local_organs = await asyncio.gather(ollama_task, local_task)
        spaces = {"skipped": True, "count": len(HF_SPACES)}
    return {
        "version": VERSION,
        "platform": platform.platform(),
        "is_wsl": is_wsl(),
        "no_proxy": os.environ.get("NO_PROXY", ""),
        "banned_ports": sorted(BANNED_PORTS),
        "ollama": ollama,
        "local_organs": local_organs,
        "hf_spaces": spaces,
    }


@mcp.tool()
async def ollama_status(refresh: bool = False) -> dict[str, Any]:
    """Dynamically resolve WSL2 CUDA Ollama (OLLAMA_HOST / `wsl hostname -I` / loopback) and list models."""
    return await discover_ollama(refresh=refresh)


@mcp.tool()
async def ollama_chat(
    prompt: str,
    model: str = "",
    system: str = "",
    temperature: float = 0.7,
    max_tokens: int = 1024,
) -> dict[str, Any]:
    """Send a chat completion request to the discovered local/WSL2 CUDA Ollama daemon."""
    info = await discover_ollama()
    if info["status"] != "online":
        return info
    chosen = (model or os.environ.get("OLLAMA_MODEL") or (info["models"][0] if info["models"] else "")).strip()
    if not chosen:
        return {"status": "standby", "error": "Ollama is online but has no installed models."}
    messages = []
    if system.strip():
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    payload = {
        "model": chosen,
        "messages": messages,
        "stream": False,
        "options": {"temperature": float(temperature), "num_predict": max(1, min(int(max_tokens), 8192))},
    }
    async with _local_client(120.0) as client:
        try:
            r = await client.post(f"{info['url']}/api/chat", json=payload)
            if r.status_code != 200:
                return {"status": "error", "http_status": r.status_code, "detail": r.text[:400]}
            data = r.json()
            return {"status": "ok", "url": info["url"], "model": chosen, "reply": (data.get("message") or {}).get("content", "")}
        except Exception as exc:
            return {"status": "standby", "error": f"{type(exc).__name__}: {exc}"}


@mcp.tool()
async def neural_sim_status() -> dict[str, Any]:
    """Check health and runtime status of Neural-Sim v2 (:7860)."""
    base = _resolve_local_url("ARTEMIS_NEURAL_SIM_URL", 7860)
    ok, code, health = await _probe_json(f"{base}/api/health")
    if not ok:
        return {"status": "standby", "url": base, "hint": "Launch NeuralSim.exe or `python launch.py` on port 7860."}
    _, _, status_body = await _probe_json(f"{base}/api/status")
    return {"status": "online", "url": base, "http_status": code, "health": health, "runtime": (status_body or {}).get("runtime") if isinstance(status_body, dict) else None}


@mcp.tool()
async def neural_sim_generate(prompt: str, max_tokens: int = 120, temperature: float = 0.8) -> dict[str, Any]:
    """Generate text through Neural-Sim v2 (:7860 POST /api/chat) and pulse its bio cortex."""
    base = _resolve_local_url("ARTEMIS_NEURAL_SIM_URL", 7860)
    async with _local_client(30.0) as client:
        try:
            r = await client.post(
                f"{base}/api/chat",
                json={"prompt": prompt[:4000], "max_tokens": max(1, min(int(max_tokens), 512)), "temperature": float(temperature)},
            )
            if r.status_code != 200:
                return {"status": "error", "http_status": r.status_code, "detail": r.text[:400]}
            return {"status": "ok", "url": base, "result": r.json()}
        except Exception as exc:
            return {"status": "standby", "url": base, "error": type(exc).__name__}


@mcp.tool()
async def llm_bridge_status() -> dict[str, Any]:
    """Probe shared port :8765 (llm-bridge Common Ground / speech-to-speech / local_ollama_arena_agent)."""
    organs = await _probe_local_organs()
    return organs["shared-8765"]


@mcp.tool()
async def avatar_status() -> dict[str, Any]:
    """Probe gemma-avatar / atrium 3D UI (:3000) config and conversation state."""
    base = _resolve_local_url("ARTEMIS_AVATAR_URL", 3000)
    ok, code, cfg = await _probe_json(f"{base}/api/config")
    if not ok:
        return {"status": "standby", "url": base, "hint": "Start gemma-avatar or atrium UI on port 3000."}
    _, _, convo = await _probe_json(f"{base}/api/convo-state")
    return {"status": "online", "url": base, "http_status": code, "config": cfg, "convo_state": convo}


@mcp.tool()
async def avatar_convo_action(action: str, payload_json: str = "{}") -> dict[str, Any]:
    """Send a conversation/gesture action to gemma-avatar (:3000 POST /api/convo-action)."""
    base = _resolve_local_url("ARTEMIS_AVATAR_URL", 3000)
    try:
        body = json.loads(payload_json or "{}")
        if not isinstance(body, dict):
            return {"status": "error", "error": "payload_json must decode to a JSON object."}
    except json.JSONDecodeError as exc:
        return {"status": "error", "error": f"Invalid payload_json: {exc}"}
    body.setdefault("action", action)
    async with _local_client(10.0) as client:
        try:
            r = await client.post(f"{base}/api/convo-action", json=body)
            return {"status": "ok" if r.status_code < 400 else "error", "http_status": r.status_code, "body": r.text[:1000]}
        except Exception as exc:
            return {"status": "standby", "url": base, "error": type(exc).__name__}


@mcp.tool()
async def sage_status() -> dict[str, Any]:
    """Probe Sage (awake daemon, :8770) health and continuity state."""
    base = _resolve_local_url("ARTEMIS_SAGE_URL", 8770)
    ok, code, hz = await _probe_json(f"{base}/healthz")
    if not ok:
        return {"status": "standby", "url": base, "hint": "Start Sage via `./run.sh` (AWAKE_PORT=8770)."}
    _, _, state = await _probe_json(f"{base}/api/state")
    return {"status": "online", "url": base, "http_status": code, "healthz": hz, "state": state}


@mcp.tool()
async def sage_say(text: str) -> dict[str, Any]:
    """Send an utterance/message to Sage (awake daemon, :8770 POST /api/say)."""
    base = _resolve_local_url("ARTEMIS_SAGE_URL", 8770)
    async with _local_client(30.0) as client:
        try:
            r = await client.post(f"{base}/api/say", json={"text": text[:4000]})
            return {"status": "ok" if r.status_code < 400 else "error", "http_status": r.status_code, "body": r.text[:2000]}
        except Exception as exc:
            return {"status": "standby", "url": base, "error": type(exc).__name__}


@mcp.tool()
async def forge_voice_status() -> dict[str, Any]:
    """Check FORGE speak.py & my-voice disk availability plus the Windows voice-bridge (:9876). Never returns the token."""
    paths = _forge_paths()
    voice_url = _resolve_local_url("ARTEMIS_VOICE_BRIDGE_URL", 9876, prefer_windows_host=True)
    vp = urlparse(voice_url)
    reachable = await _probe_tcp(vp.hostname or "127.0.0.1", vp.port or 9876, 1.0)
    return {
        "bridge_url": voice_url,
        "bridge_status": "online" if reachable else "standby",
        "voice_dir": str(paths["voice_dir"]),
        "voice_dir_exists": paths["voice_dir"].is_dir(),
        "speak_py": str(paths["speak_py"]),
        "speak_py_exists": paths["speak_py"].is_file(),
        "token_file": str(paths["token_file"]),
        "token_file_exists": paths["token_file"].is_file(),
        "hint": None if reachable else "Start gemma-avatar/voice-bridge/windows_server.py on Windows port 9876 (see artemis://agents).",
    }


@mcp.tool()
async def forge_speak(text: str, language: str = "en", output_path: str = "") -> dict[str, Any]:
    """Synthesize speech using the authenticated FORGE speak.py voice-bridge (:9876 POST /synthesize)."""
    clean = (text or "").strip()
    if not clean or len(clean) > MAX_SPEAK_CHARS:
        return {"status": "error", "error": f"text must be 1..{MAX_SPEAK_CHARS} characters."}
    paths = _forge_paths()
    if not paths["token_file"].is_file():
        return {"status": "standby", "error": f"Voice bridge token file not found at {paths['token_file']}."}
    token = paths["token_file"].read_text(encoding="utf-8", errors="ignore").strip()
    if len(token) < 32:
        return {"status": "error", "error": "Voice bridge token file must contain at least 32 characters."}
    voice_url = _resolve_local_url("ARTEMIS_VOICE_BRIDGE_URL", 9876, prefer_windows_host=True)
    async with _local_client(60.0) as client:
        try:
            r = await client.post(
                f"{voice_url}/synthesize",
                headers={"Authorization": f"Bearer {token}"},
                json={"text": clean, "language": (language or "en").strip()[:12]},
            )
            if r.status_code != 200:
                return {"status": "error", "http_status": r.status_code, "detail": r.text[:240]}
            wav_bytes = r.content
            if output_path.strip():
                dest = Path(output_path).expanduser().resolve()
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(wav_bytes)
                return {"status": "ok", "bytes": len(wav_bytes), "saved_to": str(dest)}
            return {
                "status": "ok",
                "bytes": len(wav_bytes),
                "mime_type": r.headers.get("content-type", "audio/wav"),
                "audio_wav_b64": base64.b64encode(wav_bytes).decode("ascii"),
            }
        except Exception as exc:
            return {"status": "standby", "bridge_url": voice_url, "error": type(exc).__name__}


@mcp.tool()
def agent_list_tools() -> dict[str, Any]:
    """List dynamically registered tools in flrtemis/agent's tools/ directory."""
    tdir = _agent_tools_dir()
    if tdir is None or not tdir.is_dir():
        return {"status": "standby", "tools": [], "hint": "Set ARTEMIS_AGENT_DIR to your local flrtemis/agent clone."}
    items = []
    for jf in sorted(tdir.glob("*.json")):
        try:
            meta = json.loads(jf.read_text(encoding="utf-8"))
        except Exception:
            meta = {"error": "invalid json"}
        items.append({"name": jf.stem, "has_py": jf.with_suffix(".py").is_file(), "schema": meta})
    return {"status": "online", "tools_dir": str(tdir), "count": len(items), "tools": items}


@mcp.tool()
def agent_create_tool(
    name: str,
    description: str,
    code: str,
    parameters_json: str = "{}",
    required_json: str = "[]",
) -> dict[str, Any]:
    """Create a dynamic Python tool in flrtemis/agent/tools/ (AST-validated; requires ARTEMIS_ALLOW_TOOL_WRITE=1)."""
    if not TOOL_NAME_RE.match(name or ""):
        return {"status": "error", "error": "Tool name must be lowercase snake_case (2..64 chars, starting with a letter)."}
    if len(code.encode("utf-8")) > MAX_TOOL_CODE_BYTES:
        return {"status": "error", "error": f"Tool code exceeds {MAX_TOOL_CODE_BYTES} bytes."}
    try:
        ast.parse(code, filename=f"{name}.py")
    except SyntaxError as exc:
        return {"status": "error", "error": f"Python syntax error on line {exc.lineno}: {exc.msg}"}
    try:
        props = json.loads(parameters_json or "{}")
        req = json.loads(required_json or "[]")
        if not isinstance(props, dict) or not isinstance(req, list):
            return {"status": "error", "error": "parameters_json must be an object and required_json must be a list."}
    except json.JSONDecodeError as exc:
        return {"status": "error", "error": f"Invalid schema JSON: {exc}"}

    if os.environ.get("ARTEMIS_ALLOW_TOOL_WRITE", "").strip() != "1":
        return {
            "status": "blocked",
            "validated": True,
            "error": "Dynamic tool file writes are disabled by default. Set ARTEMIS_ALLOW_TOOL_WRITE=1 and ARTEMIS_AGENT_DIR to enable.",
        }
    tdir = _agent_tools_dir()
    if tdir is None:
        return {"status": "standby", "error": "Set ARTEMIS_AGENT_DIR to your local flrtemis/agent clone."}
    tdir.mkdir(parents=True, exist_ok=True)
    py_path = (tdir / f"{name}.py").resolve()
    json_path = (tdir / f"{name}.json").resolve()
    if py_path.parent != tdir.resolve():
        return {"status": "error", "error": "Path traversal rejected."}
    schema = {
        "type": "function",
        "function": {
            "name": name,
            "description": description.strip(),
            "parameters": {"type": "object", "properties": props, "required": [str(x) for x in req]},
        },
    }
    py_path.write_text(code, encoding="utf-8")
    json_path.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
    return {"status": "created", "name": name, "py_path": str(py_path), "json_path": str(json_path)}


@mcp.tool()
async def probe_hf_spaces(timeout_s: float = 3.5) -> dict[str, Any]:
    """Probe all 12 Hugging Face Spaces (https://ftrtemis-*.hf.space) using standard proxy routing; degrades gracefully offline."""
    if os.environ.get("ARTEMIS_OFFLINE", "").strip() == "1":
        return {"status": "offline_mode", "online": 0, "total": len(HF_SPACES), "spaces": [{**s, "status": "offline"} for s in HF_SPACES]}
    t = max(0.5, min(float(timeout_s), 20.0))
    async with _remote_client(t) as client:
        results = await asyncio.gather(*(_probe_single_space(client, sp) for sp in HF_SPACES))
    online = sum(1 for r in results if r["status"] == "online")
    return {"online": online, "total": len(results), "spaces": results}


@mcp.tool()
def search_capabilities(query: str) -> dict[str, Any]:
    """Search across all 23 repos, 47 branches (including arena/*), 12 HF Spaces, and port map."""
    q = (query or "").strip().lower()
    if not q:
        return {"query": q, "repos": list(REPOS_CATALOG.keys()), "hf_spaces": [s["slug"] for s in HF_SPACES]}
    tokens = [t for t in q.split() if t]
    branch_hits = []
    for rname, rinfo in REPOS_CATALOG.items():
        for br in rinfo["branches"]:
            hay = f"{rname} {rinfo['runtime']} {br['name']} {br['summary']} {br['entrypoint']} {br['port']} {' '.join(br['unique_files'])}".lower()
            if all(t in hay for t in tokens):
                branch_hits.append({"repo": rname, "branch": br["name"], "sha": br["sha"], "port": br["port"], "entrypoint": br["entrypoint"], "flagship": br["flagship"], "summary": br["summary"]})
    space_hits = []
    for sp in HF_SPACES:
        hay = f"{sp['slug']} {' '.join(sp['aliases'])} {sp['url']} {sp['sdk']} {sp['summary']}".lower()
        if all(t in hay for t in tokens):
            space_hits.append(sp)
    port_hits = [p for p in PORT_MAP if all(t in f"{p['port']} {p['service']} {p['status']} {p['notes']}".lower() for t in tokens)]
    return {"query": query, "branches": branch_hits, "hf_spaces": space_hits, "ports": port_hits}


@mcp.tool()
def list_repo_branches(repo: str) -> dict[str, Any]:
    """Return every branch (including arena/*), head SHA, entrypoint, port, and capabilities for a flrtemis repo."""
    key = next((k for k in REPOS_CATALOG if k.lower() == (repo or "").strip().lower()), None)
    if not key:
        return {"status": "not_found", "available_repos": sorted(REPOS_CATALOG.keys())}
    return {"repo": key, **REPOS_CATALOG[key]}


@mcp.tool()
def get_port_map() -> dict[str, Any]:
    """Return the master ARTEMIS port allocation & collision table (including banned port 8000)."""
    return {"banned_ports": sorted(BANNED_PORTS), "ports": PORT_MAP}


# ---------------------------------------------------------------------------
# Hybrid HTTP/SSE ASGI App (mounts /sse, /messages/, /mcp, /health)
# ---------------------------------------------------------------------------
def build_hybrid_app(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> Starlette:
    validate_port(port)
    sec = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    sse = mcp.sse_app(sse_path="/sse", message_path="/messages/", transport_security=sec, host=host)
    shttp = mcp.streamable_http_app(streamable_http_path="/mcp", transport_security=sec, host=host)

    async def health(_: Request) -> JSONResponse:
        return JSONResponse(
            {
                "status": "ok",
                "name": "artemis-mcp",
                "version": VERSION,
                "port": port,
                "transports": {"sse": "/sse", "streamable_http": "/mcp"},
                "no_proxy": os.environ.get("NO_PROXY", ""),
                "repos": len(REPOS_CATALOG),
                "branches": ECOSYSTEM_CATALOG["branch_count"],
                "hf_spaces": len(HF_SPACES),
            }
        )

    @asynccontextmanager
    async def lifespan(app: Starlette):
        async with shttp.router.lifespan_context(shttp):
            yield

    routes = [Route("/health", health, methods=["GET"]), *sse.routes, *shttp.routes]
    app = Starlette(routes=routes, lifespan=lifespan)

    class _OriginGuardMiddleware:
        """Pure-ASGI Origin check (never buffers SSE streams)."""

        def __init__(self, inner):
            self.inner = inner

        async def __call__(self, scope, receive, send):
            if scope.get("type") in ("http", "websocket"):
                hdrs = {k.decode("latin1").lower(): v.decode("latin1") for k, v in scope.get("headers") or ()}
                origin = hdrs.get("origin", "").strip()
                if origin and not _is_origin_allowed(origin, hdrs.get("host", "")):
                    resp = JSONResponse({"detail": "Cross-origin request blocked by artemis-mcp."}, status_code=403)
                    await resp(scope, receive, send)
                    return
            await self.inner(scope, receive, send)

    app.add_middleware(_OriginGuardMiddleware)
    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ARTEMIS lightweight hybrid MCP server")
    parser.add_argument(
        "--transport",
        choices=("stdio", "hybrid", "sse", "streamable-http"),
        default="stdio",
        help="Transport mode (default: stdio on-demand; use 'hybrid' for /sse + /mcp + /health daemon).",
    )
    parser.add_argument("--daemon", action="store_true", help="Shortcut for --transport hybrid --host 0.0.0.0 --port 9090.")
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"Bind address for HTTP/SSE (default: {DEFAULT_HOST}).")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"TCP port for HTTP/SSE (default: {DEFAULT_PORT}; 8000 is forbidden).")
    parser.add_argument("--version", action="version", version=f"artemis-mcp {VERSION}")
    args = parser.parse_args(argv)

    transport = "hybrid" if args.daemon else args.transport
    if transport == "stdio":
        mcp.run(transport="stdio")
        return 0

    try:
        port = validate_port(args.port)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if transport == "hybrid":
        import uvicorn

        app = build_hybrid_app(host=args.host, port=port)
        uvicorn.run(app, host=args.host, port=port, log_level="warning", access_log=False)
        return 0

    sec = TransportSecuritySettings(enable_dns_rebinding_protection=False) if args.host == "0.0.0.0" else None
    mcp.run(transport=transport, host=args.host, port=port, transport_security=sec)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
