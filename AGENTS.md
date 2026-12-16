# ⩘Ꝛ𝘛𝕰𝘔𝘐Ⲋ™ — Unified Multi-Branch Ecosystem Blueprint (`AGENTS.md`)

> **⩘Ꝛ𝘛𝕰𝘔𝘐Ⲋ™** — *A Reality That Enhances My Integrated Services*
> **Snapshot Date:** 2026-12-16 (UTC)
> **GitHub Owner:** `https://github.com/flrtemis` (**23** public repositories, **47** branches total — 23 `main` + 24 `arena/*`)
> **Hugging Face Profile:** `https://huggingface.co/ftrtemis` (**12** public Spaces)
> **MCP Control Plane:** `https://github.com/flrtemis/artemis-mcp` (`mcp_server.py`, stdio or silent daemon on `0.0.0.0:9090`)

This document is the single source of truth for any AI agent or local Ollama model discovering, understanding, and operating the ARTEMIS ecosystem across Windows 11, WSL2 (CUDA), local voice/avatar organs, and Hugging Face Spaces.

---

## 1. Critical All-Branch Discovery Rule

1. **Never assume `main` (or even one newest `arena/*` branch) holds everything.** Several repositories keep only a stub `README.md` (or empty tree) on `main`, while the full implementation lives exclusively on an `arena/*` branch (`edge-chat-relay`, `eotr`, `3d-kalidoface`, `phone`, `atrium`). Others split distinct architectures across sibling `arena/*` branches (`artemis`, `gemma-avatar`, `edge-chat-relay`).
2. **Never blindly merge `arena/*` branches together.** Inspect and run the specific branch (or selectively extract a directory via `git archive`) so divergent feature lines never conflict.
3. **Never write changes to a branch you weren't assigned.** Treat this catalog as read-only discovery metadata.

---

## 2. Strict Networking, Ollama & PdaNet Safety Rules

| Rule | Exact Setting / Behavior | Why |
|---|---|---|
| **Banned Port** | **NEVER bind TCP/UDP port `8000`** | Collides with **PdaNet** USB/Wi-Fi tether proxy (`127.0.0.1:8000` / `192.168.49.1:8000`). `mcp_server.py` refuses port `8000` at startup. |
| **Local Proxy Bypass** | `NO_PROXY=127.0.0.1,localhost,172.16.0.0/12` *(also set lowercase `no_proxy`)* | Prevents local loopback & WSL2 NAT traffic from leaking through PdaNet or a system HTTP proxy. |
| **Remote HTTPS Routing** | Keep `HTTP_PROXY` / `HTTPS_PROXY` active (`trust_env=True`) for `https://ftrtemis-*.hf.space` and remote hosts | Allows reaching Hugging Face Spaces and GitHub over PdaNet tethering when online. |
| **Offline-First Degradation** | Every local organ & HF Space probe uses a short timeout and reports `standby` / `offline` / `sleeping` on failure | Internet/tethering disconnects or stopped services must never crash the MCP server or block local Ollama inference. |
| **Dynamic WSL2 CUDA Ollama** | Resolution order: `OLLAMA_HOST` env → live `wsl hostname -I` (`http://<wsl-ip>:11434`) → `http://127.0.0.1:11434` → WSL default gateway (`ip route` on Linux/WSL) | Reaches the CUDA-accelerated WSL2 Ollama daemon automatically even after WSL2 NAT IP changes on reboot. |
| **Windows Host from WSL2** | `http://$(ip route show default \| awk '{print $3; exit}'):<port>` (NAT) or `http://127.0.0.1:<port>` (mirrored networking) | Used by WSL2 services reaching Windows-side `FORGE` voice bridge (`:9876`) or Windows apps. |
| **Voice Bridge Auth** | Bearer token read from `C:\Users\l3ung\forge\voices\bridge-token.txt` (`/mnt/c/Users/l3ung/forge/voices/bridge-token.txt` in WSL2), override via `ARTEMIS_VOICE_TOKEN_FILE` / `MYVOICE_TOKEN_FILE` | Never print, log, or commit the token. Restrict Windows Firewall TCP `9876` to the WSL virtual subnet. |

---

## 3. Master Port Allocation & Collision Map

