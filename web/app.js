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
};
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const mhz = (hz) => (hz ? (hz / 1e6).toFixed(3) + ' MHz' : '–');

C.Ion.defaultAccessToken = undefined;
const viewer = new C.Viewer('globe', {
  baseLayer: C.ImageryLayer.fromProviderAsync(
    C.TileMapServiceImageryProvider.fromUrl(C.buildModuleUrl('Assets/Textures/NaturalEarthII'))),
  baseLayerPicker: false, geocoder: false, timeline: false, animation: false, homeButton: false,
  sceneModePicker: false, navigationHelpButton: false, fullscreenButton: false, infoBox: false,
  selectionIndicator: false, requestRenderMode: false,
});
const scene = viewer.scene;
window.__viewer = viewer;
scene.globe.enableLighting = true;
scene.skyAtmosphere.show = true;
viewer.camera.setView({ destination: C.Cartesian3.fromDegrees(19, 45, 2.2e7) });

// Points are drawn in the translucent pass so they are left out of the depth pick that
// mouse-wheel zoom uses; with opaque points, zooming with a satellite under the cursor
// turned the camera position into NaN and stopped rendering.
const satPoints = scene.primitives.add(new C.PointPrimitiveCollection({ blendOption: C.BlendOption.TRANSLUCENT }));
const stationPoints = scene.primitives.add(new C.PointPrimitiveCollection({ blendOption: C.BlendOption.TRANSLUCENT }));
const overlay = viewer.entities; // orbit line, footprint, links for the current selection

let sats = [], stations = [], selected = null;
const filter = { svc: '', mode: '', offline: false };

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
  if (selected && selected.kind === 'station') renderStation(selected.item, true);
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
  for (const s of sats) {
    if (!s.point) continue;
    s.point.show = !!s.ecf && matches(s); // never show a satellite whose orbit could not be computed
    if (s.point.show) shown++;
  }
  for (const st of stations) st.point.show = filter.offline || st.status !== 'Offline';
  const online = stations.filter((g) => g.status === 'Online').length;
  $('counts').textContent = `${shown} of ${sats.filter((s) => s.rec).length} satellites shown · ${online} stations online of ${stations.length} registered`;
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

function renderSat(s) {
  const active = s.tx.filter((t) => t.active).length;
  $('body').innerHTML = `<h2>${esc(s.name)}</h2>
    <div class="sub">NORAD ${s.norad ?? '–'}${s.aka ? ' · ' + esc(s.aka) : ''}</div>
    <div>${s.cc ? `<span class="tag">${esc(s.cc)}</span>` : ''}${s.op ? `<span class="tag">${esc(s.op)}</span>` : ''}
      ${s.launched ? `<span class="tag">launched ${s.launched}</span>` : ''}
      <span class="tag">${s.decoder ? 'telemetry decoder available' : 'no telemetry decoder'}</span></div>
    <h3>Now</h3><div id="live">${s.rec ? '' : s.far ? 'More than 100,000 km from Earth, so it is not drawn on the globe.' : 'No orbit data in SatNOGS DB, so it is not drawn on the globe.'}</div>
    <h3>What it transmits (${active} active of ${s.tx.length})</h3>${txTable(s.tx)}
    <h3>Links</h3><a href="https://db.satnogs.org/satellite/${encodeURIComponent(s.id)}" target="_blank" rel="noopener">SatNOGS DB entry</a>
    ${s.norad ? ` · <a href="https://network.satnogs.org/observations/?norad=${s.norad}" target="_blank" rel="noopener">recent observations</a>` : ''}
    ${s.web ? ` · <a href="${esc(s.web)}" target="_blank" rel="noopener">website</a>` : ''}`;
  $('info').style.display = 'block';
  updateSatLive(s);
}

