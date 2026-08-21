import { api } from '../../api.js';
import { showToast } from '../../app.js';

// ── ONVIF Dialog ──────────────────────────────────────────────────────────────

export function openONVIFDialog(existing, onSave, groups = []) {
  const isEdit = !!existing?.id;
  const overlay = document.createElement('div');
  overlay.className = 'panel-overlay';
  overlay.innerHTML = `
    <div class="panel-box" style="width:560px">
      <h3>${isEdit ? 'Upravit ONVIF kameru' : 'Přidat ONVIF kameru'}</h3>

      <!-- Krok 1: přihlašovací údaje -->
      <div id="step-connect">
        <div class="form-row">
          <div class="form-group" style="flex:2">
            <label>Host / IP</label>
            <input id="f-host" value="${existing?.host || ''}" placeholder="192.168.1.100">
          </div>
          <div class="form-group" style="flex:1">
            <label>ONVIF port</label>
            <input id="f-onvif-port" type="number" value="${existing?.onvif_port || 80}">
          </div>
        </div>
        <div class="form-row">
          <div class="form-group">
            <label>Uživatel</label>
            <input id="f-user" value="${existing?.username || ''}">
          </div>
          <div class="form-group">
            <label>Heslo</label>
            <input id="f-pass" type="password" value="${existing?.password || ''}">
          </div>
        </div>
        <div id="connect-error" style="color:var(--accent-red);font-size:.82rem;margin-bottom:10px;display:none"></div>
        <div class="form-actions">
          <button id="btn-connect" class="btn-primary">🔌 Připojit a načíst profily</button>
          <button id="btn-cancel-1">Zrušit</button>
        </div>
      </div>

      <!-- Krok 2: výběr profilů + uložení (skrytý dokud neprobehne probe) -->
      <div id="step-config" style="display:none">
        <div id="device-info" style="
          background:var(--bg-card);border:1px solid var(--border);
          border-radius:6px;padding:10px 14px;margin-bottom:16px;
          font-size:.82rem;color:var(--text-muted)
        "></div>
        <div class="form-row">
          <div class="form-group" style="flex:2">
            <label>Název kamery</label>
            <input id="f-name" value="${existing?.name || ''}" placeholder="Kamera 1">
          </div>
          <div class="form-group" style="flex:1">
            <label>Skupina</label>
            <input id="f-group" list="f-group-list" value="${existing?.group || ''}" placeholder="např. Outdoor">
            <datalist id="f-group-list">${groups.map(g => `<option value="${g}">`).join('')}</datalist>
          </div>
        </div>
        <div class="form-row">
          <div class="form-group">
            <label>Hlavní stream (main)</label>
            <select id="f-main-stream"></select>
          </div>
          <div class="form-group">
            <label>Sub stream (volitelný)</label>
            <select id="f-sub-stream"></select>
          </div>
        </div>
        <div class="form-row" style="margin-top:4px">
          <div class="form-group">
            <label>PTZ</label>
            <select id="f-ptz-control">
              <option value="onvif" ${(existing?.ptz_control || 'onvif') === 'onvif' ? 'selected' : ''}>ONVIF</option>
              <option value="off"   ${existing?.ptz_control === 'off' ? 'selected' : ''}>Vypnuto</option>
            </select>
          </div>
          <div class="form-group">
            <label style="display:flex;gap:8px;align-items:center">
              <input id="f-ts" type="checkbox" ${existing?.timestamp_overlay ? 'checked' : ''}>
              Datum &amp; čas v obrazu
            </label>
          </div>
        </div>
        <div class="form-group" style="margin-top:4px" id="rec-mode-group">
          <label>Nahrávání</label>
          <select id="f-rec-mode">
            <option value="continuous" ${(existing?.recording_mode || 'continuous') === 'continuous' ? 'selected' : ''}>Kontinuální</option>
            <option value="motion"     ${existing?.recording_mode === 'motion' ? 'selected' : ''}>Při pohybu</option>
            <option value="off"       ${existing?.recording_mode === 'off' ? 'selected' : ''}>Vypnuto</option>
          </select>
        </div>
        <div class="form-row" style="margin-top:4px">
          <div class="form-group">
            <label>Detekce pohybu</label>
            <select id="f-motion-detection">
              <option value="onvif" ${(existing?.motion_detection || 'pynvr') === 'onvif' ? 'selected' : ''}>ONVIF (on-device)</option>
              <option value="pynvr" ${(existing?.motion_detection || 'pynvr') === 'pynvr' ? 'selected' : ''}>Nativní (pyNVR)</option>
              <option value="off"   ${existing?.motion_detection === 'off' ? 'selected' : ''}>Vypnuto</option>
            </select>
            <div id="motion-detection-note" style="font-size:.72rem;color:var(--text-muted);margin-top:4px"></div>
          </div>
          <div class="form-group" id="sensitivity-group">
            <label>Citlivost: <span id="sens-val">${existing?.motion_sensitivity != null ? Math.round(existing.motion_sensitivity * 100) : 50}%</span></label>
            <input id="f-sensitivity" type="range" min="0" max="100" value="${existing?.motion_sensitivity != null ? Math.round(existing.motion_sensitivity * 100) : 50}" style="width:100%;accent-color:var(--accent)">
          </div>
        </div>
        <div id="detection-group">
          <div class="form-row" style="margin-top:4px">
            <div class="form-group">
              <label style="display:flex;gap:8px;align-items:center">
                <input id="f-person-det" type="checkbox" ${existing?.person_detection_enabled ? 'checked' : ''}>
                Detekce osob <span style="font-size:.78rem;color:var(--text-muted)">(YOLO)</span>
              </label>
            </div>
            <div class="form-group">
              <label style="display:flex;gap:8px;align-items:center">
                <input id="f-animal-det" type="checkbox" ${existing?.animal_detection_enabled ? 'checked' : ''}>
                Detekce zvířat <span style="font-size:.78rem;color:var(--text-muted)">(YOLO)</span>
              </label>
            </div>
          </div>
        </div>
        <div class="form-row" style="margin-top:4px" id="motion-snap-group">
          <div class="form-group">
            <label style="display:flex;gap:8px;align-items:center">
              <input id="f-motion-snap" type="checkbox" ${existing?.motion_snapshot !== false ? 'checked' : ''}>
              Snapshot při pohybu
            </label>
          </div>
        </div>
        <!-- Thingino credentials – shown only when firmware detected -->
        <div id="thingino-creds" style="display:none">
          <div style="border-top:1px solid var(--border);margin:16px 0 0;padding:14px 0 0">
            <div style="font-size:.82rem;font-weight:600;color:var(--accent);margin-bottom:6px">🏠 Thingino firmware detekován</div>
            <p style="font-size:.8rem;color:var(--text-muted);margin:0 0 10px">
              Zadej token z webového rozhraní kamery (Settings → API).
            </p>
            <div class="form-group">
              <label>Token</label>
              <input id="f-th-apikey" placeholder="např. 64f11fe3…"
                     value="${existing?.thingino_api_key || ''}"
                     style="font-family:monospace;font-size:.82rem">
            </div>
          </div>
        </div>

        <div class="form-actions">
          <button id="btn-save" class="btn-primary">💾 Uložit do config.yaml</button>
          <button id="btn-back">← Zpět</button>
          <button id="btn-cancel-2">Zrušit</button>
        </div>
      </div>
    </div>
  `;
  document.body.appendChild(overlay);

  let probeResult = null;
  let probeProfiles = [];  // uchovává rtsp_url pro každý profil

  overlay.querySelector('#btn-cancel-1').onclick = () => overlay.remove();
  overlay.querySelector('#btn-cancel-2').onclick = () => overlay.remove();
  overlay.addEventListener('click', e => { if (e.target === overlay) overlay.remove(); });

  // Pokud editujeme existující kameru, zobrazíme krok 2 a hned načteme profily v pozadí
  if (isEdit) {
    overlay.querySelector('#btn-connect').textContent = '🔌 Znovu načíst profily';
    showStep2({ device_info: {}, profiles: [], is_thingino: existing?.thingino || false }, existing, overlay);
    const mainSel = overlay.querySelector('#f-main-stream');
    const subSel  = overlay.querySelector('#f-sub-stream');
    mainSel.innerHTML = '<option value="">Načítám profily…</option>';
    subSel.innerHTML  = '<option value="">Načítám profily…</option>';
    (async () => {
      try {
        const resp = await fetch('api/cameras/onvif/probe', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            host: existing.host,
            onvif_port: existing.onvif_port || 80,
            username: existing.username,
            password: existing.password,
          }),
        });
        if (!resp.ok) throw new Error();
        const data = await resp.json();
        probeProfiles = data.profiles || [];
        showStep2(data, existing, overlay);
      } catch {
        // Probe selhal – zobrazíme alespoň uložené tokeny, aby se daly zachovat
        mainSel.innerHTML = existing?.main_stream_profile
          ? `<option value="${existing.main_stream_profile}" selected>${existing.main_stream_profile}</option>`
          : '<option value="">(profily nedostupné)</option>';
        subSel.innerHTML = '<option value="">— bez sub streamu —</option>' +
          (existing?.sub_stream_profile
            ? `<option value="${existing.sub_stream_profile}" selected>${existing.sub_stream_profile}</option>`
            : '');
      }
    })();
  }

  overlay.querySelector('#btn-connect').onclick = async () => {
    const btn = overlay.querySelector('#btn-connect');
    const errEl = overlay.querySelector('#connect-error');
    errEl.style.display = 'none';
    btn.disabled = true;
    btn.textContent = '⏳ Připojuji…';

    const host = overlay.querySelector('#f-host').value.trim();
    const onvifPort = parseInt(overlay.querySelector('#f-onvif-port').value) || 80;
    const username = overlay.querySelector('#f-user').value;
    const password = overlay.querySelector('#f-pass').value;

    if (!host) {
      errEl.textContent = 'Zadej host / IP adresu.';
      errEl.style.display = '';
      btn.disabled = false;
      btn.textContent = '🔌 Připojit a načíst profily';
      return;
    }

    try {
      probeResult = await fetch('api/cameras/onvif/probe', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ host, onvif_port: onvifPort, username, password }),
      });
      if (!probeResult.ok) {
        const err = await probeResult.json().catch(() => ({ detail: probeResult.statusText }));
        throw new Error(err.detail || 'Chyba připojení');
      }
      probeResult = await probeResult.json();
      probeProfiles = probeResult.profiles || [];
      showStep2(probeResult, existing, overlay);
    } catch (e) {
      errEl.textContent = e.message;
      errEl.style.display = '';
    }
    btn.disabled = false;
    btn.textContent = '🔌 Připojit a načíst profily';
  };

  overlay.querySelector('#btn-back').onclick = () => {
    overlay.querySelector('#step-config').style.display = 'none';
    overlay.querySelector('#step-connect').style.display = '';
  };

  // Sensitivity only applies to pyNVR's own frame-diff — and person/animal
  // (YOLO) detection only runs off that same detector's frame captures, so
  // it's tied to the same mode too (see CameraConfig.motion_detection).
  // "Snapshot při pohybu" just needs motion detection to be on at all
  // (either implementation), so it's hidden only for "off".
  function updateMotionVisibility() {
    const mode = overlay.querySelector('#f-motion-detection').value;
    const isPynvr = mode === 'pynvr';
    const g = overlay.querySelector('#sensitivity-group');
    g.style.display = isPynvr ? '' : 'none';
    const dg = overlay.querySelector('#detection-group');
    if (dg) dg.style.display = isPynvr ? '' : 'none';
    const snapGroup = overlay.querySelector('#motion-snap-group');
    if (snapGroup) snapGroup.style.display = mode === 'off' ? 'none' : '';
    const note = overlay.querySelector('#motion-detection-note');
    note.textContent = mode === 'onvif'
      ? 'Kamera sama posílá event při detekci pohybu — nižší zátěž než (pyNVR) detekce.'
      : '';
  }
  overlay.querySelector('#f-motion-detection').addEventListener('change', updateMotionVisibility);
  updateMotionVisibility();

  overlay.querySelector('#f-sensitivity').addEventListener('input', e => {
    overlay.querySelector('#sens-val').textContent = e.target.value + '%';
  });

  overlay.querySelector('#btn-save').onclick = async () => {
    const host = overlay.querySelector('#f-host').value.trim();
    const onvifPort = parseInt(overlay.querySelector('#f-onvif-port').value) || 80;
    const username = overlay.querySelector('#f-user').value;
    const password = overlay.querySelector('#f-pass').value;
    const name = overlay.querySelector('#f-name').value.trim() || host;
    const mainToken = overlay.querySelector('#f-main-stream').value;
    const subToken = overlay.querySelector('#f-sub-stream').value;

    const mainProfile = probeProfiles.find(p => p.token === mainToken);
    const subProfile  = probeProfiles.find(p => p.token === subToken);
    // If a fresh profile probe never loaded (camera unreachable, or the
    // background probe hadn't finished when Save was clicked), the selects
    // fall back to a placeholder/blank option — don't let that silently wipe
    // an already-stored profile token. Once real profiles ARE loaded, an
    // empty selection is a deliberate "no sub stream" choice and is respected.
    const hasFreshProfiles = probeProfiles.length > 0;
    const thinginoVisible = overlay.querySelector('#thingino-creds').style.display !== 'none';
    const data = {
      name,
      connection_type: 'onvif',
      host,
      port: 554,
      username,
      password,
      onvif_port: onvifPort,
      main_stream_profile: mainToken || (hasFreshProfiles ? '' : (existing?.main_stream_profile || '')),
      sub_stream_profile:  subToken  || (hasFreshProfiles ? '' : (existing?.sub_stream_profile  || '')),
      main_stream_rtsp: mainProfile?.rtsp_url || existing?.main_stream_rtsp || '',
      sub_stream_rtsp:  subProfile?.rtsp_url  || existing?.sub_stream_rtsp  || '',
      rtsp_url: '',
      ptz_control: overlay.querySelector('#f-ptz-control').value,
      motion_detection: overlay.querySelector('#f-motion-detection').value,
      person_detection_enabled: overlay.querySelector('#f-person-det').checked,
      animal_detection_enabled: overlay.querySelector('#f-animal-det').checked,
      motion_sensitivity: parseInt(overlay.querySelector('#f-sensitivity').value) / 100,
      recording_mode: overlay.querySelector('#f-rec-mode').value,
      motion_snapshot: overlay.querySelector('#f-motion-snap').checked,
      timestamp_overlay: overlay.querySelector('#f-ts').checked,
      group: overlay.querySelector('#f-group').value.trim(),
      enabled: true,
      thingino: thinginoVisible || existing?.thingino || false,
      thingino_api_key: thinginoVisible ? (overlay.querySelector('#f-th-apikey').value.trim()) : (existing?.thingino_api_key || ''),
    };

    try {
      if (isEdit) {
        await api.updateCamera(existing.id, data);
        showToast('Kamera aktualizována a uložena do config.yaml');
      } else {
        await api.addCamera(data);
        showToast('Kamera přidána a uložena do config.yaml');
      }
      overlay.remove();
      onSave();
    } catch (e) {
      showToast(e.message, 'error');
    }
  };
}