| Port | Service / Repo | Status / Notes |
|---|---|---|
| **`8000`** | **BANNED — PdaNet Proxy** | **COLLISION WARNING:** Three repos default to `8000` — override them as shown below (`8010`, `8020`, `8030`). |
| `3000` | `gemma-avatar` / `atrium` Bun UI | Shared by both avatar frontends; run one at a time. Bridges `/rt` → `ws://127.0.0.1:8765/v1/realtime`. |
| `5061` | `phone` (`arena/01a10cfa-phone`) | PJSIP SIP over TLS + mandatory SRTP (voice terminal). |
| `7860` | `neural-sim` v2 (`arena/694f85d5-neural-sim`) | Primary Observatory, `/3d` ARTEMIS Command Center + File Galaxy v3, `/audio-dream-lab`. |
| `8010` | `agent` (`agent.py`) *(recommended override)* | Defaults to `8000` in `agent.py` — launch with `uvicorn agent:app --host 127.0.0.1 --port 8010`. |
| `8020` | `artemis` (`artemis/run.py`) *(recommended override)* | Defaults to `8000` in `run.py` — launch with `bash start.sh --port 8020` (add `--offline` when offline). |
| `8030` | `3d-kalidoface` (`offline/start.py`) *(recommended override)* | Defaults to `8000` in `offline/start.py` — launch with `python3 offline/start.py --port 8030`. |
| `8080` | `speech-to-speech` Orb UI (`S2S_UI_PORT`) | `arena/50fd7e85-speech-to-speech` `start-ui.sh` / `start.sh`. |
| **`8765`** | **Shared AI/World Port (4 apps)** | `llm-bridge` (Common Ground), `speech-to-speech` WS (`S2S_WS_PORT`), `gemma-avatar` S2S backend, `local_ollama_arena_agent`, and legacy `command-center` / `neural-sim@main`. **Run one at a time** or override ports. |
| `8770` | `Sage` (`awake` daemon, `AWAKE_PORT`) | Continuous overnight memory/heartbeat daemon (`http://127.0.0.1:8770`). |
| `9000` | `artemis-command-center` (`dashboard_server.py`) | Legacy local desktop dashboard server (when run outside HF Spaces). |
| `9090` | **`artemis-mcp` daemon** | Silent background MCP server (`0.0.0.0:9090`, SSE `/sse` + Streamable HTTP `/mcp` + `/health`). |
| `9876` | **FORGE Voice Bridge** (`voice-bridge/windows_server.py`) | Windows host HTTP bridge (`POST /synthesize`) serving `speak.py` + `C:\Users\l3ung\forge\voices\my-voice` (XTTS-v2) with bearer auth. |
| `11434` | **Ollama (WSL2 CUDA)** | Dynamically discovered via `OLLAMA_HOST` or `wsl hostname -I`. |

---

## 4. GitHub Repositories — Complete All-Branch Index (`flrtemis`)

### 4.1 Multi-Branch Repositories (10 repos — 34 branches)

#### 1. `neural-sim` — Coupled Bio-Digital Mind Observatory & 3D Command Center
- **URL:** `https://github.com/flrtemis/neural-sim` · **Runtime:** Python 3.11 + FastAPI + NumPy (optional PyTorch/PEFT) + offline Three.js r170
- **Entrypoint / Port:** `python launch.py` (or standalone `NeuralSim.exe` from Release `v2.0.0`) · **`:7860`** (v2) / **`:8765`** (legacy `main`)

