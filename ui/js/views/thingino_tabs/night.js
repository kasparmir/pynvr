import { api } from '../../api.js';
import { showToast } from '../../app.js';
import { safeLoad } from '../thingino_helpers.js';

// ── Noc / IR ─────────────────────────────────────────────────────────────

export async function renderNight(el, cam) {
  const state = await safeLoad(() => api.thinginoState(cam.id));
  const nightOn  = state.daynight_mode === 'night' || state.daynight_mode === 1;
  const irLedOn  = state.ir850_state === 255 || state.ir850_state === 1 || state.ir850_state === true;
  const irCutDay = state.ircut_state === 1 || state.ircut_state === true;

  el.innerHTML = `
    <div class="th-section">

      <div class="th-subsection">
        <div class="th-sublabel">Noční režim</div>
        <div class="th-btn-group">
          <button id="btn-day"   class="${!nightOn ? 'btn-primary' : ''}">☀ Den</button>
          <button id="btn-night" class="${nightOn  ? 'btn-primary' : ''}">🌙 Noc</button>
          <button id="btn-auto">🔄 Auto</button>
        </div>
        <p class="th-hint">Přepne IR LED, IR-cut filtr a profil ISP najednou.</p>
      </div>

      <div class="th-subsection">
        <div class="th-sublabel">IR LED</div>
        <div class="th-btn-group">
          <button id="btn-led-on"  class="${irLedOn  ? 'btn-primary' : ''}">💡 Zapnout</button>
          <button id="btn-led-off" class="${!irLedOn ? 'btn-primary' : ''}">💡 Vypnout</button>
        </div>
      </div>

      <div class="th-subsection">
        <div class="th-sublabel">IR-cut filtr (mechanický)</div>
        <div class="th-btn-group">
          <button id="btn-cut-day"   class="${irCutDay  ? 'btn-primary' : ''}">☀ Den (filtr IN)</button>
          <button id="btn-cut-night" class="${!irCutDay ? 'btn-primary' : ''}">🌙 Noc (filtr OUT)</button>
        </div>
        <p class="th-hint">Den = filtr blokuje IR → barevný obraz. Noc = filtr propouští IR → větší citlivost.</p>
      </div>

    </div>`;

  const btn = id => el.querySelector(id);
  btn('#btn-day').onclick   = () => setNight(el, cam, false);
  btn('#btn-night').onclick = () => setNight(el, cam, true);
  btn('#btn-auto').onclick  = async () => {
    try { await api.thinginoSetNightAuto(cam.id); showToast('Automatický přechod aktivní'); }
    catch (e) { showToast(e.message, 'error'); }
  };
  btn('#btn-led-on').onclick  = () => setIrLed(el, cam, true);
  btn('#btn-led-off').onclick = () => setIrLed(el, cam, false);
  btn('#btn-cut-day').onclick   = () => setIrCut(el, cam, true);
  btn('#btn-cut-night').onclick = () => setIrCut(el, cam, false);
}

async function setNight(el, cam, on) {
  try {
    await api.thinginoSetNight(cam.id, on);
    showToast(on ? 'Noční režim' : 'Denní režim');
    el.querySelector('#btn-day').className   = !on ? 'btn-primary' : '';
    el.querySelector('#btn-night').className = on  ? 'btn-primary' : '';
    setTimeout(() => renderNight(el, cam), 900);
  } catch (e) { showToast(e.message, 'error'); }
}
async function setIrLed(el, cam, on) {
  try {
    await api.thinginoSetIrLed(cam.id, on);
    showToast(`IR LED ${on ? 'zapnuta' : 'vypnuta'}`);
    el.querySelector('#btn-led-on').className  = on  ? 'btn-primary' : '';
    el.querySelector('#btn-led-off').className = !on ? 'btn-primary' : '';
    setTimeout(() => renderNight(el, cam), 900);
  } catch (e) { showToast(e.message, 'error'); }
}
async function setIrCut(el, cam, day) {
  try {
    await api.thinginoSetIrCut(cam.id, day);
    showToast(`IR-cut: ${day ? 'denní' : 'noční'} poloha`);
    el.querySelector('#btn-cut-day').className   = day  ? 'btn-primary' : '';
    el.querySelector('#btn-cut-night').className = !day ? 'btn-primary' : '';
    setTimeout(() => renderNight(el, cam), 900);
  } catch (e) { showToast(e.message, 'error'); }
}
