import { api } from '../api.js';
import { showToast } from '../app.js';
import { openONVIFDialog } from './camera_dialogs/onvif_dialog.js';
import { openRTSPDialog } from './camera_dialogs/rtsp_dialog.js';

export async function renderCameras(container) {
  container.innerHTML = `
    <div class="section-header">
      <h2>Správa kamer</h2>
      <div style="display:flex;gap:8px">
        <button id="btn-add-onvif" class="btn-primary">+ Přidat ONVIF kameru</button>
        <button id="btn-add-rtsp">+ Přidat RTSP kameru</button>
      </div>
    </div>
    <div id="cam-list"><div class="spinner"></div></div>
    <div class="settings-section" style="margin-top:24px">
      <h3>ONVIF Discovery</h3>
      <button id="btn-discover">🔍 Vyhledat kamery v síti</button>
      <div id="discover-results" style="margin-top:12px"></div>
    </div>
  `;

  let currentGroups = [];
  container.querySelector('#btn-add-onvif').onclick = () => openONVIFDialog(null, refresh, currentGroups);
  container.querySelector('#btn-add-rtsp').onclick = () => openRTSPDialog(null, refresh, currentGroups);
  container.querySelector('#btn-discover').onclick = () => doDiscover(container, currentGroups);

  async function refresh() {
    const list = container.querySelector('#cam-list');
    if (!list) return;
    let cameras = [];
    try { cameras = await api.getCameras(); } catch {}
    if (!cameras.length) {
      list.innerHTML = '<p style="color:var(--text-muted);font-size:.85rem">Žádné kamery. Přidej první kameru pomocí tlačítka výše.</p>';
      return;
    }
    currentGroups = [...new Set(cameras.map(c => c.config.group).filter(Boolean))];
    list.innerHTML = `
      <table>
        <thead><tr><th>Název</th><th>Skupina</th><th>Typ</th><th>Host</th><th>Stav</th><th>Akce</th></tr></thead>
        <tbody>
          ${cameras.map(({ config: c, status: s }) => `
            <tr>
              <td>${c.name}</td>
              <td style="color:var(--text-muted);font-size:.82rem">${c.group || '—'}</td>
              <td>${c.connection_type.toUpperCase()}</td>
              <td>${c.host}${c.connection_type === 'onvif' ? `:${c.onvif_port}` : ''}</td>
              <td>${s?.online
                ? '<span class="badge badge-online">Online</span>'
                : '<span class="badge badge-offline">Offline</span>'}</td>
              <td style="display:flex;gap:6px;flex-wrap:wrap">
                <button data-id="${c.id}" class="btn-live btn-primary">▶ Live</button>
                <button data-id="${c.id}" class="btn-edit">✏ Upravit</button>
                <button data-id="${c.id}" class="btn-delete btn-danger">🗑 Smazat</button>
              </td>
            </tr>
          `).join('')}
        </tbody>
      </table>
    `;
    list.querySelectorAll('.btn-live').forEach(b => {
      b.onclick = () => {
        sessionStorage.setItem('liveCamera', b.dataset.id);
        location.hash = 'live';
      };
    });
    list.querySelectorAll('.btn-edit').forEach(b => {
      b.onclick = () => {
        const { config: c } = cameras.find(cam => cam.config.id === b.dataset.id);
        if (c.connection_type === 'onvif') openONVIFDialog(c, refresh, currentGroups);
        else openRTSPDialog(c, refresh, currentGroups);
      };
    });
    list.querySelectorAll('.btn-delete').forEach(b => {
      b.onclick = async () => {
        if (!confirm('Smazat kameru?')) return;
        try {
          await api.deleteCamera(b.dataset.id);
          showToast('Kamera smazána');
          refresh();
        } catch (e) { showToast(e.message, 'error'); }
      };
    });
  }

  refresh();
}

// ── ONVIF network discovery ───────────────────────────────────────────────────

async function doDiscover(container, groups = []) {
  const btn = container.querySelector('#btn-discover');
  const results = container.querySelector('#discover-results');
  btn.disabled = true;
  results.innerHTML = '<div class="spinner"></div> Hledám kamery v síti…';
  try {
    const found = await api.discoverCameras();
    if (!found.length) {
      results.innerHTML = '<p style="color:var(--text-muted);font-size:.85rem">Žádné kamery nenalezeny.</p>';
    } else {
      results.innerHTML = found.map(c => `
        <div style="display:flex;justify-content:space-between;align-items:center;
                    padding:10px 0;border-bottom:1px solid var(--border)">
          <div>
            <div style="font-size:.9rem">${c.name}</div>
            <div style="font-size:.75rem;color:var(--text-muted)">${c.host}:${c.onvif_port}</div>
          </div>
          <button data-host="${c.host}" data-port="${c.onvif_port}" class="btn-prefill btn-primary">
            + Přidat
          </button>
        </div>
      `).join('');
      results.querySelectorAll('.btn-prefill').forEach(b => {
        b.onclick = () => openONVIFDialog(
          { host: b.dataset.host, onvif_port: parseInt(b.dataset.port) },
          () => container.querySelector('#cam-list')
            && renderCameras(container.closest('#content') || container),
          groups,
        );
      });
    }
  } catch (e) {
    results.innerHTML = `<p style="color:var(--accent-red);font-size:.82rem">${e.message}</p>`;
  }
  btn.disabled = false;
}
