#!/data/data/com.termux/files/usr/bin/bash
# install_termux.sh — one-shot setup of pyNVR on a Termux (Android) device.
#
# Handles everything needed to go from "fresh Termux + a copy of this repo"
# to "pyNVR running and surviving reboots":
#   1. Termux native packages (rust/clang/etc. — pydantic-core, cryptography
#      and bcrypt all need a Rust toolchain to build on Android since PyPI
#      doesn't ship Android wheels for them; Pillow/lxml need C libs).
#   2. A Python venv (--system-site-packages, so it can fall back to any
#      Termux-provided compiled packages) with pyNVR installed into it.
#   3. The go2rtc binary — pinned to the known-good v1.0.0 by default (see
#      KNOWN_GOOD_VERSION in pynvr/streaming/go2rtc.py for why: newer go2rtc
#      releases SIGSYS-crash on this Android kernel's seccomp filter).
#   4. config/config.yaml bootstrapped from config.example.yaml if missing.
#   5. Autostart: a termux-services (runit) entry so pyNVR is supervised and
#      auto-restarted, plus a Termux:Boot script so it comes up after the
#      phone reboots without anyone opening Termux by hand.
#
# Usage:
#   cd ~/pynvr && ./scripts/install_termux.sh [options]
#
# Options:
#   --yes, -y            Non-interactive: assume yes on pkg upgrade prompt.
#   --skip-upgrade        Skip `pkg upgrade` (faster re-runs).
#   --with-dev             Also install dev extras (ruff, pytest). Off by
#                          default: ruff has no Android wheel and would be
#                          built from its full Rust source tree on-device —
#                          slow and not needed to just run the app.
#   --with-detection        Best-effort install of the `detection-arm` extra
#                          (ai-edge-litert). pyproject.toml notes this target
#                          is really for ARM64 Linux / Termux proot-distro
#                          (glibc) — under native Termux (bionic libc) it may
#                          simply not work. Failure here is non-fatal.
#   --rebuild-go2rtc       Build go2rtc from source with `pkg install golang`
#                          instead of fetching the pinned v1.0.0 binary. A
#                          native Termux Go toolchain builds with GOOS=android,
#                          which should sidestep the SIGSYS bug on newer go2rtc
#                          releases too — UNTESTED, not yet verified live.
#                          The existing binary is backed up first either way.
#   --go2rtc-version=X     Version to fetch (fetch mode) passed through as
#                          GO2RTC_VERSION, or git tag to build (rebuild mode).
#   --no-autostart         Skip termux-services + Termux:Boot setup.
#   --repo-dir=PATH        Repo checkout to install (default: parent of this
#                          script).
#   -h, --help             Show this help.
set -euo pipefail

# ---------------------------------------------------------------------------
# Defaults / arg parsing
# ---------------------------------------------------------------------------
ASSUME_YES=0
SKIP_UPGRADE=0
WITH_DEV=0
WITH_DETECTION=0
REBUILD_GO2RTC=0
GO2RTC_VERSION=""
NO_AUTOSTART=0
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

usage() { sed -n '2,/^set -euo/p' "${BASH_SOURCE[0]}" | sed '$d' | sed 's/^# \{0,1\}//'; }

while [ $# -gt 0 ]; do
    case "$1" in
        --yes|-y) ASSUME_YES=1 ;;
        --skip-upgrade) SKIP_UPGRADE=1 ;;
        --with-dev) WITH_DEV=1 ;;
        --with-detection) WITH_DETECTION=1 ;;
        --rebuild-go2rtc) REBUILD_GO2RTC=1 ;;
        --go2rtc-version=*) GO2RTC_VERSION="${1#*=}" ;;
        --no-autostart) NO_AUTOSTART=1 ;;
        --repo-dir=*) REPO_DIR="${1#*=}" ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown option: $1" >&2; usage; exit 1 ;;
    esac
    shift
done

# ---------------------------------------------------------------------------
# Small logging helpers
# ---------------------------------------------------------------------------
c_step() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
c_info() { printf '    %s\n' "$*"; }
c_warn() { printf '    \033[1;33m! %s\033[0m\n' "$*" >&2; }
c_err()  { printf '\033[1;31mERROR: %s\033[0m\n' "$*" >&2; }