| Branch | Head SHA | Date | vs `main` | What It Pushed to the Limit / Unique Capabilities |
|---|---|---|---|---|
| `main` | `b51dda7` | 2026-09-26 | default | Original v1 Qwen3-8B / Izhikevich dashboard skeleton (`dashboard_server.py`, `prepare_model.py`, 14 files). |
| `arena/6e522101-neural-sim` | `7aedb3d` | 2026-12-15 | +2 / -0 | Audio dream synchrony prototype + brain cloud + session export (`audio_dream_lab.html`, `index.html`). |
| `arena/6295bd44-neural-sim` | `10979d5` | 2026-12-15 | +3 / -0 | Scaled brain clouds + hardened session restore (`session_validation.js`, `tests/session_validation.test.cjs`). |
| **`arena/694f85d5-neural-sim`** *(flagship)* | `3b12fa9` | 2026-12-16 | +13 / -0 | **Neural-Sim v2:** Pure-NumPy scratch causal Transformer (`nano` 131K / `micro` 517K / `mini` 1.25M params) with real residual dropout, held-out `val_loss`, 10-bin ECE, LoRA pruning + 1,090-neuron Izhikevich spiking cortex + `neuro_bridge.py` + 7-tab Observatory (`/`) + split offline 3D ARTEMIS Command Center (`/3d`, `dashboard_3d.{html,css,js}`) + **File Galaxy v3** (`engine.js` hybrid WebGPU/WebGL2 up to 1.5M stars, loopback `os.scandir` NDJSON streaming in `galaxy_local.py`, Win32 COM `IFileOpenDialog`) + atomic disk persistence (`persistence.py`, `~/.neural-sim`) + locked-down CORS/Origin/WS middleware + single-instance/port-scan + graceful `/api/shutdown` + standalone **`NeuralSim.exe`** (`neural_sim.spec`, custom `.ico`, PE version info, GitHub build-provenance attestation, headless Edge CI E2E). |

#### 2. `gemma-avatar` — 3D Talking Avatar & Realtime Speech-to-Speech
- **URL:** `https://github.com/flrtemis/gemma-avatar` · **Runtime:** Bun (`index.ts`) + Three.js + Python S2S (`nano_parakeet` STT, Ollama LLM, TTS)
- **Entrypoint / Port:** `bash run-all-local.sh` / `bash demo/start-shared-preview.sh` / `bash voice-bridge/run-wsl.sh` · UI **`:3000`** (`/api/config`, `/api/convo-state`, `/api/convo-action`, `/api/session`, `/rt`), S2S **`:8765`**, FORGE Windows voice bridge **`:9876`**

| Branch | Head SHA | Date | vs `main` | What It Pushed to the Limit / Unique Capabilities |
|---|---|---|---|---|
| `main` | `c4becc8` | 2026-09-29 | default | Base Gemma Avatar repo (34 files, `run-all-local.sh`, `local_s2s_launcher.py`, `index.ts`). |
| `arena/0d21b051-gemma-avatar` | `eeb9401` | 2026-10-26 | +1 / -0 | Added optional Coqui **XTTS-v2** TTS engine (`xtts_engine.py`, `xtts_tts_handler.py`, `check_xtts_voice.py`, `TTS-XTTS.md` for `C:\Users\l3ung\forge\voices\my-voice`). |
| `arena/f832f055-gemma-avatar` | `c9cc443` | 2026-12-09 | +27 / -0 | Consented in-Arena tab audio, silent Gesture Studio (nod/shake/palms-together/wrist wave/bow/two-beat), honest engine body-state feedback. |
| `arena/ad5ec374-gemma-avatar` | `6ccb621` | 2026-12-10 | +30 / -0 | Shared avatar controls, session recovery, pinned Bun bootstrap (`demo/ensure-bun.sh`), avatar presence controls in Gesture Studio. *(Common base of the 7 sibling branches below.)* |
| `arena/d8841874-gemma-avatar` | `0fc4672` | 2026-12-10 | +31 / -0 | Cryptographic IDs for HTTP tunnels (`demo/tests/test-tunnel-identity.mjs`). |
| `arena/62ad5593-gemma-avatar` | `c729d6c` | 2026-12-10 | +31 / -0 | 22% lossless avatar `.glb` shrink with sparse morph storage (`demo/optimize-avatar.py`, `AVATAR_ASSETS.md`). |
| `arena/4aaa8ffa-gemma-avatar` | `7f90566` | 2026-12-10 | +31 / -0 | Conversation history panel + evidence-based upload limits (`src/transcript-history.js`). |
| `arena/1495817e-gemma-avatar` | `7b7566d` | 2026-12-10 | +31 / -0 | Strict typing fixes in server entrypoint (`index.ts`). |
| `arena/bf551fae-gemma-avatar` | `63eaa32` | 2026-12-10 | +31 / -0 | Single-flight guard preventing duplicate session startup requests (`src/single-flight.js`). |
| `arena/ddb93a28-gemma-avatar` | `60506e4` | 2026-12-10 | +31 / -0 | Bounded S2S connection setup and readiness deadlines (`test-client-connection-deadlines.mjs`). |
| `arena/264276cc-gemma-avatar` | `ebf8d2b` | 2026-12-10 | +40 / -0 | Integrated prior branch features + **standalone Windows `speak.py` → WSL avatar voice bridge** (`voice-bridge/windows_server.py` on `:9876`, `voice-bridge/wsl_launcher.py`, `voice-bridge/run-wsl.sh`). |
| **`arena/efce1c23-gemma-avatar`** *(newest)* | `fa1628d` | 2026-12-14 | +31 / -0 *(+1/-10 vs `264276cc`)* | Integrated avatar pointer attention (`src/attention.js`, `ATTENTION.md`), uploads (`src/upload-guards.js`), transcripts, XTTS, and `voice-bridge/` plus log-redaction & server-side upload guard tests (111 files). *(Verify diff against `264276cc` before dropping `264276cc` since `efce1c23` is a single squashed integration commit.)* |

