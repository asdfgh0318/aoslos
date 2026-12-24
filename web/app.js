/* Aoslos globe: satellites and ground stations from the SatNOGS snapshot.
   Reads only data/snapshot.json; never calls SatNOGS from the browser. */
'use strict';

const C = Cesium;
const COL = {
  satOn: C.Color.fromCssColorString('#5ec8ff'),
  satOff: C.Color.fromCssColorString('#56677a'),
  Online: C.Color.fromCssColorString('#4ade80'),
  Testing: C.Color.fromCssColorString('#facc15'),
  Offline: C.Color.fromCssColorString('#6b7280'),
  pick: C.Color.fromCssColorString('#ffffff'),
  rx: C.Color.fromCssColorString('#c084fc'),
  rxHf: C.Color.fromCssColorString('#7c6f9c'),
};
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const mhz = (hz) => (hz ? (hz / 1e6).toFixed(3) + ' MHz' : '–');

C.Ion.defaultAccessToken = undefined;
const viewer = new C.Viewer('globe', {
  baseLayer: false,
  baseLayerPicker: false, geocoder: false, timeline: false, animation: false, homeButton: false,
  sceneModePicker: false, navigationHelpButton: false, fullscreenButton: false, infoBox: false,
  selectionIndicator: false, requestRenderMode: false,
});
const scene = viewer.scene;
window.__viewer = viewer;
scene.globe.enableLighting = false;
scene.skyAtmosphere.show = true;
viewer.camera.setView({ destination: C.Cartesian3.fromDegrees(19, 45, 2.2e7) });

// Points are drawn in the translucent pass so they are left out of the depth pick that
// mouse-wheel zoom uses; with opaque points, zooming with a satellite under the cursor
// turned the camera position into NaN and stopped rendering.
const satPoints = scene.primitives.add(new C.PointPrimitiveCollection({ blendOption: C.BlendOption.TRANSLUCENT }));
const stationPoints = scene.primitives.add(new C.PointPrimitiveCollection({ blendOption: C.BlendOption.TRANSLUCENT }));
const receiverPoints = scene.primitives.add(new C.PointPrimitiveCollection({ blendOption: C.BlendOption.TRANSLUCENT }));
let receivers = []; // public internet receivers (WebSDR, OpenWebRX, KiwiSDR), an extra way to listen
const overlay = viewer.entities; // orbit line, footprint, links for the current selection

let sats = [], stations = [], recent = [], selected = null;
const filter = { svc: '', mode: '', offline: false };

/* ---------- modes ----------
   The page answers one question at a time. A mode says what it is for, shows only its own controls (data-modes in
   index.html; a module's controls go to the mode in MODULE_MODE) and only its own things on the globe. */
const MODES = {
  listen: { label: 'Listen', title: 'What are satellites saying?',
    aim: 'Voice, Morse and data that volunteer stations picked up from satellites in the last 7 days, turned into text. Recordings arrive minutes to hours after a pass; this is not live yet.',
    todo: 'Pick a message to see who heard it and where the satellite was.', open: 'Show messages',
    legend: [['#5ec8ff', 'satellite that was heard'], ['#4ade80', 'station that heard it']] },
  sky: { label: 'My sky', title: 'What can I hear from here?',
    aim: 'Satellites above your place now, the next passes, and the stations and receivers nearby.',
    todo: 'Click your place on the globe.', hint: 'Click your place on the globe',
    legend: [['#5ec8ff', 'satellite that transmits'], ['#4ade80', 'station online']] },
  explore: { label: 'Satellites', title: 'What is up there, and what does it send?',
    aim: 'Every satellite in the open catalogue, its signals and its latest readings.',
    todo: 'Click a satellite, or filter by kind of signal.',
    legend: [['#5ec8ff', 'transmits'], ['#56677a', 'no active transmitter'], ['#4ade80', 'station online']] },
  earth: { label: 'Pictures', title: 'What do satellites see?',
    aim: 'Weather pictures that volunteers received by radio, laid on the map where they were taken.',
    todo: 'Pick a picture to fly there.', open: 'Show pictures', on: ['Pictures on the globe'], legend: [] },
  track: { label: 'Traffic', title: 'Who is moving down here?',
    aim: 'Weather balloons, aircraft and ships that broadcast their own position. The latest snapshot, not for navigation.',
    todo: 'Click a dot for its story.', on: ['Weather balloons (SondeHub)', 'Aircraft (adsb.lol)', 'Ships, Baltic (Digitraffic AIS)'], view: [19, 54, 4.5e6],
    legend: [['#fb923c', 'weather balloon'], ['#f472b6', 'aircraft'], ['#2dd4bf', 'ship']] },
  network: { label: 'Network', title: 'Who is listening, and where is a station missing?',
    aim: 'The volunteer ground stations. More of them means more of the sky heard by everyone.',
    todo: 'Click a station to see what it hears, or ask where one is needed.',
    legend: [['#4ade80', 'station online'], ['#facc15', 'testing'], ['#6b7280', 'offline']] },
};
const MODULE_MODE = { interpreters: 'explore', comms: 'listen', gapmap: 'network', telemetry: 'explore', images: 'earth', nav: 'track', mesh: 'network', shadow: 'track' };
let mode = null;
const kept = {}; // mode -> labels of its layers that were on when it was left

/* Satellites and stations that appear in the messages now loaded. */
function heard() {
  const sat = new Set(), station = new Set();
  for (const e of (window.aoslos && window.aoslos.comms ? window.aoslos.comms.state.events : [])) {
    if (e.kind === 'carrier' || (e.kind === 'data' && !e.text)) continue;
    sat.add(e.sat); station.add(String(e.station));
  }
  return { sat, station };
}
const layerLabel = (input) => input.closest('label').textContent.trim();
const layersOf = (key) => [...document.querySelectorAll('#modules label[data-modes] input[type=checkbox]')].filter((i) => i.closest('label').dataset.modes.split(' ').includes(key));
const flip = (input, on) => { if (input.checked !== on) { input.checked = on; input.dispatchEvent(new Event('change')); } };

function showControls() {
  for (const el of document.querySelectorAll('[data-modes]')) el.hidden = !el.dataset.modes.split(' ').includes(mode);
}
function setMode(key, opts = {}) { // opts.quiet: something is about to be selected, so open no panel of its own
  if (!MODES[key]) return;
  const m = MODES[key], first = mode === null;
  if (mode && mode !== key) {
    kept[mode] = layersOf(mode).filter((i) => i.checked).map(layerLabel);
    layersOf(mode).forEach((i) => flip(i, false));
  }
  const changed = mode !== key;
  mode = key;
  document.body.dataset.mode = key;
  for (const b of $('modes').children) b.setAttribute('aria-current', String(b.dataset.key === key));
  $('modetitle').textContent = m.title; $('modeaim').textContent = m.aim; $('modedo').textContent = m.todo;
  $('legend').innerHTML = m.legend.map(([c, t]) => `<span class="dot" style="background:${c}"></span>${esc(t)}`).join('<br>');
  $('hint').textContent = m.hint || ''; $('hint').hidden = !m.hint;
  showControls();
  if (changed && !opts.quiet) {
    if (!first) select(null, null);
    const on = kept[key] || m.on || [];
    layersOf(key).forEach((i) => { if (on.includes(layerLabel(i))) flip(i, true); });
    if (m.view && !kept[key]) viewer.camera.flyTo({ destination: C.Cartesian3.fromDegrees(...m.view), duration: 1.2 });
    openModePanel();
  }
  applyFilter();
  if (!selected && !opts.quiet) setUrl(home());
}
function openModePanel() {
  const b = MODES[mode].open && [...$('modbuttons').children].find((x) => x.textContent.startsWith(MODES[mode].open));
  if (b) b.click();
}
let restoring = false; // while the browser goes back or forward, addresses are read, not written
function setUrl(url) {
  if (restoring || url === location.pathname + location.search + location.hash) return;
  history[setUrl.ready ? 'pushState' : 'replaceState'](null, '', url);
}
const home = () => location.pathname + location.search + (mode && mode !== 'listen' ? '#mode=' + mode : '');

