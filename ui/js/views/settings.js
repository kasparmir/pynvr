import { api } from '../api.js';

const API_KEY_STORAGE = 'pynvr_api_key';

export async function renderSettings(container) {
  let cfg = {};
  try { cfg = await api.getSettings(); } catch (e) {}

  const s = cfg.server || {};
  const g = cfg.go2rtc || {};
  const r = cfg.recording || {};

  container.innerHTML = `
    <div class="section-header"><h2>Nastavení</h2></div>
    <div class="settings-section">
      <h3>Server</h3>
      <div class="form-row">
        <div class="form-group"><label>Host</label><input id="s-host" value="${s.host || '0.0.0.0'}"></div>
        <div class="form-group"><label>Port</label><input id="s-port" type="number" value="${s.port || 8080}"></div>
      </div>
      <div class="form-group">
        <label>API klíč (prázdné = bez autentizace)</label>
        <input id="s-apikey" value="${s.api_key || ''}" placeholder="nastavte pro zapnutí autentizace API">
      </div>
    </div>
    <div class="settings-section">
      <h3>go2rtc</h3>
      <div class="form-group"><label>Cesta k binárce</label><input id="g-binary" value="${g.binary || '/usr/local/bin/go2rtc'}"></div>
      <div class="form-row">
        <div class="form-group"><label>API port</label><input id="g-api" type="number" value="${g.api_port || 1984}"></div>
        <div class="form-group"><label>RTSP port</label><input id="g-rtsp" type="number" value="${g.rtsp_port || 8554}"></div>
        <div class="form-group"><label>WebRTC port</label><input id="g-webrtc" type="number" value="${g.webrtc_port || 8555}"></div>
      </div>
    </div>
    <div class="settings-section">
      <h3>Nahrávání</h3>
      <div class="form-group">
        <label style="display:flex;gap:8px;align-items:center">
          <input id="r-enabled" type="checkbox" ${r.enabled !== false ? 'checked' : ''}> Globálně zapnuto
        </label>
      </div>
      <div class="form-row">
        <div class="form-group"><label>Délka segmentu (s)</label><input id="r-seg" type="number" value="${r.segment_seconds || 900}"></div>
        <div class="form-group"><label>Retence (dny)</label><input id="r-ret" type="number" value="${r.retention_days || 7}"></div>
      </div>
      <div class="form-group"><label>Cesta k nahrávkám</label><input id="r-path" value="${r.path || 'data/recordings'}"></div>
    </div>
    <div class="form-actions">
      <button id="btn-save" class="btn-primary">Uložit nastavení</button>
    </div>
    <div id="save-msg" style="margin-top:10px;font-size:.85rem;color:var(--accent-green);display:none">Uloženo.</div>
  `;

  container.querySelector('#btn-save').onclick = async () => {
    const data = {
      server: {
        host: container.querySelector('#s-host').value,
        port: parseInt(container.querySelector('#s-port').value),
        api_key: container.querySelector('#s-apikey').value,
      },
      go2rtc: {
        binary: container.querySelector('#g-binary').value,
        api_port: parseInt(container.querySelector('#g-api').value),
        rtsp_port: parseInt(container.querySelector('#g-rtsp').value),
        webrtc_port: parseInt(container.querySelector('#g-webrtc').value),
        config_path: g.config_path || 'data/go2rtc.yaml',
      },
      recording: {
        enabled: container.querySelector('#r-enabled').checked,
        segment_seconds: parseInt(container.querySelector('#r-seg').value),
        retention_days: parseInt(container.querySelector('#r-ret').value),
        path: container.querySelector('#r-path').value,
      },
    };
    try {
      await api.saveSettings(data);
      // Keep our own key in sync so we don't immediately lock ourselves out
      // of the next request once the server starts requiring it.
      if (data.server.api_key) localStorage.setItem(API_KEY_STORAGE, data.server.api_key);
      else localStorage.removeItem(API_KEY_STORAGE);
      toast('Nastavení uloženo');
    } catch (e) {
      toast(e.message, 'error');
    }
  };

  function toast(msg, type = 'success') {
    const tc = document.getElementById('toast-container');
    if (!tc) return;
    const t = document.createElement('div');
    t.className = `toast ${type}`;
    t.textContent = msg;
    tc.appendChild(t);
    setTimeout(() => t.remove(), 3000);
  }
}