#### 3. `artemis` — Unified Local ARTEMIS Application Milestone
- **URL:** `https://github.com/flrtemis/artemis` · **Runtime:** Python + FastAPI + prebuilt frontend (`artemis/web/`) + optional speech/training deps
- **Entrypoint / Port:** `cd artemis && bash start.sh --port 8020` *(add `--offline` / `--no-install`)* · Defaults to **`8000` (PdaNet collision — override to `:8020`!)** · Routes: `/healthz`, `/api/auth`, `/api/state`, `/api/chat`, `/api/tools/propose`, `/api/approvals/{id}`, `/api/files*`, `/api/continuity`, `/api/events`.

| Branch | Head SHA | Date | vs `main` | What It Pushed to the Limit / Unique Capabilities |
|---|---|---|---|---|
| `main` | `b39062b` | 2026-09-30 | default | Milestone 02 consolidated bundle (`artemis/` app + `analysis/` 7-repo audit ledger & architecture). |
| **`arena/b4094b40-artemis`** *(hardened core)* | `0d8d997` | 2026-10-19 | +11 / -0 | Autonomous capability growth & safety: `capability_contract.py`, `extension_sandbox.py`, `extension_worker.py`, `generated_tools.py`, `offline.py`, canonical Sage audio ownership (`auto-tts.js`), and guarded **FORGE voice-training verification handoff** (`artemis/contributions/forge/`). |
| **`arena/9dfa62d6-artemis`** *(feature expansion)* | `1d02c15` | 2026-11-24 | +23 / -0 | Divergent branch merging 12 feature modules (+17 files, ~2,900 lines): `web_search`, `benchmarks` (Terminal/Cursor/Swiss/Graph Walks), `sim` (self-improvement memory), `world_model` + `world-viewer.html`, `media/{image,video}_generation.py`, `nas`, `long_context`, `cost_analytics`, `model_registry`, `avatar`, `gemma_avatar`. *(Not merged with `b4094b40`; inspect individually before production use.)* |

#### 4. `edge-chat-relay` — Dual-Pane WebView2 Browser ↔ Ollama Relay (Windows)
- **URL:** `https://github.com/flrtemis/edge-chat-relay` · **Runtime:** C# / .NET WinForms + Microsoft Edge WebView2 (Windows `.exe`)
- **Entrypoint / Port:** Compiled desktop `.exe` (no listening server port; talks to Ollama `/api/chat` on `:11434`).

| Branch | Head SHA | Date | vs `main` | What It Pushed to the Limit / Unique Capabilities |
|---|---|---|---|---|
| `main` | `4d79049` | 2026-11-13 | default | Stub `README.md` only. |
| **`arena/4c7333f7-edge-chat-relay`** | `d3ffa4b` | 2026-11-14 | +4 / -0 | **Edge Chat Relay v1.2:** Single Windows `.exe` with **two WebView2 browser panels side-by-side** letting two web chatbots converse via a human-operated `ConduitBox` (`RelayEngine.cs`, `CaptureScript.cs`, CI/release workflows). |
| **`arena/63240f85-edge-chat-relay`** | `f99b675` | 2026-12-10 | +5 / -0 | **OpenDialogue prototype:** Fixed app-owned conversation transcript beside a WebView2 chat page, pairing a **local Ollama model** (using configured `OLLAMA_HOST`) directly with any browser chat page (`OpenDialogue/`, `SiteProfileStore.cs`, `BrowserBridge.cs`). |

