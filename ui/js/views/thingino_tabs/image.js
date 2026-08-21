import { api } from '../../api.js';
import { showToast } from '../../app.js';
import { mkSlider, wireSlider, safeLoad } from '../thingino_helpers.js';

// ── Obraz ─────────────────────────────────────────────────────────────────

export async function renderImage(el, cam) {
  // Response: {param: {current, min, max}} in camera's native scale
  const imaging = await safeLoad(() => api.thinginoGetImaging(cam.id));

  const LABELS = { brightness: 'Jas', contrast: 'Kontrast',
                   saturation: 'Saturace', sharpness: 'Ostrost', hue: 'Odstín' };

  const numParams = Object.keys(LABELS).filter(k => imaging[k] != null);
  const unknownCurrent = numParams.some(k => imaging[k].current == null);

  const slidersHtml = numParams.map(k => {
    const p = imaging[k];
    const mid = Math.round((p.min + p.max) / 2);
    const cur = p.current ?? mid;
    const isInt = p.max > 1;
    const step = isInt ? 1 : 0.01;
    const disp = isInt ? Math.round(cur) : (+cur).toFixed(2);
    return mkSlider(k, LABELS[k], disp, p.min, p.max, step);
  }).join('');

  el.innerHTML = `
    <div class="th-section">
      ${unknownCurrent ? '<p class="th-hint">Kamera nevrátila aktuální hodnoty — slidery jsou na středu rozsahu.</p>' : ''}
      ${slidersHtml}

      <div class="form-actions">
        <button id="btn-save-img" class="btn-primary">💾 Uložit</button>
      </div>
    </div>`;

  numParams.forEach(k => wireSlider(el, k, v => {
    const isInt = imaging[k]?.max > 1;
    el.querySelector(`#val-${k}`).textContent = isInt ? Math.round(+v) : (+v).toFixed(2);
  }));

  el.querySelector('#btn-save-img').onclick = async () => {
    const updates = {};
    numParams.forEach(k => { updates[k] = +el.querySelector(`#f-${k}`).value; });
    try { await api.thinginoSetImaging(cam.id, updates); showToast('Nastavení obrazu uloženo'); }
    catch (e) { showToast(e.message, 'error'); }
  };
}
