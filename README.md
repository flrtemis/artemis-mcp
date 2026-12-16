# ⩘Ꝛ𝘛𝕰𝘔𝘐Ⲋ™ MCP (`artemis-mcp`)

Lightweight, zero-clutter hybrid **Model Context Protocol (MCP)** server and unified multi-branch ecosystem blueprint (`AGENTS.md`) for **⩘Ꝛ𝘛𝕰𝘔𝘐Ⲋ™** (*A Reality That Enhances My Integrated Services*).

- **Only two dependencies:** `mcp[cli]>=2.0.0` and `httpx>=0.27.0` (+ Python 3.10+ stdlib).
- **Full all-branch blueprint (`AGENTS.md`):** Catalogs all **23** repositories and **47** branches under `flrtemis` (including every divergent `arena/*` branch — never merges them) plus all **12** Hugging Face Spaces under `ftrtemis`.
- **PdaNet & WSL2 proxy-safe:** Refuses to bind TCP port **`8000`** (PdaNet collision), enforces `NO_PROXY=127.0.0.1,localhost,172.16.0.0/12` (with `trust_env=False` for local/WSL2 calls), preserves system/PdaNet HTTPS proxy routing for `https://ftrtemis-*.hf.space`, and degrades gracefully when offline.
- **Dynamic WSL2 CUDA Ollama discovery:** Automatically checks `OLLAMA_HOST`, live `wsl hostname -I`, `127.0.0.1:11434`, and the WSL2 default gateway.

---

## Install

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Run Modes

### 1. `stdio` (Default — zero windows, zero idle RAM)
Your MCP client launches it on demand and closes it automatically when finished:
```bash
python mcp_server.py
```

Example MCP client config (Claude Desktop / Cursor / local MCP host):
```json
{
  "mcpServers": {
    "artemis": {
      "command": "/path/to/artemis-mcp/.venv/bin/python",
      "args": ["/path/to/artemis-mcp/mcp_server.py"],
      "env": {
        "NO_PROXY": "127.0.0.1,localhost,172.16.0.0/12"
      }
    }
  }
}
```

### 2. Silent Background Daemon (`0.0.0.0:9090` — SSE + Streamable HTTP)
```bash
python mcp_server.py --daemon
# equivalent to: python mcp_server.py --transport hybrid --host 0.0.0.0 --port 9090
```
Exposes:
- `GET  /sse` (+ `/messages/`) — MCP SSE transport
- `POST /mcp` — MCP Streamable HTTP transport
- `GET  /health` — JSON health check

**One-click silent autostart:**
- **WSL2 / Linux (systemd user service):**
  ```bash
  bash install_autostart.sh          # --status | --uninstall | --port 9091
  ```
- **Windows (hidden Task Scheduler / Startup via `pythonw.exe` + `wscript.exe //B`, zero console window):**
  ```bat
  install_autostart.bat
  install_autostart.bat /uninstall
  ```

---

## Resources & Tools

**Resources:** `artemis://agents` (`AGENTS.md`), `artemis://catalog` (JSON), `artemis://network-policy`, `artemis://status`.

**Tools:** `artemis_ecosystem_status`, `ollama_status`, `ollama_chat`, `neural_sim_status`, `neural_sim_generate`, `llm_bridge_status`, `avatar_status`, `avatar_convo_action`, `sage_status`, `sage_say`, `forge_voice_status`, `forge_speak`, `agent_list_tools`, `agent_create_tool`, `probe_hf_spaces`, `search_capabilities`, `list_repo_branches`, `get_port_map`.

## Optional Environment Variables

| Variable | Default | Purpose |
|---|---|---|
| `OLLAMA_HOST` | auto-discovered | Override Ollama URL (otherwise probes `wsl hostname -I` & `127.0.0.1:11434`) |
| `OLLAMA_MODEL` | first installed | Default model for `ollama_chat` |
| `ARTEMIS_OFFLINE` | `0` | Set to `1` to skip remote Hugging Face Space probes |
| `ARTEMIS_NEURAL_SIM_URL` | `http://127.0.0.1:7860` | Neural-Sim v2 base URL |
| `ARTEMIS_VOICE_DIR` | `C:\Users\l3ung\forge\voices\my-voice` *(or `/mnt/c/...` in WSL2)* | FORGE XTTS-v2 voice folder |
| `ARTEMIS_SPEAK_PY` | `C:\Users\l3ung\Desktop\forge\use-my-voice\speak.py` *(or `/mnt/c/...`)* | FORGE `speak.py` path |
| `ARTEMIS_VOICE_TOKEN_FILE` | `...\forge\voices\bridge-token.txt` | Bearer token file for Windows `voice-bridge` (`:9876`) |
| `ARTEMIS_AGENT_DIR` | auto-detected sibling `agent/` | Path to `flrtemis/agent` clone for dynamic tools |
| `ARTEMIS_ALLOW_TOOL_WRITE` | `0` | Must be `1` for `agent_create_tool` to write files to `tools/` |
