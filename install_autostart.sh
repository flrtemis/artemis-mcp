#!/usr/bin/env bash
# install_autostart.sh — One-click silent WSL2/Linux systemd user service for artemis-mcp
# Runs mcp_server.py in hybrid SSE + Streamable HTTP mode on 0.0.0.0:9090 (never port 8000).
#
# Usage:
#   bash install_autostart.sh              # install & start daemon on port 9090
#   bash install_autostart.sh --port 9091  # custom port (8000 is forbidden — PdaNet)
#   bash install_autostart.sh --status     # inspect running status
#   bash install_autostart.sh --uninstall  # stop and remove service

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_NAME="artemis-mcp.service"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT_PATH="$UNIT_DIR/$SERVICE_NAME"
HOST="0.0.0.0"
PORT="9090"
ACTION="install"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port) PORT="${2:-}"; shift 2 ;;
    --host) HOST="${2:-}"; shift 2 ;;
    --status) ACTION="status"; shift ;;
    --uninstall) ACTION="uninstall"; shift ;;
    -h|--help)
      sed -n '2,10p' "$0"
      exit 0
      ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ "$PORT" == "8000" ]]; then
  echo "ERROR: Port 8000 is forbidden (collides with PdaNet). Choose another port (default: 9090)." >&2
  exit 2
fi

if [[ "$ACTION" == "status" ]]; then
  systemctl --user status "$SERVICE_NAME" --no-pager || true
  exit 0
fi

if [[ "$ACTION" == "uninstall" ]]; then
  if command -v systemctl >/dev/null 2>&1; then
    systemctl --user disable --now "$SERVICE_NAME" 2>/dev/null || true
    rm -f "$UNIT_PATH"
    systemctl --user daemon-reload 2>/dev/null || true
  else
    rm -f "$UNIT_PATH"
  fi
  echo "Removed $SERVICE_NAME."
  exit 0
fi

if [[ ! -d "$SCRIPT_DIR/.venv" ]]; then
  echo "Creating virtual environment at $SCRIPT_DIR/.venv ..."
  python3 -m venv "$SCRIPT_DIR/.venv"
fi

echo "Installing minimal dependencies (mcp[cli], httpx) ..."
"$SCRIPT_DIR/.venv/bin/python" -m pip install -q --upgrade pip
"$SCRIPT_DIR/.venv/bin/python" -m pip install -q -r "$SCRIPT_DIR/requirements.txt"

mkdir -p "$UNIT_DIR"
cat > "$UNIT_PATH" <<EOF
[Unit]
Description=ARTEMIS MCP Hybrid Control Plane (SSE + Streamable HTTP)
After=network.target

[Service]
Type=simple
WorkingDirectory=$SCRIPT_DIR
Environment="PYTHONUNBUFFERED=1"
Environment="NO_PROXY=127.0.0.1,localhost,172.16.0.0/12"
Environment="no_proxy=127.0.0.1,localhost,172.16.0.0/12"
ExecStart=$SCRIPT_DIR/.venv/bin/python $SCRIPT_DIR/mcp_server.py --transport hybrid --host $HOST --port $PORT
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF

echo "Wrote $UNIT_PATH"

if command -v systemctl >/dev/null 2>&1 && systemctl --user list-units >/dev/null 2>&1; then
  systemctl --user daemon-reload
  systemctl --user enable --now "$SERVICE_NAME"
  WSL_IP="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
  echo "artemis-mcp is running silently on http://${WSL_IP:-127.0.0.1}:${PORT}"
  echo "  SSE endpoint : http://${WSL_IP:-127.0.0.1}:${PORT}/sse"
  echo "  HTTP endpoint: http://${WSL_IP:-127.0.0.1}:${PORT}/mcp"
  echo "  Health check : http://${WSL_IP:-127.0.0.1}:${PORT}/health"
  if command -v loginctl >/dev/null 2>&1; then
    echo "Tip: run 'sudo loginctl enable-linger $USER' if you want it active without an open WSL shell."
  fi
else
  echo "NOTE: systemd --user is not active in this shell."
  echo "  In WSL2, add these two lines to /etc/wsl.conf, then run 'wsl --shutdown' in Windows PowerShell:"
  echo "    [boot]"
  echo "    systemd=true"
  echo "  Or start it silently right now without systemd:"
  echo "    nohup \"$SCRIPT_DIR/.venv/bin/python\" \"$SCRIPT_DIR/mcp_server.py\" --transport hybrid --host $HOST --port $PORT >/dev/null 2>&1 &"
fi
