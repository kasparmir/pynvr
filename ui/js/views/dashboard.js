import { api } from '../api.js';
import { negotiateWebRTC } from '../webrtc.js';
import { openONVIFDialog } from './camera_dialogs/onvif_dialog.js';
import { openRTSPDialog } from './camera_dialogs/rtsp_dialog.js';

// ── Tile size (dashboard "zoom") ──────────────────────────────────────────
const TILE_SIZES  = [190, 240, 290, 380, 480];
const TILE_LABELS = ['XS', 'S', 'M', 'L', 'XL'];
const TILE_SIZE_KEY = 'pynvr_dashboard_tile_min';

// ── Live mode (global — applies to every card at once) ────────────────────
const LIVE_MODE_KEY = 'pynvr_dashboard_live_mode';

// negotiateWebRTC (see ../webrtc.js for why: same-origin SDP proxy through
// our own backend rather than go2rtc's own WS signaling/stream.html) throws
// if no track arrives in time — almost always a transient connection race,
// so retry a couple times before giving up on a tile.
const WEBRTC_MAX_RETRIES = 2;

export async function renderDashboard(container) {
  container.innerHTML = `
    <div class="section-header">
      <h2>Dashboard</h2>
      <div class="dash-controls">
        <div class="tab-group" id="live-mode-control" title="Živý náhled pro všechny kamery">
          <button id="live-mode-off">📷 Snímky</button>
          <button id="live-mode-on">🔴 Live</button>
        </div>
        <div class="tile-size-control" title="Velikost dlaždic">
          <button id="tile-smaller" title="Zmenšit dlaždice">－</button>
          <span id="tile-size-label">M</span>
          <button id="tile-bigger" title="Zvětšit dlaždice">＋</button>
        </div>
        <button onclick="location.hash='cameras'">+ Přidat kameru</button>
      </div>
    </div>
    <div id="cam-grid"></div>
  `;

  // Clicking anywhere on a tile opens the camera, same as its "Otevřít
  // kameru" button — delegated once on the (stable) grid root so it keeps
  // working across renderGrid() rebuilds.
  container.querySelector('#cam-grid').addEventListener('click', (e) => {
    if (e.target.closest('.btn-edit-tile')) return; // handled by its own listener below
    const card = e.target.closest('[data-id]');
    if (!card) return;
    sessionStorage.setItem('liveCamera', card.dataset.id);
    location.hash = 'live';
  });

  container.querySelector('#cam-grid').addEventListener('click', (e) => {
    const btn = e.target.closest('.btn-edit-tile');
    if (!btn) return;
    e.stopPropagation();
    const cam = cameras.find(c => c.config.id === btn.dataset.id)?.config;
    if (!cam) return;
    const groups = [...new Set(cameras.map(c => c.config.group).filter(Boolean))];
    const onSaved = () => loadAll();
    if (cam.connection_type === 'onvif') openONVIFDialog(cam, onSaved, groups);
    else openRTSPDialog(cam, onSaved, groups);
  });

  // ── Tile size wiring ───────────────────────────────────────────────────
  let tileIdx = (() => {
    const saved = parseInt(localStorage.getItem(TILE_SIZE_KEY) || '', 10);
    const i = TILE_SIZES.indexOf(saved);
    return i >= 0 ? i : 2; // default: M
  })();

  function applyTileSize() {
    container.style.setProperty('--cam-tile-min', `${TILE_SIZES[tileIdx]}px`);
    const label = container.querySelector('#tile-size-label');
    if (label) label.textContent = TILE_LABELS[tileIdx];
    const smaller = container.querySelector('#tile-smaller');
    const bigger = container.querySelector('#tile-bigger');
    if (smaller) smaller.disabled = tileIdx === 0;
    if (bigger) bigger.disabled = tileIdx === TILE_SIZES.length - 1;
  }

  container.querySelector('#tile-smaller').onclick = () => {
    if (tileIdx === 0) return;
    tileIdx--;
    localStorage.setItem(TILE_SIZE_KEY, TILE_SIZES[tileIdx]);
    applyTileSize();
  };
  container.querySelector('#tile-bigger').onclick = () => {
    if (tileIdx === TILE_SIZES.length - 1) return;
    tileIdx++;
    localStorage.setItem(TILE_SIZE_KEY, TILE_SIZES[tileIdx]);
    applyTileSize();
  };
  applyTileSize();

  // ── Live mode wiring ─────────────────────────────────────────────────────
  let globalLiveMode = localStorage.getItem(LIVE_MODE_KEY) === '1';
  const peerConnections = new Map(); // camera id -> RTCPeerConnection, so we can .close() them

  async function startLiveForCard(card, attempt = 0) {
    const camId = card.dataset.id;
    const wrap = card.querySelector('.snapshot-wrap');
    const video = card.querySelector('.live-video');
    if (!wrap || !video) return;
    wrap.classList.add('live-mode');
    try {
      // Prefer the sub stream for the dashboard grid — lower resolution/
      // bitrate is plenty for a small tile and cheaper for go2rtc to push to
      // several tiles at once; fall back to main when there's no sub stream.
      const urls = await api.getStreamUrls(camId);
      if (!globalLiveMode) return; // toggled off again while this was in flight
      const pc = await negotiateWebRTC(camId, video, urls.has_sub);
      if (!globalLiveMode) { pc.close(); return; } // ditto, checked again after negotiation
      peerConnections.set(camId, pc);
    } catch (e) {
      // See the comment on WEBRTC_TRACK_TIMEOUT_MS in ../webrtc.js — this is
      // almost always transient contention, so retry a couple times before
      // giving up.
      if (attempt < WEBRTC_MAX_RETRIES && globalLiveMode) {
        console.warn('Live preview retry', attempt + 1, 'for', camId, e);
        startLiveForCard(card, attempt + 1);
        return;
      }
      console.error('Live preview failed for', camId, e);
      wrap.classList.remove('live-mode');
    }
  }

  function stopLiveForCard(card) {
    const camId = card.dataset.id;
    const wrap = card.querySelector('.snapshot-wrap');
    if (wrap) wrap.classList.remove('live-mode');
    const pc = peerConnections.get(camId);
    if (pc) { pc.close(); peerConnections.delete(camId); }
    const video = card.querySelector('.live-video');
    if (video) { video.srcObject = null; }
    swapSnapshot(card); // pull a fresh snapshot right away instead of waiting for the next tick
  }

  function applyLiveModeToAllCards() {
    const root = container.querySelector('#cam-grid');
    if (!root) return;
    root.querySelectorAll('[data-id]').forEach(card => {
      if (globalLiveMode) startLiveForCard(card);
      else stopLiveForCard(card);
    });
  }

  function setGlobalLiveMode(on) {
    globalLiveMode = on;
    localStorage.setItem(LIVE_MODE_KEY, on ? '1' : '0');
    container.querySelector('#live-mode-off').classList.toggle('active', !on);
    container.querySelector('#live-mode-on').classList.toggle('active', on);
    applyLiveModeToAllCards();
  }

  container.querySelector('#live-mode-off').onclick = () => setGlobalLiveMode(false);
  container.querySelector('#live-mode-on').onclick  = () => setGlobalLiveMode(true);
  container.querySelector('#live-mode-off').classList.toggle('active', !globalLiveMode);
  container.querySelector('#live-mode-on').classList.toggle('active', globalLiveMode);

  let cameras = [];

  async function loadAll() {
    try { cameras = await api.getCameras(); } catch (e) { console.error(e); }
    renderGrid();
  }

  function buildOverlayDots(status, config) {
    return `
      <div class="status-dot ${status?.online ? 'online' : 'offline'}"></div>
      ${status?.recording ? '<div class="status-dot recording"></div>' : ''}
      ${config?.motion_detection !== 'off' && status?.motion ? '<div class="status-dot motion"></div>' : ''}
    `;
  }

  function buildStatusBadges(status, config) {
    return `
      ${status?.online    ? '<span class="badge badge-online">Online</span>'     : '<span class="badge badge-offline">Offline</span>'}
      ${status?.recording ? '<span class="badge badge-recording">Nahrává</span>' : ''}
      ${config?.motion_detection !== 'off' && status?.motion ? '<span class="badge badge-motion">Pohyb</span>' : ''}
    `;
  }

  function buildMotionBadge(status, config) {
    // Separate from the small dot in .snapshot-overlays — a readable badge
    // right on the tile itself, visible in both snapshot and live mode.
    if (!(config?.motion_detection !== 'off' && status?.motion)) return '';
    return `<div class="motion-badge">⚡ Pohyb</div>`;
  }

  function buildCard(cam, status) {
    return `
      <div class="snapshot-wrap">
        <img class="snapshot active" src="api/cameras/${cam.id}/snapshot?t=${Date.now()}" alt="${cam.name}">
        <img class="snapshot" src="" alt="" aria-hidden="true">
        <div class="snapshot-placeholder">📷</div>
        <video class="live-video" muted autoplay playsinline></video>
        <div class="live-badge">LIVE</div>
        <div class="motion-badge-slot">${buildMotionBadge(status, cam)}</div>
        <div class="snapshot-overlays">${buildOverlayDots(status, cam)}</div>
      </div>
      <div class="card-body">
        <div class="card-title">${cam.name}</div>
        <div class="status-row">${buildStatusBadges(status, cam)}</div>
        <div class="card-actions">
          <button onclick="location.hash='live';sessionStorage.setItem('liveCamera','${cam.id}')">⛶ Otevřít kameru</button>
          <button class="btn-edit-tile" data-id="${cam.id}">✏ Upravit</button>
        </div>
      </div>
    `;
  }

  function makeCard(cam, status) {
    const card = document.createElement('div');
    card.className = 'camera-card';
    card.dataset.id = cam.id;
    card.innerHTML = buildCard(cam, status);
    return card;
  }

  function renderGroup(parent, groupName, items) {
    const section = document.createElement('div');
    section.className = 'camera-group';

    if (groupName !== null) {
      const n = items.length;
      const countLabel = n === 1 ? '1 kamera' : n < 5 ? `${n} kamery` : `${n} kamer`;
      const hdr = document.createElement('div');
      hdr.className = 'group-header';
      hdr.innerHTML = `<h3>${groupName}</h3><span class="group-count">${countLabel}</span>`;
      section.appendChild(hdr);
    }

    const grid = document.createElement('div');
    grid.className = 'camera-grid';
    items.forEach(({ config: cam, status }) => grid.appendChild(makeCard(cam, status)));
    section.appendChild(grid);
    parent.appendChild(section);
  }

  function renderGrid() {
    const root = container.querySelector('#cam-grid');
    if (!root) return;
    // Rebuilding the DOM drops any live <video> elements — close the matching
    // peer connections first so they don't keep streaming into nowhere.
    peerConnections.forEach(pc => pc.close());
    peerConnections.clear();
    root.innerHTML = '';

    if (!cameras.length) {
      root.innerHTML = `
        <div class="empty-state">
          <div class="big-icon">📹</div>
          <p>Žádné kamery nejsou nakonfigurované.</p>
          <button onclick="location.hash='cameras'">Přidej první kameru →</button>
        </div>
      `;
      return;
    }

    const hasGroups = cameras.some(c => c.config.group);
    if (!hasGroups) {
      // flat grid — no group headers
      const grid = document.createElement('div');
      grid.className = 'camera-grid';
      cameras.forEach(({ config: cam, status }) => grid.appendChild(makeCard(cam, status)));
      root.appendChild(grid);
    } else {
      // Collect and order groups (preserve insertion order, ungrouped last)
      const groupMap = new Map();
      const ungrouped = [];
      cameras.forEach(entry => {
        const g = entry.config.group || '';
        if (!g) { ungrouped.push(entry); return; }
        if (!groupMap.has(g)) groupMap.set(g, []);
        groupMap.get(g).push(entry);
      });

      groupMap.forEach((items, name) => renderGroup(root, name, items));
      if (ungrouped.length) renderGroup(root, null, ungrouped);
    }

    if (globalLiveMode) applyLiveModeToAllCards();
  }

  // ── Snapshot double-buffer swap ───────────────────────────────────────────

  function swapSnapshot(card) {
    const [cur, nxt] = card.querySelectorAll('.snapshot-wrap .snapshot');
    if (!cur || !nxt) return;
    const active = cur.classList.contains('active') ? cur : nxt;
    const idle   = active === cur ? nxt : cur;

    const newSrc = `api/cameras/${card.dataset.id}/snapshot?t=${Date.now()}`;
    idle.onload = () => {
      idle.classList.add('active');
      active.classList.remove('active');
    };
    idle.onerror = () => { idle.src = ''; };
    idle.src = newSrc;
  }

  function updateCardStatus(card, status) {
    const config = cameras.find(c => c.config.id === card.dataset.id)?.config;
    const overlays = card.querySelector('.snapshot-overlays');
    if (overlays) overlays.innerHTML = buildOverlayDots(status, config);
    const statusRow = card.querySelector('.status-row');
    if (statusRow) statusRow.innerHTML = buildStatusBadges(status, config);
    const motionSlot = card.querySelector('.motion-badge-slot');
    if (motionSlot) motionSlot.innerHTML = buildMotionBadge(status, config);
  }

  // ── Refresh loop ──────────────────────────────────────────────────────────

  function structureKey(cams) {
    return cams.map(c => `${c.config.id}|${c.config.group || ''}`).join(',');
  }

  let tick = 0;

  async function refresh() {
    tick++;
    const root = container.querySelector('#cam-grid');
    if (!root) return;

    if (tick % 2 === 0) {
      try {
        const prevKey = structureKey(cameras);
        cameras = await api.getCameras();
        if (structureKey(cameras) !== prevKey) {
          renderGrid();
          return;
        }
        cameras.forEach(({ config: cam, status }) => {
          const card = root.querySelector(`[data-id="${cam.id}"]`);
          if (card) updateCardStatus(card, status);
        });
      } catch (_) {}
    }

    if (!globalLiveMode) {
      root.querySelectorAll('[data-id]').forEach(card => swapSnapshot(card));
    }
  }

  await loadAll(); // renderGrid() (called from here) already applies live mode if it's on

  const refreshId = setInterval(refresh, 5000);

  const obs = new MutationObserver(() => {
    if (!document.contains(container)) {
      clearInterval(refreshId);
      peerConnections.forEach(pc => pc.close());
      peerConnections.clear();
      obs.disconnect();
    }
  });
  obs.observe(document.body, { childList: true, subtree: true });
}