/* ---------- propagation ---------- */

function ecfOf(sat, date, gmst) {
  const pv = satellite.propagate(sat.rec, date);
  if (!pv.position || Number.isNaN(pv.position.x)) return null;
  return satellite.eciToEcf(pv.position, gmst); // km
}

function updateSatellites() {
  const now = new Date();
  const gmst = satellite.gstime(now);
  for (const s of sats) {
    if (!s.rec) continue;
    const p = ecfOf(s, now, gmst);
    if (!p) { s.ecf = null; s.point.show = false; continue; }
    s.ecf = p;
    s.point.position = new C.Cartesian3(p.x * 1000, p.y * 1000, p.z * 1000);
  }
  if (selected && selected.kind !== 'sat') renderStation(selected.item, true);
  if (selected && selected.kind === 'sat') updateSatLive(selected.item);
}

/* Which satellites are above a station's horizon right now. */
function overhead(st) {
  const obs = { longitude: satellite.degreesToRadians(st.lng), latitude: satellite.degreesToRadians(st.lat), height: st.alt / 1000 };
  const out = [];
  for (const s of sats) {
    if (!s.ecf) continue;
    const la = satellite.ecfToLookAngles(obs, s.ecf);
    const el = satellite.radiansToDegrees(la.elevation);
    if (el < Math.max(st.horizon, 0)) continue;
    const hearable = s.tx.filter((t) => t.active && t.dl && st.ant.some((a) => t.dl >= a.f0 && t.dl <= a.f1));
    out.push({ s, el, az: satellite.radiansToDegrees(la.azimuth), hearable });
  }
  return out.sort((a, b) => (b.hearable.length > 0) - (a.hearable.length > 0) || b.el - a.el);
}

/* Which non-offline stations have a satellite above their horizon right now. */
function stationsSeeing(s) {
  if (!s.ecf) return [];
  const out = [];
  for (const st of stations) {
    if (st.status === 'Offline') continue;
    const obs = { longitude: satellite.degreesToRadians(st.lng), latitude: satellite.degreesToRadians(st.lat), height: st.alt / 1000 };
    const el = satellite.radiansToDegrees(satellite.ecfToLookAngles(obs, s.ecf).elevation);
    if (el >= Math.max(st.horizon, 0)) out.push({ st, el });
  }
  return out.sort((a, b) => b.el - a.el);
}

/* ---------- drawing ---------- */

function matches(s) {
  if (!filter.svc && !filter.mode) return true;
  return s.tx.some((t) => t.active && (!filter.svc || t.svc === filter.svc) && (!filter.mode || t.mode === filter.mode));
}

function applyFilter() {
  let shown = 0;
  const h = mode === 'listen' ? heard() : null, pick = selected && selected.kind, item = selected && selected.item;
  const sky = mode === 'sky' || mode === 'explore' || pick === 'station' || pick === 'place' || pick === 'rx';
  for (const s of sats) {
    if (!s.point) continue;
    // never show a satellite whose orbit could not be computed
    s.point.show = !!s.ecf && (s === item || (h && !sky ? h.sat.has(s.id) : sky && matches(s) && (mode !== 'sky' || s.tx.some((t) => t.active))));
    if (s.point.show) shown++;
  }
  const ground = mode === 'sky' || mode === 'explore' || mode === 'network' || pick === 'sat';
  for (const st of stations) st.point.show = st === item || (h && h.station.has(String(st.id))) || (ground && (st.status !== 'Offline' || (mode === 'network' && filter.offline)));
  const rx = $('websdr'); // gone when this site does not carry the receiver list
  receiverPoints.show = !!rx && rx.checked && !rx.closest('label').hidden;
  names(h);
  const online = stations.filter((g) => g.status === 'Online').length;
  $('counts').textContent = `${shown} of ${sats.filter((s) => s.rec).length} satellites shown · ${online} stations online of ${stations.length} registered`
    + (receivers.length ? ` · ${receivers.filter((r) => !r.hf).length} public web receivers (+${receivers.filter((r) => r.hf).length} shortwave)` : '');
}

/* Names on the globe are ordinary page text, not Cesium labels: Cesium draws letters by reading a canvas back, and browsers
   that protect against fingerprinting (Brave, Firefox with the setting on) fill that with noise. */
const tags = new Set();
function addTag(text, at, opts = {}) { // at() -> Cartesian3 or null; opts: { color, max (metres of camera distance), item }
  const el = document.createElement('div');
  el.className = 'tag3d'; el.textContent = text;
  if (opts.color) el.style.color = opts.color;
  if (opts.item) { el.classList.add('click'); el.onclick = () => select('sat', opts.item, false); }
  $('tags').append(el);
  const t = { el, at, max: opts.max || Infinity, remove() { tags.delete(t); el.remove(); } };
  tags.add(t);
  return t;
}
const occluder = new C.EllipsoidalOccluder(C.Ellipsoid.WGS84, C.Cartesian3.ZERO);
scene.postRender.addEventListener(() => {
  if (!tags.size) return;
  occluder.cameraPosition = viewer.camera.positionWC;
  for (const t of tags) {
    const p = t.at(), w = p && occluder.isPointVisible(p) && C.Cartesian3.distance(p, viewer.camera.positionWC) < t.max && C.SceneTransforms.worldToWindowCoordinates(scene, p);
    t.el.style.display = w ? '' : 'none';
    if (w) t.el.style.transform = `translate(${Math.round(w.x + 9)}px, ${Math.round(w.y - 8)}px)`;
  }
});
/* In Listen the few satellites on the globe carry their names. */
let nameTags = [], namesNow = '';
function names(h) {
  const list = h ? sats.filter((s) => s.point && s.point.show && h.sat.has(s.id)) : [], key = list.map((s) => s.id).join();
  if (key === namesNow) return;
  namesNow = key;
  nameTags.forEach((t) => t.remove());
  nameTags = list.map((s) => addTag(s.name, () => s.point && s.point.position, { item: s }));
}

/* Selection overlays are created once and read live values through CallbackProperty,
   so they follow the satellite without being rebuilt every second. */
const live = { orbit: [], sub: C.Cartesian3.ZERO, radius: 1, linkKey: '', links: [] };
const dyn = (fn) => new C.CallbackProperty(fn, false);