function showStep2(probe, existing, overlay) {
  const { device_info = {}, profiles = [], is_thingino = false } = probe;
  overlay.querySelector('#step-connect').style.display = 'none';
  const step2 = overlay.querySelector('#step-config');
  step2.style.display = '';

  // Device info banner
  const infoEl = overlay.querySelector('#device-info');
  if (device_info.make || device_info.model) {
    infoEl.innerHTML = `
      <strong style="color:var(--accent)">📷 ${device_info.make || ''} ${device_info.model || ''}</strong>
      ${device_info.firmware ? `<span style="margin-left:12px">FW: ${device_info.firmware}</span>` : ''}
      <span style="margin-left:12px;color:var(--accent-green)">✓ Připojeno</span>
    `;
  } else {
    infoEl.style.display = 'none';
  }

  // Pre-fill name if empty
  const nameInput = overlay.querySelector('#f-name');
  if (!nameInput.value && (device_info.make || device_info.model)) {
    nameInput.value = `${device_info.make || ''} ${device_info.model || ''}`.trim();
  }

  // Thingino credentials section
  const thCreds = overlay.querySelector('#thingino-creds');
  const isThingino = is_thingino || existing?.thingino;
  if (isThingino) thCreds.style.display = '';

  // PTZ "thingino" option only exists for cameras with thingino firmware —
  // rebuild the select's options each time so it always matches the current
  // isThingino state (this runs again once the live probe confirms it).
  const ptzSelect = overlay.querySelector('#f-ptz-control');
  const currentPtz = existing?.ptz_control || 'onvif';
  ptzSelect.innerHTML = `
    <option value="onvif">ONVIF</option>
    ${isThingino ? '<option value="thingino">Thingino (motor)</option>' : ''}
    <option value="off">Vypnuto</option>
  `;
  if ([...ptzSelect.options].some(o => o.value === currentPtz)) {
    ptzSelect.value = currentPtz;
  }

  // ONVIF on-device motion works for Thingino too (verified against a real
  // camera: GetServiceCapabilities reports WSPullPointSupport, and a real
  // subscription returns proper MotionAlarm/IsMotion events) — see
  // onvif_events.py's module docstring. Its note text is set by
  // updateMotionVisibility() based on the #f-motion-detection selection.

  // Fill profile dropdowns
  const mainSel = overlay.querySelector('#f-main-stream');
  const subSel = overlay.querySelector('#f-sub-stream');
  mainSel.innerHTML = profiles.length
    ? profiles.map(p => `<option value="${p.token}" ${p.token === existing?.main_stream_profile ? 'selected' : ''}>${p.name || p.token}</option>`).join('')
    : '<option value="">(žádné profily)</option>';
  subSel.innerHTML = '<option value="">— bez sub streamu —</option>' +
    profiles.map(p => `<option value="${p.token}" ${p.token === existing?.sub_stream_profile ? 'selected' : ''}>${p.name || p.token}</option>`).join('');
}