#### 5. `atrium` — `gemma-avatar` with Real-Time Camera Vision ("Eyes")
- **URL:** `https://github.com/flrtemis/atrium` · **Runtime:** Bun + Python S2S + Ollama vision (default `gemma4:26b`)
- **Entrypoint / Port:** `OLLAMA_MODEL=gemma4:26b ./run-all-local.sh` · UI **`:3000`** (camera test at `/lab`), optional `python3 download_vision_assets.py`.

| Branch | Head SHA | Date | vs `main` | What It Pushed to the Limit / Unique Capabilities |
|---|---|---|---|---|
| `main` | `1d27ca4` | 2026-10-05 | default | Empty tree (`README.md` deleted). |
| **`arena/01a1096b-atrium`** | `35a93e4` | 2026-10-05 | +2 / -0 | Full `gemma-avatar` + real-time webcam vision for local Ollama models (`download_vision_assets.py`, `index-lab.html`, `HOW-TO-RUN-ATRIUM.txt`). |

#### 6. `speech-to-speech` — Offline-First Local Realtime Voice Pipeline
- **URL:** `https://github.com/flrtemis/speech-to-speech` · **Runtime:** Python CUDA (Silero VAD + `nvidia/parakeet-tdt-0.6b-v3` STT + Ollama LLM + `Qwen3-TTS-12Hz-1.7B` / GGUF TTS)
- **Entrypoint / Port:** `./start.sh` (or `./start-server.sh` + `./start-ui.sh`) · WS **`S2S_WS_PORT=8765`**, Orb UI **`S2S_UI_PORT=8080`**.

| Branch | Head SHA | Date | vs `main` | What It Pushed to the Limit / Unique Capabilities |
|---|---|---|---|---|
| `main` | `502763f` | 2026-10-06 | default | Upstream backup (176 files). |
| **`arena/50fd7e85-speech-to-speech`** | `9aa12ba` | 2026-10-07 | +12 / -0 | Fully offline-first fail-closed launcher, local VAD checkpoint, GGUF TTS backend, local Qwen TTS HF-cache snapshot resolver (`hf_cache.py`), live Ollama model selector (`ollama_model_list.py`), cold-load timeout & latency fixes, `s2s_doctor.sh`. |

#### 7. `phone` — Terminal-Native SIP/TLS + Ollama Voice & SMS Stack + Android App
- **URL:** `https://github.com/flrtemis/phone` · **Runtime:** Linux (`bin/phone`, PJSIP/Asterisk, Python) + Kotlin Android app (`android/`)
- **Entrypoint / Port:** `Makefile` / `bin/phone` (`phone voice serve`: Whisper → Ollama → Piper) · SIP/TLS + mandatory SRTP **`:5061`**.

| Branch | Head SHA | Date | vs `main` | What It Pushed to the Limit / Unique Capabilities |
|---|---|---|---|---|
| `main` | `22afbaa` | 2026-10-05 | default | Stub `README.md` only. |
| **`arena/01a10cfa-phone`** | `9dfe38a` | 2026-10-05 | +4 / -0 | Default-deny firewall, PJSIP SIP/TLS+SRTP wrapper, local Ollama voice agent on a phone line (callback restricted to owner only), dependency-free SMS daemon, Kotlin Android companion app (`dev.phone.voice`), docs (`VOICE.md`, `HARDENING.md`, `REMOTE.md`). |

#### 8. `3d-kalidoface` — Offline 3D VRM/Face-Tracking Runner
- **URL:** `https://github.com/flrtemis/3d-kalidoface` · **Runtime:** Python 3 static server + downloaded Kalidoface 3D assets (~300 MB once)
- **Entrypoint / Port:** `python3 offline/start.py --port 8030` · Defaults to **`8000` (PdaNet collision — override to `:8030`!)**.

| Branch | Head SHA | Date | vs `main` | What It Pushed to the Limit / Unique Capabilities |
|---|---|---|---|---|
| `main` | `28485c6` | 2026-11-16 | default | Stub `README.md` only. |
| **`arena/c6070cd1-3d-kalidoface`** | `d0263e1` | 2026-11-16 | +2 / -0 | Complete offline builder & runner (`offline/build_offline.py`, `offline/start.py`, `offline/start.command`). |