function setLinks(targets, color) { // targets: [{from: Cartesian3 | () => Cartesian3, to: same, key}]
  const key = targets.map((t) => t.key).join(',');
  if (key === live.linkKey) return;
  live.linkKey = key;
  for (const e of live.links) overlay.remove(e);
  live.links = targets.map((t) => overlay.add({ polyline: { positions: dyn(() => [t.from(), t.to()]), width: 1, material: color, arcType: C.ArcType.NONE } }));
}

function refreshSelection() {
  if (!selected) return;
  const now = new Date(), gmst = satellite.gstime(now);
  if (selected.kind === 'sat') {
    const s = selected.item;
    if (!s.rec || !s.ecf) return;
    const periodMin = (2 * Math.PI) / s.rec.no; // rec.no is rad/min
    const pts = [];
    for (let i = 0; i <= 120; i++) { // one revolution, drawn in the current Earth frame
      const p = ecfOf(s, new Date(now.getTime() + (i / 120) * periodMin * 60000), gmst);
      if (p) pts.push(new C.Cartesian3(p.x * 1000, p.y * 1000, p.z * 1000));
    }
    live.orbit = pts;
    // Footprint: the circle on the ground from which the satellite is above the horizon.
    const g = satellite.eciToGeodetic(satellite.propagate(s.rec, now).position, gmst);
    const re = 6371;
    live.sub = C.Cartesian3.fromRadians(g.longitude, g.latitude);
    live.radius = re * Math.acos(re / (re + g.height)) * 1000;
    setLinks(stationsSeeing(s).slice(0, 60).map(({ st }) => ({ key: st.id, from: () => st.point.position, to: () => s.point.position })), COL.Online.withAlpha(0.6));
  } else {
    const st = selected.item;
    setLinks(overhead(st).filter((o) => o.hearable.length).slice(0, 40).map((o) => ({ key: o.s.id, from: () => st.point.position, to: () => o.s.point.position })), COL.satOn.withAlpha(0.55));
  }
}

function drawSelection() {
  overlay.removeAll();
  live.linkKey = ''; live.links = []; live.orbit = [];
  if (!selected) return;
  if (selected.kind === 'sat' && selected.item.rec) {
    overlay.add({ polyline: { positions: dyn(() => live.orbit), width: 1.5, material: COL.satOn.withAlpha(0.75), arcType: C.ArcType.NONE } });
    overlay.add({
      position: dyn(() => live.sub),
      ellipse: { semiMajorAxis: dyn(() => live.radius), semiMinorAxis: dyn(() => live.radius), height: 0,
        material: COL.satOn.withAlpha(0.10), outline: true, outlineColor: COL.satOn.withAlpha(0.7) },
    });
  }
  refreshSelection();
}

/* ---------- panels ---------- */

function txTable(tx) {
  if (!tx.length) return '<p class="sub">No transmitters recorded in SatNOGS DB.</p>';
  return '<table><tr><th>Signal</th><th>Mode</th><th>Downlink</th><th>Service</th></tr>' + tx.map((t) =>
    `<tr class="${t.active ? '' : 'off'}"><td>${esc(t.d)}${t.ul ? `<br><small>uplink ${mhz(t.ul)} · ${esc(t.type)}</small>` : ''}</td>
     <td>${esc(t.mode || '–')}${t.baud ? `<br><small>${t.baud} Bd</small>` : ''}</td><td>${mhz(t.dl)}</td>
     <td>${esc(t.svc)}${t.active ? '' : '<br><small>inactive</small>'}</td></tr>`).join('') + '</table>';
}

/* One plain sentence about what a satellite sends, from the catalogue. */
function sentence(s) {
  const on = s.tx.filter((t) => t.active && t.dl), ham = (t) => [[28e6, 29.7e6], [144e6, 146e6], [430e6, 440e6]].some(([a, b]) => t.dl >= a && t.dl <= b), has = (re, f = () => true) => on.some((t) => f(t) && re.test(`${t.mode} ${t.d}`));
  const what = [has(/voice|repeater|transponder/i, ham) && 'voices of radio amateurs', has(/^CW\b/) && 'Morse code', has(/APRS|digipeat/i) && 'short text messages', has(/SSTV|LRPT|HRPT|imagery|camera/i) && 'pictures'].filter(Boolean);
  if (!on.length) return 'The catalogue lists no active transmitter for it.';
  return what.length ? `According to the catalogue it sends ${what.join(', ').replace(/, ([^,]*)$/, ' and $1')}${on.length > what.length ? ', and data for its operators' : ''}.` : 'According to the catalogue it sends data for its operators.';
}

function renderSat(s) {
  const active = s.tx.filter((t) => t.active).length;
  $('body').innerHTML = `<h2>${esc(s.name)}</h2>
    <div class="sub">${s.aka ? 'also ' + esc(s.aka) + ' · ' : ''}NORAD ${s.norad ?? '–'}</div>
    <p style="margin:6px 0">${esc(sentence(s))}</p>
    <div>${s.cc ? `<span class="tag">${esc(s.cc)}</span>` : ''}${s.op ? `<span class="tag">${esc(s.op)}</span>` : ''}
      ${s.launched ? `<span class="tag">launched ${s.launched}</span>` : ''}
    </div>
    <h3>Now</h3><div id="live">${s.rec ? '' : s.far ? 'More than 100,000 km from Earth, so it is not drawn on the globe.' : 'No orbit data in SatNOGS DB, so it is not drawn on the globe.'}</div>
    <div id="hooks"></div>
    <details><summary>All its signals in the catalogue (${active} active of ${s.tx.length})</summary>${txTable(s.tx)}</details>
    <h3>Links</h3><a href="https://db.satnogs.org/satellite/${encodeURIComponent(s.id)}" target="_blank" rel="noopener">SatNOGS DB entry</a>
    ${s.norad ? ` · <a href="https://network.satnogs.org/observations/?norad=${s.norad}" target="_blank" rel="noopener">recent observations</a>` : ''}
    ${s.web ? ` · <a href="${esc(s.web)}" target="_blank" rel="noopener">website</a>` : ''}`;
  $('info').style.display = 'block';
  runPanelHooks('sat', s);
  updateSatLive(s);
}

function updateSatLive(s) {
  const el = $('live');
  if (!el || !s.rec || !s.ecf) return;
  const now = new Date();
  const g = satellite.eciToGeodetic(satellite.propagate(s.rec, now).position, satellite.gstime(now));
  const seeing = stationsSeeing(s);
  const la = satellite.degreesLat(g.latitude), lo = satellite.degreesLong(g.longitude);
  el.innerHTML = `${Math.round(g.height).toLocaleString()} km up, ${esc(nearTown(la, lo) || 'over the open sea or empty land')} <small>(${la.toFixed(1)}°, ${lo.toFixed(1)}°)</small>.
    In view of ${seeing.length} active station${seeing.length === 1 ? '' : 's'}${seeing.length ? ': ' : '.'}
    ${seeing.slice(0, 8).map((o) => `<span class="link" data-st="${o.st.id}">${esc(o.st.name)}</span> <small>${o.el.toFixed(0)}°</small>`).join(', ')}${seeing.length > 8 ? ' …' : ''}`;
}

