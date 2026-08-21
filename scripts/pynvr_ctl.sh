#!/data/data/com.termux/files/usr/bin/bash
# pynvr_ctl.sh — manual start/stop/status/logs for pyNVR on Termux.
#
# Works regardless of how install_termux.sh set things up: if pyNVR is
# registered as a termux-services (runit) service, commands are delegated to
# `sv` (which is what actually supervises/auto-restarts it); otherwise this
# falls back to a plain nohup + PID file. Also used as the boot-time fallback
# by ~/.termux/boot/start-pynvr.sh when termux-services isn't installed.
#
# Usage: pynvr_ctl.sh {start|stop|restart|status|logs}
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYNVR_BIN="$REPO_DIR/venv/bin/pynvr"
RUN_DIR="$REPO_DIR/run"
PID_FILE="$RUN_DIR/pynvr.pid"
LOG_FILE="$REPO_DIR/logs/pynvr.log"
SV_LINK="${PREFIX:-/data/data/com.termux/files/usr}/var/service/pynvr"

mkdir -p "$RUN_DIR" "$REPO_DIR/logs"

use_sv() { [ -L "$SV_LINK" ] || [ -d "$SV_LINK" ]; }

pid_alive() { [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; }

start() {
    if use_sv; then
        sv up pynvr
        echo "Started via termux-services (sv up pynvr)."
        return
    fi
    if pid_alive; then
        echo "Already running (PID $(cat "$PID_FILE"))."
        return
    fi
    if [ ! -x "$PYNVR_BIN" ]; then
        echo "error: $PYNVR_BIN not found — run install_termux.sh first" >&2
        exit 1
    fi
    ( cd "$REPO_DIR" && nohup "$PYNVR_BIN" >>"$LOG_FILE" 2>&1 & echo $! > "$PID_FILE" )
    disown 2>/dev/null || true
    echo "Started (PID $(cat "$PID_FILE")), logging to $LOG_FILE."
}

stop() {
    if use_sv; then
        sv down pynvr
        echo "Stopped via termux-services (sv down pynvr)."
        return
    fi
    if pid_alive; then
        pid="$(cat "$PID_FILE")"
        kill -TERM "$pid"
        rm -f "$PID_FILE"
        echo "Sent SIGTERM to PID $pid. Graceful shutdown can occasionally"
        echo "hang (e.g. a slow ONVIF motion watcher, or a browser holding a"
        echo "keep-alive connection open). If it's still around after ~30s:"
        echo "  kill -INT $pid"
    else
        echo "Not running (no valid PID file)."
        rm -f "$PID_FILE"
    fi
}

status() {
    if use_sv; then
        sv status pynvr
        return
    fi
    if pid_alive; then
        echo "Running (PID $(cat "$PID_FILE"))."
    else
        echo "Not running."
    fi
}

logs() {
    tail -n 100 -F "$LOG_FILE"
}

case "${1:-}" in
    start) start ;;
    stop) stop ;;
    restart) stop || true; sleep 1; start ;;
    status) status ;;
    logs) logs ;;
    *) echo "Usage: $0 {start|stop|restart|status|logs}" >&2; exit 1 ;;
esac
