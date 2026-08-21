import { api } from '../../api.js';
import { stateGrid, safeLoad } from '../thingino_helpers.js';

// ── Stav ─────────────────────────────────────────────────────────────────

export async function renderState(el, cam) {
  const state = await safeLoad(() => api.thinginoState(cam.id));
  if (!Object.keys(state).length) {
    el.innerHTML = `<div class="th-empty">Kamera nevrátila stav. Zkontrolujte připojení nebo firmware.</div>`;
    return;
  }
  el.innerHTML = `
    <div class="th-section">
      <div class="th-state-grid">${stateGrid(state)}</div>
      <div style="margin-top:14px">
        <button id="btn-refresh-state">↺ Obnovit</button>
      </div>
    </div>`;
  el.querySelector('#btn-refresh-state').onclick = () => renderState(el, cam);
}
