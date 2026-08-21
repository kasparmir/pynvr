import { api } from '../api.js';

export async function renderRecordings(container) {
  let cameras = [];
  try { cameras = await api.getCameras(); } catch (e) {}

  container.innerHTML = `
    <div class="section-header"><h2>Nahrávky</h2></div>
    <div class="tab-group" style="margin-bottom:16px">
      <button id="tab-rec" class="active">📹 Nahrávky</button>
      <button id="tab-snap">📷 Snapshoty pohybu</button>
    </div>
    <div id="tab-content"></div>
  `;

  const tabContent = container.querySelector('#tab-content');

  container.querySelector('#tab-rec').onclick = () => {
    container.querySelector('#tab-rec').classList.add('active');
    container.querySelector('#tab-snap').classList.remove('active');
    renderRecordingsTab(tabContent, cameras);
  };
  container.querySelector('#tab-snap').onclick = () => {
    container.querySelector('#tab-snap').classList.add('active');
    container.querySelector('#tab-rec').classList.remove('active');
    renderSnapshotsTab(tabContent, cameras);
  };

  renderRecordingsTab(tabContent, cameras);
}

// ── Recordings tab ────────────────────────────────────────────────────────────

function renderRecordingsTab(container, cameras) {
  container.innerHTML = `
    <div class="recordings-layout">
      <div class="card">
        <div class="form-group">
          <label>Kamera</label>
          <select id="rec-cam-select">
            ${cameras.map(({ config: c }) => `<option value="${c.id}">${c.name}</option>`).join('')}
          </select>
        </div>
        <div id="calendar-area" style="margin-top:12px"></div>
      </div>
      <div>
        <div id="recordings-list"></div>
        <div id="video-player" style="margin-top:16px;display:none">
          <video id="player-vid" controls style="width:100%;border-radius:8px;background:#000"></video>
        </div>
      </div>
    </div>
  `;

  let selectedDate = null;
  let currentCamId = cameras[0]?.config?.id;

  async function loadDates(camId) {
    let dates = [];
    try { dates = await api.getRecordingDates(camId); } catch (_) {}
    renderCalendar(container.querySelector('#calendar-area'), dates, selectedDate, date => {
      selectedDate = date;
      loadRecordings(camId, date);
      loadDates(camId);
    });
  }

  async function loadRecordings(camId, date) {
    const list = container.querySelector('#recordings-list');
    list.innerHTML = '<div class="spinner"></div>';
    let files = [];
    try { files = await api.getRecordings(camId, date); } catch (_) {}
    if (!files.length) {
      list.innerHTML = `<p style="color:var(--text-muted);font-size:.85rem">Žádné nahrávky pro ${date || 'vybraný den'}.</p>`;
      return;
    }
    list.innerHTML = files.map(f => `
      <div class="recording-item">
        <div>
          <div style="font-size:.9rem">${f.filename}</div>
          <div style="font-size:.75rem;color:var(--text-muted)">${new Date(f.started_at).toLocaleTimeString('cs-CZ')} · ${formatBytes(f.size_bytes)}</div>
        </div>
        <div style="display:flex;gap:6px">
          <button data-url="${f.url}" class="btn-play">▶</button>
          <a href="${f.url}" download="${f.filename}"><button>⬇</button></a>
          <button data-cam="${camId}" data-file="${f.filename}" class="btn-del btn-danger">🗑</button>
        </div>
      </div>
    `).join('');
    list.querySelectorAll('.btn-play').forEach(b => {
      b.onclick = () => {
        const vid = container.querySelector('#video-player');
        const el = container.querySelector('#player-vid');
        vid.style.display = '';
        el.src = b.dataset.url;
        el.play();
        el.scrollIntoView({ behavior: 'smooth' });
      };
    });
    list.querySelectorAll('.btn-del').forEach(b => {
      b.onclick = async () => {
        if (!confirm('Smazat nahrávku?')) return;
        try {
          await api.deleteRecording(b.dataset.cam, b.dataset.file);
          loadRecordings(camId, selectedDate);
          loadDates(camId);
        } catch (e) { alert(e.message); }
      };
    });
  }

  container.querySelector('#rec-cam-select')?.addEventListener('change', e => {
    currentCamId = e.target.value;
    selectedDate = null;
    loadDates(currentCamId);
    container.querySelector('#recordings-list').innerHTML = '';
  });

  if (currentCamId) loadDates(currentCamId);
}

// ── Snapshots tab ─────────────────────────────────────────────────────────────

