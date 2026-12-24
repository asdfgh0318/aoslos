/* Aoslos module: what we can interpret.

   For every transmitter: which kind of data it carries, which Aoslos interpreter reads it, and whether
   one exists ("built"). The mode table and the rules are in data/interpreters.json (written by
   tests/interpreters/build.py); counts are computed here from the loaded snapshot. */
(() => {
  const NONE_MODE = '(not given)';

  /* Same logic as classify() in tests/interpreters/build.py; the test compares the two. */
  function classify(table, sat, tx) {
    const name = tx.mode || NONE_MODE;
    const mode = Object.prototype.hasOwnProperty.call(table.modes, name) ? table.modes[name]
      : { kind: 'unknown', interpreter: 'none', status: 'none yet', frames: false, explain: 'A mode Aoslos has no description for yet.' };
    const d = tx.d || '';
    const has = (re) => new RegExp(re, 'i').test(d);
    const rule = table.rules.find((r) => (!r.modes || r.modes.includes(name)) && (!r.match || has(r.match)));
    const kind = rule ? rule.kind : mode.default_kind || mode.kind;
    let interpreter = table.kinds[kind].interpreter;
    let built = false, note = (rule && rule.note) || '';
    if (kind === 'voice') {
      const inBand = table.amateur_bands_hz.some(([a, b]) => (tx.dl || 0) >= a && (tx.dl || 0) <= b);
      built = table.voice_modes.includes(name) && inBand;
      if (!inBand) note = 'Outside the amateur bands, so not transcribed.';
    } else if (kind === 'morse') {
      built = table.morse_modes.includes(name) && (tx.dl || 0) < 1e9;
      if (!built) note = 'Above 1 GHz: usually a bare beacon carrier, and few volunteer stations can receive it.';
    } else if (kind === 'packet text') {
      built = mode.frames || name === 'FM' || name === 'FMN';
      if (!built) { interpreter = 'none'; note = 'Needs its own demodulator.'; }
    } else if (kind === 'telemetry') {
      built = !!(mode.frames && sat.decoder);
      if (!mode.frames) note = 'This radio mode is not turned into data frames yet.';
      else if (!sat.decoder) note = 'No decoder for this satellite in SatNOGS DB.';
    } else if (kind === 'image') {
      let sstv = name === 'SSTV' || (table.sstv_modes.includes(name) && has('sstv'));
      if (sstv && has('robot[ -]?72')) { sstv = false; note = 'This SSTV format is not read yet.'; }
      built = sstv || (name === 'LRPT' && /meteor/i.test(sat.name));
    } else if (kind === 'navigation') {
      note = 'The navigation layers use ground feeds, not this signal.';
    } else if (!note) {
      note = 'What it carries is not known.';
    }
    return { kind, interpreter, status: built ? 'built' : 'none yet', note };
  }

  /* Per mode and per kind: satellites, active transmitters, and how many of those have an interpreter. */
  function matrix(table, sats) {
    const modes = new Map(), kinds = new Map(), all = new Set();
    let total = 0, covered = 0;
    const row = (map, key, sat, ok) => {
      let r = map.get(key);
      if (!r) map.set(key, r = { key, sats: new Set(), tx: 0, covered: 0, kinds: new Map() });
      r.sats.add(sat.id); r.tx++; if (ok) r.covered++;
      return r;
    };
    for (const sat of sats) {
      for (const tx of sat.tx) {
        if (!tx.active) continue;
        const c = classify(table, sat, tx), ok = c.status === 'built';
        total++; if (ok) covered++; all.add(sat.id);
        const m = row(modes, tx.mode || NONE_MODE, sat, ok);
        m.kinds.set(c.kind, (m.kinds.get(c.kind) || 0) + 1);
        row(kinds, c.kind, sat, ok);
      }
    }
    const sort = (map) => [...map.values()].sort((a, b) => b.covered - a.covered || b.tx - a.tx || a.key.localeCompare(b.key));
    return { modes: sort(modes), kinds: sort(kinds), total, covered, sats: all.size };
  }

  if (typeof module !== 'undefined' && module.exports) { module.exports = { classify, matrix }; return; }

  let api = null, table = null, failed = '', toggle = null, pick = null;
  const original = new Map(); // satellite -> {color, size} while the highlight is on
  const esc = (s) => api.esc(s);
  const badge = (status) => `<span class="tag" style="${status === 'built' ? 'color:#4ade80;border-color:#4ade80' : ''}">${esc(status)}</span>`;
  const dot = (kind) => `<span class="dot" style="background:${esc(table.kinds[kind].color)}"></span>`;
  const reader = (name) => (name === 'none' ? 'no interpreter' : `${name} interpreter`);

  /* ---------- satellite panel ---------- */

  function section(sat) {
    if (!table) return `<h3>What we can interpret</h3><div class="sub">${failed ? esc(failed) : 'Loading…'}</div>`;
    const active = sat.tx.filter((t) => t.active);
    const inactive = sat.tx.length - active.length;
    if (!active.length) return '<h3>What we can interpret</h3><div class="sub">No active transmitter, so there is nothing to read.</div>';
    const rows = active.map((t) => {
      const c = classify(table, sat, t), m = table.modes[t.mode || NONE_MODE];
      return `<tr><td>${esc(t.d)}<br><small>${esc(t.mode || 'mode not given')} · ${api.mhz(t.dl)}${m ? ' — ' + esc(m.explain) : ''}</small></td>
        <td>${dot(c.kind)}${esc(c.kind)}</td>
        <td>${esc(reader(c.interpreter))}<br>${badge(c.status)}${c.note ? `<br><small>${esc(c.note)}</small>` : ''}</td></tr>`;
    }).join('');
    return `<h3>What we can interpret</h3>
      <table class="interp"><tr><th>Signal</th><th>Data</th><th>Interpreter</th></tr>${rows}</table>
      <div class="sub">The kind of data is inferred from the catalogue's mode and description and can be wrong. "Being built" means the code is in progress, not that this signal has been read.${inactive ? ` ${inactive} inactive transmitter${inactive === 1 ? '' : 's'} left out.` : ''}</div>`;
  }

  /* Put the section right after the transmitter table (before "Links"); append if that is not there. */
  function place(sat) {
    const body = document.getElementById('body');
    if (!body) return '';
    body.querySelectorAll('#interp-sec').forEach((e) => e.remove());
    const html = `<div id="interp-sec">${section(sat)}</div>`;
    const links = [...body.querySelectorAll('h3')].find((h) => h.textContent === 'Links');
    if (!links) return html;
    links.insertAdjacentHTML('beforebegin', html);
    return '';
  }

  /* ---------- matrix ---------- */

  function showMatrix() {
    if (!table) { api.showPanel(`<h2>What can we read?</h2><div class="sub">${failed ? esc(failed) : 'Still loading, try again in a moment.'}</div>`); return; }
    const x = matrix(table, api.sats);
    const pct = (a, b) => (b ? Math.round((100 * a) / b) : 0);
    const kinds = x.kinds.map((k) => `<tr><td>${dot(k.key)}<span class="link" data-kind="${esc(k.key)}" title="Highlight on the globe">${esc(table.kinds[k.key].label)}</span></td>
      <td>${k.sats.size}</td><td>${k.tx}</td><td>${k.covered}</td></tr>`).join('');
    const modes = x.modes.map((r) => {
      const m = table.modes[r.key] || { explain: '', interpreter: 'none', status: 'none yet', kind: 'unknown' };
      const mix = [...r.kinds].sort((a, b) => b[1] - a[1]).map(([k, n]) => `${esc(k)} ${n}`).join(', ');
      return `<tr data-mode="${esc(r.key)}"><td><b>${esc(r.key)}</b> ${badge(m.status)}<br><small>${esc(m.explain)}</small><br>
        <small>${esc(reader(m.interpreter))} · carries: ${mix}</small></td>
        <td>${r.sats.size}</td><td>${r.tx}</td><td>${r.covered}</td></tr>`;
    }).join('');
    const gaps = x.modes.filter((r) => !r.covered);
    api.showPanel(`<h2>What can we read?</h2>
      <div class="sub">${x.covered} of ${x.total} active transmitters (${pct(x.covered, x.total)}%; ${x.sats} satellites have active ones) have an interpreter. That is not the same as read: it says that code for this kind of signal exists, not that a station has received it.</div>
      <h3>By kind of data</h3>
      <table id="interp-kinds"><tr><th>Data</th><th>Sats</th><th>Tx</th><th>Covered</th></tr>${kinds}</table>
      <div class="sub">Click a kind to highlight its satellites on the globe.</div>
      <h3>Gaps: ${gaps.length} modes with nothing covered</h3>
      <div id="interp-gaps">${gaps.map((r) => `<span class="tag">${esc(r.key)} · ${r.tx}</span>`).join(' ') || '<span class="sub">None.</span>'}</div>
      <div class="sub">The number is active transmitters.</div>
      <h3>All ${x.modes.length} modes, most covered first</h3>
      <table id="interp-modes"><tr><th>Mode</th><th>Sats</th><th>Tx</th><th>Cov.</th></tr>${modes}</table>`);
  }

  /* ---------- highlight on the globe ---------- */

  function setSize(sat, size) {
    // The app remembers the size of the selected point and puts it back on deselect, so change that value.
    const sel = api.selected;
    if (sel && sel.item === sat) sel.size = size; else sat.point.pixelSize = size;
  }

  function highlight(kind) {
    const { C } = api;
    for (const s of api.sats) {
      if (!s.point) continue;
      let o = original.get(s);
      if (!o) {
        if (!kind) continue;
        const sel = api.selected;
        original.set(s, o = { color: C.Color.clone(s.point.color), size: sel && sel.item === s ? sel.size : s.point.pixelSize });
      }
      if (!kind) { s.point.color = o.color; setSize(s, o.size); continue; }
      const hit = s.tx.some((t) => t.active && classify(table, s, t).kind === kind);
      s.point.color = hit ? C.Color.fromCssColorString(table.kinds[kind].color) : C.Color.fromCssColorString('#56677a').withAlpha(0.25);
      setSize(s, hit ? 7 : 2);
    }
    if (!kind) original.clear();
  }

  function apply() {
    if (!table) return;
    highlight(toggle.checked ? pick.value : '');
  }

  /* ---------- start ---------- */

  aoslos.register({
    id: 'interpreters',
    init(a) {
      api = a;
      toggle = api.addToggle('Show those that send', false, apply);
      pick = document.createElement('select');
      pick.id = 'interp-kind';
      pick.title = 'Kind of data to highlight';
      pick.style.cssText = 'width:auto;flex:1;min-width:0;padding:2px 4px;font-size:12px';
      pick.disabled = true;
      // choosing a kind switches the highlight on
      pick.onchange = () => { toggle.checked = true; apply(); };
      toggle.parentNode.append(pick);
      api.addButton('What can we read?', showMatrix);
      api.onPanel('sat', place);
      document.getElementById('body').addEventListener('click', (e) => {
        const t = e.target.closest('[data-kind]');
        if (!t || !table || !table.kinds[t.dataset.kind]) return;
        pick.value = t.dataset.kind; toggle.checked = true; apply();
      });
      fetch('data/interpreters.json').then((r) => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); }).then((d) => {
        if (!d || !d.modes || !d.kinds || !Array.isArray(d.rules)) throw new Error("unexpected content");
        table = d;
        pick.innerHTML = Object.entries(d.kinds).map(([k, v]) => `<option value="${esc(k)}">${esc(v.label)}</option>`).join('');
        pick.disabled = false;
        apply();
      }).catch((err) => { failed = `Could not load data/interpreters.json (${err.message}).`; })
        .finally(() => {
          // a satellite panel opened before the table arrived (deep link)
          const sel = api.selected;
          if (sel && sel.kind === 'sat') { const h = place(sel.item); if (h) document.getElementById('body').insertAdjacentHTML('beforeend', h); }
        });
    },
  });
})();