/* Upcoming passes over a station or a clicked place, for satellites it could receive. */
function passFinder(st, minutes = 120, stepS = 30) {
  const obs = { longitude: satellite.degreesToRadians(st.lng), latitude: satellite.degreesToRadians(st.lat), height: st.alt / 1000 };
  const horizon = Math.max(st.horizon, 0), t0 = Date.now(), n = (minutes * 60) / stepS;
  const times = Array.from({ length: n + 1 }, (_, k) => { const d = new Date(t0 + k * stepS * 1000); return [d, satellite.gstime(d)]; });
  return (s) => {
    const out = [];
    if (!s.rec) return out;
    const tx = s.tx.filter((t) => t.active && t.dl && st.ant.some((a) => t.dl >= a.f0 && t.dl <= a.f1));
    if (!tx.length) return out;
    let cur = null;
    for (let k = 0; k <= n; k++) {
      const p = ecfOf(s, times[k][0], times[k][1]);
      const el = p ? satellite.radiansToDegrees(satellite.ecfToLookAngles(obs, p).elevation) : -90;
      if (el >= horizon) {
        if (!cur) cur = { s, tx, start: times[k][0], end: times[k][0], max: el, already: k === 0 };
        else { cur.end = times[k][0]; if (el > cur.max) cur.max = el; }
      } else if (cur) { out.push(cur); cur = null; }
    }
    if (cur) out.push(cur);
    // Skip what is already up (listed under "right now") and passes that barely clear the horizon.
    return out.filter((q) => !q.already && q.max >= 10);
  };
}
const byStart = (a, b) => a.start - b.start;
function passes(st, minutes, stepS) { return sats.flatMap(passFinder(st, minutes, stepS)).sort(byStart); }
/* The same in slices of about 12 ms, so the globe keeps moving. stop() true = give up, returns null. */
async function passesAsync(st, stop) {
  const find = passFinder(st), out = [];
  let t = performance.now();
  for (const s of sats) {
    out.push(...find(s));
    if (performance.now() - t < 12) continue;
    await new Promise((r) => setTimeout(r));
    if (stop()) return null;
    t = performance.now();
  }
  return out.sort(byStart);
}

/* The next 12 hours for a person, not a radio operator: a few passes worth trying, in local time. */
const DIRECTIONS = ['north', 'north-east', 'east', 'south-east', 'south', 'south-west', 'west', 'north-west'];
function worth(s) {
  const on = s.tx.filter((t) => t.active && t.dl), ham = (t) => (t.dl >= 144e6 && t.dl <= 146e6) || (t.dl >= 430e6 && t.dl <= 440e6);
  const was = heard().sat.has(s.id), find = (re, f) => on.find((t) => f(t) && re.test(`${t.mode} ${t.d}`));
  const v = find(/voice|repeater|crew/i, (t) => ham(t) && /^FM/.test(t.mode || ''));
  if (s.norad === 25544) return { rank: 3, what: 'voices, text messages, now and then pictures', easy: 'any scanner or walkie-talkie for 145/437 MHz', tx: v };
  if (v) return { rank: was ? 3 : 1.5, what: 'people talking', easy: 'a scanner or walkie-talkie', tx: v };
  if (/^METEOR.M2/i.test(s.name) && find(/LRPT/, () => true)) return { rank: 2.5, what: 'weather pictures', easy: 'a USB radio stick and a computer', tx: find(/LRPT/, () => true) };
  const c = was && find(/^CW\b/, ham);
  return c ? { rank: 1.5, what: 'Morse code', easy: 'a USB radio stick', tx: c } : null;
}
function showTonight(st) {
  setTimeout(() => {
    const el = $('tonight');
    if (!el || !selected || selected.item !== st) return;
    const obs = { longitude: satellite.degreesToRadians(st.lng), latitude: satellite.degreesToRadians(st.lat), height: 0 };
    const find = passFinder({ ...st, ant: [{ f0: 0, f1: 1e12 }] }, 720, 60), list = [];
    for (const s of sats) {
      const w = s.rec && worth(s);
      if (!w) continue;
      for (const q of find(s)) if (q.max >= 20) list.push({ ...q, ...w, score: w.rank * 30 + q.max });
    }
    const seen = {}, best = list.sort((a, b) => b.score - a.score).filter((q) => (seen[q.s.id] = (seen[q.s.id] || 0) + 1) <= 2).slice(0, 8).sort(byStart);
    const time = (d) => d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    el.innerHTML = best.length ? best.map((q) => {
      const mid = new Date((q.start.getTime() + q.end.getTime()) / 2), p = ecfOf(q.s, mid, satellite.gstime(mid));
      const az = p ? satellite.radiansToDegrees(satellite.ecfToLookAngles(obs, p).azimuth) : 0;
      return `<div style="display:flex;gap:10px;padding:8px 0;border-bottom:1px solid var(--line)"><b style="font-size:16px;color:var(--text);min-width:3.2em">${esc(time(q.start))}</b>
        <div><span class="link" data-sat="${esc(q.s.id)}" style="font-size:14.5px">${esc(friendly(q.s))}</span>, ${q.max > 70 ? 'almost overhead' : (q.max > 40 ? 'high in the ' : 'low in the ') + DIRECTIONS[Math.round(az / 45) % 8]}, ${Math.max(1, Math.round((q.end - q.start) / 60000))} min<br>
        <span style="color:var(--text)">${esc(q.what)}</span> · needs ${esc(q.easy)}${q.tx ? ` · ${mhz(q.tx.dl)}` : ''}</div></div>`;
    }).join('') + '<div style="margin-top:6px">Times on your clock. A pass does not promise a signal: somebody has to be talking.</div>' : 'Nothing easy in the next 12 hours.';
  }, 60);
}
const friendly = (s) => (s.norad === 25544 ? 'Space station (ISS)' : s.norad === 27607 ? 'SO-50' : s.name);

function showPasses(st) {
  setTimeout(async () => {
    const el = $('passes');
    const gone = () => !el || !el.isConnected || !selected || selected.item !== st;
    if (gone()) return;
    const list = await passesAsync(st, gone);
    if (!list || gone()) return;
    const hhmm = (d) => d.toISOString().slice(11, 16);
    el.innerHTML = list.length ? `<div class="sub">${list.length} passes reaching at least 10°. Times in UTC.</div>
      <table><tr><th>Rise</th><th>Satellite</th><th>Max</th><th>Signals</th></tr>` + list.slice(0, 40).map((q) =>
      `<tr><td>${hhmm(q.start)}<br><small>${Math.max(1, Math.round((q.end - q.start) / 60000))} min</small></td>
       <td><span class="link" data-sat="${esc(q.s.id)}">${esc(q.s.name)}</span></td><td>${q.max.toFixed(0)}°</td>
       <td>${q.tx.slice(0, 2).map((t) => `${esc(t.mode || '?')} ${mhz(t.dl)}`).join('<br>')}</td></tr>`).join('') + '</table>'
      : '<div class="sub">No passes above 10° in the next 2 hours.</div>';
  }, 30);
}

function nearest(list, lat, lng, n = 5) {
  const rad = Math.PI / 180;
  const dist = (g) => 6371 * Math.acos(Math.min(1, Math.sin(lat * rad) * Math.sin(g.lat * rad) + Math.cos(lat * rad) * Math.cos(g.lat * rad) * Math.cos((g.lng - lng) * rad)));
  return list.map((g) => ({ g, km: dist(g) })).sort((a, b) => a.km - b.km).slice(0, n);
}
const nearestStations = (lat, lng) => nearest(stations.filter((g) => g.status !== 'Offline'), lat, lng);

