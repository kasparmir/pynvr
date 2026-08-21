import { api } from '../../api.js';
import { showToast } from '../../app.js';

// ── Soukromí ──────────────────────────────────────────────────────────────

export function renderPrivacy(el, cam) {
  let privacyOn = false;

  function render() {
    el.innerHTML = `
      <div class="th-section">
        <p class="th-hint" style="margin-bottom:18px">
          Privacy mód zablokuje výstup obrazu kamery (černý obraz).
          Kamera stále běží, ale video není přenášeno.
        </p>
        <div class="th-btn-group">
          <button id="btn-priv-on"  class="${privacyOn  ? 'btn-primary' : ''}">🔒 Zapnout privacy</button>
          <button id="btn-priv-off" class="${!privacyOn ? 'btn-primary' : ''}">🔓 Vypnout privacy</button>
        </div>
      </div>`;
    el.querySelector('#btn-priv-on').onclick  = () => setPrivacy(true);
    el.querySelector('#btn-priv-off').onclick = () => setPrivacy(false);
  }

  async function setPrivacy(on) {
    try {
      await api.thinginoSetPrivacy(cam.id, on);
      privacyOn = on;
      showToast(on ? 'Privacy zapnuto' : 'Privacy vypnuto');
      render();
    } catch (e) { showToast(e.message, 'error'); }
  }

  render();
}
