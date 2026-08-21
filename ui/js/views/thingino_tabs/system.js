import { api } from '../../api.js';
import { showToast } from '../../app.js';
import { stateGrid, safeLoad } from '../thingino_helpers.js';

// ── Systém ────────────────────────────────────────────────────────────────

export async function renderSystem(el, cam) {
  const info = await safeLoad(() => api.thinginoGetSystem(cam.id));

  el.innerHTML = `
    <div class="th-section">
      <div class="th-state-grid">${Object.keys(info).length ? stateGrid(info) : '<span style="color:var(--text-dim)">Žádná data</span>'}</div>

      <div style="margin-top:20px;padding-top:16px;border-top:1px solid var(--border)">
        <div class="th-sublabel">Správa</div>
        <div style="display:flex;gap:10px">
          <button id="btn-sys-refresh">↺ Obnovit</button>
          <button id="btn-reboot" class="btn-danger">⚡ Restartovat kameru</button>
        </div>
      </div>

      <div style="margin-top:20px;padding-top:16px;border-top:1px solid var(--border)">
        <div class="th-sublabel">Token</div>
        <p class="th-hint" style="margin-bottom:10px">
          Kamera vyžaduje token jako <code>?token=...</code> v každém požadavku.
          Najdi ho v kameře: webové rozhraní → Settings → API nebo v <code>/etc/prudynt-t.cfg</code>.
        </p>
        <div class="form-group">
          <label>Token</label>
          <input id="f-th-apikey" value="${cam.thingino_api_key || ''}"
                 placeholder="např. 64f11fe3…" style="font-family:monospace;font-size:.82rem">
        </div>
        <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap">
          <button id="btn-save-creds" class="btn-primary">💾 Uložit</button>
          <button id="btn-test-creds">🔍 Otestovat připojení</button>
        </div>
        <pre id="auth-test-result" style="display:none;margin-top:10px;font-size:.75rem;
             background:var(--bg-card);border:1px solid var(--border);border-radius:4px;
             padding:8px;white-space:pre-wrap;color:var(--text-secondary)"></pre>
      </div>
    </div>`;

  el.querySelector('#btn-sys-refresh').onclick = () => renderSystem(el, cam);
  el.querySelector('#btn-reboot').onclick = async () => {
    if (!confirm(`Opravdu restartovat kameru „${cam.name}"?`)) return;
    try { await api.thinginoReboot(cam.id); showToast('Restart odeslán. Kamera se restartuje…'); }
    catch (e) { showToast(e.message, 'error'); }
  };
  el.querySelector('#btn-save-creds').onclick = async () => {
    const api_key = el.querySelector('#f-th-apikey').value.trim();
    try {
      await api.thinginoSaveCredentials(cam.id, api_key);
      cam.thingino_api_key = api_key;
      showToast('API klíč uložen');
    } catch (e) { showToast(e.message, 'error'); }
  };

  el.querySelector('#btn-test-creds').onclick = async () => {
    const btn = el.querySelector('#btn-test-creds');
    const pre = el.querySelector('#auth-test-result');
    btn.disabled = true;
    btn.textContent = '⏳ Testuji…';
    pre.style.display = '';
    pre.textContent = 'Čekám na odpověď kamery…';
    try {
      const r = await api.thinginoTestAuth(cam.id);
      pre.textContent = JSON.stringify(r, null, 2);
    } catch (e) {
      pre.textContent = 'Chyba: ' + e.message;
    }
    btn.disabled = false;
    btn.textContent = '🔍 Otestovat připojení';
  };
}
