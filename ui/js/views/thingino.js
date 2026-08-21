import { renderState } from './thingino_tabs/state.js';
import { renderPrivacy } from './thingino_tabs/privacy.js';
import { renderImage } from './thingino_tabs/image.js';
import { renderNight } from './thingino_tabs/night.js';
import { renderGpio } from './thingino_tabs/gpio.js';
import { renderMotion } from './thingino_tabs/motion.js';
import { renderStream } from './thingino_tabs/stream.js';
import { renderSystem } from './thingino_tabs/system.js';

export { renderThinginoMotor } from './thingino_motor.js';

/**
 * Render Thingino controls inline into `container`.
 * cam = { id, name, host, onvif_port, ... }
 */
export function renderThinginoSection(container, cam) {
  container.innerHTML = `
    <div class="thingino-tabs" id="th-tabs">
      <button class="th-tab active" data-tab="state">Stav</button>
      <button class="th-tab" data-tab="privacy">Soukromí</button>
      <button class="th-tab" data-tab="image">Obraz</button>
      <button class="th-tab" data-tab="night">Noc / IR</button>
      <button class="th-tab" data-tab="gpio">GPIO</button>
      <button class="th-tab" data-tab="motion">Pohyb</button>
      <button class="th-tab" data-tab="stream">Stream</button>
      <button class="th-tab" data-tab="system">Systém</button>
    </div>
    <div id="th-content" class="thingino-content">
      <div class="th-loading"></div>
    </div>
  `;

  container.querySelectorAll('.th-tab').forEach(tab => {
    tab.onclick = () => {
      container.querySelectorAll('.th-tab').forEach(t => t.classList.remove('active'));
      tab.classList.add('active');
      loadTab(tab.dataset.tab);
    };
  });

  // Local override: remembers user-set GPIO pin state until heartbeat confirms
  // it. Scoped to this open camera panel — a fresh object per renderThinginoSection
  // call, so switching cameras never leaks one camera's overrides into another's.
  const gpioOverrides = {};

  loadTab('state');

  function loadTab(tab) {
    const el = container.querySelector('#th-content');
    el.innerHTML = '<div class="th-loading"></div>';
    ({
      state:   () => renderState(el, cam),
      privacy: () => renderPrivacy(el, cam),
      image:   () => renderImage(el, cam),
      night:   () => renderNight(el, cam),
      gpio:    () => renderGpio(el, cam, gpioOverrides),
      motion:  () => renderMotion(el, cam),
      stream:  () => renderStream(el, cam),
      system:  () => renderSystem(el, cam),
    }[tab] || (() => {}))();
  }
}