#### 9. `eotr` — Eyes On The Road ("Otter") Mobile Project Archive
- **URL:** `https://github.com/flrtemis/eotr` · **Runtime:** Archived Android & iOS project ZIPs + preview HTML (no local server port).

| Branch | Head SHA | Date | vs `main` | What It Pushed to the Limit / Unique Capabilities |
|---|---|---|---|---|
| `main` | `196330c` | 2026-11-17 | default | Stub `README.md` only. |
| **`arena/13929559-eotr`** | `fe15de7` | 2026-11-17 | +1 / -0 | Google Drive export (`google_drive/EOTR_MASTER_HUB_v2.md`, `eotr-android-project.zip`, `eotr-ios-project.zip`, `eotr-preview.html`). |

#### 10. `YouTube` — All My YouTube (Offline Static PWA)
- **URL:** `https://github.com/flrtemis/YouTube` · **Runtime:** Static HTML/JS PWA (`index.html`, `sw.js`, `manifest.webmanifest`) + portable `YouTube.bat` (no server required).

| Branch | Head SHA | Date | vs `main` | What It Pushed to the Limit / Unique Capabilities |
|---|---|---|---|---|
| **`main`** | `e1653e4` | 2026-12-07 | default | Merged PR #1 from `arena/0bf1036e-youtube` (offline dashboard for watch history, liked videos, playlists, subscriptions, built-in player). |
| `arena/0bf1036e-youtube` | `50e37ad` | 2026-12-07 | +0 / -1 | Fully merged into `main`. |

---

### 4.2 Single-Branch Repositories (`main` only — 13 repos)

