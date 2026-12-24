/* Aoslos module: coverage gap map.

   Question it answers: where would one new ground station add the most listening time
   that no active station has today?

   Method (all on a sphere, Earth radius 6371 km):
   1. A satellite in a circular orbit at height h is above a station's horizon limit e
      exactly when its sub-satellite point lies within the Earth central angle
        lambda(e) = acos(Re * cos(e) / (Re + h)) - e
      of the station. So each station "owns" a spherical cap of that radius; for 550 km and
      e = 10 deg the cap radius is about 15 deg (1,660 km), for e = 0 about 23 deg.
   2. The globe is cut into a lat/lng grid (1 deg by default). A cell is "served" n times if
      n active stations have its centre inside their cap: when a satellite is right above
      that cell, n stations hear it.
   3. Where the satellite spends its time. Over many days the Earth turns under the orbit,
      so the ground track covers all longitudes evenly. Latitude is not even: for a circular
      orbit of inclination i, sin(lat) = sin(i) sin(u) with u (argument of latitude) uniform,
      so the share of time spent south of latitude L is
        F(L) = 1/2 + asin(sin L / sin i) / pi      (i folded to <= 90 deg, clamped).
      Each grid row gets F(top) - F(bottom), shared evenly by its cells. The inclinations
      are a mix: one entry per low-orbit satellite with an active transmitter in the
      snapshot, so the weights follow the real catalogue (mostly sun-synchronous ~97 deg
      and ISS-like ~52 deg orbits).
   4. Value of a new station at cell P (horizon 10 deg, like "From here"):
        gain(P) = 1440 min/day * sum of time weights of cells inside P's cap that no active
                  station serves.
      That is the number of minutes per day, for one satellite of the mix at 550 km, during
      which the new station would hear it while no existing station does. total(P) is the
      same sum without the "not served" condition: the station's own pass time per day.
      The cap sums are done row by row with prefix sums, so the whole map takes O(cells x
      rows in a cap), well under a second at 1 deg.

   Simplifications, stated so nobody reads more into the map than it holds:
   - Spherical Earth, circular orbit at one height (550 km), no J2, no atmosphere.
   - Every Online or Testing station counts, whatever its antennas and bands, and is assumed
     free at that moment. Real stations miss passes (scheduling, one job per radio, broken
     hardware, stale status in the catalogue).
   - A station's horizon limit is one number for all azimuths (SatNOGS stores one), negative
     values are treated as 0. Real horizons have hills and buildings.
   - Public web receivers, when included, get a 10 deg horizon and are counted only when
     the directory says the site mentions VHF/UHF. Nobody checked that they can hear 435 MHz.
   - Coverage is binary per satellite position: "someone hears it" or not. It ignores signal
     strength, elevation-dependent quality and the time a pass is long enough to decode.
   - The value of a new station ignores the stations that would be built after it.

   The browser reads only data already in the page (snapshot and receivers); nothing is
   fetched. The heavy part runs in a Web Worker built from the same function below;
   when a worker cannot start, it runs once on the main thread after a short delay. */
'use strict';

/* Pure maths, no globals: used by the worker, by the main thread fallback and by the Node
   tests (tests/gapmap/). Input:
     { stations: [{lat, lng, horizon}], incl: [{i, w}], h (km), cand (deg), res (deg) }
   Output: { res, nLat, nLng, served: Uint16Array, gain: Float32Array, rowTotal: Float64Array,
             rowW: Float64Array (time share of ONE cell in each row), lam: Float64Array,
             lamCand, coveredShare, ms } */
