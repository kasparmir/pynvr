#!/usr/bin/env bash
# Downloads the go2rtc binary this app is known to work with on Android/Termux.
#
# WHY PINNED TO v1.0.0:
# go2rtc built for GOOS=linux crashes with SIGSYS whenever it spawns a
# subprocess (its ffmpeg fallback) on Android/Termux: the seccomp filter on
# these kernels kills the process instead of returning ENOSYS for the
# `faccessat2` and `pidfd_open` syscalls Go's os/exec has used since Go
# 1.20/1.21. Every go2rtc release with ONVIF support (v1.5.0+) is built with
# Go 1.20+, so it's affected. v1.0.0 (2023-01-20) predates that toolchain and
# doesn't hit this. See KNOWN_GOOD_VERSION in pynvr/streaming/go2rtc.py for
# the matching runtime-side pin/check.
#
# This app resolves ONVIF stream URIs itself and always hands go2rtc a plain
# rtsp:// URL (never onvif://), so go2rtc's own (missing) ONVIF support isn't
# needed — v1.0.0 works fine for that reason too.
#
# On a non-Android host (regular Linux/macOS/Windows, or a go2rtc rebuilt
# with GOOS=android), this bug doesn't apply — override GO2RTC_VERSION to
# get a current release with more features/fixes.
#
# Usage: ./scripts/fetch_go2rtc.sh [output_path]
#        GO2RTC_VERSION=1.9.14 ./scripts/fetch_go2rtc.sh
set -euo pipefail

VERSION="${GO2RTC_VERSION:-1.0.0}"
OUT="${1:-./go2rtc}"

case "$(uname -m)" in
    aarch64|arm64) ARCH=arm64 ;;
    armv7l|armv6l) ARCH=arm ;;
    x86_64|amd64)  ARCH=amd64 ;;
    i386|i686)     ARCH=i386 ;;
    mips*)         ARCH=mipsel ;;
    *) echo "Unsupported architecture: $(uname -m)" >&2; exit 1 ;;
esac

case "$(uname -s)" in
    Linux)  OS=linux ;;
    Darwin) OS=mac ;;
    *) echo "Unsupported OS: $(uname -s)" >&2; exit 1 ;;
esac

URL="https://github.com/AlexxIT/go2rtc/releases/download/v${VERSION}/go2rtc_${OS}_${ARCH}"

echo "Fetching go2rtc v${VERSION} (${OS}/${ARCH}) -> ${OUT}"
curl -sL -o "${OUT}" "${URL}"
chmod +x "${OUT}"
echo "Done. Point config.yaml's go2rtc.binary at: $(cd "$(dirname "${OUT}")" && pwd)/$(basename "${OUT}")"

if [ "${VERSION}" != "1.0.0" ]; then
    echo "NOTE: this is not the known-good pinned version (1.0.0)." >&2
    echo "      On Android/Termux it will likely crash-loop (SIGSYS on subprocess spawn — see the WHY PINNED comment at the top of this file)." >&2
fi