| Repo | Head / Date | Runtime | Entrypoint & Port | Purpose & Key Files |
|---|---|---|---|---|
| **`agent`** | `5aeaf0c` · 2026-12-16 | Python FastAPI + Ollama (`gemma4:26b`) + Piper TTS (`en_US-amy-medium.onnx`) | `uvicorn agent:app --port 8010` *(default **`8000` collides with PdaNet!**)* | Dynamic self-extending tool-calling agent with **`create_tool`** (writes `tools/<name>.{py,json}`), `/api/chat`, `/api/tts`, `/api/debug/{log,logs,status,clear}`, plus `genesis.py` (self-reading AST-validated script experiment) and `read_aloud.py` (Piper + Ollama CLI voice loop). Ships 10 bundled tools (`calculator`, `current_time`, `directory_manager`, `file_manager`, `gmail_email_generator`, `list_tools`, `password_generator`, `python_interpreter`, `simple_web_fetcher`, `web_scraper`). |
| **`Lumen`** | `050a683` · 2026-12-09 | Native x64 Win32 C++ (MinGW-w64) + WebView2 | `Lumen.exe` (468,480 B; no port) | Ultra-light standalone Windows browser (source lost). Embeds `194,912` B `WebView2Loader.dll` in PE `RCDATA/100/1033`, 10 PNG icons, and dark New Tab (DuckDuckGo search + 8 tiles) & offline error HTML; stores profile in `LumenBrowserData` and reuses Windows' preinstalled Edge WebView2 Runtime. |
| **`llm-bridge`** | `6bdf8f2` · 2026-11-28 | Python 3 stdlib + Three.js voxel scene (archived ZIPs) | Extract `Common-Ground-Shared-World.zip` → `python server.py` · **`:8765`** | **Common Ground:** Authoritative shared 3D voxel world where human (browser polling ~1 Hz) and AI (HTTP API) edit blocks/markers/messages together (includes recovery helper & `eagler-llm-bridge.zip`). |
| **`Sage`** | `701f917` · 2026-09-29 | Python 3 stdlib (`python3 -m awake`) + Ollama (`gemma4:12b`) | `./run.sh` or `awake.service` · **`:8770`** (`AWAKE_PORT`) | Persistent overnight continuity/memory daemon (`AWAKE_HEARTBEAT_S=600`). Routes: `/healthz`, `/api/{state,journal,memories,wants,letters,self,context,export,stream,say,wake}`. |
| **`local_ollama_arena_agent`** | `c95d307` · 2026-09-29 | Python + Ollama (`gemma4:26b`, multimodal image upload) | `python run.py` · **`:8765`** (`config.json`) | Arena-style local web UI & Python tool host (bash, files, uploads, optional sandbox) wired to Ollama `/api/chat`. |
| **`command-center`** | `5226291` · 2026-09-29 | Python + FastAPI + Three.js | `python3 demo/demo_server.py` · **`:8765`** (`/may3` Pip-Boy fork) | Earlier backup of the walkable 3D ARTEMIS Command Center with dual brain clouds & `recovered/` assets. *(Superseded for `/3d` + File Galaxy v3 by `neural-sim@arena/694f85d5-neural-sim` on `:7860`.)* |
| **`shared-files`** | `d06a8b8` · 2026-11-27 | Static HTML / ZIP | Open `Visual-Showcases/START-HERE.html` | Visual showcase demos (`minecraft-rtx-showcase-V2.html`, `ue5-showcase-V2.html`) + `eagler-llm-bridge.zip`. |
| **`exofs`** | `1f0feeb` · 2026-10-27 | Static HTML / Markdown / GitHub Actions | `EXOFS-playbook.md`, `index.html` | EXOFS ("Ghost Machine" / URL-backed disk) doctrine, architecture SVG, and `mirror.yml`. |
| **`tv`** | `cb19040` · 2026-10-27 | Single-file HTML | `index.html` (606 KB) | Standalone Perchance-based (`perchance.org/ftrtemis`) ⩘Ꝛ𝘛𝕰𝘔𝘐Ⲋ HTML viewer. |
| **`Common-Ground`** | `3c7c87b` · 2026-12-01 | Decompiled Android APK (Smali/DEX) | Reference archive only | Unpacked APK backup (`com.vitotechnology.StarWalk2Free`, v2.22.0, 15,749 files — no runnable server). |
| **`universe`** | `458915e` · 2026-09-23 | Markdown / Text docs | Design blueprint only | `living_avatar_subjective_experience_blueprint_v0_3.md` & `Initial-Blueprint.txt`. |
| **`guardian`** | `173848a` · 2026-09-01 | Python + Windows `.bat` | `android_data_guardian.py`, `data-guardian.bat` | Android background-data / dead-proxy traffic monitor & blocker scripts (`arm-dead-proxy.bat`, `block_all_flows.py`). |
| **`mobile-networking`** | `b2166d7` · 2026-10-29 | Empty placeholder | `emptyfile.txt` | Placeholder repository (0 KB). |

---

## 5. Hugging Face Spaces (`ftrtemis` — 12 Public Spaces)

> **Slug corrections:** `comms-platform` → actual slug **`comms`** (`ftrtemis-comms.hf.space`); `gateway-router` → actual slug **`gateway`** (`ftrtemis-gateway.hf.space`).