function renderStation(st, liveOnly) {
  const up = overhead(st);
  const hear = up.filter((o) => o.hearable.length);
  const liveHtml = `<div class="sub">${up.length} satellites above the horizon (${st.horizon}°), ${hear.length} ${st.place ? 'with an active transmitter' : 'transmitting in its antenna range'}.</div>` +
    (hear.length ? '<table><tr><th>Satellite</th><th>Elev.</th><th>Signals</th></tr>' + hear.slice(0, 25).map((o) =>
      `<tr><td><span class="link" data-sat="${esc(o.s.id)}">${esc(o.s.name)}</span></td><td>${o.el.toFixed(0)}°</td>
       <td>${o.hearable.slice(0, 3).map((t) => `${esc(t.mode || '?')} ${mhz(t.dl)}`).join('<br>')}</td></tr>`).join('') + '</table>' : '');
  if (liveOnly) { const el = $('live'); if (el) el.innerHTML = liveHtml; return; }
  const head = st.web
    ? `<h2>${esc(st.name)}</h2><div class="sub">Public internet receiver · ${st.lat.toFixed(2)}°, ${st.lng.toFixed(2)}° · run by its owner, not by SatNOGS</div>
       <h3>Listen live</h3><table>${st.rx.map((r) => `<tr><td><a href="${esc(r.url)}" target="_blank" rel="noopener noreferrer">${esc(r.label || r.url)}</a></td>
         <td>${esc(r.type)}${r.type === 'KiwiSDR' ? '<br><small>shortwave only</small>' : r.vu ? '<br><small>mentions VHF/UHF</small>' : ''}</td></tr>`).join('')}</table>
       <div class="sub">Opens the owner's own page; you tune it yourself. The directory does not list frequency coverage, so the lists below assume ${st.hf ? 'shortwave (0–30 MHz)' : 'the 2 m and 70 cm satellite bands'}.</div>`
    : st.place
    ? `<h2>${esc(st.name === 'From here' ? 'From here' : st.name)}</h2><div class="sub">${esc(nearTown(st.lat, st.lng))} (${st.lat.toFixed(2)}°, ${st.lng.toFixed(2)}°)</div>
       <h3>Best in the next 12 hours</h3><div id="tonight" class="sub">Looking…</div>
       <details><summary>Everything, with radio details</summary>
       <label class="chk">Antenna for <select id="placeband">${Object.entries(PLACE_BANDS).map(([k, b]) => `<option value="${k}"${k === placeBand ? ' selected' : ''}>${b.label}</option>`).join('')}</select></label>
       <h3>Nearest active stations</h3><table>${nearestStations(st.lat, st.lng).map((o) =>
         `<tr><td><span class="link" data-st="${o.g.id}">${esc(o.g.name)}</span></td><td>${Math.round(o.km).toLocaleString()} km</td><td>${o.g.status}</td></tr>`).join('')}</table>
       ${receivers.length ? `<h3>Nearest public web receivers</h3><table>${nearest(receivers.filter((r) => !r.hf), st.lat, st.lng).map((o) =>
         `<tr><td><span class="link" data-rx="${o.g.id}">${esc(o.g.name)}</span></td><td>${Math.round(o.km).toLocaleString()} km</td><td>${o.g.rx.some((r) => r.vu) ? 'VHF/UHF' : ''}</td></tr>`).join('')}</table>` : ''}`
    : `<h2>${esc(st.name)}</h2>
    <div class="sub">Station #${st.id} · ${esc(st.qth || '')} · ${st.lat.toFixed(2)}°, ${st.lng.toFixed(2)}° · ${st.alt} m</div>
    <div><span class="tag"><span class="dot" style="background:${COL[st.status].toCssColorString()}"></span>${st.status}</span>
      <span class="tag">${st.obs.toLocaleString()} observations</span>${st.seen ? `<span class="tag">last seen ${st.seen}</span>` : ''}</div>
    <h3>Antennas</h3>${st.ant.length ? '<table>' + st.ant.map((a) => `<tr><td>${esc(a.type)}</td><td>${esc(a.band)}</td><td>${(a.f0 / 1e6).toFixed(0)}–${(a.f1 / 1e6).toFixed(0)} MHz</td></tr>`).join('') + '</table>' : '<p class="sub">None listed.</p>'}`;
  $('body').innerHTML = `${head}
    <h3>${st.place ? 'Receivable right now' : 'What it could hear right now'}</h3><div id="live">${liveHtml}</div>
    <h3>Passes in the next 2 hours</h3><div id="passes" class="sub">Computing…</div>
    ${st.place ? '</details><div id="hooks"></div>' : ''}
    ${st.place || st.web ? '' : `<h3>Links</h3><a href="https://network.satnogs.org/stations/${st.id}/" target="_blank" rel="noopener">SatNOGS station page</a>`}`;
  $('info').style.display = 'block';
  runPanelHooks(st.web ? 'rx' : st.place ? 'place' : 'station', st);
  if (st.place) showTonight(st);
  showPasses(st);
}

/* Feed of observations that SatNOGS stations uploaded recently (from the snapshot). */
function renderRecent() {
  select(null, null);
  const rows = recent.map((o) => {
    const s = sats.find((x) => x.id === o.sat), g = stations.find((x) => x.id === o.station);
    return `<tr><td>${o.end.slice(5, 16).replace('T', ' ')}</td>
      <td>${s ? `<span class="link" data-sat="${esc(s.id)}">${esc(s.name)}</span>` : 'NORAD ' + o.norad}<br><small>${esc(o.mode || '')} ${mhz(o.freq)}</small></td>
      <td>${g ? `<span class="link" data-st="${g.id}">${esc(g.name)}</span>` : 'station ' + o.station}<br>
        <small>${o.frames ? o.frames + ' decoded frame' + (o.frames === 1 ? '' : 's') + ' · ' : ''}<a href="https://network.satnogs.org/observations/${o.id}/" target="_blank" rel="noopener">waterfall and audio</a></small></td></tr>`;
  }).join('');
  $('body').innerHTML = `<h2>Recently heard</h2>
    <div class="sub">Latest observations that station owners or SatNOGS rated as good. Times in UTC. As of the snapshot, not live.</div>
    ${rows ? '<table><tr><th>Ended</th><th>Satellite</th><th>Station</th></tr>' + rows + '</table>' : '<p class="sub">The snapshot holds no observations (SatNOGS limits anonymous requests; run the ingest again later).</p>'}`;
  $('info').style.display = 'block';
}

