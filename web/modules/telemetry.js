/* Telemetry: a section in the satellite panel with the latest decoded values, when they were received
   and by which station, or a plain note when there is nothing to show and why.
   Data: web/data/telemetry.json (python -m interp.telemetry build), else telemetry.sample.json. */
(() => {
  const SHOW = 12; // values per frame shown before "all values"
  let data = null, byNorad = new Map(), state = 'loading';

  const load = async () => {
    for (const f of ['data/telemetry.json', 'data/telemetry.sample.json']) {
      try {
        const r = await fetch(f);
        const d = r.ok ? await r.json() : null;
        if (d && Array.isArray(d.satellites)) { data = d; break; }
      } catch { /* try the next file */ }
    }
    state = data ? 'ready' : 'missing';
    if (data) byNorad = new Map(data.satellites.map((e) => [e.norad, e]));
  };

  aoslos.register({
    id: 'telemetry',
    init(api) {
      const { esc } = api;
      const label = (k) => k.replace(/_/g, ' ').replace(/ (temp) c$| (voltage) v$| (current) ma$/, ' $1$2$3');
      const num = (v) => (typeof v !== 'number' ? String(v) : Number.isInteger(v) ? String(v) : String(+v.toPrecision(5)));
      const when = (t) => (t ? t.slice(0, 16).replace('T', ' ') + ' UTC' : 'time unknown');

      function station(g) {
        const st = api.stations.find((x) => x.id === g.station);
        const name = (st && st.name) || g.station_name || `station ${g.station}`;
        return st ? `<span class="link" data-st="${esc(st.id)}">${esc(name)}</span>` : esc(name);
      }

      function rows(g, entries) {
        return entries.map(([k, v]) => {
          const odd = (g.suspect || []).includes(k);
          const text = Array.isArray(v) ? v.map(num).join(', ') : num(v);
          return `<tr><td style="width:55%">${esc(label(k))}</td><td>${esc(text)}${g.units && g.units[k] ? ' ' + esc(g.units[k]) : ''}${odd ? ' <small>implausible, sensor or reception fault</small>' : ''}</td></tr>`;
        }).join('');
      }

      function group(g) {
        const all = Object.entries(g.values || {});
        const how = g.source === 'morse-audio'
          ? `read by our Morse decoder from the recording${g.conf != null ? `, confidence ${Math.round(g.conf * 100)}%` : ''}`
          : 'from a data frame';
        const obs = Number(g.obs);
        return `<div class="sub" style="margin:8px 0 2px">${esc(when(g.time))} · ${station(g)} ·
            <a href="https://network.satnogs.org/observations/${obs}/" target="_blank" rel="noopener">observation</a><br>${esc(how)}${g.text ? `<br><code style="overflow-wrap:anywhere">${esc(g.text)}</code>` : ''}</div>
          <table style="overflow-wrap:anywhere">${rows(g, all.slice(0, SHOW))}</table>` + (all.length > SHOW
          ? `<details><summary class="sub" style="cursor:pointer">${all.length - SHOW} more values</summary><table>${rows(g, all.slice(SHOW))}</table></details>` : '')
          + (g.lost && g.lost.length ? `<div class="sub">Left out because a character was unreadable: ${esc(g.lost.map(label).join(', '))}.</div>` : '');
      }

      const note = (t) => `<div class="sub">${t}</div>`;

      function section(sat) {
        if (state === 'loading') return note('Loading…');
        if (state === 'missing') return note('No telemetry data on this server yet.');
        const e = byNorad.get(sat.norad);
        const decoders = (e && e.decoders) || (data.decoders && data.decoders[sat.norad]) || [];
        if (e && e.groups && e.groups.length) {
          return note(`Newest value of each field from ${esc(e.decoded + e.morse_decoded)} decoded frame${e.decoded + e.morse_decoded === 1 ? '' : 's'}, decoder ${esc(decoders.join(', '))}. Not live.`)
            + e.groups.map(group).join('')
            + `<div class="sub" style="margin-top:8px">Machine decoding, may be wrong. ${data.sample ? 'Sample data. ' : ''}Decoder: satnogs-decoders (AGPL-3.0). Frames: SatNOGS Network, CC BY-SA 4.0.</div>`;
        }
        if (!decoders.length && !sat.decoder) return note('No decoder exists for this satellite in SatNOGS DB, so its telemetry cannot be turned into named values here.');
        const name = decoders.length ? ` (${esc(decoders.join(', '))})` : '';
        if (e && e.status === 'only_relayed') return note(`A decoder exists${name}. The frames received were messages relayed for people on the ground, not telemetry.`);
        if (e && e.status === 'undecodable') return note(`A decoder exists${name}, but none of the ${esc(e.frames)} received frames tried could be decoded.`);
        return note(`A decoder exists${name}, but no frames of this satellite have been processed yet.`);
      }

      api.onPanel('sat', (sat) => `<div id="telemetry" data-norad="${esc(sat.norad ?? '')}"><h3>Telemetry</h3><div>${section(sat)}</div></div>`);
      load().then(() => {
        const el = document.getElementById('telemetry'), sel = api.selected;
        if (el && sel && sel.kind === 'sat') el.lastElementChild.innerHTML = section(sel.item);
      });
    },
  });
})();