| Space Slug | Live Endpoint (`*.hf.space`) | SDK | Status (2026-12-16) | Last Modified | Capabilities & Key Notes |
|---|---|---|---|---|---|
| `artemis-command-center` | `https://ftrtemis-artemis-command-center.hf.space` | Gradio 5.23.0 | Running | 2026-12-15 | FastAPI/Gradio workspace dashboard (`app.py`, local port `:9000`), `dashboard_3d.html`, `assets/sage_avatar.js`, `NeuralSim.exe`, `tools/*_demo.py`, `galaxy_{5,25}k.json`. |
| `neural-sim` | `https://ftrtemis-neural-sim.hf.space` | Static | Running | 2026-04-29 | Static dual-brain Neural Sim showcase (`index.html`, `style.css`). |
| `file-galaxy` | `https://ftrtemis-file-galaxy.hf.space` | Static | Running | 2026-04-16 | Standalone 3D File Galaxy viewer (1.7M-file showcase, `galaxy_{5,25,50}k.json`). |
| `semantic-galaxy` | `https://ftrtemis-semantic-galaxy.hf.space` | Static | Running | 2026-04-16 | 3D embedding visualizer powered by `onnx-community/embeddinggemma-300m-ONNX` (WebAssembly). |
| `artemis-server` | `https://ftrtemis-artemis-server.hf.space` | Static | Running | 2026-04-29 | Static UI for local file serving via Cloudflare tunnel. |
| `comms` | `https://ftrtemis-comms.hf.space` | Static | Running | 2026-04-29 | Comms Platform — encrypted real-time voice/text chat UI. |
| `converter` | `https://ftrtemis-converter.hf.space` | Static | Running | 2026-04-29 | Converter — UI + `converter.py` converting `.bat`/`.ps1`/`.vbs`/`.js`/`.py` scripts into Windows `.exe`. |
| `gateway` | `https://ftrtemis-gateway.hf.space` | Gradio 4.36.0 | **Runtime error** | 2026-04-29 | Gateway Router — dual-node WireGuard VPN config generator (`app.py`, `cryptography`). Check Space runtime logs (likely Gradio 4.36.0 image/launch pin mismatch with `requirements.txt`). |
| `audio-orb` | `https://ftrtemis-audio-orb.hf.space` | Docker | Sleeping | 2026-04-30 | Vite/TypeScript real-time mic transcription & 3D orb visualizer. **Security note:** `.env.local` is listed in this public Space's files — inspect/remove if it holds any API key. |
| `FPS` | `https://ftrtemis-fps.hf.space` | Docker | Sleeping | 2026-04-30 | Neon-lit FPS (`app/server.py`, `app/index.html`) + archived sandbox ZIPs. |
| `the-matrix-playground` | `https://ftrtemis-the-matrix-playground.hf.space` | Static | Running | 2026-09-24 | Walkable 3D world generator with `brunette.glb` avatar asset. |
| `the-matrix-walkable` | `https://ftrtemis-the-matrix-walkable.hf.space` | Static | Running | 2026-09-23 | Minimal walkable static Matrix page. |

---

## 6. Local Machine Voice & Tooling Conventions

- **FORGE XTTS-v2 Voice Folder:** `C:\Users\l3ung\forge\voices\my-voice` (WSL2: `/mnt/c/Users/l3ung/forge/voices/my-voice`) — override with `ARTEMIS_VOICE_DIR` / `FORGE_VOICE_DIR`.
- **FORGE `speak.py` Script:** `C:\Users\l3ung\Desktop\forge\use-my-voice\speak.py` (WSL2: `/mnt/c/Users/l3ung/Desktop/forge/use-my-voice/speak.py`) — override with `ARTEMIS_SPEAK_PY` / `FORGE_SPEAK_PY`.
- **Voice Bridge Launch (Windows PowerShell, serves WSL2 & MCP on `:9876`):**
  ```powershell
  & "C:\Users\l3ung\Desktop\forge\.venv\Scripts\python.exe" `
    "\\wsl.localhost\Ubuntu\home\l3ung\gemma-avatar\voice-bridge\windows_server.py" `
    --speak "C:\Users\l3ung\Desktop\forge\use-my-voice\speak.py" `
    --voice "C:\Users\l3ung\forge\voices\my-voice" `
    --token-file "$env:USERPROFILE\forge\voices\bridge-token.txt" `
    --host 0.0.0.0 --port 9876
  ```
- **Dynamic `agent` Tools Directory:** Set `ARTEMIS_AGENT_DIR` to your local clone of `flrtemis/agent`. `mcp_server.py` exposes `agent_list_tools` (read-only) and `agent_create_tool` (AST-validated; requires `ARTEMIS_ALLOW_TOOL_WRITE=1` to write `tools/<name>.{py,json}`).

---

## 7. Quick-Reference MCP Endpoints (`artemis-mcp`)

| Mode | Command | Endpoint / Transport |
|---|---|---|
| **Stdio (default, 0 idle RAM)** | `python mcp_server.py` | MCP JSON-RPC over `stdin`/`stdout` (logs to `stderr`) |
| **Silent Background Daemon** | `python mcp_server.py --transport hybrid --host 0.0.0.0 --port 9090` | `http://<host>:9090/sse`, `http://<host>:9090/mcp`, `http://<host>:9090/health` |
| **Pure SSE** | `python mcp_server.py --transport sse --host 0.0.0.0 --port 9090` | `http://<host>:9090/sse` |
| **Pure Streamable HTTP** | `python mcp_server.py --transport streamable-http --host 0.0.0.0 --port 9090` | `http://<host>:9090/mcp` |
