/* Radar and AIS check: ships and aircraft seen from orbit, compared with the positions they broadcast.
   Reads data/shadow.json (real, archived scenes; made by tools/import_spoofcheck.py). See docs/shadow.md. */
'use strict';
(() => {
  const KIND = {
    consistent: { color: '#38bdf8', label: 'Broadcast and image agree' },
    radar_only: { color: '#f472b6', label: 'Seen by radar, no broadcast found' },
    not_seen: { color: '#94a3b8', label: 'Broadcast, not seen in the image' },
    optical_only: { color: '#c4b5fd', label: 'Seen in the image, no broadcast found' },
    artefact: { color: '#94a3b8', label: 'Does not fit, but probably a timing error in the data' },
    spoof_candidate: { color: '#fbbf24', label: 'Broadcast position does not fit the image' },
  };
  const UNKNOWN = { color: '#94a3b8', label: 'Not classified' };

  aoslos.register({
    id: 'shadow',
    init(api) {
      const { C, esc } = api;
      const num = (v) => typeof v === 'number' && Number.isFinite(v);
      const kind = (t) => (Object.hasOwn(KIND, t.class) ? KIND[t.class] : UNKNOWN);
      const css = (c, a = 1) => C.Color.fromCssColorString(c).withAlpha(a);
      const when = (t) => String(t).slice(0, 16).replace('T', ' ') + ' UTC';
      const dot = (c) => `<span class="dot" style="background:${c}"></span>`;
      const place = (t) => (num(t.lat) && num(t.lng) ? { lat: t.lat, lng: t.lng } : num(t.sent_lat) && num(t.sent_lng) ? { lat: t.sent_lat, lng: t.sent_lng } : null);
      const what = (t) => (t.platform === 'aircraft' ? 'Aircraft' : 'Ship');
      let data = null, error = '', layer = null, loading = null;

      function load() {
        loading ||= fetch('data/shadow.json').then((r) => { if (!r.ok) throw new Error('file ' + r.status); return r.json(); })
          .then((d) => { if (!Array.isArray(d.scenes)) throw new Error('unexpected file'); data = d; error = ''; draw(); })
          .catch((err) => { error = err.message; loading = null; });
        return loading;
      }

      function draw() {
        layer = new C.CustomDataSource('shadow');
        layer.show = toggle.checked;
        api.viewer.dataSources.add(layer);
        data.scenes.forEach((s, si) => {
          if (Array.isArray(s.footprint)) {
            layer.entities.add({ polyline: { positions: s.footprint.map(([lng, lat]) => C.Cartesian3.fromDegrees(lng, lat)), width: 1.5, material: css('#5ec8ff', 0.8) } });
          }
          s.targets.forEach((t, ti) => {
            const p = place(t);
            if (!p) return;
            const color = kind(t).color;
            layer.entities.add({ shadowTarget: [si, ti], position: C.Cartesian3.fromDegrees(p.lng, p.lat, 50),
              point: { pixelSize: t.class === 'radar_only' ? 9 : 6, color: css(color, 0.95), outlineColor: C.Color.BLACK, outlineWidth: 1 } });
          });
        });
      }

      const count = (s, c) => s.targets.filter((t) => t.class === c).length;
      const doubt = `<h3>What this does not prove</h3>
        <div class="sub">A radar echo without a broadcast is not proof of a hidden ship. It can be a small boat that need not broadcast, a ship our AIS archive did not hear, a platform or wind turbine, or a false echo. Radar shows no name.</div>
        <div class="sub">A place with no alert is not thereby confirmed as safe: only the targets that were seen were checked.</div>`;

      const ships = (s) => s.targets.some((t) => t.platform === 'vessel');
      const shift = '<div class="sub">Radar draws a moving ship beside its true place, often by hundreds of metres. The difference is given after correcting for that, so it is smaller than the distance between the two positions. Up to 800 m counts as agreement.</div>';

      function listHtml() {
        if (error) return `<h2>Do ships report truthfully?</h2><p>Could not load the scenes (${esc(error)}).</p>`;
        if (!data) return '<h2>Do ships report truthfully?</h2><p>Loading…</p>';
        return `<div id="shadow-panel"><h2>Do ships report truthfully?</h2>
          <div class="sub">Ships and aircraft broadcast their own position, and that can be switched off or falsified. A satellite image shows where they really were. These are real scenes from the archive, not a live view.</div>
          ${data.scenes.map((s, i) => `<h3><span class="link" data-shadow="${i}">${esc(when(s.time))}</span></h3>
            <div class="sub">${esc(s.sensor)}</div>
            <table>${Object.keys(KIND).filter((c) => count(s, c)).map((c) => `<tr><td>${dot(KIND[c].color)}${esc(KIND[c].label)}</td><td>${count(s, c)}</td></tr>`).join('')}</table>`).join('')}
          ${doubt}</div>`;
      }

      function sceneHtml(i) {
        const s = data.scenes[i];
        const seen = count(s, 'consistent');
        return `<div id="shadow-panel"><div class="sub"><span class="link" data-shadow="">All scenes</span></div><h2>${esc(when(s.time))}</h2>
          <div class="sub">${esc(s.sensor)}, compared with ${esc(s.broadcast_source)}</div>
          <table>${Object.keys(KIND).filter((c) => count(s, c)).map((c) => `<tr><td>${dot(KIND[c].color)}${esc(KIND[c].label)}</td><td>${count(s, c)}</td></tr>`).join('')}
          ${s.split_echoes ? `<tr><td>Extra echoes counted with the same object</td><td>${esc(s.split_echoes)}</td></tr>` : ''}
          ${s.land_echoes ? `<tr><td>Echoes left out because they lie on land or at the shore</td><td>${esc(s.land_echoes)}</td></tr>` : ''}
          ${num(s.median_offset_m) ? `<tr><td>Typical difference where they agree${ships(s) ? ', after correction' : ''}</td><td>${esc(Math.round(s.median_offset_m))} m</td></tr>` : ''}
          ${num(s.smallest_shift_found_m) ? `<tr><td>Smallest false shift reliably noticed in tests</td><td>${esc(s.smallest_shift_found_m / 1000)} km</td></tr>` : ''}</table>
          <p>${count(s, 'spoof_candidate') ? 'Some broadcast positions do not fit the image.' : seen < 3 ? 'Too few matches to judge the area.' : 'No sign of shifted positions among the matched targets.'}</p>
          ${ships(s) ? shift : ''}${doubt}<h3>Data</h3>${(s.attribution || []).map((a) => `<div class="sub">${esc(a)}</div>`).join('')}</div>`;
      }

      function targetHtml(si, ti) {
        const s = data.scenes[si], t = s.targets[ti], p = place(t), k = kind(t);
        const row = (name, v) => `<tr><td>${name}</td><td>${v}</td></tr>`;
        return `<div id="shadow-panel"><div class="sub"><span class="link" data-shadow="${si}">Whole scene</span></div>
          <h2>${t.class === 'radar_only' ? 'Unidentified radar echo' : what(t)}</h2><p>${dot(k.color)}<b>${esc(k.label)}</b></p>
          <table>${row('Time', esc(when(s.time)))}${p ? row('Position', `${esc(p.lat.toFixed(3))}°, ${esc(p.lng.toFixed(3))}°`) : ''}
          ${num(t.offset_m) ? row(t.platform === 'aircraft' ? 'Broadcast differs from image by' : 'Difference after correction', `${esc(Math.round(t.offset_m))} m`) : ''}
          ${num(t.seen_length_m) ? row('Length from radar, rough', `${esc(Math.round(t.seen_length_m))} m`) : ''}
          ${num(t.sent_length_m) ? row('Length it broadcasts', `${esc(Math.round(t.sent_length_m))} m`) : ''}</table>
          ${t.caveat ? `<p>${esc(t.caveat)}</p>` : ''}${t.platform === 'aircraft' ? '' : shift}
          <div class="sub">Names and identification numbers are left out on purpose. They are not secret: ship broadcasts of that day are in a public Danish archive.</div>${doubt}</div>`;
      }

      function show(html) {
        api.showPanel(html);
        const body = document.getElementById('body');
        if (body) body.scrollTop = 0;
      }
      function openScene(i) {
        const s = data && data.scenes[i];
        if (!s) return show(listHtml());
        show(sceneHtml(i));
        toggle.checked = true; layer.show = true;
        const pts = s.targets.map(place).filter(Boolean).concat((s.footprint || []).map(([lng, lat]) => ({ lat, lng })));
        if (!pts.length) return;
        const lats = pts.map((p) => p.lat), lngs = pts.map((p) => p.lng), mid = (a) => (Math.min(...a) + Math.max(...a)) / 2;
        api.viewer.camera.flyTo({ destination: C.Cartesian3.fromDegrees(mid(lngs), mid(lats), 3.2e5), duration: 1.2 });
      }

      const toggle = api.addToggle('Ships checked by radar (archive)', false, (on) => {
        if (layer) layer.show = on;
        if (!on && document.getElementById('shadow-panel')) document.getElementById('close').click();
        if (on) load().then(() => { if (error) api.toast(`Radar and AIS check: ${esc(error)}`); else show(listHtml()); });
      });
      api.addButton('Do ships report truthfully?', () => {
        show(listHtml());
        if (!data) load().then(() => { if (document.querySelector('#info h2')?.textContent === 'Do ships report truthfully?') show(listHtml()); });
      });

      document.getElementById('body').addEventListener('click', (ev) => {
        const t = ev.target.closest('[data-shadow]');
        if (t) openScene(t.dataset.shadow);
      });
      /* app.js handles the same click first and opens "From here"; a hit on this layer replaces that panel. */
      new C.ScreenSpaceEventHandler(api.scene.canvas).setInputAction((ev) => {
        if (!layer || !layer.show) return;
        const hit = api.scene.pick(ev.position);
        const id = hit && hit.id && hit.id.shadowTarget;
        if (id) show(targetHtml(...id));
      }, C.ScreenSpaceEventType.LEFT_CLICK);
    },
  });
})();