on_error() {
    local line=$1
    c_err "install_termux.sh failed at line $line."
    c_err "Re-run with the same flags after fixing the issue above — every"
    c_err "step here is safe to repeat (packages/files already in place are"
    c_err "skipped or overwritten cleanly)."
}
trap 'on_error $LINENO' ERR

# ---------------------------------------------------------------------------
# 1. Sanity checks
# ---------------------------------------------------------------------------
c_step "Checking environment"
if [ -z "${PREFIX:-}" ] || [ "${PREFIX#*com.termux}" = "$PREFIX" ]; then
    c_err "This doesn't look like Termux (\$PREFIX=${PREFIX:-unset})."
    c_err "install_termux.sh is Termux-specific (pkg/, Termux:Boot, termux-services)."
    exit 1
fi
c_info "Termux prefix: $PREFIX"

if [ ! -f "$REPO_DIR/pyproject.toml" ] || [ ! -d "$REPO_DIR/pynvr" ]; then
    c_err "REPO_DIR ($REPO_DIR) doesn't look like a pyNVR checkout."
    c_err "Copy the repo onto the device first (git clone / rsync / scp), then"
    c_err "run this script from inside it, or pass --repo-dir=/path/to/pynvr."
    exit 1
fi
c_info "Repo dir: $REPO_DIR"
chmod +x "$REPO_DIR/scripts/pynvr_ctl.sh" "$REPO_DIR/scripts/fetch_go2rtc.sh" 2>/dev/null || true

# ---------------------------------------------------------------------------
# 2. Native packages
# ---------------------------------------------------------------------------
c_step "Updating Termux package lists"
if [ "$ASSUME_YES" = "1" ]; then
    pkg update -y
else
    pkg update
fi
if [ "$SKIP_UPGRADE" != "1" ]; then
    if [ "$ASSUME_YES" = "1" ]; then pkg upgrade -y; else pkg upgrade; fi
else
    c_info "Skipping pkg upgrade (--skip-upgrade)"
fi

pkg_install() {
    local name="$1" required="${2:-0}"
    if pkg list-installed 2>/dev/null | grep -q "^${name}/"; then
        c_info "pkg $name: already installed"
        return 0
    fi
    if pkg install -y "$name"; then
        c_info "pkg $name: installed"
    elif [ "$required" = "1" ]; then
        c_err "Required Termux package '$name' failed to install."
        exit 1
    else
        c_warn "Optional Termux package '$name' failed to install — continuing."
        c_warn "(pip install below may fail if pyNVR's Python deps need it;"
        c_warn " if so, install '$name' manually and re-run this script.)"
    fi
}

c_step "Installing native packages"
c_info "Required (Rust toolchain — pydantic-core/cryptography/bcrypt build from"
c_info "source on Android since there are no prebuilt wheels for it):"
for p in python git curl clang make pkg-config binutils rust libffi openssl; do
    pkg_install "$p" 1
done
c_info "Optional (C libs for Pillow/lxml, camera streaming, wake-lock/services):"
for p in libjpeg-turbo libxml2 libxslt libwebp ffmpeg termux-api termux-services; do
    pkg_install "$p" 0
done
if [ "$REBUILD_GO2RTC" = "1" ]; then
    pkg_install golang 1
fi

# ---------------------------------------------------------------------------
# 3. Python venv + pyNVR install
# ---------------------------------------------------------------------------
c_step "Setting up Python venv"
VENV_DIR="$REPO_DIR/venv"
if [ -d "$VENV_DIR" ]; then
    c_info "venv already exists at $VENV_DIR — reusing"
else
    python -m venv --system-site-packages "$VENV_DIR"
    c_info "Created venv at $VENV_DIR (--system-site-packages, so pkg-installed"
    c_info "compiled Python modules are visible as a fallback too)"
fi

c_step "Installing pyNVR + Python dependencies (this is the slow step — Rust"
c_info "crates for pydantic-core/cryptography/bcrypt compile from source here)"
# Some Termux rust setups struggle fetching the crates.io index over the
# default git protocol; the sparse/CLI fallback is more reliable on-device.
export CARGO_NET_GIT_FETCH_WITH_CLI=true

