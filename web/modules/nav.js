/* Aoslos module: navigation and tracking layers (radiosondes, aircraft, ships).

   Reads only data/nav.json, written by ingest/nav.py (falls back to the small committed
   data/nav.sample.json). Positions are shown where they were last reported; nothing is
   extrapolated. The lines are the reports collected by successive ingest runs. */
(() => {
  const RELOAD_MS = 60000;
  const LAYERS = {
    sondes: {
      label: 'Weather balloons (SondeHub)', title: 'Radiosondes', one: 'Radiosonde', color: '#fb923c', size: 7,
      hz: (i) => (i.freq_mhz ? i.freq_mhz * 1e6 : 403e6), antennaM: 10,
      own: 'Yes, with the hardware of a UHF satellite station: the same SDR and a 400 MHz antenna (a 70 cm one is close), running radiosonde_auto_rx, which uploads to SondeHub. One SDR does one job at a time, so it is taken between satellite passes.',
    },
    aircraft: {
      label: 'Aircraft (adsb.lol)', title: 'Aircraft', one: 'Aircraft', color: '#f472b6', size: 5,
      hz: () => 1090e6, antennaM: 10,
      own: 'Same SDR type and computer, but not the same antenna: ADS-B is on 1090 MHz and needs its own antenna (and in practice its own dongle, running all the time).',
    },
    ships: {
      label: 'Ships, Baltic (Digitraffic AIS)', title: 'Ships', one: 'Ship', color: '#2dd4bf', size: 5,
      hz: () => 162e6, antennaM: 10,
      own: 'Same SDR type and computer with a marine VHF antenna (162 MHz), running an AIS decoder. Only useful near water: the range is roughly the radio horizon.',
    },
  };
  const state = {}; // layer -> { on, points, lines }
  let data = null, isSample = false, loading = null, timer = null, shown = null, api = null;

  const finite = (v) => typeof v === 'number' && Number.isFinite(v);
  const utc = (t) => (finite(t) ? new Date(t * 1000).toISOString().replace('T', ' ').slice(0, 19) + ' UTC' : '–');
  const age = (t) => {
    const m = Math.round((Date.now() / 1000 - t) / 60);
    return !finite(m) ? '' : m < 1 ? 'under a minute ago' : m < 120 ? `${m} min ago` : m < 2880 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`;
  };
  const items = (name) => ((data && data.layers[name] && data.layers[name].items) || []).filter((i) => finite(i.lat) && finite(i.lng));
  const label = (name, i) => i.name || i.call || i.id;

  function load() {
    if (loading) return loading;
    const get = (file) => fetch(file, { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
    loading = get('data/nav.json').then(async (d) => {
      let sample = false;
      if (!d || !d.layers) { d = await get('data/nav.sample.json'); sample = true; }
      if (d && d.layers) { data = d; isSample = sample || !!d.sample; }
      loading = null;
      return data;
    });
    return loading;
  }

  function draw(name) {
    const { C, scene } = api, cfg = LAYERS[name], s = state[name];
    if (!s.points) {
      // translucent pass, like the app's own points: keeps mouse-wheel zoom working over a point
      s.points = scene.primitives.add(new C.PointPrimitiveCollection({ blendOption: C.BlendOption.TRANSLUCENT }));
      s.lines = scene.primitives.add(new C.PolylineCollection());
    }
    s.points.removeAll();
    s.lines.removeAll();
    s.points.show = s.lines.show = s.on;
    if (!s.on) return;
    const color = C.Color.fromCssColorString(cfg.color);
    const at = (lng, lat, alt) => C.Cartesian3.fromDegrees(lng, lat, Math.max(finite(alt) ? alt : 0, 0) + 100);
    for (const i of items(name)) {
      const id = { nav: name, key: i.id }; // no .kind, so app.js does not treat it as its own object
      s.points.add({ position: at(i.lng, i.lat, i.alt), pixelSize: cfg.size, color, outlineColor: C.Color.BLACK, outlineWidth: 1, id });
      const trail = (i.trail || []).filter((p) => finite(p[0]) && finite(p[1]));
      // a jump of more than 5 degrees between reports is a gap or a bad fix: do not draw across it
      const ok = trail.every((p, k) => !k || (Math.abs(p[1] - trail[k - 1][1]) < 5 && Math.abs(p[0] - trail[k - 1][0]) < 5));
      if (trail.length > 1 && ok) {
        s.lines.add({ positions: trail.map((p) => at(p[0], p[1], p[2])), width: 1.5,
          material: C.Material.fromType('Color', { color: color.withAlpha(0.7) }), id });
      }
    }
  }

  /* Active stations whose listed antennas cover the frequency. */
  const equipped = (hz) => api.stations.filter((g) => g.status !== 'Offline' && g.ant.some((a) => hz >= a.f0 && hz <= a.f1));
  /* Radio line of sight over a smooth Earth with standard refraction; heights in metres, result in km. */
  const horizonKm = (objM, antennaM) => 4.12 * (Math.sqrt(Math.max(objM, 2)) + Math.sqrt(antennaM));

  function attribution(name) {
    const l = data && data.layers[name];
    if (!l) return '<div class="sub">No data for this layer. Run <code>python ingest/nav.py</code>.</div>';
    const e = api.esc;
    const link = (url, text) => (/^https:\/\//.test(url || '') ? `<a href="${e(url)}" target="_blank" rel="noopener noreferrer">${e(text)}</a>` : e(text));
    const area = l.area ? ` Area: ${e(Math.round(l.area.radius_km))} km around ${e(l.area.lat)}°, ${e(l.area.lng)}°.` : '';
    return `<div class="sub">${e(l.attribution)}. ${link(l.url, l.source)} · licence ${link(l.license_url, l.license)}.
      ${e(items(name).length)} objects, ${l.live_until || l.fetched ? `last updated ${e(utc(l.live_until || l.fetched))} (${e(age(l.live_until || l.fetched))})` : 'never updated'}.${area}
      ${l.error ? `<br>Last refresh failed: ${e(l.error)}. ${l.fetched ? 'Showing older data.' : 'There is no data yet.'}` : ''}</div>`;
  }

  const sampleNote = () => (isSample ? '<div class="sub"><b>Sample file:</b> a few objects from one past run, not current traffic.</div>' : '');

  function overviewHtml() {
    const e = api.esc;
    return `<h2>Navigation and tracking</h2>${sampleNote()}
      <div class="sub">Positions that vehicles and instruments broadcast themselves, collected by open community networks.
        They are as old as the last fetch and are not for navigation or safety.</div>` +
      Object.entries(LAYERS).map(([name, cfg]) => `<h3><span class="dot" style="background:${cfg.color}"></span>${e(cfg.title)}</h3>
        ${attribution(name)}
        <div><b>Could a volunteer station receive this itself?</b> ${e(cfg.own)}</div>
        <div class="sub">${e(equipped(cfg.hz({})).length)} stations that are not offline list an antenna covering ${e((cfg.hz({}) / 1e6).toFixed(0))} MHz.</div>`).join('');
  }

  function itemHtml(name, i) {
    const e = api.esc, cfg = LAYERS[name];
    const row = (k, v) => (v === undefined || v === null || v === '' ? '' : `<tr><th>${e(k)}</th><td>${e(v)}</td></tr>`);
    const n = (v, digits, unit) => (finite(v) ? `${v.toFixed(digits)} ${unit}` : null);
    const hz = cfg.hz(i), range = horizonKm(i.alt, cfg.antennaM);
    const ok = new Set(equipped(hz));
    const near = api.nearest([...ok], i.lat, i.lng, ok.size).filter((o) => o.km <= range);
    return `<h2>${e(label(name, i))}</h2>${sampleNote()}
      <div class="sub"><span class="dot" style="background:${cfg.color}"></span>${e(cfg.one)}${i.type ? ' · ' + e(i.type) : ''} · reported ${e(utc(i.t))} (${e(age(i.t))})</div>
      <table>${row('Position', `${i.lat.toFixed(4)}°, ${i.lng.toFixed(4)}°`)}
        ${name === 'ships' ? '' : row('Altitude', n(i.alt, 0, 'm'))}
        ${row('Frequency', (hz && (name !== 'sondes' || i.freq_mhz)) ? `${(hz / 1e6).toFixed(3)} MHz` : null)}
        ${row('Speed', n(i.speed, 1, 'm/s'))}${row('Climb', n(i.climb, 1, 'm/s'))}${row('Course', finite(i.heading) ? `${i.heading.toFixed(0)}°` : null)}
        ${row('Maker', i.maker)}${row(name === 'sondes' ? 'Serial' : name === 'ships' ? 'MMSI' : 'ICAO address', i.id)}
        ${row('Destination (as entered on board)', i.dest)}${row('Position from', i.via)}
        ${row('Track', (i.trail || []).length > 1 ? `${i.trail.length} reports since ${utc(i.trail[0][3])}` : 'single report')}</table>
      <h3>Stations that could be hearing it</h3>
      <div class="sub">Within radio line of sight (about ${e(Math.round(range))} km, assuming a ${e(cfg.antennaM)} m antenna and no hills)
        with a listed antenna for ${e((hz / 1e6).toFixed(0))} MHz. This is geometry, not a report that they do.</div>
      ${near.length ? '<table>' + near.slice(0, 8).map((o) => `<tr><td><span class="link" data-st="${e(o.g.id)}">${e(o.g.name)}</span></td><td>${e(Math.round(o.km))} km</td></tr>`).join('') + '</table>' : '<div>None.</div>'}
      ${near.length > 8 ? `<div class="sub">and ${e(near.length - 8)} more</div>` : ''}
      <h3>Receiving it yourself</h3><div>${e(cfg.own)}</div>
      <h3>Source</h3>${attribution(name)}`;
  }

  function open(name, key) {
    const i = name && items(name).find((x) => x.id === key);
    api.showPanel(i ? itemHtml(name, i) : overviewHtml());
    shown = name ? [name, key] : [];
    mark();
  }

  /* showPanel is shared with other modules: this marker tells whether the panel is still ours. */
  function mark() {
    const body = document.getElementById('body');
    if (body && body.firstElementChild) body.firstElementChild.dataset.nav = '1';
  }

  function refresh() {
    load().then(() => {
      for (const name of Object.keys(LAYERS)) if (state[name].on) draw(name);
      const h = document.querySelector('#body > [data-nav]'), info = document.getElementById('info');
      if (h && shown && info.style.display !== 'none') {
        const top = info.scrollTop;
        open(shown[0], shown[1]);
        info.scrollTop = top;
      }
    });
  }

  function toggle(name, on) {
    state[name].on = on;
    const any = Object.values(state).some((s) => s.on);
    if (any && !timer) timer = setInterval(refresh, RELOAD_MS);
    if (!any && timer) { clearInterval(timer); timer = null; }
    load().then(() => {
      draw(name);
    });
  }

  aoslos.register({
    id: 'nav',
    init(a) {
      api = a;
      for (const [name, cfg] of Object.entries(LAYERS)) {
        state[name] = { on: false };
        api.addToggle(cfg.label, false, (on) => toggle(name, on));
      }
      api.addButton('About this data', () => load().then(() => open())); // sources and licences; the layer names carry the source too
      // app.js handles the same click first (and treats it as a click on the ground); this runs after it.
      new api.C.ScreenSpaceEventHandler(api.scene.canvas).setInputAction((ev) => {
        const hit = api.scene.pick(ev.position);
        if (hit && hit.id && hit.id.nav) open(hit.id.nav, hit.id.key);
      }, api.C.ScreenSpaceEventType.LEFT_CLICK);
    },
  });
})();
