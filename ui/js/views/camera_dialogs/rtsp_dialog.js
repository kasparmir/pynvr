import { api } from '../../api.js';
import { showToast } from '../../app.js';

// ── RTSP Dialog ───────────────────────────────────────────────────────────────

export function openRTSPDialog(existing, onSave, groups = []) {
  const isEdit = !!existing?.id;
  const overlay = document.createElement('div');
  overlay.className = 'panel-overlay';
  overlay.innerHTML = `
    <div class="panel-box" style="width:480px">
      <h3>${isEdit ? 'Upravit RTSP kameru' : 'Přidat RTSP kameru'}</h3>
      <div class="form-row">
        <div class="form-group" style="flex:2">
          <label>Název</label>
          <input id="f-name" value="${existing?.name || ''}" placeholder="Kamera 1">
        </div>
        <div class="form-group" style="flex:1">
          <label>Skupina</label>
          <input id="f-group" list="f-group-list" value="${existing?.group || ''}" placeholder="např. Indoor">
          <datalist id="f-group-list">${groups.map(g => `<option value="${g}">`).join('')}</datalist>
        </div>
      </div>
      <div class="form-group">
        <label>RTSP URL</label>
        <input id="f-rtsp" value="${existing?.rtsp_url || ''}" placeholder="rtsp://user:pass@192.168.1.100:554/stream">
      </div>
      <div class="form-group">
        <label>Host / IP <span style="color:var(--text-muted);font-weight:400">(pro metadata)</span></label>
        <input id="f-host" value="${existing?.host || ''}" placeholder="192.168.1.100">
      </div>
      <div class="form-group">
        <label style="display:flex;gap:8px;align-items:center">
          <input id="f-ts" type="checkbox" ${existing?.timestamp_overlay ? 'checked' : ''}>
          Datum &amp; čas v obrazu
        </label>
      </div>
      <div class="form-group">
        <label>Nahrávání</label>
        <select id="f-rec-mode">
          <option value="continuous" ${(existing?.recording_mode || 'continuous') === 'continuous' ? 'selected' : ''}>Kontinuální</option>
          <option value="motion"     ${existing?.recording_mode === 'motion' ? 'selected' : ''}>Při pohybu</option>
          <option value="off"       ${existing?.recording_mode === 'off' ? 'selected' : ''}>Vypnuto</option>
        </select>
      </div>
      <div class="form-row">
        <div class="form-group">
          <label>Detekce pohybu</label>
          <select id="f-motion-detection">
            <option value="pynvr" ${(existing?.motion_detection || 'pynvr') === 'pynvr' ? 'selected' : ''}>Nativní (pyNVR)</option>
            <option value="off"   ${existing?.motion_detection === 'off' ? 'selected' : ''}>Vypnuto</option>
          </select>
          <div style="font-size:.72rem;color:var(--text-muted);margin-top:4px">
            ONVIF on-device detekce vyžaduje ONVIF připojení — u čisté RTSP kamery není k dispozici.
          </div>
        </div>
        <div class="form-group" id="sensitivity-group">
          <label>Citlivost: <span id="sens-val">${existing?.motion_sensitivity != null ? Math.round(existing.motion_sensitivity * 100) : 50}%</span></label>
          <input id="f-sensitivity" type="range" min="0" max="100" value="${existing?.motion_sensitivity != null ? Math.round(existing.motion_sensitivity * 100) : 50}" style="width:100%;accent-color:var(--accent)">
        </div>
      </div>
      <div id="detection-group">
        <div class="form-row">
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
      <div class="form-row" id="motion-snap-group">
        <div class="form-group">
          <label style="display:flex;gap:8px;align-items:center">
            <input id="f-motion-snap" type="checkbox" ${existing?.motion_snapshot !== false ? 'checked' : ''}>
            Snapshot při pohybu
          </label>
        </div>
      </div>
      <div class="form-actions">
        <button id="btn-save" class="btn-primary">💾 Uložit do config.yaml</button>
        <button id="btn-cancel">Zrušit</button>
      </div>
    </div>
  `;
  document.body.appendChild(overlay);
  overlay.querySelector('#btn-cancel').onclick = () => overlay.remove();
  overlay.addEventListener('click', e => { if (e.target === overlay) overlay.remove(); });

  function updateMotionVisibility() {
    const mode = overlay.querySelector('#f-motion-detection').value;
    const isPynvr = mode === 'pynvr';
    const g = overlay.querySelector('#sensitivity-group');
    g.style.display = isPynvr ? '' : 'none';
    const dg = overlay.querySelector('#detection-group');
    if (dg) dg.style.display = isPynvr ? '' : 'none';
    const snapGroup = overlay.querySelector('#motion-snap-group');
    if (snapGroup) snapGroup.style.display = mode === 'off' ? 'none' : '';
  }
  overlay.querySelector('#f-motion-detection').addEventListener('change', updateMotionVisibility);
  updateMotionVisibility();

  overlay.querySelector('#f-sensitivity').addEventListener('input', e => {
    overlay.querySelector('#sens-val').textContent = e.target.value + '%';
  });

  overlay.querySelector('#btn-save').onclick = async () => {
    const name = overlay.querySelector('#f-name').value.trim();
    const rtspUrl = overlay.querySelector('#f-rtsp').value.trim();
    if (!name || !rtspUrl) { showToast('Vyplň název a RTSP URL', 'error'); return; }

    const data = {
      name,
      connection_type: 'rtsp',
      host: overlay.querySelector('#f-host').value.trim() || rtspUrl,
      port: 554,
      username: '', password: '',
      rtsp_url: rtspUrl,
      main_stream_rtsp: rtspUrl,
      sub_stream_rtsp: '',
      onvif_port: 80,
      main_stream_profile: '', sub_stream_profile: '',
      ptz_control: 'off',
      motion_detection: overlay.querySelector('#f-motion-detection').value,
      person_detection_enabled: overlay.querySelector('#f-person-det').checked,
      animal_detection_enabled: overlay.querySelector('#f-animal-det').checked,
      motion_sensitivity: parseInt(overlay.querySelector('#f-sensitivity').value) / 100,
      recording_mode: overlay.querySelector('#f-rec-mode').value,
      motion_snapshot: overlay.querySelector('#f-motion-snap').checked,
      timestamp_overlay: overlay.querySelector('#f-ts').checked,
      group: overlay.querySelector('#f-group').value.trim(),
      enabled: true,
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
    } catch (e) { showToast(e.message, 'error'); }
  };
}