"$VENV_DIR/bin/pip" install --upgrade pip wheel setuptools

EXTRAS=""
if [ "$WITH_DEV" = "1" ]; then
    EXTRAS="dev"
    c_info "Including [dev] extra (ruff/pytest) — ruff has no Android wheel"
    c_info "and will compile its full Rust source tree; this can take a while."
fi
if [ -n "$EXTRAS" ]; then
    "$VENV_DIR/bin/pip" install -e "$REPO_DIR[$EXTRAS]"
else
    "$VENV_DIR/bin/pip" install -e "$REPO_DIR"
fi

if [ "$WITH_DETECTION" = "1" ]; then
    c_info "Attempting best-effort install of [detection-arm] extra (ai-edge-litert)"
    c_warn "pyproject.toml notes this extra targets ARM64 Linux / Termux proot-distro"
    c_warn "(glibc) — under native Termux (bionic libc) it may not load even if pip"
    c_warn "reports success. Person/animal detection just won't be available if so."
    if ! "$VENV_DIR/bin/pip" install -e "$REPO_DIR[detection-arm]"; then
        c_warn "detection-arm install failed — continuing without it."
    fi
fi

# ---------------------------------------------------------------------------
# 4. Data dirs + config.yaml bootstrap
# ---------------------------------------------------------------------------
c_step "Preparing data directories"
mkdir -p "$REPO_DIR/data/recordings" "$REPO_DIR/logs" "$REPO_DIR/run"

CONFIG_PATH="$REPO_DIR/config/config.yaml"
EXAMPLE_PATH="$REPO_DIR/config/config.example.yaml"
if [ -f "$CONFIG_PATH" ]; then
    c_step "config/config.yaml already exists — leaving it untouched"
else
    c_step "Bootstrapping config/config.yaml from config.example.yaml"
    if [ ! -f "$EXAMPLE_PATH" ]; then
        c_err "config/config.example.yaml not found — can't bootstrap a config."
        exit 1
    fi
    cp "$EXAMPLE_PATH" "$CONFIG_PATH"
    # Point go2rtc.binary at this checkout's absolute path and drop the
    # single placeholder example camera (real cameras get added via the UI).
    "$VENV_DIR/bin/python" - "$CONFIG_PATH" "$REPO_DIR/go2rtc" <<'PY'
import sys
import yaml

cfg_path, go2rtc_bin = sys.argv[1], sys.argv[2]
with open(cfg_path) as f:
    data = yaml.safe_load(f) or {}

data.setdefault("go2rtc", {})["binary"] = go2rtc_bin
data["cameras"] = []  # drop the placeholder example camera

with open(cfg_path, "w") as f:
    yaml.safe_dump(data, f, sort_keys=True)
PY
    c_info "Wrote $CONFIG_PATH (go2rtc.binary=$REPO_DIR/go2rtc, no cameras yet —"
    c_info "add them from the web UI's Camera Management page)"
fi

# ---------------------------------------------------------------------------
# 5. go2rtc binary
# ---------------------------------------------------------------------------
c_step "Setting up go2rtc"
GO2RTC_BIN="$REPO_DIR/go2rtc"
if [ -f "$GO2RTC_BIN" ]; then
    cp "$GO2RTC_BIN" "$GO2RTC_BIN.bak.$(date +%Y%m%d%H%M%S)"
    c_info "Backed up existing go2rtc binary"
fi

if [ "$REBUILD_GO2RTC" = "1" ]; then
    c_warn "Building go2rtc from source (--rebuild-go2rtc) — untested path,"
    c_warn "not yet verified live. If the app crash-loops go2rtc afterwards,"
    c_warn "restore the .bak binary above and drop back to the pinned fetch"
    c_warn "(re-run without --rebuild-go2rtc)."
    BUILD_DIR="$REPO_DIR/.build/go2rtc-src"
    rm -rf "$BUILD_DIR"
    mkdir -p "$(dirname "$BUILD_DIR")"
    CLONE_ARGS=(--depth 1)
    [ -n "$GO2RTC_VERSION" ] && CLONE_ARGS+=(--branch "v$GO2RTC_VERSION")
    git clone "${CLONE_ARGS[@]}" https://github.com/AlexxIT/go2rtc.git "$BUILD_DIR"
    ( cd "$BUILD_DIR" && go build -o "$GO2RTC_BIN" . )
    chmod +x "$GO2RTC_BIN"
    c_info "Built go2rtc from source -> $GO2RTC_BIN"