function select(kind, item, fly) {
  if (selected) {
    const p = selected.item.point;
    if (selected.kind === 'place') { stationPoints.remove(p); selected.item.point = null; }
    else if (p) { p.pixelSize = selected.size; p.outlineWidth = selected.outline; p.outlineColor = C.Color.BLACK; }
  }
  if (item && kind === 'place') {
    item.point = stationPoints.add({ position: C.Cartesian3.fromDegrees(item.lng, item.lat), pixelSize: 9, color: COL.pick, id: { kind: 'place', item } });
  }
  selected = item ? { kind, item, size: item.point ? item.point.pixelSize : 0, outline: item.point ? item.point.outlineWidth : 0 } : null;
  document.body.classList.toggle('panel', !!selected);
  $('back').hidden = !(selected && MODES[mode || 'listen'].open);
  if (selected) $('back').textContent = mode === 'earth' ? '‹ Back to pictures' : '‹ Back to messages';
  $('hint').hidden = !!selected || !MODES[mode || 'listen'].hint;
  applyFilter();
  if (!selected) { $('info').style.display = 'none'; overlay.removeAll(); if (!select.quiet) setUrl(home()); return; }
  if (item.point) { item.point.show = true; item.point.pixelSize = 11; item.point.outlineColor = COL.pick; item.point.outlineWidth = 2; }
  if (kind === 'sat') renderSat(item); else renderStation(item);
  setUrl(kind === 'sat' ? (item.norad ? '#sat=' + item.norad : home())
    : kind === 'place' ? `#at=${item.lat.toFixed(3)},${item.lng.toFixed(3)}` : kind === 'rx' ? home() : '#station=' + item.id);
  drawSelection();
  if (fly && item.point && item.point.position) {
    const c = C.Cartographic.fromCartesian(item.point.position);
    viewer.camera.flyTo({ destination: C.Cartesian3.fromRadians(c.longitude, c.latitude, Math.max(c.height * 4, 1.4e7)), duration: 1.2 });
  }
}

/* What a person at a clicked place could plausibly receive; the whole catalogue gives hundreds of passes. */
const PLACE_BANDS = {
  vu: { label: '2 m and 70 cm (simple antenna)', ant: [{ f0: 144e6, f1: 146e6 }, { f0: 430e6, f1: 440e6 }] },
  wx: { label: '137 MHz (weather pictures)', ant: [{ f0: 136e6, f1: 138e6 }] },
  l: { label: '1.5 to 1.8 GHz (small dish)', ant: [{ f0: 1.5e9, f1: 1.8e9 }] },
  all: { label: 'every frequency', ant: [{ f0: 0, f1: 1e12 }] },
};
let placeBand = 'vu';
const placeAt = (lat, lng, name) => ({ place: true, id: 'place', name: name || 'From here', lat, lng, alt: 0, horizon: 10, ant: PLACE_BANDS[placeBand].ant, status: 'Place' });

/* ---------- map layers ---------- */

const BASES = {
  s2: { credit: '<a href="https://s2maps.eu" target="_blank" rel="noopener">Sentinel-2 cloudless</a> 2016 by EOX IT Services GmbH (contains modified Copernicus Sentinel data 2016), <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener">CC BY 4.0</a>',
    make: () => new C.UrlTemplateImageryProvider({ url: 'https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/{z}/{y}/{x}.jpg', maximumLevel: 13 }) },
  viirs: { credit: 'NASA GIBS, VIIRS NOAA-20 true colour', under: 'ne', // some cloud tiles are missing: show land and sea there
    make: () => { // yesterday's global mosaic: today's is still being filled in
      const day = new Date(Date.now() - 86400000).toISOString().slice(0, 10);
      BASES.viirs.credit = `NASA GIBS, VIIRS NOAA-20 true colour, ${day}; where it has no picture, Natural Earth`;
      return new C.UrlTemplateImageryProvider({ url: `https://gibs.earthdata.nasa.gov/wmts/epsg4326/best/VIIRS_NOAA20_CorrectedReflectance_TrueColor/default/${day}/250m/{z}/{y}/{x}.jpg`, tilingScheme: new C.GeographicTilingScheme(), maximumLevel: 8 });
    } },
  ne: { credit: 'Natural Earth II', make: () => C.TileMapServiceImageryProvider.fromUrl(C.buildModuleUrl('Assets/Textures/NaturalEarthII')) },
};
async function setBase(key) {
  const provider = await BASES[key].make(), under = BASES[key].under && await BASES[BASES[key].under].make();
  if ($('base').value !== key) return; // switched again meanwhile
  viewer.imageryLayers.removeAll();
  if (under) viewer.imageryLayers.addImageryProvider(under);
  const layer = viewer.imageryLayers.addImageryProvider(provider);
  if (under) { layer.colorToAlpha = C.Color.BLACK; layer.colorToAlphaThreshold = 0.03; } // polar night is black in the picture itself
  $('basecredit').innerHTML = BASES[key].credit;
}

let coverage = null;
function setCoverage(on) {
  if (!coverage) { // ground area from which each active station sees a satellite at 550 km above its own horizon limit
    coverage = new C.CustomDataSource('coverage');
    viewer.dataSources.add(coverage);
    const re = 6371, h = 550;
    for (const g of stations) {
      if (g.status === 'Offline') continue;
      const e = Math.max(g.horizon, 0) * Math.PI / 180;
      const r = re * (Math.acos((re * Math.cos(e)) / (re + h)) - e) * 1000;
      coverage.entities.add({ position: C.Cartesian3.fromDegrees(g.lng, g.lat), ellipse: { semiMajorAxis: r, semiMinorAxis: r, height: 0,
        fill: false, outline: true, outlineColor: COL.Online.withAlpha(0.45) } }); // outlines only: 360 overlapping fills turn Europe solid green
    }
  }
  coverage.show = on;
}

/* ---------- interaction ---------- */

new C.ScreenSpaceEventHandler(scene.canvas).setInputAction((e) => {
  const hit = mode === 'sky' && !receiverPoints.show ? null : scene.pick(e.position); // in My sky a click always means "here"
  if (hit && hit.id && hit.id.kind) { select(hit.id.kind, hit.id.item, false); return; }
  if (mode !== 'sky' && mode !== 'network') return; // elsewhere a click on the ground means nothing
  const ground = viewer.camera.pickEllipsoid(e.position, scene.globe.ellipsoid);
  if (!ground) return;
  const c = C.Cartographic.fromCartesian(ground);
  select('place', placeAt(C.Math.toDegrees(c.latitude), C.Math.toDegrees(c.longitude)), false);
}, C.ScreenSpaceEventType.LEFT_CLICK);

