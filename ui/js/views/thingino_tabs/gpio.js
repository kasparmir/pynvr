import { api } from '../../api.js';
import { showToast } from '../../app.js';
import { safeLoad } from '../thingino_helpers.js';

// ── GPIO ─────────────────────────────────────────────────────────────────

// Quick-toggle definitions: [api_pin, label, api_set_fn]
const GPIO_QUICK = [
  ['status',  'Status LED',          (cam, on) => api.thinginoSetStatusLed(cam.id, on)],
  ['white',   'Bílá LED',            (cam, on) => api.thinginoSetWhiteLed(cam.id, on)],
  ['spk',     'Bzučák / reproduktor',(cam, on) => api.thinginoSetSpeaker(cam.id, on)],
  ['ir850',   'IR LED 850 nm',       (cam, on) => api.thinginoSetIrLed(cam.id, on)],
  ['ircut',   'IR-cut filtr',        (cam, day) => api.thinginoSetIrCut(cam.id, day)],
];

// Maps GPIO quick-pin name → heartbeat state field that carries its current value.
const PIN_STATE_KEY = {
  ircut:    'ircut_state',
  ir850:    'ir850_state',
  ir940:    'ir940_state',
  white:    'white_state',
  spk:      'spk_enabled',
  mic:      'mic_enabled',
  daynight: 'daynight_mode',
  status:   'status_state',
};

/**
 * cam = camera config object.
 * gpioOverrides = mutable {pin: bool} map owned by the caller (renderThinginoSection),
 * scoped to one open camera panel — remembers user-set pin state until heartbeat confirms it.
 */
export async function renderGpio(el, cam, gpioOverrides) {
  const [gpioMap, state] = await Promise.all([
    safeLoad(() => api.thinginoGetGpioMap(cam.id)),
    safeLoad(() => api.thinginoState(cam.id)),
  ]);
  // ir850 uses 0/255; treat any non-zero truthy value as on
  const isOn = v => !!v && v !== '0' && v !== 0;

  const quickHtml = GPIO_QUICK
    .filter(([pin]) => pin in gpioMap)
    .map(([pin, label]) => {
      const sk = PIN_STATE_KEY[pin];
      let val;
      if (sk !== undefined && sk in state) {
        val = state[sk];
        delete gpioOverrides[pin]; // heartbeat confirmed — clear override
      } else if (pin in gpioOverrides) {
        val = gpioOverrides[pin] ? 1 : 0;
      } else {
        val = gpioMap[pin];
      }
      return mkGpioToggle(pin, label, isOn(val));
    })
    .join('');

  el.innerHTML = `
    <div class="th-section">
      <div class="th-sublabel">Rychlé výstupy</div>
      <div class="gpio-quick-grid" id="gpio-quick-grid">
        ${quickHtml || '<p class="th-hint">Žádné ovladatelné GPIO piny nenalezeny.</p>'}
      </div>

      <div class="th-sublabel" style="margin-top:20px">Přímé GPIO</div>
      <p class="th-hint" style="margin-bottom:10px">
        Dostupné piny: <code>${Object.keys(gpioMap).join(', ') || '—'}</code>
      </p>
      <div class="form-row">
        <div class="form-group">
          <label>Název pinu</label>
          <input id="f-gpio-pin" list="gpio-pin-list" placeholder="${Object.keys(gpioMap)[0] || 'ircut'}">
          <datalist id="gpio-pin-list">
            ${Object.keys(gpioMap).map(p => `<option value="${p}">`).join('')}
          </datalist>
        </div>
        <div class="form-group" style="flex:0 0 120px">
          <label>Hodnota</label>
          <select id="f-gpio-val">
            <option value="1">1 — zapnuto</option>
            <option value="0">0 — vypnuto</option>
            <option value="t">t — přepnout</option>
          </select>
        </div>
        <div class="form-group" style="flex:0 0 auto;align-self:flex-end;margin-bottom:16px">
          <button id="btn-gpio-raw" class="btn-primary">Nastavit</button>
        </div>
      </div>
      <div id="gpio-raw-result" style="font-size:.8rem;color:var(--text-secondary)"></div>

      <div class="th-sublabel" style="margin-top:20px">Stav GPIO</div>
      <div class="th-state-grid">${stateGpio(state)}</div>
    </div>`;

  el.querySelectorAll('.gpio-toggle-btn').forEach(btn => {
    btn.onclick = async () => {
      const pin = btn.dataset.pin;
      const newVal = btn.dataset.on !== 'true';
      const toggle = GPIO_QUICK.find(([p]) => p === pin);
      btn.disabled = true;
      try {
        if (toggle) {
          await toggle[2](cam, newVal);
        } else {
          await api.thinginoSetGpio(cam.id, { [pin]: newVal ? 1 : 0 });
        }
        gpioOverrides[pin] = newVal;
        btn.dataset.on = String(newVal);
        btn.className = `gpio-toggle-btn ${newVal ? 'btn-primary' : ''}`;
        btn.textContent = newVal ? '✓ Zapnuto' : '○ Vypnuto';
        showToast(`${pin}: ${newVal ? 'zapnuto' : 'vypnuto'}`);
      } catch (e) {
        showToast(e.message, 'error');
      } finally {
        btn.disabled = false;
      }
    };
  });

  el.querySelector('#btn-gpio-raw').onclick = async () => {
    const pin = el.querySelector('#f-gpio-pin').value.trim();
    const val = el.querySelector('#f-gpio-val').value;
    if (!pin) { showToast('Zadej název pinu', 'error'); return; }
    try {
      await api.thinginoSetGpio(cam.id, { [pin]: val });
      if (val !== 't') gpioOverrides[pin] = val === '1';
      el.querySelector('#gpio-raw-result').textContent = `OK: ${pin} = ${val}`;
      showToast(`GPIO ${pin} = ${val}`);
    } catch (e) {
      el.querySelector('#gpio-raw-result').textContent = `Chyba: ${e.message}`;
      showToast(e.message, 'error');
    }
  };
}

function mkGpioToggle(pin, label, isOn) {
  return `
    <div class="gpio-quick-item">
      <span class="gpio-quick-label">${label}</span>
      <button class="gpio-toggle-btn ${isOn ? 'btn-primary' : ''}" data-pin="${pin}" data-on="${isOn}">
        ${isOn ? '✓ Zapnuto' : '○ Vypnuto'}
      </button>
    </div>`;
}

function stateGpio(state) {
  const entries = Object.entries(PIN_STATE_KEY)
    .filter(([, field]) => field in state && state[field] !== undefined)
    .map(([pin, field]) => {
      const v = state[field];
      const on = !!v && v !== 0 && v !== '0';
      return `<div class="th-state-item">
        <span class="th-state-key">${pin}</span>
        <span style="color:${on?'var(--green)':'var(--text-secondary)'}">${on?'✓ 1':'○ 0'}</span>
      </div>`;
    });
  return entries.length ? entries.join('') : '<span style="color:var(--text-dim)">Žádné GPIO hodnoty v heartbeatu</span>';
}
