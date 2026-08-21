# pyNVR

A self-hosted NVR (network video recorder) for ONVIF/RTSP/Thingino cameras.
FastAPI backend + vanilla-JS web UI, [go2rtc](https://github.com/AlexxIT/go2rtc)
for WebRTC/RTSP restreaming, optional YOLO-based person/animal detection, and
an optional Home Assistant integration. Runs on regular Linux or, notably,
directly on an Android phone under [Termux](https://termux.dev/) — no root,
no separate NVR box.

## Features

- **Camera onboarding** via ONVIF discovery/probe, plain RTSP, or Thingino
  (`prudynt-t`) devices — main + sub stream, PTZ, snapshots.
- **Live view**: WebRTC negotiated through pyNVR's own backend proxy (not
  go2rtc's bundled page, which is a cross-origin iframe that fails silently
  on some setups) with an HLS fallback.
- **Recording**: continuous or motion-triggered, segmented, with retention
  cleanup (`pynvr/recording/`).
- **Motion detection**, per camera, one of three modes: pyNVR's own
  frame-diff detector, the camera's native ONVIF pull-point events, or off.
- **Person/animal detection** (optional extra, YOLO via `ai-edge-litert`)
  layered on top of pyNVR's own motion detector.
- **PTZ control**: generic ONVIF continuous-move joystick, or Thingino's
  native motor API, per camera.
- **Dashboard** with live/snapshot toggle, adjustable tile size, motion/
  detection badges.
- **Home Assistant integration** (`ha_integration/custom_components/pynvr/`):
  camera + image + motion + PTZ + recording-mode entities, plus a proxied
  sidebar panel embedding the full pyNVR UI.
- **Opt-in API key auth** for `/api/*` (`server.api_key` in config).

## Quickstart

### On Termux (Android phone) — recommended path

```bash
# 1. Get the repo onto the phone (git clone / rsync / scp/adb push), then:
cd ~/pynvr
./scripts/install_termux.sh
```

This single script installs the Rust/C toolchain packages pyNVR's Python
dependencies need to compile on Android, creates the venv, installs pyNVR,
fetches the pinned-known-good `go2rtc` binary, bootstraps
`config/config.yaml`, and sets up autostart (a `termux-services` supervised
service + a Termux:Boot script so it comes back after a reboot). See
`--help` for options (`--with-dev`, `--with-detection`, `--rebuild-go2rtc`,
`--no-autostart`, ...).

Afterwards, manage it with:

```bash
./scripts/pynvr_ctl.sh {start|stop|restart|status|logs}
```

**Why Termux needs special handling:** a couple of pyNVR's Python dependencies
(`pydantic-core`, `cryptography`, `bcrypt`) have no prebuilt Android wheels and
compile from Rust source on-device, and go2rtc itself has a real Android/
bionic-specific crash on newer releases — see `KNOWN_GOOD_VERSION` in
`pynvr/streaming/go2rtc.py` for that one.

### On regular Linux/macOS

```bash
python3 -m venv venv
./venv/bin/pip install -e ".[dev]"
cp config/config.example.yaml config/config.yaml   # edit as needed
./scripts/fetch_go2rtc.sh                            # downloads ./go2rtc
# point config.yaml's go2rtc.binary at that path, then:
./venv/bin/pynvr
```

Open `http://<host>:8080` and add cameras from **Správa kamer** (Camera
Management).

## Configuration

`config/config.yaml` (gitignored, per-deployment — start from
`config/config.example.yaml`):

- `server`: `host`/`port`, optional `api_key` (empty = API open, no auth).
- `go2rtc`: path to the binary + its ports.
- `recording`: global enable, segment length, retention.
- `cameras`: one entry per camera — connection type (`onvif`/`rtsp`/
  `thingino`), `motion_detection` (`onvif`/`pynvr`/`off`), `recording_mode`
  (`continuous`/`motion`/`off`), `ptz_control` (`onvif`/`thingino`/`off`).
  All of this is normally edited from the UI, not by hand.
- `ha`: optional Home Assistant MQTT broker settings, only used if the HA
  integration is deployed.

## Home Assistant integration

Copy `ha_integration/custom_components/pynvr/` to your HA instance's
`custom_components/pynvr/` and reload the integration (or restart HA). Adds
camera/image/binary_sensor/select/button entities per pyNVR camera, and a
sidebar panel that proxies the full pyNVR web UI into HA (works over HA's
own HTTPS/remote access for everything except live video: go2rtc's own
WebRTC/HLS ports aren't proxied, so live view in the panel still needs
direct LAN/VPN reach to the pyNVR host).

## Development

```bash
./venv/bin/pip install -e ".[dev]"
./venv/bin/pytest
./venv/bin/ruff check .
```

`tests/` covers config migration, the go2rtc manager, ONVIF motion events,
PTZ client caching, recording engine, snapshot fallback chain, and stream
URL resolution.

## Project layout

```
pynvr/               FastAPI app (pynvr/main.py is the entry point)
  api/                REST routers (cameras, ptz, recordings, snapshots, stream, settings, thingino)
  camera/             ONVIF client/events, Thingino client, RTSP probing, camera registry
  motion/             frame-diff motion detector + YOLO object detector
  recording/          recording engine, cleanup, snapshots
  streaming/          go2rtc process manager
ui/                  static web UI (vanilla JS)
ha_integration/      Home Assistant custom_component
scripts/             fetch_go2rtc.sh, install_termux.sh, pynvr_ctl.sh
tests/               pytest suite
```

## Known caveats

- go2rtc is pinned to v1.0.0 on Android/Termux (newer releases SIGSYS-crash
  under that kernel's seccomp filter — see `KNOWN_GOOD_VERSION` in
  `pynvr/streaming/go2rtc.py`); the app resolves ONVIF stream URIs itself so
  go2rtc never needs its own ONVIF support either way.
- Recording segment files have been observed rotating far more often (~4s)
  than the configured `segment_seconds` (900s) on at least one deployment —
  not yet root-caused.
- ONVIF PTZ/motion event support varies by camera firmware — some cameras
  don't answer `PullMessages` for pull-point event subscriptions, in which
  case fall back to `motion_detection: pynvr` for that camera.
