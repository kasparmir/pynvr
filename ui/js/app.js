import { renderDashboard } from './views/dashboard.js';
import { renderLiveView } from './views/liveview.js';
import { renderCameras } from './views/cameras.js';
import { renderRecordings } from './views/recordings.js';
import { renderSettings } from './views/settings.js';

const views = {
  dashboard: renderDashboard,
  live: renderLiveView,
  cameras: renderCameras,
  recordings: renderRecordings,
  settings: renderSettings,
};

const content = document.getElementById('content');
const toastContainer = document.createElement('div');
toastContainer.id = 'toast-container';
document.body.appendChild(toastContainer);

export function showToast(msg, type = 'success') {
  const t = document.createElement('div');
  t.className = `toast ${type}`;
  t.textContent = msg;
  toastContainer.appendChild(t);
  setTimeout(() => t.remove(), 3000);
}

function navigate() {
  const hash = location.hash.replace('#', '') || 'dashboard';
  document.querySelectorAll('#sidebar a').forEach(a => {
    a.classList.toggle('active', a.dataset.view === hash);
  });
  content.innerHTML = '';
  const renderer = views[hash] || views.dashboard;
  renderer(content);
}

window.addEventListener('hashchange', navigate);
document.addEventListener('DOMContentLoaded', navigate);
