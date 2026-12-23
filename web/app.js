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
scene.globe.enableLighting = true;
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
  for (const s of sats) {
    if (!s.point) continue;
    s.point.show = !!s.ecf && matches(s); // never show a satellite whose orbit could not be computed
    if (s.point.show) shown++;
  }
  for (const st of stations) st.point.show = filter.offline || st.status !== 'Offline';
  const online = stations.filter((g) => g.status === 'Online').length;
  $('counts').textContent = `${shown} of ${sats.filter((s) => s.rec).length} satellites shown · ${online} stations online of ${stations.length} registered`
    + (receivers.length ? ` · ${receivers.filter((r) => !r.hf).length} public web receivers (+${receivers.filter((r) => r.hf).length} shortwave)` : '');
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
  runPanelHooks('sat', s);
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
    ? `<h2>From here</h2><div class="sub">${st.lat.toFixed(2)}°, ${st.lng.toFixed(2)}° · horizon ${st.horizon}°</div>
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
    ${st.desc ? `<h3>Owner's description</h3><div class="sub">${esc(st.desc)}</div>` : ''}
    ${st.place || st.web ? '' : `<h3>Links</h3><a href="https://network.satnogs.org/stations/${st.id}/" target="_blank" rel="noopener">SatNOGS station page</a>`}`;
  $('info').style.display = 'block';
  runPanelHooks(st.web ? 'rx' : st.place ? 'place' : 'station', st);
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
  if (!selected) { $('info').style.display = 'none'; overlay.removeAll(); history.replaceState(null, '', location.pathname); return; }
  if (item.point) { item.point.show = true; item.point.pixelSize = 11; item.point.outlineColor = COL.pick; item.point.outlineWidth = 2; }
  if (kind === 'sat') renderSat(item); else renderStation(item);
  history.replaceState(null, '', kind === 'sat' ? (item.norad ? '#sat=' + item.norad : location.pathname)
    : kind === 'place' ? `#at=${item.lat.toFixed(3)},${item.lng.toFixed(3)}` : kind === 'rx' ? location.pathname : '#station=' + item.id);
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
const placeAt = (lat, lng) => ({ place: true, id: 'place', name: 'From here', lat, lng, alt: 0, horizon: 10, ant: PLACE_BANDS[placeBand].ant, status: 'Place' });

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
  const hit = scene.pick(e.position);
  if (hit && hit.id && hit.id.kind) { select(hit.id.kind, hit.id.item, false); return; }
  const ground = viewer.camera.pickEllipsoid(e.position, scene.globe.ellipsoid);
  if (!ground) return;
  const c = C.Cartographic.fromCartesian(ground);
  select('place', placeAt(C.Math.toDegrees(c.latitude), C.Math.toDegrees(c.longitude)), false);
}, C.ScreenSpaceEventType.LEFT_CLICK);

$('close').onclick = () => select(null, null);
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
$('websdr').onchange = (e) => { receiverPoints.show = e.target.checked; };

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
  const at = location.hash.match(/^#at=(-?[\d.]+),(-?[\d.]+)$/);
  if (at) { if (!(selected && selected.kind === 'place')) select('place', placeAt(+at[1], +at[2]), true); return; }
  const m = location.hash.match(/^#(sat|station)=(\d+)$/);
  if (!m) return;
  const item = m[1] === 'sat' ? sats.find((s) => String(s.norad) === m[2]) : stations.find((g) => String(g.id) === m[2]);
  if (item && !(selected && selected.item === item)) select(m[1], item, true);
}

/* ---------- modules ----------
   A module is one file web/modules/<name>.js that calls aoslos.register({ id, init(api) }).
   Modules never edit this file; they use the api object below. Missing files are skipped. */
const MODULES = ['interpreters', 'comms', 'gapmap', 'telemetry', 'images', 'nav', 'mesh', 'shadow'];
const panelHooks = { sat: [], station: [], place: [], rx: [] };
function runPanelHooks(kind, item) {
  for (const fn of panelHooks[kind]) {
    try { const html = fn(item); if (html) $('body').insertAdjacentHTML('beforeend', html); } catch (err) { console.error('panel hook', err); }
  }
}
const api = {
  C, viewer, scene, esc, mhz, overhead, passes, nearest, stationsSeeing, ecfOf, select,
  get sats() { return sats; }, get stations() { return stations; }, get receivers() { return receivers; },
  get recent() { return recent; }, get selected() { return selected; },
  /* Replace the right-hand panel with your own HTML (clears the current selection). */
  showPanel(html) { select(null, null); $('body').innerHTML = html; $('info').style.display = 'block'; },
  /* Add a checkbox under the search box; fn(checked) runs on change. Returns the input. */
  addToggle(label, checked, fn) {
    const l = document.createElement('label'); l.className = 'chk';
    const i = document.createElement('input'); i.type = 'checkbox'; i.checked = !!checked;
    i.onchange = () => fn(i.checked); l.append(i, ' ' + label); $('modules').append(l); return i;
  },
  /* Add a button under the search box. Returns the button. */
  addButton(label, fn) { const b = document.createElement('button'); b.type = 'button'; b.textContent = label; b.onclick = fn; $('modbuttons').append(b); return b; },
  /* fn(item) returns HTML appended to the panel of kind 'sat' | 'station' | 'place' | 'rx'. */
  onPanel(kind, fn) { panelHooks[kind].push(fn); },
  /* Pop-up notice, bottom right. opts: { onClick, ms (default 12000, 0 = stays), cls ('alert' for calls for help) }. */
  toast(html, opts = {}) {
    const t = document.createElement('div'); t.className = 'toast ' + (opts.cls || ''); t.innerHTML = html;
    t.onclick = () => { if (opts.onClick) opts.onClick(); t.remove(); };
    $('toasts').prepend(t);
    if (opts.ms !== 0) setTimeout(() => t.remove(), opts.ms || 12000);
    return t;
  },
};
function loadModules() {
  window.aoslos.api = api;
  window.aoslos.register = (m) => { try { m.init(api); console.info('module loaded:', m.id); } catch (err) { console.error('module failed:', m.id, err); } };
  for (const name of MODULES) { const el = document.createElement('script'); el.src = `modules/${name}.js`; document.body.appendChild(el); }
}

/* ---------- load ---------- */

function fillSelect(id, counts) {
  $(id).insertAdjacentHTML('beforeend', [...counts].sort((a, b) => b[1] - a[1]).map(([k, n]) => `<option value="${esc(k)}">${esc(k)} (${n})</option>`).join(''));
}

fetch('data/snapshot.json').then((r) => { if (!r.ok) throw new Error('snapshot ' + r.status); return r.json(); }).then((snap) => {
  sats = snap.satellites; stations = snap.stations; recent = snap.recent || [];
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
  setBase('s2');
  fetch('data/receivers.json').then((r) => (r.ok ? r.json() : null)).then((d) => {
    if (!d) return;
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
  openFromHash();
  window.addEventListener('hashchange', openFromHash);
  window.aoslos = { sats, stations, recent, select, overhead, stationsSeeing, passes };
  loadModules(); // for the console and tests
}).catch((err) => { $('counts').textContent = 'Could not load data/snapshot.json (' + err.message + '). Run ingest/snapshot.py first.'; });
