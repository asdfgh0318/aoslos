/* Images from stations: weather-satellite pictures received by volunteer stations, draped on the globe.
   Reads data/images.json (written by interp/images.py), or data/images.sample.json if that is missing. */
'use strict';
aoslos.register({
  id: 'images',
  init(api) {
    const { C, esc } = api;
    const state = { data: null, shown: false, source: null, error: '' };
    window.aoslos.images = state; // for the console and tests

    const read = (f) => fetch(f).then((r) => { if (!r.ok) throw new Error(f + ' ' + r.status); return r.json(); });
    const okImage = (s) => /^data:image\/webp;base64,[A-Za-z0-9+/=]+$/.test(s); // nothing but an embedded picture
    const load = read('data/images.json').catch(() => read('data/images.sample.json')).then((d) => {
      state.data = { rejected: [], ...d, images: d.images.filter((i) => okImage(i.image)) };
      return state.data;
    }).catch((err) => { state.error = err.message; });

    const when = (i) => i.time.slice(0, 16).replace('T', ' ') + ' UTC';
    const age = (i) => {
      const h = (Date.now() - Date.parse(i.time)) / 3.6e6;
      return h < 1 ? 'less than an hour ago' : h < 48 ? Math.round(h) + ' h ago' : Math.round(h / 24) + ' days ago';
    };
    const rough = (i) => i.placement.method !== 'land';
    const width = (i) => ((i.rect[2] - i.rect[0]) % 360 + 360) % 360;

    /* An entity rather than an imagery layer: switching the base map removes all imagery layers, and
       day-and-night shading would black out pictures from the night side. */
    function draw() {
      if (state.source || !state.data) return;
      state.source = new C.CustomDataSource('images');
      const H = 3000; // metres, just above the ground so the two surfaces do not flicker
      [...state.data.images].reverse().forEach((i, k) => { // oldest first, newest on top
        const [w, s, e, n] = i.rect;
        const line = [...i.outline, i.outline[0]].flatMap(([lat, lng]) => [lng, lat, H + 500]);
        const color = C.Color.fromCssColorString(rough(i) ? '#facc15' : '#5ec8ff').withAlpha(0.8);
        state.source.entities.add({
          rectangle: { coordinates: C.Rectangle.fromDegrees(w, s, e, n), height: H + k * 50,
            material: new C.ImageMaterialProperty({ image: i.image, transparent: true }) },
          polyline: { positions: C.Cartesian3.fromDegreesArrayHeights(line), width: 1.5,
            material: rough(i) ? new C.PolylineDashMaterialProperty({ color }) : color },
        });
        const [lat, lng] = i.corners.reduce((a, c) => (c[0] > a[0] ? c : a)); // northernmost corner
        const corner = C.Cartesian3.fromDegrees(lng, lat, H + 1000);
        api.addTag(`${when(i)}\n${i.station_name || 'station ' + i.station}`, () => (state.source.show ? corner : null), { max: 1.6e7 });
      });
      api.viewer.dataSources.add(state.source);
    }

    async function show(on) {
      state.shown = on;
      toggle.checked = on;
      await load;
      if (state.shown) draw();
      if (state.source) state.source.show = state.shown;
      if (on && !state.data) api.toast('No station images: ' + esc(state.error));
    }

    async function flyTo(id) {
      const i = state.data && state.data.images.find((x) => x.id === id);
      if (!i) return;
      await show(true);
      const [w, s, , n] = i.rect;
      api.viewer.camera.flyTo({ destination: C.Cartesian3.fromDegrees(w + width(i) / 2, (s + n) / 2, 4.5e6), duration: 1.2 });
    }

    const card = (i) => `<div data-image="${esc(i.id)}" style="cursor:pointer;margin:8px 0;padding-bottom:8px;border-bottom:1px solid var(--line)">
      <img src="${esc(i.image)}" alt="Satellite picture, ${esc(when(i))}" style="width:100%;background:#05070a;border-radius:4px;display:block">
      <div style="margin-top:6px"><b style="font-size:14.5px">${esc(placeName(i))}</b> <small style="color:var(--dim)">${esc(age(i))}</small></div>
      <div class="sub" style="margin:0">From ${i.sat ? `<span class="link" data-sat="${esc(i.sat)}">${esc(i.sat_name)}</span>` : esc(i.sat_name)}, received by
        <span class="link" data-st="${esc(i.station)}">${esc(i.station_name || 'station ' + i.station)}</span>
        <details><summary>Details</summary>${esc(when(i))}, ${esc(i.product)}. ${Math.round(i.quality.received * 100)}% of the picture received. Position: ${esc(i.placement.text)}.
        <a href="https://network.satnogs.org/observations/${encodeURIComponent(i.id)}/" target="_blank" rel="noopener">original at SatNOGS</a></details></div></div>`;
    const placeName = (i) => { const [w, s, , n] = i.rect, t = api.nearTown ? api.nearTown((s + n) / 2, ((w + width(i) / 2 + 540) % 360) - 180) : ''; return t ? t[0].toUpperCase() + t.slice(1) : when(i); };

    async function panel() {
      await show(true);
      const d = state.data;
      if (!d) { api.showPanel(`<h2>What do satellites see?</h2><p class="sub">No images available (${esc(state.error)}).</p>`); return; }
      const bad = d.rejected.map((r) => `<tr><td>${esc(r.time.slice(5, 16).replace('T', ' '))}</td><td>${esc(r.station_name)}</td><td>${esc(r.reason)}</td></tr>`).join('');
      api.showPanel(`<h2>What do satellites see?</h2>
        <div class="sub">Weather-satellite pictures that volunteer stations received by radio. Click one to see it on the globe. Not official
          weather data; brightened for display, and gaps in reception are left empty.${d.sample ? ' This is the small sample shipped with the code, at low resolution.' : ''}</div>
        ${d.images.map(card).join('') || '<p class="sub">No usable pictures.</p>'}
        ${bad ? `<details><summary>${d.rejected.length} more were too damaged to show</summary><table><tr><th>Pass</th><th>Station</th><th>Why</th></tr>${bad}</table></details>` : ''}
        <div class="sub" style="margin-top:10px">Pictures: ${esc(d.licence || '')}. List made ${esc(d.generated.replace('T', ' ').replace('Z', ' UTC'))}.</div>`);
    }

    /* Short list for the panels of a satellite, a station or a clicked place. */
    const list = (items, title) => (items.length ? `<h3>${title}</h3>` + items.map((i) =>
      `<div class="sub" style="margin:2px 0"><span class="link" data-image="${esc(i.id)}">${esc(when(i))}</span> · ${esc(i.sat_name)}, ${esc(i.station_name)}</div>`).join('') : '');
    const covers = (i, p) => { // point in outline, longitudes counted from the west edge
      const x = (v) => ((v - i.rect[0]) % 360 + 360) % 360, px = x(p.lng), o = i.outline;
      if (px > width(i) + 0.01) return false;
      const ox = o.map(([, lng]) => { const v = x(lng); return v > 359.9 ? 0 : v; }); // the west edge itself can round to 360
      let inside = false;
      for (let a = 0, b = o.length - 1; a < o.length; b = a++) {
        if ((o[a][0] > p.lat) !== (o[b][0] > p.lat) && px < ox[a] + (ox[b] - ox[a]) * (p.lat - o[a][0]) / (o[b][0] - o[a][0])) inside = !inside;
      }
      return inside;
    };
    state.covers = covers;
    const imgs = () => (state.data ? state.data.images : []);
    api.onPanel('sat', (s) => list(imgs().filter((i) => i.sat === s.id), 'Pictures received'));
    api.onPanel('station', (g) => list(imgs().filter((i) => i.station === g.id), 'Pictures this station received'));
    api.onPanel('place', (p) => list(imgs().filter((i) => covers(i, p)), 'Pictures of this place'));

    const toggle = api.addToggle('Pictures on the globe', false, show);
    api.addButton('Show pictures', panel);
    document.getElementById('body').addEventListener('click', (e) => {
      if (e.target.closest('a,summary,[data-sat],[data-st]')) return; // links inside a card keep their own meaning
      const t = e.target.closest('[data-image]');
      if (t) flyTo(t.dataset.image);
    });
  },
});