/* Closing a detail in a mode that has a list goes back to the list; closing the list shows the globe. */
function closePanel() {
  const detail = !!selected && MODES[mode].open;
  select(null, null);
  if (detail) openModePanel();
}
$('close').onclick = closePanel;
$('back').onclick = closePanel;
/* What looks like a link can be used from the keyboard too. */
new MutationObserver(() => { for (const el of $('body').querySelectorAll('.link:not([tabindex]), [data-image]:not([tabindex])')) { el.tabIndex = 0; el.setAttribute('role', 'button'); } }).observe($('body'), { childList: true, subtree: true });
$('body').addEventListener('keydown', (e) => { if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('[role=button]')) { e.preventDefault(); e.target.click(); } });
document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape') return;
  if ($('results').innerHTML) { $('results').innerHTML = ''; $('q').focus(); } else if ($('info').style.display === 'block') closePanel();
});
$('body').addEventListener('click', (e) => {
  const t = e.target.closest('[data-sat],[data-st],[data-rx]');
  if (!t) return;
  if (t.dataset.rx) select('rx', receivers.find((r) => r.id === t.dataset.rx), true);
  else if (t.dataset.sat) select('sat', sats.find((s) => s.id === t.dataset.sat), true);
  else select('station', stations.find((g) => String(g.id) === t.dataset.st), true);
});
$('body').addEventListener('change', (e) => {
  if (e.target.id !== 'placeband' || !selected || selected.kind !== 'place') return;
  placeBand = e.target.value;
  select('place', placeAt(selected.item.lat, selected.item.lng), false);
});
$('base').onchange = (e) => setBase(e.target.value);
$('shade').onchange = (e) => { scene.globe.enableLighting = e.target.checked; };
$('cover').onchange = (e) => setCoverage(e.target.checked);
$('recent').onclick = renderRecent;
$('websdr').onchange = applyFilter;
$('modes').innerHTML = Object.entries(MODES).map(([k, m]) => `<button type="button" data-key="${k}" title="${esc(m.title)}">${esc(m.label)}</button>`).join('');
$('modes').onclick = (e) => { const b = e.target.closest('[data-key]'); if (!b) return; if (b.dataset.key === mode) { select(null, null); openModePanel(); } else setMode(b.dataset.key); };
$('locate').onclick = () => {
  if (!navigator.geolocation) return api.toast('This browser cannot tell your location. Click your place on the globe.');
  navigator.geolocation.getCurrentPosition((p) => select('place', placeAt(p.coords.latitude, p.coords.longitude), true), // stays in the browser
    () => api.toast('No location given. Click your place on the globe.'), { maximumAge: 600000, timeout: 15000 });
};

