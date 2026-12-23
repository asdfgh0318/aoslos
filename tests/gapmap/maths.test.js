/* Node tests for the gap map maths (web/modules/gapmap.js, gapCompute).
   Run: node tests/gapmap/maths.test.js   (no dependencies) */
'use strict';
const path = require('path');
const fs = require('fs');
const { gapCompute, gapLand } = require(path.join(__dirname, '../../web/modules/gapmap.js'));

const D = Math.PI / 180, RE = 6371, H = 550;
let fails = 0;
const check = (name, ok, detail = '') => { console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  — ' + detail : ''}`); if (!ok) fails++; };
const ang = (la1, lo1, la2, lo2) => Math.acos(Math.min(1, Math.max(-1, Math.sin(la1 * D) * Math.sin(la2 * D) + Math.cos(la1 * D) * Math.cos(la2 * D) * Math.cos((lo2 - lo1) * D))));

/* 1. Cap radius against an independent formula (law of sines in the Earth-station-satellite triangle). */
{
  const out = gapCompute({ stations: [{ lat: 0, lng: 0, horizon: 0 }, { lat: 0, lng: 0, horizon: 10 }], incl: [{ i: 90, w: 1 }], h: H, cand: 10, res: 2 });
  for (const [k, e] of [[0, 0], [1, 10]]) {
    const eta = Math.asin((RE * Math.cos(e * D)) / (RE + H));
    const lam = Math.PI / 2 - e * D - eta;
    check(`cap radius e=${e}°`, Math.abs(out.lam[k] - lam) < 1e-12, `${(out.lam[k] / D).toFixed(3)}° = ${Math.round(out.lam[k] * RE)} km`);
  }
}

/* 2. Time weights: sum to 1; a polar orbit spends equal time per degree of latitude;
      an ISS-like orbit never goes beyond its inclination. */
{
  const polar = gapCompute({ stations: [], incl: [{ i: 90, w: 1 }], res: 1 });
  const sum = polar.rowW.reduce((a, b) => a + b, 0) * polar.nLng;
  check('weights sum to 1 (polar)', Math.abs(sum - 1) < 1e-12, sum.toFixed(15));
  const perRow = Array.from(polar.rowW, (w) => w * polar.nLng);
  check('polar orbit: equal time per latitude row', perRow.every((p) => Math.abs(p - 1 / 180) < 1e-12));
  const iss = gapCompute({ stations: [], incl: [{ i: 51.6, w: 1 }], res: 1 });
  const beyond = Array.from(iss.rowW).reduce((a, w, r) => a + (Math.abs(-90 + r + 0.5) > 52 ? w : 0), 0);
  const sumI = iss.rowW.reduce((a, b) => a + b, 0) * iss.nLng;
  check('ISS orbit: no time beyond 52°, sums to 1', beyond === 0 && Math.abs(sumI - 1) < 1e-12);
  const retro = gapCompute({ stations: [], incl: [{ i: 97.5, w: 1 }], res: 1 }), pro = gapCompute({ stations: [], incl: [{ i: 82.5, w: 1 }], res: 1 });
  check('retrograde 97.5° has the latitude profile of 82.5°', retro.rowW.every((w, r) => Math.abs(w - pro.rowW[r]) < 1e-15));
}

/* 3. Two-station toy case: A at (0, 0), B at (0, 30), horizon 0. Compare the fast
      row/prefix-sum code against a brute-force double loop over all cells. */
const toyStations = [{ lat: 0, lng: 0, horizon: 0 }, { lat: 0, lng: 30, horizon: 0 }];
const toy = gapCompute({ stations: toyStations, incl: [{ i: 51.6, w: 1 }], h: H, cand: 10, res: 2 });
{
  const { nLat, nLng, res } = toy;
  const ctr = (r, j) => [-90 + (r + 0.5) * res, -180 + (j + 0.5) * res];
  let servedBad = 0, two = 0;
  const bfServed = new Uint16Array(nLat * nLng);
  for (let r = 0; r < nLat; r++) for (let j = 0; j < nLng; j++) {
    const [la, lo] = ctr(r, j);
    const n = toyStations.reduce((a, s, k) => a + (ang(la, lo, s.lat, s.lng) <= toy.lam[k] + 1e-12 ? 1 : 0), 0);
    bfServed[r * nLng + j] = n;
    if (n !== toy.served[r * nLng + j]) servedBad++;
    if (n === 2) two++;
  }
  check('served counts equal brute force', servedBad === 0, `${servedBad} mismatches, ${two} cells seen by both A and B`);
  let maxErr = 0;
  for (let r = 0; r < nLat; r++) for (let j = 0; j < nLng; j += 3) {
    const [la, lo] = ctr(r, j);
    let g = 0;
    for (let r2 = 0; r2 < nLat; r2++) for (let j2 = 0; j2 < nLng; j2++) {
      const [la2, lo2] = ctr(r2, j2);
      if (bfServed[r2 * nLng + j2] === 0 && ang(la, lo, la2, lo2) <= toy.lamCand + 1e-12) g += toy.rowW[r2];
    }
    maxErr = Math.max(maxErr, Math.abs(g * 1440 - toy.gain[r * nLng + j]));
  }
  check('gain equals brute force (every 3rd column)', maxErr < 1e-3, `max difference ${maxErr.toExponential(2)} min/day`);
  const at = (la, lo) => (Math.floor((la + 90) / res)) * nLng + Math.floor((lo + 180) / res);
  check('gain at station A is 0 (its cap contains the new one)', toy.gain[at(1, 1)] === 0, `${toy.gain[at(1, 1)]}`);
  const far = at(1, 179), farRow = Math.floor(91 / res);
  check('gain far away equals the full pass time', Math.abs(toy.gain[far] - toy.rowTotal[farRow]) < 1e-3, `${toy.gain[far].toFixed(2)} vs ${toy.rowTotal[farRow].toFixed(2)} min/day`);
  check('gain between A and B (lng 15) is 0', toy.gain[at(1, 15)] === 0);
  check('gain at lng 60 is between 0 and the full pass time', toy.gain[at(1, 61)] > 0 && toy.gain[at(1, 61)] < toy.rowTotal[farRow], `${toy.gain[at(1, 61)].toFixed(2)} min/day`);
}

/* 4. Against a time simulation of a real circular orbit (Earth turning under it), 30 days
      at 10 s steps: minutes/day a satellite is above 10° at the candidate P, and minutes/day
      it is above 10° at P while below 0° at both A and B. The model uses grid cells, so a
      few per cent difference is expected. */
function simulate(inc, P, stations, days = 30, dt = 10) {
  const a = RE + H, n = Math.sqrt(398600.4418 / a ** 3), we = 7.2921159e-5;
  const sv = (la, lo) => [Math.cos(la * D) * Math.cos(lo * D), Math.cos(la * D) * Math.sin(lo * D), Math.sin(la * D)];
  const el = (u, s) => { // elevation of satellite position vector p (km) from unit station vector u
    const d = [s[0] - RE * u[0], s[1] - RE * u[1], s[2] - RE * u[2]], r = Math.hypot(...d);
    return Math.asin((d[0] * u[0] + d[1] * u[1] + d[2] * u[2]) / r) / D;
  };
  const uP = sv(P.lat, P.lng), us = stations.map((s) => [sv(s.lat, s.lng), Math.max(s.horizon, 0)]);
  let seen = 0, gap = 0; const N = Math.round((days * 86400) / dt);
  for (let k = 0; k < N; k++) {
    const t = k * dt, u = n * t, th = -we * t; // node fixed in inertial space, Earth turns by th
    const xi = a * Math.cos(u), yi = a * Math.sin(u) * Math.cos(inc * D), zi = a * Math.sin(u) * Math.sin(inc * D);
    const s = [xi * Math.cos(th) - yi * Math.sin(th), xi * Math.sin(th) + yi * Math.cos(th), zi];
    if (el(uP, s) >= 10) { seen++; if (us.every(([v, hz]) => el(v, s) < hz)) gap++; }
  }
  return { total: (seen / N) * 1440, gap: (gap / N) * 1440 };
}
// Last two: near the pole, where a cap wraps all longitudes (the edge cases of the span code).
for (const [inc, P] of [[51.6, { lat: 9, lng: 45 }], [51.6, { lat: 45, lng: 15 }], [97.5, { lat: 1, lng: 15 }], [97.5, { lat: -80, lng: 100 }], [97.5, { lat: 75, lng: -170 }]]) {
  const out = gapCompute({ stations: toyStations, incl: [{ i: inc, w: 1 }], h: H, cand: 10, res: 1 });
  const P1 = { lat: Math.floor(P.lat) + 0.5, lng: Math.floor(P.lng) + 0.5 }; // a cell centre
  const r = Math.floor(P1.lat + 90), j = Math.floor(P1.lng + 180);
  const sim = simulate(inc, P1, toyStations);
  const mt = out.rowTotal[r], mg = out.gain[r * out.nLng + j];
  const ok = Math.abs(mt - sim.total) <= Math.max(0.6, 0.05 * sim.total) && Math.abs(mg - sim.gap) <= Math.max(0.6, 0.06 * sim.total);
  check(`simulation i=${inc}° at (${P1.lat}, ${P1.lng})`, ok,
    `pass time model ${mt.toFixed(2)} / sim ${sim.total.toFixed(2)} min/day; new time model ${mg.toFixed(2)} / sim ${sim.gap.toFixed(2)} min/day`);
}

/* Land mask: known places on land and at sea (catches a flipped or shifted mask). */
{
  const land = [[52, 21], [-25, 135], [39, -100], [-10, -55], [15, 20], [65, 100], [-31, 22], [-80, 0]];
  const sea = [[0, -30], [-40, -120], [30, -45], [-59.5, -12.5], [20, 180], [-30, 80], [45, -160], [85, 0]];
  const wrong = [...land.filter((p) => !gapLand(...p)), ...sea.filter((p) => gapLand(...p))];
  check('land mask at 8 land and 8 sea points', wrong.length === 0, JSON.stringify(wrong));
}

/* 5. Real snapshot: speed and plausibility. */
{
  const snapPath = path.join(__dirname, '../../web/data/snapshot.json');
  if (fs.existsSync(snapPath)) {
    const snap = JSON.parse(fs.readFileSync(snapPath, 'utf8'));
    const st = snap.stations.filter((g) => g.status !== 'Offline').map((g) => ({ lat: g.lat, lng: g.lng, horizon: Math.max(g.horizon || 0, 0) }));
    const bins = new Map();
    for (const s of snap.satellites) {
      if (!s.tle || !s.tx.some((t) => t.active)) continue;
      const inc = parseFloat(s.tle[1].slice(8, 16)), mm = parseFloat(s.tle[1].slice(52, 63));
      if (!(inc >= 0) || !(mm >= 11)) continue;
      bins.set(Math.round(inc), (bins.get(Math.round(inc)) || 0) + 1);
    }
    const incl = [...bins].map(([i, w]) => ({ i, w }));
    const out = gapCompute({ stations: st, incl, h: H, cand: 10, res: 1 });
    let gmax = 0, im = 0;
    out.gain.forEach((g, i) => { if (g > gmax) { gmax = g; im = i; } });
    const zero = out.served.reduce((a, n) => a + (n === 0 ? 1 : 0), 0);
    console.log(`INFO  real snapshot: ${st.length} active stations, ${incl.reduce((a, b) => a + b.w, 0)} LEO satellites in the mix, ${out.ms} ms at 1°`);
    console.log(`INFO  covered share of satellite time ${(out.coveredShare * 100).toFixed(1)}%, unserved cells ${zero} of ${out.served.length}`);
    console.log(`INFO  best cell (${(-90 + Math.floor(im / out.nLng) + 0.5).toFixed(1)}, ${(-180 + (im % out.nLng) + 0.5).toFixed(1)}) gain ${gmax.toFixed(1)} min/day`);
    check('real snapshot computes in under 3 s at 1°', out.ms < 3000, `${out.ms} ms`);
    check('gain never exceeds pass time', out.gain.every((g, i) => g <= out.rowTotal[Math.floor(i / out.nLng)] + 1e-3));
  } else console.log('SKIP  real snapshot test: web/data/snapshot.json not found');
}

console.log(fails ? `\n${fails} FAILED` : '\nall passed');
process.exit(fails ? 1 : 0);
