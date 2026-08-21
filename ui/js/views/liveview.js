import { api } from '../api.js';
import { negotiateWebRTC } from '../webrtc.js';
import { renderPTZ } from '../components/ptz_joystick.js';
import { renderThinginoSection, renderThinginoMotor } from './thingino.js';
import { openONVIFDialog } from './camera_dialogs/onvif_dialog.js';
import { openRTSPDialog } from './camera_dialogs/rtsp_dialog.js';

// negotiateWebRTC (see ../webrtc.js) throws if no track arrives in time —
// almost always transient connection contention, so retry before giving up.
const WEBRTC_MAX_RETRIES = 2;

export async function renderLiveView(container) {
  let cameras = [];
  try { cameras = await api.getCameras(); } catch (e) { console.error(e); }

  const savedId = sessionStorage.getItem('liveCamera') || (cameras[0]?.config?.id ?? '');
  sessionStorage.removeItem('liveCamera');

  if (!cameras.length) {
    container.innerHTML = `
      <div class="section-header"><h2>Live View</h2></div>
      <div class="empty-state">
        <div class="big-icon">🎥</div>
        <p>Žádné kamery. Přidej kameru v sekci Správa kamer.</p>
        <button onclick="location.hash='cameras'">Přidat kameru</button>
      </div>
    `;
    return;
  }

  container.innerHTML = `
    <div class="section-header"><h2>Live View</h2></div>
    <div class="liveview-layout">
      <div class="player-wrapper">
        <div class="player-toolbar">
          <select id="cam-select">
            ${cameras.map(({ config: c }) =>
              `<option value="${c.id}" ${c.id === savedId ? 'selected' : ''}>${c.name}</option>`
            ).join('')}
          </select>
          <div id="sub-toggle" class="tab-group" style="display:none">
            <button id="btn-main" class="active">Main</button>
            <button id="btn-sub">Sub</button>
          </div>
          <div class="tab-group">
            <button id="btn-webrtc" class="active">WebRTC</button>
            <button id="btn-hls">HLS</button>
          </div>
          <button id="btn-edit-cam" title="Upravit konfiguraci kamery">✏ Upravit</button>
          <button id="btn-reload" title="Obnovit přehrávání (pomůže, když se video nespustí)" style="padding:7px 10px">🔄</button>
          <button id="btn-fullscreen" title="Fullscreen" style="padding:7px 10px">⛶</button>
        </div>
        <div id="player-area" style="position:relative">
          <div class="stream-placeholder">Načítám…</div>
        </div>
        <div id="stream-info" class="player-info"></div>
        <div id="motion-bar" class="motion-bar" style="display:none">
          <div class="motion-col">
            <div class="motion-col-label">Pohyb</div>
            <div id="motion-indicator" class="motion-col-state state-idle">Klid</div>
          </div>
          <div class="motion-col-sep" id="person-sep" style="display:none"></div>
          <div class="motion-col" id="person-col" style="display:none">
            <div class="motion-col-label">Osoba</div>
            <div id="person-indicator" class="motion-col-state state-no">—</div>
          </div>
          <div class="motion-col-sep" id="animal-sep" style="display:none"></div>
          <div class="motion-col" id="animal-col" style="display:none">
            <div class="motion-col-label">Zvíře</div>
            <div id="animal-indicator" class="motion-col-state state-no">—</div>
          </div>
        </div>
      </div>
      <div id="ptz-area"></div>
    </div>
    <div id="thingino-section" style="margin-top:16px"></div>
  `;

  let currentMode = 'webrtc';
  let currentSub = false;
  let currentUrls = null;
  let currentCam = null;
  let tsIntervalId = null;
  let motionPollId = null;
  let currentPC = null;      // active RTCPeerConnection for WebRTC mode, if any
  let webrtcGeneration = 0;  // invalidates in-flight negotiations after a mode/camera switch

  // ── Fullscreen — celý player-area, aby overlay byl vidět ─────────────────
  container.querySelector('#btn-fullscreen').onclick = () => {
    container.querySelector('#player-area')?.requestFullscreen?.();
  };

  // ── Upravit konfiguraci aktuální kamery ───────────────────────────────────
  container.querySelector('#btn-edit-cam').onclick = () => {
    const cfg = currentCam?.config;
    if (!cfg) return;
    const groups = [...new Set(cameras.map(c => c.config.group).filter(Boolean))];
    const onSaved = async () => {
      try { cameras = await api.getCameras(); } catch (e) { console.error(e); }
      loadCamera(cfg.id);
    };
    if (cfg.connection_type === 'onvif') openONVIFDialog(cfg, onSaved, groups);
    else openRTSPDialog(cfg, onSaved, groups);
  };

  container.querySelector('#btn-webrtc').onclick = () => { currentMode = 'webrtc'; renderPlayer(); };
  container.querySelector('#btn-hls').onclick    = () => { currentMode = 'hls';    renderPlayer(); };

  // WebRTC mode already retries itself on a failed/stuck negotiation (see
  // startWebRTCPlayer); HLS mode's hls.js instance is a third-party player
  // we don't have the same visibility into. Either way, a manual "just try
  // again" is a useful fallback the user can reach for directly.
  container.querySelector('#btn-reload').onclick = () => renderPlayer();
  container.querySelector('#btn-main').onclick   = () => { currentSub = false; updateSubToggle(); renderPlayer(); };
  container.querySelector('#btn-sub').onclick    = () => { currentSub = true;  updateSubToggle(); renderPlayer(); };

  function updateSubToggle() {
    container.querySelector('#btn-main').classList.toggle('active', !currentSub);
    container.querySelector('#btn-sub').classList.toggle('active',  currentSub);
  }

  // ── Timestamp overlay ────────────────────────────────────────────────────

  function startTimestamp(playerArea) {
    stopTimestamp();
    const el = document.createElement('div');
    el.className = 'ts-overlay';
    playerArea.appendChild(el);

    function tick() {
      const now = new Date();
      const p = n => String(n).padStart(2, '0');
      el.textContent = `${p(now.getDate())}.${p(now.getMonth()+1)}.${now.getFullYear()} `
                     + `${p(now.getHours())}:${p(now.getMinutes())}:${p(now.getSeconds())}`;
    }
    tick();
    tsIntervalId = setInterval(tick, 1000);
  }

  function stopTimestamp() {
    if (tsIntervalId) { clearInterval(tsIntervalId); tsIntervalId = null; }
    container.querySelector('.ts-overlay')?.remove();
  }

  // ── Motion polling ───────────────────────────────────────────────────────

  async function pollMotion() {
    if (!currentCam) return;
    try {
      const states = await api.getMotionStatus();
      const entry = states[currentCam.config.id];
      const bar = container.querySelector('#motion-bar');
      if (!bar) return;
      const active = !!entry?.enabled;
      bar.style.display = active ? '' : 'none';
      if (!active) return;

      const motionEl = container.querySelector('#motion-indicator');
      if (motionEl) {
        motionEl.className = entry.motion ? 'motion-col-state state-active' : 'motion-col-state state-idle';
        motionEl.textContent = entry.motion ? 'Detekován' : 'Klid';
      }

      const showCol = (colId, sepId, detected) => {
        const col = container.querySelector(colId);
        const sep = container.querySelector(sepId);
        if (!col) return;
        col.style.display = '';
        if (sep) sep.style.display = '';
        const el = col.querySelector('.motion-col-state');
        if (el) {
          el.className = detected ? 'motion-col-state state-yes' : 'motion-col-state state-no';
          el.textContent = detected ? 'Ano' : '—';
        }
      };
      const hideCol = (colId, sepId) => {
        const col = container.querySelector(colId);
        const sep = container.querySelector(sepId);
        if (col) col.style.display = 'none';
        if (sep) sep.style.display = 'none';
      };

      if (entry.person_detection) showCol('#person-col', '#person-sep', entry.person_detected);
      else hideCol('#person-col', '#person-sep');
      if (entry.animal_detection) showCol('#animal-col', '#animal-sep', entry.animal_detected);
      else hideCol('#animal-col', '#animal-sep');
    } catch (_) {}
  }

  function startMotionPoll() {
    stopMotionPoll();
    pollMotion();
    motionPollId = setInterval(pollMotion, 4000);
  }

  function stopMotionPoll() {
    if (motionPollId) { clearInterval(motionPollId); motionPollId = null; }
  }

  // ── WebRTC lifecycle ─────────────────────────────────────────────────────
  // webrtcGeneration invalidates any in-flight negotiation started before a
  // mode/camera switch or a page-away — without it, a slow negotiation that
  // finally resolves after the user already moved on could still assign
  // itself to currentPC (leaking a connection nothing ever closes) or, worse,
  // attach a track to a <video> element that's since been replaced.
  function closeWebRTC() {
    webrtcGeneration++;
    if (currentPC) { currentPC.close(); currentPC = null; }
  }

  // ── Cleanup on navigation ─────────────────────────────────────────────────

  const obs = new MutationObserver(() => {
    if (!document.contains(container)) {
      stopTimestamp();
      stopMotionPoll();
      closeWebRTC();
      obs.disconnect();
    }
  });
  obs.observe(document.body, { childList: true, subtree: true });

  // ── Camera loading ────────────────────────────────────────────────────────

  async function loadCamera(camId) {
    currentCam = cameras.find(c => c.config.id === camId) || null;
    const playerArea = container.querySelector('#player-area');
    const info = container.querySelector('#stream-info');
    const thinginoEl = container.querySelector('#thingino-section');
    const ptzArea = container.querySelector('#ptz-area');

    currentSub = false;
    updateSubToggle();
    stopTimestamp();
    closeWebRTC();
    playerArea.innerHTML = `<div class="stream-placeholder"><span class="spinner"></span> Načítám stream…</div>`;
    info.textContent = '';
    thinginoEl.innerHTML = '';
    ptzArea.innerHTML = '';

    const cfg = currentCam?.config;

    // Thingino obecná sekce (night mode, image, gpio…) — nezávislá na volbě PTZ
    if (cfg?.thingino) {
      renderThinginoSection(thinginoEl, cfg);
    }

    // PTZ implementace podle cfg.ptz_control: "onvif" | "thingino" | "off".
    // "thingino" dává smysl (a je v dialogu nabízené) jen pro cfg.thingino kamery.
    const ptzControl = cfg?.ptz_control || 'onvif';
    if (cfg?.thingino && ptzControl === 'thingino') {
      renderThinginoMotor(ptzArea, cfg);
    }
    const showPTZ = ptzControl === 'onvif';

    try {
      currentUrls = await api.getStreamUrls(camId);
    } catch (e) {
      playerArea.innerHTML = streamError('Nelze načíst URL streamu: ' + e.message);
      return;
    }

    try {
      const health = await api.getStreamHealth();
      if (!health.reachable) {
        playerArea.innerHTML = streamError(
          `go2rtc ${health.running ? 'běží, ale nereaguje na API' : 'neběží'}.<br>
           Zkontroluj cestu k binárce v Nastavení.`
        );
        info.textContent = `RTSP: ${currentUrls.rtsp}`;
        if (showPTZ) renderPTZ(ptzArea, cfg);
        startMotionPoll();
        return;
      }
    } catch (_) {}

    const subToggle = container.querySelector('#sub-toggle');
    if (subToggle) subToggle.style.display = currentUrls.has_sub ? '' : 'none';

    info.textContent = `RTSP: ${currentUrls.rtsp}`;
    renderPlayer();
    if (showPTZ) renderPTZ(ptzArea, cfg);
    startMotionPoll();
  }

  // ── Player rendering ──────────────────────────────────────────────────────

  function renderPlayer() {
    if (!currentUrls) return;
    const playerArea = container.querySelector('#player-area');

    container.querySelector('#btn-webrtc').classList.toggle('active', currentMode === 'webrtc');
    container.querySelector('#btn-hls').classList.toggle('active', currentMode === 'hls');

    stopTimestamp();
    closeWebRTC();

    const hlsUrl = currentSub ? currentUrls.hls_sub : currentUrls.hls;

    if (currentMode === 'webrtc') {
      startWebRTCPlayer();
    } else {
      playerArea.innerHTML = `
        <video id="hls-video" controls autoplay muted playsinline
          style="width:100%;aspect-ratio:16/9;border-radius:var(--radius);background:#000;display:block">
        </video>
        <div id="hls-error" style="display:none;padding:10px;color:var(--red);font-size:.82rem"></div>
      `;
      initHLS(hlsUrl);
    }

    // Timestamp overlay — přidá se JAKO POSLEDNÍ do player-area
    if (currentCam?.config?.timestamp_overlay) {
      startTimestamp(playerArea);
    }
  }

  // Real WebRTC via our own backend's SDP proxy — see ../webrtc.js. Used to
  // be an <iframe src="..."> straight into go2rtc's own stream.html page,
  // which negotiates over go2rtc's internal WS/trickle-ICE signaling; that
  // page is plain black with no error UI, so an occasional silent failure
  // there was indistinguishable from a slow-but-working connection. This
  // path is the one that's actually hardened (track-arrival timeout +
  // retry) and already proven reliable on the dashboard.
  async function startWebRTCPlayer(attempt = 0, generation = ++webrtcGeneration, video = null) {
    if (!video) {
      const playerArea = container.querySelector('#player-area');
      playerArea.innerHTML = `
        <video id="webrtc-video" autoplay muted playsinline controls
          style="width:100%;aspect-ratio:16/9;border-radius:var(--radius);background:#000;display:block">
        </video>
      `;
      video = container.querySelector('#webrtc-video');
    }
    const camId = currentCam?.config?.id;
    if (!camId || !video) return;

    try {
      const pc = await negotiateWebRTC(camId, video, currentSub);
      if (generation !== webrtcGeneration) { pc.close(); return; } // superseded while this was in flight
      currentPC = pc;
    } catch (e) {
      if (generation !== webrtcGeneration) return; // ditto
      if (attempt < WEBRTC_MAX_RETRIES) {
        console.warn('Live view WebRTC retry', attempt + 1, 'for', camId, e);
        return startWebRTCPlayer(attempt + 1, generation, video);
      }
      console.error('Live view WebRTC failed for', camId, e);
      const playerArea = container.querySelector('#player-area');
      if (playerArea) {
        playerArea.innerHTML = streamError(
          'Nelze spustit WebRTC přenos (kamera nebo go2rtc neodpovídá). Zkus 🔄 Obnovit nebo přepni na HLS.'
        );
      }
    }
  }

  function initHLS(hlsUrl) {
    const video = container.querySelector('#hls-video');
    if (!video) return;

    if (video.canPlayType('application/vnd.apple.mpegurl')) {
      video.src = hlsUrl;
      return;
    }

    function startHLS() {
      const Hls = window.Hls;
      if (!Hls.isSupported()) { showHLSError('HLS není podporován. Zkus WebRTC.'); return; }
      const hls = new Hls({ enableWorker: false });
      hls.loadSource(hlsUrl);
      hls.attachMedia(video);
      hls.on(Hls.Events.ERROR, (_, data) => {
        if (data.fatal) showHLSError('HLS chyba: ' + data.details);
      });
    }

    if (window.Hls) {
      startHLS();
    } else {
      const s = document.createElement('script');
      s.src = 'https://cdn.jsdelivr.net/npm/hls.js@1/dist/hls.min.js';
      s.onload = startHLS;
      s.onerror = () => showHLSError('Nelze načíst hls.js. Zkus WebRTC.');
      document.head.appendChild(s);
    }
  }

  function showHLSError(msg) {
    const el = container.querySelector('#hls-error');
    if (el) { el.textContent = msg; el.style.display = ''; }
  }

  function streamError(html) {
    return `<div class="stream-error"><div class="err-icon">⚠</div><div class="err-msg">${html}</div></div>`;
  }

  // ── Init ──────────────────────────────────────────────────────────────────

  loadCamera(savedId || cameras[0]?.config?.id);

  container.querySelector('#cam-select')?.addEventListener('change', e => {
    loadCamera(e.target.value);
  });
}