function renderSnapshotsTab(container, cameras) {
  container.innerHTML = `
    <div class="recordings-layout">
      <div class="card">
        <div class="form-group">
          <label>Kamera</label>
          <select id="snap-cam-select">
            ${cameras.map(({ config: c }) => `<option value="${c.id}">${c.name}</option>`).join('')}
          </select>
        </div>
        <div id="snap-calendar-area" style="margin-top:12px"></div>
      </div>
      <div id="snap-grid-wrap">
        <p style="color:var(--text-muted);font-size:.85rem">Vyber den v kalendáři.</p>
      </div>
    </div>
  `;

  let selectedDate = null;
  let currentCamId = cameras[0]?.config?.id;

  async function loadDates(camId) {
    let dates = [];
    try { dates = await api.getSnapshotDates(camId); } catch (_) {}
    renderCalendar(container.querySelector('#snap-calendar-area'), dates, selectedDate, date => {
      selectedDate = date;
      loadSnapshots(camId, date);
      loadDates(camId);
    });
  }

  async function loadSnapshots(camId, date) {
    const wrap = container.querySelector('#snap-grid-wrap');
    wrap.innerHTML = '<div class="spinner"></div>';
    let files = [];
    try { files = await api.getSnapshots(camId, date); } catch (_) {}
    if (!files.length) {
      wrap.innerHTML = `<p style="color:var(--text-muted);font-size:.85rem">Žádné snapshoty pro ${date || 'vybraný den'}.</p>`;
      return;
    }
    wrap.innerHTML = `<div class="snapshot-grid">${files.map(f => `
      <div class="snap-card">
        <a href="${f.url}" target="_blank">
          <img src="${f.url}" loading="lazy" alt="${f.filename}">
        </a>
        <div class="snap-meta">
          <span>${new Date(f.taken_at).toLocaleTimeString('cs-CZ')}</span>
          <span>${formatBytes(f.size_bytes)}</span>
          <button data-cam="${camId}" data-file="${f.filename}" class="btn-del-snap btn-danger" style="padding:2px 7px;font-size:.75rem">🗑</button>
        </div>
      </div>
    `).join('')}</div>`;
    wrap.querySelectorAll('.btn-del-snap').forEach(b => {
      b.onclick = async () => {
        if (!confirm('Smazat snapshot?')) return;
        try {
          await api.deleteSnapshot(b.dataset.cam, b.dataset.file);
          loadSnapshots(camId, selectedDate);
          loadDates(camId);
        } catch (e) { alert(e.message); }
      };
    });
  }

  container.querySelector('#snap-cam-select')?.addEventListener('change', e => {
    currentCamId = e.target.value;
    selectedDate = null;
    loadDates(currentCamId);
    container.querySelector('#snap-grid-wrap').innerHTML =
      '<p style="color:var(--text-muted);font-size:.85rem">Vyber den v kalendáři.</p>';
  });

  if (currentCamId) loadDates(currentCamId);
}

// ── Shared helpers ────────────────────────────────────────────────────────────

function renderCalendar(area, availableDates, selectedDate, onSelect) {
  const now = new Date();
  const year = now.getFullYear();
  const month = now.getMonth();
  const firstDay = new Date(year, month, 1).getDay();
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  const monthName = now.toLocaleString('cs-CZ', { month: 'long', year: 'numeric' });
  const days = ['Po', 'Út', 'St', 'Čt', 'Pá', 'So', 'Ne'];
  const startOffset = (firstDay + 6) % 7;

  let cells = days.map(d => `<div class="cal-cell day-label">${d}</div>`).join('');
  for (let i = 0; i < startOffset; i++) cells += '<div class="cal-cell"></div>';
  for (let d = 1; d <= daysInMonth; d++) {
    const dateStr = `${year}-${String(month + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
    const hasRec = availableDates.includes(dateStr);
    const isSel = dateStr === selectedDate;
    cells += `<div class="cal-cell ${hasRec ? 'has-recordings' : ''} ${isSel ? 'selected' : ''}"
      data-date="${dateStr}">${d}</div>`;
  }

  area.innerHTML = `
    <div class="calendar">
      <div class="cal-header"><span>${monthName}</span></div>
      <div class="cal-grid">${cells}</div>
    </div>
  `;
  area.querySelectorAll('.cal-cell.has-recordings').forEach(cell => {
    cell.addEventListener('click', () => onSelect(cell.dataset.date));
  });
}

function formatBytes(bytes) {
  if (bytes < 1024) return bytes + ' B';
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
  if (bytes < 1024 * 1024 * 1024) return (bytes / 1024 / 1024).toFixed(1) + ' MB';
  return (bytes / 1024 / 1024 / 1024).toFixed(2) + ' GB';
}
