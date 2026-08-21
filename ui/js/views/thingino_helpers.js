// Shared helpers used by the individual Thingino tab renderers.

export function mkSlider(id, label, value, min, max, step = 1) {
  return `
    <div class="th-slider-row">
      <span class="th-slider-lbl">${label}</span>
      <input type="range" id="f-${id}" min="${min}" max="${max}" step="${step}" value="${value}"
             style="flex:1;accent-color:var(--accent)">
      <span class="th-slider-val" id="val-${id}">${value}</span>
    </div>`;
}

export function wireSlider(el, id, onChange) {
  const inp = el.querySelector(`#f-${id}`);
  const val = el.querySelector(`#val-${id}`);
  inp.addEventListener('input', () => {
    val.textContent = inp.value;
    onChange && onChange(inp.value);
  });
}

export function stateGrid(obj, prefix = '') {
  if (!obj || typeof obj !== 'object') return '';
  return Object.entries(obj).map(([k, v]) => {
    const path = prefix ? `${prefix}.${k}` : k;
    if (v !== null && typeof v === 'object' && !Array.isArray(v))
      return stateGrid(v, path);
    const display = typeof v === 'boolean'
      ? (v
        ? `<span style="color:var(--green)">✓ zapnuto</span>`
        : `<span style="color:var(--text-secondary)">○ vypnuto</span>`)
      : v === null
        ? `<span style="color:var(--text-dim)">—</span>`
        : `<span>${String(v)}</span>`;
    return `<div class="th-state-item"><span class="th-state-key">${path}</span>${display}</div>`;
  }).join('');
}

export async function safeLoad(fn) {
  try { return await fn(); }
  catch { return {}; }
}