else
    if [ -n "$GO2RTC_VERSION" ]; then
        GO2RTC_VERSION="$GO2RTC_VERSION" "$REPO_DIR/scripts/fetch_go2rtc.sh" "$GO2RTC_BIN"
    else
        "$REPO_DIR/scripts/fetch_go2rtc.sh" "$GO2RTC_BIN"
    fi
fi

# ---------------------------------------------------------------------------
# 6. Autostart: termux-services + Termux:Boot
# ---------------------------------------------------------------------------
if [ "$NO_AUTOSTART" = "1" ]; then
    c_step "Skipping autostart setup (--no-autostart)"
else
    c_step "Setting up autostart"

    SV_DIR="$HOME/.termux/service/pynvr"
    if command -v sv-enable >/dev/null 2>&1; then
        mkdir -p "$SV_DIR"
        cat > "$SV_DIR/run" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
cd "$REPO_DIR" || exit 1
exec "$REPO_DIR/venv/bin/pynvr" >> "$REPO_DIR/logs/pynvr.log" 2>&1
EOF
        chmod +x "$SV_DIR/run"
        sv-enable pynvr
        c_info "Registered pyNVR as a termux-services (runit) service"

        # Make sure the supervisor is actually running now, and pick up the
        # newly-enabled service, so this takes effect immediately (not just
        # after the next reboot / new Termux session).
        pgrep -x runsvdir >/dev/null 2>&1 || nohup runsvdir "$PREFIX/var/service" >/dev/null 2>&1 &
        sleep 2
        sv up pynvr 2>/dev/null || true
        sleep 1
        c_info "Current status: $(sv status pynvr 2>&1 || echo 'unknown')"
    else
        c_warn "termux-services not available — skipping supervised (auto-restart-"
        c_warn "on-crash) service. Falling back to a plain boot-time start via"
        c_warn "scripts/pynvr_ctl.sh (no crash auto-restart, only starts at boot)."
    fi

    mkdir -p "$HOME/.termux/boot"
    BOOT_SCRIPT="$HOME/.termux/boot/start-pynvr.sh"
    cat > "$BOOT_SCRIPT" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
# Auto-generated by install_termux.sh — runs after Android boots, once the
# Termux:Boot app is installed and has been opened at least once (Android
# only grants it the RECEIVE_BOOT_COMPLETED permission after that).
termux-wake-lock 2>/dev/null || true

if [ -d "$PREFIX/var/service/pynvr" ] || [ -L "$PREFIX/var/service/pynvr" ]; then
    pgrep -x runsvdir >/dev/null 2>&1 || nohup runsvdir "$PREFIX/var/service" >/dev/null 2>&1 &
else
    "$REPO_DIR/scripts/pynvr_ctl.sh" start
fi
EOF
    chmod +x "$BOOT_SCRIPT"
    c_info "Wrote $BOOT_SCRIPT"
fi

# ---------------------------------------------------------------------------
# 7. Summary
# ---------------------------------------------------------------------------
c_step "Done"
cat <<EOF

pyNVR is installed at: $REPO_DIR
Config:                $CONFIG_PATH
go2rtc binary:          $GO2RTC_BIN
Control:                $REPO_DIR/scripts/pynvr_ctl.sh {start|stop|restart|status|logs}

Still to do by hand (can't be automated from a script):
  1. Install the "Termux:Boot" app (F-Droid/Play, same publisher as Termux)
     if you want autostart-after-reboot, and open it once so Android grants
     it the boot permission.
  2. Install the "Termux:API" app if you didn't already, so termux-wake-lock
     actually works (the termux-api *package* installed above is just the
     CLI half — it needs the companion app for the wake-lock/etc. calls).
  3. In Android battery settings, exclude Termux from battery optimization
     (otherwise Android may still kill it in the background between boots).
  4. Open http://<phone-ip>:8080 and add your cameras from Camera Management.

Right now: $(bash "$REPO_DIR/scripts/pynvr_ctl.sh" status 2>&1 || true)
EOF