function updateSatLive(s) {
  const el = $('live');
  if (!el || !s.rec || !s.ecf) return;
  const now = new Date();
  const g = satellite.eciToGeodetic(satellite.propagate(s.rec, now).position, satellite.gstime(now));
  const seeing = stationsSeeing(s);
  el.innerHTML = `Over ${satellite.degreesLat(g.latitude).toFixed(1)}°, ${satellite.degreesLong(g.longitude).toFixed(1)}° at ${Math.round(g.height)} km.
    In view of ${seeing.length} active station${seeing.length === 1 ? '' : 's'}${seeing.length ? ': ' : '.'}
    ${seeing.slice(0, 8).map((o) => `<span class="link" data-st="${o.st.id}">${esc(o.st.name)}</span> <small>${o.el.toFixed(0)}°</small>`).join(', ')}${seeing.length > 8 ? ' …' : ''}`;
}

function renderStation(st, liveOnly) {
  const up = overhead(st);
  const hear = up.filter((o) => o.hearable.length);
  const liveHtml = `<div class="sub">${up.length} satellites above its horizon (${st.horizon}°), ${hear.length} transmitting in its antenna range.</div>` +
    (hear.length ? '<table><tr><th>Satellite</th><th>Elev.</th><th>Signals in range</th></tr>' + hear.slice(0, 25).map((o) =>
      `<tr><td><span class="link" data-sat="${esc(o.s.id)}">${esc(o.s.name)}</span></td><td>${o.el.toFixed(0)}°</td>
       <td>${o.hearable.slice(0, 3).map((t) => `${esc(t.mode || '?')} ${mhz(t.dl)}`).join('<br>')}</td></tr>`).join('') + '</table>' : '');
  if (liveOnly) { const el = $('live'); if (el) el.innerHTML = liveHtml; return; }
  $('body').innerHTML = `<h2>${esc(st.name)}</h2>
    <div class="sub">Station #${st.id} · ${esc(st.qth || '')} · ${st.lat.toFixed(2)}°, ${st.lng.toFixed(2)}° · ${st.alt} m</div>
    <div><span class="tag"><span class="dot" style="background:${COL[st.status].toCssColorString()}"></span>${st.status}</span>
      <span class="tag">${st.obs.toLocaleString()} observations</span>${st.seen ? `<span class="tag">last seen ${st.seen}</span>` : ''}</div>
    <h3>Antennas</h3>${st.ant.length ? '<table>' + st.ant.map((a) => `<tr><td>${esc(a.type)}</td><td>${esc(a.band)}</td><td>${(a.f0 / 1e6).toFixed(0)}–${(a.f1 / 1e6).toFixed(0)} MHz</td></tr>`).join('') + '</table>' : '<p class="sub">None listed.</p>'}
    <h3>What it could hear right now</h3><div id="live">${liveHtml}</div>
    ${st.desc ? `<h3>Owner's description</h3><div class="sub">${esc(st.desc)}</div>` : ''}
    <h3>Links</h3><a href="https://network.satnogs.org/stations/${st.id}/" target="_blank" rel="noopener">SatNOGS station page</a>`;
  $('info').style.display = 'block';
}

function select(kind, item, fly) {
  if (selected) { const p = selected.item.point; if (p) { p.pixelSize = selected.size; p.outlineWidth = 0; } }
  selected = item ? { kind, item, size: item.point ? item.point.pixelSize : 0 } : null;
  if (!selected) { $('info').style.display = 'none'; overlay.removeAll(); return; }
  if (item.point) { item.point.show = true; item.point.pixelSize = 11; item.point.outlineColor = COL.pick; item.point.outlineWidth = 2; }
  if (kind === 'sat') renderSat(item); else renderStation(item);
  history.replaceState(null, '', kind === 'sat' ? (item.norad ? '#sat=' + item.norad : location.pathname) : '#station=' + item.id);
  drawSelection();
  if (fly && item.point && item.point.position) {
    const c = C.Cartographic.fromCartesian(item.point.position);
    viewer.camera.flyTo({ destination: C.Cartesian3.fromRadians(c.longitude, c.latitude, Math.max(c.height * 4, 1.4e7)), duration: 1.2 });
  }
}

/* ---------- interaction ---------- */

new C.ScreenSpaceEventHandler(scene.canvas).setInputAction((e) => {
  const hit = scene.pick(e.position);
  if (hit && hit.id && hit.id.kind) select(hit.id.kind, hit.id.item, false);
}, C.ScreenSpaceEventType.LEFT_CLICK);

$('close').onclick = () => select(null, null);
$('body').addEventListener('click', (e) => {
  const t = e.target.closest('[data-sat],[data-st]');
  if (!t) return;
  if (t.dataset.sat) select('sat', sats.find((s) => s.id === t.dataset.sat), true);
  else select('station', stations.find((g) => String(g.id) === t.dataset.st), true);
});

$('q').addEventListener('input', () => {
  const q = $('q').value.trim().toLowerCase();
  const box = $('results');
  if (q.length < 2) { box.innerHTML = ''; return; }
  const hits = [];
  for (const s of sats) if (s.name.toLowerCase().includes(q) || String(s.norad) === q || (s.aka || '').toLowerCase().includes(q)) hits.push(['sat', s]);
  for (const g of stations) if (g.name.toLowerCase().includes(q) || String(g.id) === q) hits.push(['station', g]);
  box.innerHTML = hits.slice(0, 30).map(([k, o], i) => `<div data-i="${i}">${esc(o.name)} <small>${k === 'sat' ? 'satellite ' + (o.norad ?? '') : 'station · ' + o.status}</small></div>`).join('') || '<small>No match.</small>';
  box.onclick = (e) => { const d = e.target.closest('[data-i]'); if (d) { const [k, o] = hits[+d.dataset.i]; select(k, o, true); } };
});
$('svc').onchange = (e) => { filter.svc = e.target.value; applyFilter(); };
$('mode').onchange = (e) => { filter.mode = e.target.value; applyFilter(); };
$('offline').onchange = (e) => { filter.offline = e.target.checked; applyFilter(); };

/* Shareable links: #sat=25544 (NORAD id) or #station=2 (SatNOGS station id). */
function openFromHash() {
  const m = location.hash.match(/^#(sat|station)=(\d+)$/);
  if (!m) return;
  const item = m[1] === 'sat' ? sats.find((s) => String(s.norad) === m[2]) : stations.find((g) => String(g.id) === m[2]);
  if (item && !(selected && selected.item === item)) select(m[1], item, true);
}

/* ---------- load ---------- */

function fillSelect(id, counts) {
  $(id).insertAdjacentHTML('beforeend', [...counts].sort((a, b) => b[1] - a[1]).map(([k, n]) => `<option value="${esc(k)}">${esc(k)} (${n})</option>`).join(''));
}

fetch('data/snapshot.json').then((r) => { if (!r.ok) throw new Error('snapshot ' + r.status); return r.json(); }).then((snap) => {
  sats = snap.satellites; stations = snap.stations;
  $('gen').textContent = snap.generated.replace('T', ' ').replace('Z', ' UTC');
  const svc = new Map(), mode = new Map();
  for (const s of sats) {
    const active = s.tx.filter((t) => t.active);
    for (const t of active) { svc.set(t.svc, (svc.get(t.svc) || 0) + 1); if (t.mode) mode.set(t.mode, (mode.get(t.mode) || 0) + 1); }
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
  fillSelect('svc', svc); fillSelect('mode', mode);
  updateSatellites();
  // Objects beyond 100,000 km (two in the catalogue) make Cesium's depth partitioning fail when
  // the camera is close to the ground, so they stay in the catalogue but are not drawn.
  for (const s of sats) {
    if (!s.ecf || Math.hypot(s.ecf.x, s.ecf.y, s.ecf.z) < 1e5) continue;
    satPoints.remove(s.point); s.point = null; s.rec = null; s.ecf = null; s.far = true;
  }
  applyFilter();
  setInterval(() => { updateSatellites(); refreshSelection(); }, 1000);
  openFromHash();
  window.addEventListener('hashchange', openFromHash);
  window.aoslos = { sats, stations, select, overhead, stationsSeeing }; // for the console and tests
}).catch((err) => { $('counts').textContent = 'Could not load data/snapshot.json (' + err.message + '). Run ingest/snapshot.py first.'; });
