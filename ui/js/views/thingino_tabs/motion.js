import { api } from '../../api.js';
import { showToast } from '../../app.js';
import { mkSlider, wireSlider, safeLoad } from '../thingino_helpers.js';

// ── Pohyb ─────────────────────────────────────────────────────────────────

export async function renderMotion(el, cam) {
  const cur = await safeLoad(() => api.thinginoGetMotion(cam.id));
  const sens = Math.min(5, Math.max(1, cur.sensitivity || 3));

  el.innerHTML = `
    <div class="th-section">
      <div class="th-notice">
        Toto je nativní detekce pohybu kamery (Thingino). pyNVR vlastní detekce
        se nastavuje v konfiguraci kamery a funguje nezávisle.
      </div>

      <label class="th-check" style="margin-bottom:14px;font-size:13.5px">
        <input type="checkbox" id="f-mot-on" ${cur.enabled ? 'checked' : ''}> Povolena
      </label>

      ${mkSlider('mot-sens', 'Citlivost (1–5)', sens, 1, 5)}

      <div class="form-group" style="max-width:200px">
        <label>Klid po triggeru (s)</label>
        <input type="number" id="f-mot-cool" value="${cur.cooldown_time || 5}" min="1" max="3600">
      </div>

      <div class="th-sublabel" style="margin-top:16px">Oznámení</div>
      <div class="th-row" style="flex-wrap:wrap;gap:16px;margin-bottom:14px">
        <label class="th-check"><input type="checkbox" id="f-mot-email"    ${cur.send2email    ? 'checked' : ''}> Email</label>
        <label class="th-check"><input type="checkbox" id="f-mot-ftp"      ${cur.send2ftp      ? 'checked' : ''}> FTP</label>
        <label class="th-check"><input type="checkbox" id="f-mot-telegram" ${cur.send2telegram ? 'checked' : ''}> Telegram</label>
      </div>

      <div class="form-group">
        <label>Oblast detekce (ROI) <span style="color:var(--text-secondary);font-weight:400;font-size:11px">WIDTHxHEIGHTxX_OFFSETxY_OFFSET</span></label>
        <input id="f-mot-roi" value="${cur.roi || ''}" placeholder="1920x1080x0x0">
      </div>

      <div class="form-actions">
        <button id="btn-save-motion" class="btn-primary">💾 Uložit</button>
      </div>
    </div>`;

  wireSlider(el, 'mot-sens');

  el.querySelector('#btn-save-motion').onclick = async () => {
    const data = {
      enabled:       el.querySelector('#f-mot-on').checked,
      sensitivity:   +el.querySelector('#f-mot-sens').value,
      cooldown_time: +el.querySelector('#f-mot-cool').value,
      send2email:    el.querySelector('#f-mot-email').checked,
      send2ftp:      el.querySelector('#f-mot-ftp').checked,
      send2telegram: el.querySelector('#f-mot-telegram').checked,
    };
    const roi = el.querySelector('#f-mot-roi').value.trim();
    if (roi) data.roi = roi;
    try { await api.thinginoSetMotion(cam.id, data); showToast('Nastavení pohybu uloženo'); }
    catch (e) { showToast(e.message, 'error'); }
  };
}