function gapCompute(inp) {
  const t0 = Date.now();
  const RE = 6371, D = Math.PI / 180, MIN_DAY = 1440;
  const h = inp.h ?? 550, res = inp.res ?? 1, cand = inp.cand ?? 10;
  const nLat = Math.round(180 / res), nLng = Math.round(360 / res);
  const lambda = (e) => { const er = Math.max(e, 0) * D; return Math.acos((RE * Math.cos(er)) / (RE + h)) - er; };
  const latC = (r) => (-90 + (r + 0.5) * res) * D;

  // Time weights per row from the inclination mix (step 3).
  const F = (L, inc) => {
    let i = Math.abs(inc) % 360; if (i > 180) i = 360 - i; if (i > 90) i = 180 - i;
    const si = Math.sin(i * D);
    if (si < 1e-9) return L < 0 ? 0 : (L > 0 ? 1 : 0.5);
    const x = Math.max(-1, Math.min(1, Math.sin(L) / si));
    return 0.5 + Math.asin(x) / Math.PI;
  };
  const incl = inp.incl && inp.incl.length ? inp.incl : [{ i: 90, w: 1 }];
  const wSum = incl.reduce((a, b) => a + b.w, 0);
  const rowW = new Float64Array(nLat);
  for (let r = 0; r < nLat; r++) {
    const lo = (-90 + r * res) * D, hi = (-90 + (r + 1) * res) * D;
    let p = 0;
    for (const { i, w } of incl) p += w * (F(hi, i) - F(lo, i));
    rowW[r] = p / wSum / nLng; // one cell of row r
  }

  // Columns of row r whose cell centre lies within central angle lam of (phi0, lng0):
  // returns [a, b] (inclusive, may run past the ends; caller wraps) or null.
  const sinRow = new Float64Array(nLat), cosRow = new Float64Array(nLat);
  for (let r = 0; r < nLat; r++) { sinRow[r] = Math.sin(latC(r)); cosRow[r] = Math.cos(latC(r)); }
  function span(r, sp, cp, lng0, lam) {
    const c = (Math.cos(lam) - sp * sinRow[r]) / (cp * cosRow[r]);
    if (c > 1) return null;
    if (c <= -1) return [0, nLng - 1];
    const dl = Math.acos(c) / D; // degrees of longitude either side
    const a = Math.ceil((lng0 - dl + 180) / res - 0.5), b = Math.floor((lng0 + dl + 180) / res - 0.5);
    if (b < a) return null;
    if (b - a + 1 >= nLng) return [0, nLng - 1];
    return [a, b];
  }
  const rowsNear = (phi0, lam) => {
    const r0 = Math.max(0, Math.floor((phi0 / D - lam / D + 90) / res) - 1);
    const r1 = Math.min(nLat - 1, Math.ceil((phi0 / D + lam / D + 90) / res) + 1);
    return [r0, r1];
  };

  // Step 2: how many stations serve each cell.
  const served = new Uint16Array(nLat * nLng);
  const lam = new Float64Array(inp.stations.length);
  inp.stations.forEach((st, k) => {
    const L = (lam[k] = lambda(st.horizon ?? 0));
    const p = st.lat * D, sp = Math.sin(p), cp = Math.max(Math.cos(p), 1e-12);
    const [r0, r1] = rowsNear(p, L);
    for (let r = r0; r <= r1; r++) {
      const s = span(r, sp, cp, st.lng, L);
      if (!s) continue;
      for (let j = s[0]; j <= s[1]; j++) served[r * nLng + (((j % nLng) + nLng) % nLng)]++;
    }
  });

  // Prefix sums of unserved cells per row, for O(1) arc sums.
  const pre = new Int32Array(nLat * (nLng + 1));
  let covered = 0;
  for (let r = 0; r < nLat; r++) {
    const o = r * (nLng + 1);
    for (let j = 0; j < nLng; j++) {
      const free = served[r * nLng + j] === 0 ? 1 : 0;
      pre[o + j + 1] = pre[o + j] + free;
      if (!free) covered += rowW[r];
    }
  }
  const freeIn = (r, a, b) => { // unserved cells in columns a..b of row r, with wrap
    const o = r * (nLng + 1);
    const seg = (x, y) => pre[o + y + 1] - pre[o + x];
    if (a === 0 && b === nLng - 1) return seg(0, nLng - 1);
    const A = ((a % nLng) + nLng) % nLng, B = ((b % nLng) + nLng) % nLng;
    return A <= B ? seg(A, B) : seg(A, nLng - 1) + seg(0, B);
  };

  // Step 4: gain and total for a new station at every cell centre.
  const lamCand = lambda(cand);
  const gain = new Float32Array(nLat * nLng);
  const rowTotal = new Float64Array(nLat);
  // The cap's shape depends only on the candidate's row, so it is worked out once per row for
  // a candidate in column jc and moved sideways to every other column of that row.
  const jc = Math.floor(nLng / 2), lngC = -180 + (jc + 0.5) * res;
  for (let rp = 0; rp < nLat; rp++) {
    const p = latC(rp), sp = sinRow[rp], cp = cosRow[rp];
    const [r0, r1] = rowsNear(p, lamCand);
    const spans = [];
    let tot = 0;
    for (let r = r0; r <= r1; r++) {
      const s = span(r, sp, cp, lngC, lamCand);
      if (!s) continue;
      spans.push(r, s[0], s[1]);
      tot += (s[1] - s[0] + 1) * rowW[r];
    }
    rowTotal[rp] = tot * MIN_DAY;
    for (let jp = 0; jp < nLng; jp++) {
      const shift = jp - jc;
      let g = 0;
      for (let k = 0; k < spans.length; k += 3) {
        const r = spans[k], a = spans[k + 1], b = spans[k + 2];
        const full = b - a + 1 >= nLng;
        g += (full ? freeIn(r, 0, nLng - 1) : freeIn(r, a + shift, b + shift)) * rowW[r];
      }
      gain[rp * nLng + jp] = g * MIN_DAY;
    }
  }
  return { res, nLat, nLng, served, gain, rowTotal, rowW, lam, lamCand, coveredShare: covered, ms: Date.now() - t0 };
}

