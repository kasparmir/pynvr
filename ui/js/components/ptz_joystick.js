import { api } from '../api.js';

export function renderPTZ(container, cam) {
  if (cam.ptz_control !== 'onvif') {
    container.innerHTML = `<div class="card" style="color:var(--text-muted);font-size:.85rem">PTZ není povoleno pro tuto kameru.</div>`;
    return;
  }

  let speed = 0.5;
  let presets = [];

  container.innerHTML = `
    <div class="card ptz-panel">
      <div style="font-size:.85rem;color:var(--accent);margin-bottom:10px;font-weight:600">PTZ Ovládání</div>
      <div class="ptz-grid">
        <button class="ptz-btn" data-pan="-1" data-tilt="1">↖</button>
        <button class="ptz-btn" data-pan="0" data-tilt="1">↑</button>
        <button class="ptz-btn" data-pan="1" data-tilt="1">↗</button>
        <button class="ptz-btn" data-pan="-1" data-tilt="0">←</button>
        <button class="ptz-btn stop-btn" data-pan="0" data-tilt="0">⏹</button>
        <button class="ptz-btn" data-pan="1" data-tilt="0">→</button>
        <button class="ptz-btn" data-pan="-1" data-tilt="-1">↙</button>
        <button class="ptz-btn" data-pan="0" data-tilt="-1">↓</button>
        <button class="ptz-btn" data-pan="1" data-tilt="-1">↘</button>
      </div>
      <div class="ptz-zoom" style="margin-top:10px">
        <span>Zoom</span>
        <button class="ptz-zoom-btn" data-zoom="1">＋</button>
        <button class="ptz-zoom-btn" data-zoom="-1">－</button>
      </div>
      <div class="ptz-speed" style="margin-top:10px">
        <label>Rychlost: <span id="speed-val">0.5</span></label>
        <input type="range" id="speed-slider" min="0.1" max="1" step="0.1" value="0.5">
      </div>
      <div style="margin-top:12px">
        <button id="btn-home">🏠 Domácí pozice</button>
      </div>
      <div style="margin-top:12px" id="presets-area">
        <div class="form-group">
          <label>Preset</label>
          <select id="preset-select"><option>Načítám…</option></select>
        </div>
        <button id="btn-goto-preset">Přejít</button>
      </div>
    </div>
  `;

  container.querySelector('#speed-slider').addEventListener('input', e => {
    speed = parseFloat(e.target.value);
    container.querySelector('#speed-val').textContent = speed.toFixed(1);
  });

  container.querySelectorAll('.ptz-btn:not(.stop-btn)').forEach(btn => {
    const pan = parseFloat(btn.dataset.pan);
    const tilt = parseFloat(btn.dataset.tilt);
    btn.addEventListener('pointerdown', e => {
      btn.setPointerCapture(e.pointerId);
      api.ptzMove(cam.id, { action: 'move', pan, tilt, zoom: 0, speed }).catch(() => {});
    });
    btn.addEventListener('pointerup', () => api.ptzStop(cam.id).catch(() => {}));
    btn.addEventListener('pointerleave', () => api.ptzStop(cam.id).catch(() => {}));
  });

  container.querySelector('.stop-btn').addEventListener('click', () => {
    api.ptzStop(cam.id).catch(() => {});
  });

  container.querySelectorAll('.ptz-zoom-btn').forEach(btn => {
    const zoom = parseFloat(btn.dataset.zoom);
    btn.addEventListener('pointerdown', e => {
      btn.setPointerCapture(e.pointerId);
      api.ptzMove(cam.id, { action: 'move', pan: 0, tilt: 0, zoom, speed }).catch(() => {});
    });
    btn.addEventListener('pointerup', () => api.ptzStop(cam.id).catch(() => {}));
    btn.addEventListener('pointerleave', () => api.ptzStop(cam.id).catch(() => {}));
  });

  container.querySelector('#btn-home').addEventListener('click', () => {
    api.ptzHome(cam.id).catch(() => {});
  });

  container.querySelector('#btn-goto-preset').addEventListener('click', () => {
    const token = container.querySelector('#preset-select').value;
    if (token) api.ptzPreset(cam.id, token).catch(() => {});
  });

  api.getPresets(cam.id).then(ps => {
    presets = ps;
    const sel = container.querySelector('#preset-select');
    if (!ps.length) {
      sel.innerHTML = '<option value="">Žádné presety</option>';
    } else {
      sel.innerHTML = ps.map(p => `<option value="${p.token}">${p.name}</option>`).join('');
    }
  }).catch(() => {
    container.querySelector('#preset-select').innerHTML = '<option value="">Chyba načítání</option>';
  });
}
