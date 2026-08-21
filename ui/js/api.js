const API_KEY_STORAGE = 'pynvr_api_key';

function getApiKey() {
  return localStorage.getItem(API_KEY_STORAGE) || '';
}

// All endpoint paths below are written as absolute ("/api/..."), which is
// correct when pyNVR is served from its own root. When it's embedded
// through a reverse proxy under a sub-path (e.g. Home Assistant's pyNVR
// sidebar panel — see ha_integration/.../proxy.py), the proxy injects a
// <base href="..."> tag pointing at that sub-path. Resolving each path
// against document.baseURI (after stripping the leading "/") makes it
// honor that <base> tag when present and fall back to the normal absolute
// resolution otherwise, since document.baseURI defaults to the page's own
// URL when no <base> tag exists.
function resolveUrl(path) {
  return new URL(path.replace(/^\//, ''), document.baseURI).toString();
}

async function request(method, path, body, _retrying) {
  const opts = { method, headers: {} };
  const key = getApiKey();
  if (key) opts.headers['X-API-Key'] = key;
  if (body !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  const resp = await fetch(resolveUrl(path), opts);
  if (resp.status === 401 && !_retrying) {
    // server.api_key is set but we don't have it (or it's wrong/stale) — ask once.
    const entered = window.prompt('pyNVR API klíč (Nastavení → Server):');
    if (entered) {
      localStorage.setItem(API_KEY_STORAGE, entered);
      return request(method, path, body, true);
    }
  }
  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(`${resp.status}: ${text}`);
  }
  const ct = resp.headers.get('content-type') || '';
  if (ct.includes('application/json')) return resp.json();
  return resp;
}

// Raw (non-JSON) body variant — used for the WebRTC SDP offer/answer exchange.
async function requestRaw(method, path, body, contentType) {
  const opts = { method, headers: { 'Content-Type': contentType }, body };
  const key = getApiKey();
  if (key) opts.headers['X-API-Key'] = key;
  const resp = await fetch(resolveUrl(path), opts);
  if (!resp.ok) throw new Error(`${resp.status}: ${await resp.text()}`);
  return resp.text();
}

export const api = {
  getCameras: () => request('GET', '/api/cameras'),
  getCamera: id => request('GET', `/api/cameras/${id}`),
  addCamera: data => request('POST', '/api/cameras', data),
  updateCamera: (id, data) => request('PUT', `/api/cameras/${id}`, data),
  deleteCamera: id => request('DELETE', `/api/cameras/${id}`),
  discoverCameras: () => request('POST', '/api/cameras/discover'),
  testCamera: id => request('POST', `/api/cameras/${id}/test`),
  getPresets: id => request('GET', `/api/cameras/${id}/presets`),

  ptzMove: (id, cmd) => request('POST', `/api/ptz/${id}/move`, cmd),
  ptzStop: id => request('POST', `/api/ptz/${id}/stop`),
  ptzPreset: (id, token) => request('POST', `/api/ptz/${id}/preset/${token}`),
  ptzHome: id => request('POST', `/api/ptz/${id}/home`),

  getRecordings: (id, date) => request('GET', `/api/recordings/${id}${date ? `?date=${date}` : ''}`),
  getRecordingDates: id => request('GET', `/api/recordings/${id}/dates`),
  deleteRecording: (id, filename) => request('DELETE', `/api/recordings/${id}/${filename}`),

  getSnapshots: (id, date) => request('GET', `/api/snapshots/${id}${date ? `?date=${date}` : ''}`),
  getSnapshotDates: id => request('GET', `/api/snapshots/${id}/dates`),
  deleteSnapshot: (id, filename) => request('DELETE', `/api/snapshots/${id}/${filename}`),

  getStreamHealth: () => request('GET', '/api/stream/health'),
  getStreamUrls: id => request('GET', `/api/stream/${id}/urls`),
  getStreamStatus: () => request('GET', '/api/stream/status'),
  getMotionStatus: () => request('GET', '/api/stream/motion'),
  // SDP offer -> answer, proxied through our own backend (same-origin) so the
  // browser never has to talk to go2rtc's port directly — see dashboard.js.
  postWebRTCOffer: (id, offerSdp, sub = false) =>
    requestRaw('POST', `/api/stream/${id}/webrtc${sub ? '?sub=true' : ''}`, offerSdp, 'application/sdp'),

  getSettings: () => request('GET', '/api/settings'),
  saveSettings: data => request('PUT', '/api/settings', data),

  // ── Thingino ──────────────────────────────────────────────────
  thinginoDetect:        id => request('GET',  `/api/cameras/${id}/thingino/detect`),
  thinginoState:         id => request('GET',  `/api/cameras/${id}/thingino/state`),
  thinginoGetNight:      id => request('GET',  `/api/cameras/${id}/thingino/night`),
  thinginoSetNight:   (id, enabled) => request('PUT',  `/api/cameras/${id}/thingino/night`, { enabled }),
  thinginoSetNightAuto:  id => request('POST', `/api/cameras/${id}/thingino/night/auto`),
  thinginoSetIrLed:   (id, on)  => request('PUT',  `/api/cameras/${id}/thingino/ir/led`,  { on }),
  thinginoSetIrCut:   (id, day) => request('PUT',  `/api/cameras/${id}/thingino/ir/cut`,  { day }),
  thinginoGetGpioMap:    id => request('GET',  `/api/cameras/${id}/thingino/gpio/map`),
  thinginoGetGpio:       id => request('GET',  `/api/cameras/${id}/thingino/gpio`),
  thinginoSetGpio:    (id, pins) => request('PUT',  `/api/cameras/${id}/thingino/gpio`, { pins }),
  thinginoSetStatusLed: (id, on) => request('PUT',  `/api/cameras/${id}/thingino/gpio/status-led`, { on }),
  thinginoSetWhiteLed:  (id, on) => request('PUT',  `/api/cameras/${id}/thingino/gpio/white-led`,  { on }),
  thinginoSetSpeaker:   (id, on) => request('PUT',  `/api/cameras/${id}/thingino/gpio/speaker`,    { on }),
  thinginoSetPrivacy:   (id, on) => request('PUT',  `/api/cameras/${id}/thingino/privacy`, { on }),
  thinginoGetImaging:    id => request('GET',  `/api/cameras/${id}/thingino/image`),
  thinginoSetImaging: (id, updates) => request('PUT', `/api/cameras/${id}/thingino/image`, { updates }),
  thinginoGetImp:        id => request('GET',  `/api/cameras/${id}/thingino/imp`),
  thinginoSetImp:     (id, updates) => request('PATCH', `/api/cameras/${id}/thingino/imp`, { updates }),
  thinginoGetMotion:     id => request('GET',  `/api/cameras/${id}/thingino/motion`),
  thinginoSetMotion:  (id, data) => request('PUT',  `/api/cameras/${id}/thingino/motion`, data),
  thinginoMotorMove:  (id, x, y, speed) => request('POST', `/api/cameras/${id}/thingino/motor/move`, { x, y, speed }),
  thinginoMotorStop:     id => request('POST', `/api/cameras/${id}/thingino/motor/stop`),
  thinginoMotorHome:     id => request('POST', `/api/cameras/${id}/thingino/motor/home`),
  thinginoMotorCalibrate: id => request('POST', `/api/cameras/${id}/thingino/motor/calibrate`),
  thinginoMotorPresetGo:   (id, preset) => request('POST', `/api/cameras/${id}/thingino/motor/preset/go`,   { id: preset }),
  thinginoMotorPresetSave: (id, preset) => request('POST', `/api/cameras/${id}/thingino/motor/preset/save`, { id: preset }),
  thinginoGetMotorState:   id => request('GET',  `/api/cameras/${id}/thingino/motor`),
  thinginoGetStream:       id => request('GET',  `/api/cameras/${id}/thingino/stream`),
  thinginoSetStream:    (id, data) => request('PUT',  `/api/cameras/${id}/thingino/stream`, data),
  thinginoGetSystem:       id => request('GET',  `/api/cameras/${id}/thingino/system`),
  thinginoReboot:          id => request('POST', `/api/cameras/${id}/thingino/reboot`),
  thinginoSaveCredentials: (id, api_key) => request('PUT', `/api/cameras/${id}/thingino/credentials`, { api_key }),
  thinginoTestAuth:        id => request('GET', `/api/cameras/${id}/thingino/auth-test`),
};