/* Land mask, 2 deg cells, 1 bit each, rows from the south, columns from 180 W; land if any part
   sampled is land, so coasts count. From Natural Earth 1:110m land (public domain), which leaves
   out small islands. Built by tests/gapmap/make_landmask.py. Used only for the list of peaks. */
const gapLand = (() => {
  const LAND = '//////////////////////////////////////////////////////////////////////////////////////////AAf//////////////////////////gAA////////n/////////////////4AAP//////8BD4/////////////////AAD///////gAAf///////////////8AAAD///////AAAf///////////////AAAAAHgP///AAAH///////////////wAAAAAAEAD/AAAA///////////////wAAAAAAAAA+AAAAAAAH//+f//////wAAAAAAAAAAOAAAAAAAAB/4D/////wAAAAAAAAAAAHgAAAAAAAAAAAAEAAQAAAAAAAAAAAAAwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB8AAAAAAAAAAAAAAAAAAAAAAAAAAAADxAAAAAAAAAAAAAAAAAAAAAAAAAAAADxgAAAAAAAAAAAAAAAAAAAAAAAAAAAD4AAAAAAAAAADAAAAAAAAAAAAAAAAAD8AAAAAAAAAAAAAAAAAABgAAAAAAAAD8AAAAAAAAAAAAAAAAAABwAAAAAAAAB+AAAAAAAAAAAAAAAAAwA4AAAAAAAAB+AAAAAAAAAAAAAAAAA4AeAAAAAAAAB/gAAAAAAAAAAAAAAADwAHAAAAAAAAB/wAAAAAAAAAAAAAAAH4AHAAAAAAAAB/8AAAAAGAAAAAAAHAf8AMAAAAAAAAA/8AAAAAH4AAAAAAH8/+AAAAAAAAAAA/+AAAAAP8AAAAAAH//+AAAAAAAAAAA//AAAAAP+AAAAAAH//+AAAAAAAAAAA//AAAAAf+AAAAAAP//+AAAAAAAAAAA//gAAAAf/HAAAAAP//+AAAAAAAAAAA//8AAAAf/HAAAAAP//8BAAAAAAAAAAf/8AAAA//HgAAAAH//4DAAAAAAAAAA//+AAAA//jgAAAAA//wAAAAAAAAAAB//+AAAB//zgAAAAAf/gBDAAAAAAAAD//+AAAA//5wAAAAAP7gBAAAAAAAAAH//+AAAA//4gAAAAAB7AAAAAAAAAAAH///AAAA//4AAAAAAQhMMAAAAAAAAAP///gAAA//wAAAAAf8PYYAAAAAAAAAf///gAAA//wAAAAD8AX9wAAAAAAAAAf///gAAB//wAAAAGBwf/AAAAAAAAAAf//+AAAD//4AAAAOf3/EAAAAAAAAAAf//wAAAD//8AAAAe/3sAAAAAAAAAAAP/+AAAAD//+AAAAc/+AAAAAAAAAAAAP/+AAAAD///AAAA8eAAAAAAAAAAAAAH/+AAAfv///gAAB8HIAAAAAAAAAAAAf/wAAB/////gACAYCcAAAAAAAAAAAB//gAAB/////wAOAbBcAAAAAAAAAAADj/AAAH/////wAcAXhYAAAAAAAAAAAHggAAAH/////AAeAfg4AAAAAAAAAABfgAAAAH/////wA+B/gwAAAAAAAAAAH8EAAAAH////38A/B/AwAAAAAAgAAAf+P8AAAH////v+A/j+wwAAAAABAAAAfOOAAAAH//////D/7/4AAAAAAAAAAD/B8AAAAH//////D///+gAAAAAAAAAD/AcAAAAD/////3/////gAAAAAAAAAP/A8AAAAD/////v/////gAAAAAAAAAP/9wAAAAA///////////gAAAAAAAAAf//wAAAAAf//////////hAAAAAAAAA///4AAAAAf/zB///////jwAAAAAAAB///8AAAAAP/Bz///////n+AAAAAAAD///+AAAAAf/zf///////2OAAAAAAAD///+AAAAAfCbf/v/////+GAAAAAAAH////gAAAAfy/////////+CAAAAAAAH////kAAAAf//4ff//////zgAAAAAAD/////AAAAB//7////////7gAAAAAAH/////8AAAD///////////9AAAAAAAP////+8AAAH////////////gAAAAAAP/////4AAAX////////////AgAAAABf/////4AAAfv///////////AwAAeAA////v/wAAAfD//////////4B4AAHwB///+H/AAAAGD7/////////8B8AAH8f///wP+AAAAGP9///////////eAA//////wPwB4AAAP/////////////8Df/////7/8D8AcAP//////////////+////////+H+A+AB//////////////+f//////3+H/wmAA//////////////w//////934P//gAAf/zf//////////wH8AP/7//wP//gAAB8AeH///////wBAAAAH///+AP//wAAAAAOD////+H4AAAAAAHfv/wA///4AAAAAH4Af/4AP4AAAAAAD/P/4////4AAbAAA+AAf4AAAAAAAAAACf//////4AB/wAAAAD+AAAAAAAAAAAAB///////AAPwBwAADwAAAAAAAAAAAAAD/+D//wAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA';
  let bytes = null;
  return (lat, lng) => {
    if (!bytes) bytes = Uint8Array.from(atob(LAND), (c) => c.charCodeAt(0));
    const r = Math.min(89, Math.max(0, Math.floor((lat + 90) / 2))), c = ((Math.floor((lng + 180) / 2) % 180) + 180) % 180, k = r * 180 + c;
    return ((bytes[k >> 3] >> (7 - (k & 7))) & 1) === 1;
  };
})();

