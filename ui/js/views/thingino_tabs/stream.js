import { api } from '../../api.js';
import { showToast } from '../../app.js';
import { safeLoad } from '../thingino_helpers.js';

// ── Stream ────────────────────────────────────────────────────────────────

export async function renderStream(el, cam) {
  const raw = await safeLoad(() => api.thinginoGetStream(cam.id));
  const v0 = raw.video0 || raw || {};
  const v1 = raw.video1 || {};

  el.innerHTML = `
    <div class="th-section">
      <div class="th-sublabel">Hlavní stream (video0)</div>
      ${streamForm('s0', v0)}
      <div class="th-sublabel" style="margin-top:20px">Sub stream (video1)</div>
      ${streamForm('s1', v1)}
      <div class="form-actions">
        <button id="btn-save-stream" class="btn-primary">💾 Uložit</button>
      </div>
    </div>`;

  el.querySelector('#btn-save-stream').onclick = async () => {
    const save = async (idx, pfx) => {
      const codec   = el.querySelector(`#f-codec-${pfx}`).value;
      const res     = el.querySelector(`#f-res-${pfx}`).value.trim();
      const fps     = +el.querySelector(`#f-fps-${pfx}`).value || undefined;
      const bitrate = +el.querySelector(`#f-bitrate-${pfx}`).value || undefined;
      const [w, h]  = res.split('x').map(Number);
      if (codec || (w && h) || fps || bitrate) {
        await api.thinginoSetStream(cam.id, {
          stream:  idx,
          codec:   codec || undefined,
          width:   w || undefined,
          height:  h || undefined,
          fps, bitrate,
        });
      }
    };
    try { await save(0, 's0'); await save(1, 's1'); showToast('Konfigurace streamu uložena'); }
    catch (e) { showToast(e.message, 'error'); }
  };
}

function streamForm(pfx, d) {
  const res = d.resolution || d.size ||
    (d.width && d.height ? `${d.width}x${d.height}` : '');
  const codec = (d.codec || '').toLowerCase();
  return `
    <div class="form-row">
      <div class="form-group">
        <label>Kodek</label>
        <select id="f-codec-${pfx}">
          <option value="">— nezměnit —</option>
          <option value="h264" ${codec==='h264'?'selected':''}>H.264</option>
          <option value="h265" ${codec==='h265'?'selected':''}>H.265</option>
        </select>
      </div>
      <div class="form-group">
        <label>Rozlišení</label>
        <input id="f-res-${pfx}" value="${res}" placeholder="1920x1080">
      </div>
    </div>
    <div class="form-row">
      <div class="form-group">
        <label>FPS</label>
        <input type="number" id="f-fps-${pfx}" value="${d.fps||d.framerate||''}" placeholder="25" min="1" max="120">
      </div>
      <div class="form-group">
        <label>Bitrate (kbps)</label>
        <input type="number" id="f-bitrate-${pfx}" value="${d.bitrate||''}" placeholder="2048" min="128">
      </div>
    </div>`;
}
