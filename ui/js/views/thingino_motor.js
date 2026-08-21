import { api } from '../api.js';
import { showToast } from '../app.js';

/**
 * Render standalone motor controls into `container` for a Thingino camera.
 * cam = camera config object (must have .id)
 */
export function renderThinginoMotor(container, cam) {
  container.innerHTML = `
    <div class="ptz-panel">
      <div style="font-size:.85rem;color:var(--accent);font-weight:600">Ovládání motoru</div>
      <div style="display:flex;gap:16px;align-items:flex-start;flex-wrap:wrap">
        <div class="motor-pad">
          <div></div>
          <button class="motor-btn" data-x="0" data-y="1" title="Nahoru">↑</button>
          <div></div>
          <button class="motor-btn" data-x="-1" data-y="0" title="Vlevo">←</button>
          <button class="motor-btn motor-center" id="btn-mstop" title="Stop">⏹</button>
          <button class="motor-btn" data-x="1" data-y="0" title="Vpravo">→</button>
          <div></div>
          <button class="motor-btn" data-x="0" data-y="-1" title="Dolů">↓</button>
          <div></div>
        </div>
        <div style="flex:1;min-width:120px;display:flex;flex-direction:column;gap:10px">
          <div class="ptz-speed">
            <label>Kroků: <span id="steps-val">40</span></label>
            <input type="range" id="f-steps" min="1" max="200" value="40">
          </div>
          <div class="ptz-speed">
            <label>Rychlost: <span id="speed-val">100</span></label>
            <input type="range" id="f-speed" min="1" max="100" value="100">
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap">
            <button id="btn-mhome">🏠 Domácí pozice</button>
            <button id="btn-mcal">📐 Kalibrovat</button>
          </div>
        </div>
      </div>
      <div>
        <div style="font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:1px;color:var(--text-dim);margin-bottom:8px">Presety</div>
        <div class="motor-presets">
          ${[0,1,2,3,4].map(i => `
            <div class="motor-preset-cell">
              <span class="motor-preset-num">#${i}</span>
              <button class="btn-p-go"   data-p="${i}">▶</button>
              <button class="btn-p-save" data-p="${i}">💾</button>
            </div>`).join('')}
        </div>
      </div>
      <div id="motor-log" class="th-log"></div>
    </div>
  `;

  const inp = container.querySelector('#f-speed');
  const valEl = container.querySelector('#val-speed');
  inp.addEventListener('input', () => { valEl.textContent = inp.value; });

  const stepsInp = container.querySelector('#f-steps');
  stepsInp.addEventListener('input', () => {
    container.querySelector('#steps-val').textContent = stepsInp.value;
  });

  const steps = () => +container.querySelector('#f-steps').value || 40;
  const speed = () => +container.querySelector('#f-speed').value || 100;
  const log   = msg => { container.querySelector('#motor-log').textContent = msg; };

  container.querySelectorAll('.motor-btn[data-x]').forEach(btn => {
    btn.onclick = async () => {
      const x = +btn.dataset.x * steps();
      const y = +btn.dataset.y * steps();
      try { await api.thinginoMotorMove(cam.id, x, y, speed()); log(`Pohyb x=${x} y=${y}`); }
      catch (e) { showToast(e.message, 'error'); }
    };
  });

  container.querySelector('#btn-mstop').onclick = async () => {
    try { await api.thinginoMotorStop(cam.id); log('Zastaveno'); }
    catch (e) { showToast(e.message, 'error'); }
  };
  container.querySelector('#btn-mhome').onclick = async () => {
    try { await api.thinginoMotorHome(cam.id); log('Jede na domácí pozici…'); showToast('Motor → domů'); }
    catch (e) { showToast(e.message, 'error'); }
  };
  container.querySelector('#btn-mcal').onclick = async () => {
    if (!confirm('Spustit kalibraci? Motor projede celý rozsah pohybu.')) return;
    try { await api.thinginoMotorCalibrate(cam.id); log('Kalibrace probíhá…'); showToast('Kalibrace spuštěna'); }
    catch (e) { showToast(e.message, 'error'); }
  };
  container.querySelectorAll('.btn-p-go').forEach(b => {
    b.onclick = async () => {
      try { await api.thinginoMotorPresetGo(cam.id, +b.dataset.p); log(`Preset #${b.dataset.p} načten`); }
      catch (e) { showToast(e.message, 'error'); }
    };
  });
  container.querySelectorAll('.btn-p-save').forEach(b => {
    b.onclick = async () => {
      try { await api.thinginoMotorPresetSave(cam.id, +b.dataset.p); showToast(`Preset #${b.dataset.p} uložen`); }
      catch (e) { showToast(e.message, 'error'); }
    };
  });
}