if (typeof module !== 'undefined' && module.exports) module.exports = { gapCompute, gapLand };

/* ---------- page part ---------- */
if (typeof window !== 'undefined' && window.aoslos && window.aoslos.register) window.aoslos.register({
  id: 'gapmap',
  init(api) {
    const C = api.C, D = Math.PI / 180, RE = 6371, H = 550, CAND = 10, RES = 1;
    const state = { on: false, mode: 'gain', rx: false, out: null, busy: false, prim: null, key: '', list: [], incl: null, seq: 0 };

    /* Inclination mix: low-orbit satellites with an active transmitter and a TLE. */
    function inclMix() {
      if (state.incl) return state.incl;
      const bins = new Map();
      for (const s of api.sats) {
        if (!s.tle || !s.tx.some((t) => t.active)) continue;
        const l2 = s.tle[1] || '';
        const inc = parseFloat(l2.slice(8, 16)), mm = parseFloat(l2.slice(52, 63));
        if (!(inc >= 0) || !(mm >= 11)) continue; // 11 rev/day: period under ~131 min, low orbit
        const k = Math.round(inc);
        bins.set(k, (bins.get(k) || 0) + 1);
      }
      state.incl = [...bins].map(([i, w]) => ({ i, w }));
      state.inclN = state.incl.reduce((a, b) => a + b.w, 0);
      return state.incl;
    }

    function stationList() {
      const list = api.stations.filter((g) => g.status !== 'Offline')
        .filter(valid).map((g) => ({ lat: g.lat, lng: g.lng, horizon: Math.max(g.horizon || 0, 0), name: g.name, id: g.id, kind: 'station', ref: g }));
      if (state.rx) for (const r of api.receivers) {
        if (r.hf || !r.rx.some((x) => x.vu)) continue;
        list.push({ lat: r.lat, lng: r.lng, horizon: 10, name: r.name, id: r.id, kind: 'rx', ref: r });
      }
      return list;
    }

    /* Run gapCompute in a worker built from its own source; fall back to the main thread. */
    function compute(done) {
      const list = stationList();
      const inp = { stations: list.map(({ lat, lng, horizon }) => ({ lat, lng, horizon })), incl: inclMix(), h: H, cand: CAND, res: RES };
      const seq = ++state.seq; // a newer request makes this one stale: its result is dropped
      const finish = (out) => { if (seq !== state.seq) return; state.busy = false; state.out = out; state.list = list; done(out); };
      state.busy = true; status('Computing…');
      let w;
      try {
        const src = gapCompute.toString() + '\nonmessage = (e) => { const o = gapCompute(e.data); postMessage(o, [o.served.buffer, o.gain.buffer]); };';
        const url = URL.createObjectURL(new Blob([src], { type: 'text/javascript' }));
        w = new Worker(url);
        URL.revokeObjectURL(url);
        w.onmessage = (e) => { w.terminate(); finish(Object.assign(e.data, { where: 'worker' })); };
        w.onerror = (e) => { e.preventDefault(); w.terminate(); setTimeout(() => finish(Object.assign(gapCompute(inp), { where: 'main thread' })), 30); };
        w.postMessage(inp);
      } catch (err) {
        setTimeout(() => finish(Object.assign(gapCompute(inp), { where: 'main thread' })), 30);
      }
    }

    /* Colours: one hue per view, on a dark globe, so dark and faint for little, bright for a
       lot. gain: orange ramp; served: blue ramp. Drawn unlit, so they match the legend. */
    const ORANGE = [[92, 34, 20], [158, 56, 22], [222, 92, 28], [250, 156, 62], [255, 226, 138]];
    const BLUE = [[24, 56, 110], [28, 92, 170], [44, 134, 226], [110, 184, 250], [196, 228, 255]];
    const ramp = (stops, t) => {
      t = Math.max(0, Math.min(1, t)) * (stops.length - 1);
      const k = Math.min(stops.length - 2, Math.floor(t)), f = t - k;
      return stops[k].map((v, n) => Math.round(v + (stops[k + 1][n] - v) * f));
    };
    // Top of the gain scale: the value that 95% of the Earth's AREA with any gain stays under,
    // rounded up to 5 min. Weighted by area because a lat/lng grid has as many cells in a polar
    // row as at the equator; counting cells would let the poles (up to ~90 min/day) set the
    // scale and leave the rest of the world in one flat colour.
    const scaleMax = (out) => {
      const bins = new Float64Array(1441); let sum = 0;
      for (let r = 0; r < out.nLat; r++) {
        const area = Math.cos((-90 + (r + 0.5) * out.res) * D);
        for (let j = 0; j < out.nLng; j++) { const g = out.gain[r * out.nLng + j]; if (g >= 0.5) { bins[Math.min(1440, Math.ceil(g))] += area; sum += area; } }
      }
      if (!sum) return 5;
      let acc = 0, k = 0; while (k < 1440 && acc < 0.95 * sum) acc += bins[++k];
      return Math.max(5, Math.ceil(k / 5) * 5);
    };
    const SERVED_MAX = 6;
    function colourOf(out, idx, gmax) {
      if (state.mode === 'gain') {
        const g = out.gain[idx];
        if (g < 0.5) return [0, 0, 0, 0];
        const t = g / gmax;
        return [...ramp(ORANGE, t), Math.round(255 * (0.4 + 0.3 * Math.min(1, t)))];
      }
      const n = out.served[idx];
      if (n === 0) return [0, 0, 0, 0];
      const t = (Math.min(n, SERVED_MAX) - 1) / (SERVED_MAX - 1);
      return [...ramp(BLUE, t), Math.round(255 * (0.4 + 0.25 * t))];
    }

    function draw() {
      const t0 = performance.now();
      const out = state.out;
      if (state.prim) { api.scene.primitives.remove(state.prim); state.prim = null; }
      if (!out || !state.on) return;
      const cv = document.createElement('canvas');
      cv.width = out.nLng; cv.height = out.nLat;
      // willReadFrequently keeps the canvas in ordinary memory: a GPU canvas made the page wait
      // for the graphics queue when the texture was read back.
      const ctx = cv.getContext('2d', { willReadFrequently: true }), img = ctx.createImageData(out.nLng, out.nLat);
      const gmax = (state.gmax = scaleMax(out));
      for (let r = 0; r < out.nLat; r++) {
        const y = out.nLat - 1 - r; // canvas row 0 is the north
        for (let j = 0; j < out.nLng; j++) {
          const c = colourOf(out, r * out.nLng + j, gmax), o = (y * out.nLng + j) * 4;
          img.data[o] = c[0]; img.data[o + 1] = c[1]; img.data[o + 2] = c[2]; img.data[o + 3] = c[3];
        }
      }
      ctx.putImageData(img, 0, 0);
      // One rectangle over the whole Earth, the canvas as its texture (lat/lng are linear in
      // the texture coordinates). Not pickable, so clicks fall through to the globe and open
      // the "From here" panel, where this module adds its section.
      const look = new C.EllipsoidSurfaceAppearance({ aboveGround: true, flat: true, translucent: false,
        material: new C.Material({ translucent: false, fabric: { type: 'Image', uniforms: { image: cv, repeat: new C.Cartesian2(1, 1) } } }) });
      // Blended over the globe but in Cesium's opaque pass, where the page's point collections
      // are drawn too, in the order of scene.primitives. It is therefore inserted first (index 0
      // below), so station and satellite dots stay on top. It writes no depth.
      look.getRenderState = () => ({ depthTest: { enabled: true }, depthMask: false, cull: { enabled: true, face: C.CullFace.BACK }, blending: C.BlendingState.ALPHA_BLEND });
      state.canvas = cv;
      state.prim = api.scene.primitives.add(new C.Primitive({
        geometryInstances: new C.GeometryInstance({
          geometry: new C.RectangleGeometry({ rectangle: C.Rectangle.fromDegrees(-180, -90, 180, 90), height: 3000, granularity: C.Math.toRadians(1),
            vertexFormat: C.EllipsoidSurfaceAppearance.VERTEX_FORMAT }),
        }),
        appearance: look, allowPicking: false, asynchronous: true,
      }), 0);
      state.drawMs = Math.round(performance.now() - t0);
      legend();
    }

    /* Controls and legend, in a small box under the module toggle. */
    const toggle = api.addToggle('Coverage gap map: where a new station helps most', false, (on) => {
      state.on = on; box.style.display = on ? 'block' : 'none';
      if (!on) { draw(); return; }
      const key = state.rx + ':' + api.stations.length + ':' + api.receivers.length;
      if (state.out && key === state.key) { draw(); return; }
      state.key = key;
      compute(() => draw());
    });
    const box = document.createElement('div');
    box.id = 'gapmap-box';
    box.style.cssText = 'display:none;margin:6px 0 0 22px;font-size:12px;color:var(--dim)';
    box.innerHTML = `<select id="gapmap-mode" title="What the colours show" style="margin-bottom:4px">
        <option value="gain">Value of a new station here</option>
        <option value="served">Stations hearing a satellite overhead</option></select>
      <label class="chk" style="margin-top:2px"><input id="gapmap-rx" type="checkbox"> Count public web receivers that mention VHF/UHF</label>
      <div id="gapmap-legend"></div><div id="gapmap-status"></div>`;
    toggle.closest('label').after(box);
    box.querySelector('#gapmap-mode').onchange = (e) => { state.mode = e.target.value; draw(); };
    box.querySelector('#gapmap-rx').onchange = (e) => {
      state.rx = e.target.checked;
      state.key = state.rx + ':' + api.stations.length + ':' + api.receivers.length;
      compute(() => draw());
    };
    function status(txt) { const el = box.querySelector('#gapmap-status'); if (el) el.textContent = txt; }

    function legend() {
      const out = state.out, el = box.querySelector('#gapmap-legend');
      if (!out || !el) return;
      const n = state.list.length, nrx = state.list.filter((x) => x.kind === 'rx').length;
      const bar = (stops, a0, a1) => `linear-gradient(90deg, ${stops.map((c, k) => `rgba(${c.join(',')},${(a0 + (a1 - a0) * k / (stops.length - 1)).toFixed(2)})`).join(',')})`;
      el.innerHTML = state.mode === 'gain'
        ? `<div style="height:9px;border-radius:3px;margin:4px 0 1px;background:${bar(ORANGE, 0.6, 1)}"></div>
           <div style="display:flex;justify-content:space-between"><span>1</span><span>${state.gmax / 2}</span><span>${state.gmax}+ min/day</span></div>
           Minutes a day that a new station (horizon ${CAND}°) would hear a ${H} km satellite while no ${heard()} does. Clear: under half a minute.`
        : `<div style="height:9px;border-radius:3px;margin:4px 0 1px;background:${bar(BLUE, 0.6, 1)}"></div>
           <div style="display:flex;justify-content:space-between"><span>1</span><span>3</span><span>${SERVED_MAX}+ stations</span></div>
           How many ${nrx ? 'stations and web receivers' : 'active stations'} hear a ${H} km satellite when it is right above the cell. Clear: none.`;
      status(`${n - nrx} active stations${nrx ? ` + ${nrx} web receivers` : ''} hear a ${H} km satellite ${(out.coveredShare * 100).toFixed(0)}% of the time
        (orbit mix: ${state.inclN} low-orbit satellites with an active transmitter). ${out.res}° grid.
        ${state.rx && !api.receivers.length ? 'The public receiver list is not loaded, so none are counted. ' : ''}A model, not measurements: see the cell panel.`);
    }

    /* ---------- the clicked cell ---------- */
    const angle = (la1, lo1, la2, lo2) => Math.acos(Math.min(1, Math.max(-1,
      Math.sin(la1 * D) * Math.sin(la2 * D) + Math.cos(la1 * D) * Math.cos(la2 * D) * Math.cos((lo2 - lo1) * D))));
    const cellOf = (out, lat, lng) => {
      const r = Math.min(out.nLat - 1, Math.max(0, Math.floor((lat + 90) / out.res)));
      const j = ((Math.floor((lng + 180) / out.res) % out.nLng) + out.nLng) % out.nLng;
      return { r, j, idx: r * out.nLng + j, lat: -90 + (r + 0.5) * out.res, lng: -180 + (j + 0.5) * out.res };
    };
    // Mean length of one pass: tracks cross the cap like random straight chords (mean chord
    // = pi/2 x radius) at the ground-track speed of a 550 km orbit; Earth rotation ignored.
    const periodMin = 2 * Math.PI * Math.sqrt(((RE + H) ** 3) / 398600.4418) / 60;
    const meanPassMin = (lam) => ((Math.PI / 2) * lam) / ((2 * Math.PI) / periodMin);
    const valid = (g) => Number.isFinite(g.lat) && Number.isFinite(g.lng) && Math.abs(g.lat) <= 90 && Math.abs(g.lng) <= 180;
    const heard = () => (state.list.some((x) => x.kind === 'rx') ? 'active station or web receiver' : 'active station');
    const fmt = (m) => (m >= 99.5 ? Math.round(m) : m >= 9.95 ? m.toFixed(0) : m.toFixed(1));
    const linkTo = (x) => x.kind === 'rx' ? `<span class="link" data-rx="${api.esc(x.id)}">${api.esc(x.name)}</span>`
      : `<span class="link" data-st="${api.esc(x.id)}">${api.esc(x.name)}</span>`;

    function cellSection(lat, lng) {
      const out = state.out;
      if (!out) return state.busy ? '<h3>Coverage gap</h3><div class="sub">Still computing the map…</div>' : '';
      const c = cellOf(out, lat, lng);
      const gain = out.gain[c.idx], total = out.rowTotal[c.r], n = out.served[c.idx];
      const hearing = state.list.map((x, k) => ({ x, d: angle(c.lat, c.lng, x.lat, x.lng), lam: out.lam[k] }))
        .filter((o) => o.d <= o.lam).sort((a, b) => a.d - b.d);
      const near = state.list.map((x) => ({ x, d: angle(lat, lng, x.lat, x.lng) })).sort((a, b) => a.d - b.d).slice(0, 5);
      const passMin = meanPassMin(out.lamCand);
      const share = total > 0 ? Math.round((100 * gain) / total) : 0;
      return `<h3>Coverage gap (model)</h3>
        <div class="sub">Cell ${c.lat.toFixed(1)}°, ${c.lng.toFixed(1)}° (${out.res}° grid), for one satellite at ${H} km in the catalogue's orbit mix.</div>
        <table>
          <tr><td>A new station here (horizon ${CAND}°) would hear it</td><td>${fmt(total)} min/day<br><small>about ${(total / passMin).toFixed(1)} passes of ~${passMin.toFixed(0)} min</small></td></tr>
          <tr><td>…of which no ${heard()} hears it</td><td><b>${fmt(gain)} min/day</b><br><small>${share}% of its pass time is new</small></td></tr>
          <tr><td>Stations hearing a satellite right above this cell</td><td>${n}</td></tr>
        </table>
        ${hearing.length ? `<div class="sub" style="margin-top:6px">They are: ${hearing.slice(0, 8).map((o) => linkTo(o.x)).join(', ')}${hearing.length > 8 ? ' …' : ''}</div>` : ''}
        <h3>Nearest counted stations</h3>
        <table>${near.map((o) => `<tr><td>${linkTo(o.x)}</td><td>${Math.round(o.d * RE).toLocaleString()} km</td><td><small>horizon ${o.x.horizon}°</small></td></tr>`).join('')}</table>
        <div class="sub" style="margin-top:6px">Model, not measurement: round Earth, circular ${H} km orbit, every Online or Testing station
          counted whatever its bands and schedule, one horizon value per station. Real stations miss passes, so real gaps are larger.</div>`;
    }

    /* How much of a station's coverage nobody else has. */
    function stationSection(st) {
      const out = state.out;
      if (!out) return '';
      const k = state.list.findIndex((x) => x.ref === st);
      if (k < 0) return '';
      const x = state.list[k], L = out.lam[k];
      let own = 0, all = 0;
      const r0 = Math.max(0, Math.floor((x.lat - L / D + 90) / out.res) - 1), r1 = Math.min(out.nLat - 1, Math.ceil((x.lat + L / D + 90) / out.res) + 1);
      for (let r = r0; r <= r1; r++) {
        const la = -90 + (r + 0.5) * out.res;
        for (let j = 0; j < out.nLng; j++) {
          if (angle(x.lat, x.lng, la, -180 + (j + 0.5) * out.res) > L) continue;
          all += out.rowW[r];
          if (out.served[r * out.nLng + j] === 1) own += out.rowW[r];
        }
      }
      return `<h3>Coverage gap (model)</h3><div class="sub">For one satellite at ${H} km: this station hears it about ${fmt(all * 1440)} min/day
        (horizon ${x.horizon}°); for ${fmt(own * 1440)} min/day (${all ? Math.round((100 * own) / all) : 0}%) no other counted station does.</div>`;
    }

    api.onPanel('place', (p) => (state.on ? cellSection(p.lat, p.lng) : ''));
    api.onPanel('rx', (p) => (state.on ? cellSection(p.lat, p.lng) + stationSection(p) : ''));
    api.onPanel('station', (st) => (state.on ? stationSection(st) : ''));

    /* Best places: greedy peaks of the gain map, at least one cap radius apart. The highest
       values are always near the poles (most orbits here are near-polar), where hardly anyone
       can host a station, so the list keeps to land cells from 60 S to 72 N; the map shows it all. */
    const LAT_MIN = -60, LAT_MAX = 72;
    function bestPlaces(nTop = 8) {
      const out = state.out, idx = Array.from(out.gain.keys()).sort((a, b) => out.gain[b] - out.gain[a]);
      const picked = [];
      for (const i of idx) {
        if (out.gain[i] < 1) break;
        const r = Math.floor(i / out.nLng), j = i % out.nLng;
        const lat = -90 + (r + 0.5) * out.res, lng = -180 + (j + 0.5) * out.res;
        if (lat < LAT_MIN || lat > LAT_MAX || !gapLand(lat, lng) || picked.some((p) => angle(lat, lng, p.lat, p.lng) < out.lamCand)) continue;
        picked.push({ lat, lng, gain: out.gain[i], total: out.rowTotal[r] });
        if (picked.length >= nTop) break;
      }
      return picked;
    }
    /* Registered stations that are offline: real places on land where somebody already set one
       up. Ranked by what a station there would add (gain of its cell, horizon 10 deg). Entries
       that never delivered an observation are left out (test entries), and so
       are those at exactly 0, 0 (no position given). */
    function bestOffline(nTop = 10) {
      const out = state.out, picked = [];
      const all = api.stations.filter((g) => g.status === 'Offline' && g.seen && g.obs > 0 && (g.lat || g.lng))
        .map((g) => { const c = cellOf(out, g.lat, g.lng); return { g, gain: out.gain[c.idx], total: out.rowTotal[c.r] }; })
        .sort((a, b) => b.gain - a.gain);
      for (const o of all) {
        if (o.gain < 1 || picked.length >= nTop) break;
        if (!picked.some((p) => angle(o.g.lat, o.g.lng, p.g.lat, p.g.lng) < out.lamCand / 2)) picked.push(o);
      }
      return picked;
    }
    function showBest() {
      const run = () => {
        const list = bestPlaces();
        state.best = list;
        api.showPanel(`<h2>Where is a station needed?</h2>
          <div class="sub">Minutes a day of new listening for one ${H} km satellite, from the coverage gap model. Each row is judged alone:
            building one lowers the value of its neighbours.</div>
          <h3>Places on land</h3>
          <div class="sub">Highest values on land between ${-LAT_MIN}° S and ${LAT_MAX}° N, at least ${Math.round(state.out.lamCand * RE).toLocaleString('en')} km apart.
            The 2° land mask leaves out small islands; at sea, read the map.</div>
          <table><tr><th>Place</th><th>New</th><th>Pass time</th></tr>${list.map((p, k) =>
            `<tr><td><span class="link" data-gapcell="${k}">${api.esc(api.nearTown(p.lat, p.lng) || `${p.lat.toFixed(1)}°, ${p.lng.toFixed(1)}°`)}</span></td><td>${fmt(p.gain)} min/day</td><td>${fmt(p.total)} min/day</td></tr>`).join('')}</table>
          <h3>Stations that went silent and would help again</h3>
          <table><tr><th>Station</th><th>New</th><th>Last seen</th></tr>${bestOffline().map((o) =>
            `<tr><td>${linkTo({ kind: 'station', id: o.g.id, name: o.g.name })}<br><small>${o.g.lat.toFixed(1)}°, ${o.g.lng.toFixed(1)}°</small></td><td>${fmt(o.gain)} min/day</td><td>${api.esc(o.g.seen)}${Math.abs(o.g.lat) > 75 ? '<br><small>check the position</small>' : ''}</td></tr>`).join('')}</table>`);
      };
      if (!state.on) { toggle.checked = true; toggle.onchange(); }
      api.viewer.camera.flyTo({ destination: C.Cartesian3.fromDegrees(60, 20, 2.4e7), duration: 1.2 }); // Europe is well covered: look at the whole Earth
      if (state.out && !state.busy) run();
      else { const wait = setInterval(() => { if (state.out && !state.busy) { clearInterval(wait); run(); } }, 100); }
    }
    api.addButton('Where is a station needed?', showBest);
    document.addEventListener('click', (e) => {
      const t = e.target.closest && e.target.closest('[data-gapcell]');
      if (!t || !state.best) return;
      const p = state.best[+t.dataset.gapcell];
      api.select('place', { place: true, id: 'place', name: 'From here', lat: p.lat, lng: p.lng, alt: 0, horizon: CAND, ant: [{ f0: 0, f1: 1e12 }], status: 'Place' }, true);
    });

    window.aoslos.gapmap = state; // for tests and the console
  },
});