$('q').addEventListener('input', () => {
  const q = $('q').value.trim().toLowerCase();
  const box = $('results');
  if (q.length < 2) { box.innerHTML = ''; return; }
  const hits = [];
  for (const s of sats) if (s.name.toLowerCase().includes(q) || String(s.norad) === q || (s.aka || '').toLowerCase().includes(q)) hits.push(['sat', s]);
  for (const g of stations) if (g.name.toLowerCase().includes(q) || String(g.id) === q) hits.push(['station', g]);
  const towns = cities.filter((c) => c[0].toLowerCase().startsWith(q) || (c[4] || '').toLowerCase().startsWith(q)).slice(0, 5).map((c) => ['place', c]);
  hits.sort((a, b) => (b[1].name.toLowerCase().split(/[ (]/)[0] === q) - (a[1].name.toLowerCase().split(/[ (]/)[0] === q)); // "iss" means the ISS
  const all = (mode === 'sky' ? [...towns, ...hits] : [...hits.slice(0, 12), ...towns, ...hits.slice(12)]).slice(0, 30);
  box.innerHTML = all.map(([k, o], i) => `<button type="button" data-i="${i}">${esc(k === 'place' ? o[0] : o.name)} <small>${k === 'sat' ? 'satellite ' + (o.norad ?? '') : k === 'place' ? esc(o[1]) + ' · what can I hear there?' : 'station · ' + o.status}</small></button>`).join('') || '<small>No match.</small>';
  box.onclick = (e) => {
    const d = e.target.closest('[data-i]');
    if (!d) return;
    const [k, o] = all[+d.dataset.i];
    box.innerHTML = ''; $('q').value = ''; $('q').blur();
    setMode(k === 'sat' ? 'explore' : k === 'place' ? 'sky' : 'network', { quiet: true });
    if (k === 'place') select('place', placeAt(o[2], o[3], o[0]), true); else select(k, o, true);
  };
});
$('q').addEventListener('keydown', (e) => {
  const first = $('results').querySelector('button');
  if (e.key === 'Enter' && first) { e.preventDefault(); first.click(); }
  if (e.key === 'ArrowDown' && first) { e.preventDefault(); first.focus(); }
});
$('results').addEventListener('keydown', (e) => {
  const to = e.key === 'ArrowDown' ? e.target.nextElementSibling : e.key === 'ArrowUp' ? e.target.previousElementSibling || $('q') : null;
  if (to) { e.preventDefault(); to.focus(); }
});
let cities = []; // [name, country, lat, lng, plain spelling]; Natural Earth, public domain
fetch('data/cities.json').then((r) => (r.ok ? r.json() : [])).then((d) => { cities = Array.isArray(d) ? d : []; }).catch(() => {});
/* "near Rome, Italy" for a point, or '' far from any town. */
function nearTown(lat, lng) {
  let best = null, km = 600;
  const k = Math.cos(lat * Math.PI / 180);
  for (const c of cities) { const d = Math.hypot(c[2] - lat, (((c[3] - lng) + 540) % 360 - 180) * k) * 111.3; if (d < km) { km = d; best = c; } }
  return !best ? '' : km < 80 ? `near ${best[0]}, ${best[1]}` : `${Math.round(km / 10) * 10} km from ${best[0]}, ${best[1]}`;
}
$('svc').onchange = (e) => { filter.svc = e.target.value; applyFilter(); };
$('mode').onchange = (e) => { filter.mode = e.target.value; applyFilter(); };
$('offline').onchange = (e) => { filter.offline = e.target.checked; applyFilter(); };

function fail(text) {
  $('modetitle').textContent = text; $('modeaim').innerHTML = '<button type="button" onclick="location.reload()">Try again</button>'; $('modedo').textContent = '';
}
/* Shareable links: #sat=25544 (NORAD id) or #station=2 (SatNOGS station id). */
function openFromHash() {
  const at = location.hash.match(/^#at=(-?[\d.]+),(-?[\d.]+)$/);
  const want = location.hash.match(/^#mode=(\w+)$/);
  if (want && MODES[want[1]]) { if (mode === want[1]) { select(null, null); openModePanel(); } else setMode(want[1]); return; }
  if (!location.hash || location.hash.startsWith('#msg=')) { if (mode === 'listen') { select(null, null); openModePanel(); } else setMode('listen'); return; }
  if (at) { if (mode !== 'sky') setMode('sky', { quiet: true }); if (!(selected && selected.kind === 'place')) select('place', placeAt(+at[1], +at[2]), true); return; }
  const m = location.hash.match(/^#(sat|station)=(\d+)$/);
  if (!m) return;
  const item = m[1] === 'sat' ? sats.find((s) => String(s.norad) === m[2]) : stations.find((g) => String(g.id) === m[2]);
  if (!item || (selected && selected.item === item)) return;
  setMode(m[1] === 'sat' ? 'explore' : 'network', { quiet: true });
  select(m[1], item, true);
}

/* ---------- modules ----------
   A module is one file web/modules/<name>.js that calls aoslos.register({ id, init(api) }).
   Modules never edit this file; they use the api object below. Missing files are skipped. */
const MODULES = ['interpreters', 'comms', 'gapmap', 'telemetry', 'images', 'nav', 'mesh', 'shadow'];
const HOOK_ORDER = ['comms', 'images', 'telemetry'];
const panelHooks = { sat: [], station: [], place: [], rx: [] };
function runPanelHooks(kind, item) {
  const place = (fn) => { const i = HOOK_ORDER.indexOf(fn.module); return i < 0 ? 9 : i; };
  for (const fn of [...panelHooks[kind]].sort((a, b) => place(a) - place(b))) {
    try { const html = fn(item); if (html) ($('hooks') || $('body')).insertAdjacentHTML('beforeend', html); } catch (err) { console.error('panel hook', err); }
  }
}
const api = {
  C, viewer, scene, esc, mhz, overhead, passes, nearest, stationsSeeing, ecfOf, select,
  get sats() { return sats; }, get stations() { return stations; }, get receivers() { return receivers; },
  get recent() { return recent; }, get selected() { return selected; },
  /* Replace the right-hand panel with your own HTML (clears the current selection). */
  showPanel(html) { select.quiet = true; select(null, null); select.quiet = false; if (location.hash.match(/^#(sat|station|at)=/)) setUrl(home()); $('hint').hidden = true; document.body.classList.add('panel'); $('body').innerHTML = html; $('info').style.display = 'block'; },
  addTag, nearTown, passFinder, pushUrl: (u) => setUrl(u),
  /* Recompute what is on the globe, e.g. after new messages. */
  redraw() { applyFilter(); },
  /* Add a checkbox under the search box; fn(checked) runs on change. Returns the input. */
  addToggle(label, checked, fn) {
    const l = document.createElement('label'); l.className = 'chk'; l.dataset.modes = this.mode || 'explore'; l.hidden = l.dataset.modes !== mode;
    const i = document.createElement('input'); i.type = 'checkbox'; i.checked = !!checked;
    i.onchange = () => fn(i.checked); l.append(i, ' ' + label); $('modules').append(l); return i;
  },
  /* Add a button under the search box. Returns the button. */
  addButton(label, fn) { const b = document.createElement('button'); b.type = 'button'; b.textContent = label; b.onclick = fn; b.dataset.modes = this.mode || 'explore'; b.hidden = b.dataset.modes !== mode; $('modbuttons').append(b); return b; },
  /* fn(item) returns HTML appended to the panel of kind 'sat' | 'station' | 'place' | 'rx'. */
  onPanel(kind, fn) { fn.module = this.id; panelHooks[kind].push(fn); },
  /* Pop-up notice, bottom right. opts: { onClick, ms (default 12000, 0 = stays), cls ('alert' for calls for help) }. */
  toast(html, opts = {}) {
    const t = document.createElement('div'); t.className = 'toast ' + (opts.cls || ''); t.innerHTML = html;
    t.onclick = () => { if (opts.onClick) opts.onClick(); t.remove(); };
    $('toasts').prepend(t);
    if (opts.ms !== 0) setTimeout(() => t.remove(), opts.ms || 12000);
    return t;
  },
};
/* A mode opened before its module had arrived (first load, or a link): switch its layers and panel on now. */
function enterLate() {
  if (location.hash && !location.hash.startsWith('#mode=')) return;
  layersOf(mode).forEach((i) => { if (!kept[mode] && (MODES[mode].on || []).includes(layerLabel(i))) flip(i, true); });
  openModePanel();
}
function loadModules() {
  window.aoslos.api = api;
  window.aoslos.register = (m) => { try { m.init(Object.assign(Object.create(api), { mode: MODULE_MODE[m.id], id: m.id })); console.info('module loaded:', m.id); if (MODULE_MODE[m.id] === mode && !selected && $('info').style.display !== 'block') enterLate(); } catch (err) { console.error('module failed:', m.id, err); } };
  for (const name of MODULES) { const el = document.createElement('script'); el.src = `modules/${name}.js`; document.body.appendChild(el); }
}

/* ---------- load ---------- */

function fillSelect(id, counts) {
  $(id).insertAdjacentHTML('beforeend', [...counts].sort((a, b) => b[1] - a[1]).map(([k, n]) => `<option value="${esc(k)}">${esc(k)} (${n})</option>`).join(''));
}

fetch('data/snapshot.json').then((r) => { if (!r.ok) throw new Error('snapshot ' + r.status); return r.json(); }).then((snap) => {
  sats = snap.satellites; stations = snap.stations; recent = snap.recent || [];
  $('gen').textContent = snap.generated.replace('T', ' ').replace('Z', ' UTC');
  const svc = new Map(), mods = new Map();
  for (const s of sats) {
    const active = s.tx.filter((t) => t.active);
    for (const t of active) { svc.set(t.svc, (svc.get(t.svc) || 0) + 1); if (t.mode) mods.set(t.mode, (mods.get(t.mode) || 0) + 1); }
    if (!s.tle) continue;
    try { s.rec = satellite.twoline2satrec(s.tle[0], s.tle[1]); } catch { continue; }
    if (s.rec.error) { s.rec = null; continue; }
    s.point = satPoints.add({ position: C.Cartesian3.ZERO, pixelSize: active.length ? 4 : 3, color: active.length ? COL.satOn : COL.satOff, id: { kind: 'sat', item: s } });
  }
  for (const g of stations) {
    g.point = stationPoints.add({
      position: C.Cartesian3.fromDegrees(g.lng, g.lat, g.alt), pixelSize: g.status === 'Offline' ? 3 : 6,
      color: COL[g.status] || COL.Offline, outlineColor: C.Color.BLACK, outlineWidth: g.status === 'Offline' ? 0 : 1,
      id: { kind: 'station', item: g },
    });
  }
  fillSelect('svc', svc); fillSelect('mode', mods);
  updateSatellites();
  // Objects beyond 100,000 km (two in the catalogue) make Cesium's depth partitioning fail when
  // the camera is close to the ground, so they stay in the catalogue but are not drawn.
  for (const s of sats) {
    if (!s.ecf || Math.hypot(s.ecf.x, s.ecf.y, s.ecf.z) < 1e5) continue;
    satPoints.remove(s.point); s.point = null; s.rec = null; s.ecf = null; s.far = true;
  }
  applyFilter();
  setInterval(() => { updateSatellites(); refreshSelection(); }, 1000);
  setBase('s2');
  fetch('data/receivers.json').then((r) => (r.ok ? r.json() : null)).then((d) => {
    if (!d) { $('websdr').closest('label').remove(); return; } // this site does not carry the list
    const VU = [{ f0: 130e6, f1: 150e6 }, { f0: 400e6, f1: 470e6 }], HF = [{ f0: 0, f1: 30e6 }];
    receivers = d.sites.map((x, i) => {
      const hf = x.rx.every((r) => r.type === 'KiwiSDR');
      const item = { web: true, hf, id: 'rx' + i, name: x.name || 'Web receiver', lat: x.lat, lng: x.lng, alt: 0, horizon: 10, ant: hf ? HF : VU, status: 'Receiver', rx: x.rx };
      item.point = receiverPoints.add({ position: C.Cartesian3.fromDegrees(x.lng, x.lat), pixelSize: hf ? 3 : 5, color: hf ? COL.rxHf : COL.rx, id: { kind: 'rx', item } });
      return item;
    });
    window.aoslos.receivers = receivers;
    $('rxcredit').textContent = ' · receivers: receiverbook.de';
    applyFilter();
  }).catch(() => {});
  window.aoslos = { sats, stations, recent, select, overhead, stationsSeeing, passes, setMode, get mode() { return mode; } };
  openFromHash();
  if (!mode) setMode('listen');
  setUrl.ready = true;
  window.addEventListener('popstate', () => { restoring = true; try { openFromHash(); } finally { restoring = false; } });
  loadModules(); // for the console and tests
}).catch((err) => { console.error(err); fail('The satellite data did not load.'); });
