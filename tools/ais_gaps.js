/* AIS gap rules: when does a ship's silence look deliberate, and where could it have been?
   Not used by the page yet: it needs recorded AIS history. The rules follow the published
   Global Fishing Watch filters; see docs/shadow.md. Tested in tests/shadow/maths.test.js. */
'use strict';
const KM_PER_NM = 1.852, R = 6371, RAD = Math.PI / 180;

/* ---------- maths (no page needed; tested in tests/shadow) ---------- */

const RULES = { hours: 12, shore_nm: 50, reception_per_day: 10, positions_12h_before: 14 };

function distKm(a, b) {
  const s = Math.sin((b.lat - a.lat) * RAD / 2) ** 2 + Math.cos(a.lat * RAD) * Math.cos(b.lat * RAD) * Math.sin((b.lng - a.lng) * RAD / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(s)));
}
function destination(p, bearing, km) { // bearing in radians
  const d = km / R, la = p.lat * RAD, lo = p.lng * RAD;
  const la2 = Math.asin(Math.sin(la) * Math.cos(d) + Math.cos(la) * Math.sin(d) * Math.cos(bearing));
  const lo2 = lo + Math.atan2(Math.sin(bearing) * Math.sin(d) * Math.cos(la), Math.cos(d) - Math.sin(la) * Math.sin(la2));
  return { lat: la2 / RAD, lng: ((lo2 / RAD + 540) % 360) - 180 };
}
function midpoint(a, b) {
  const x = Math.cos(b.lat * RAD) * Math.cos((b.lng - a.lng) * RAD), y = Math.cos(b.lat * RAD) * Math.sin((b.lng - a.lng) * RAD);
  const la = Math.atan2(Math.sin(a.lat * RAD) + Math.sin(b.lat * RAD), Math.hypot(Math.cos(a.lat * RAD) + x, y));
  return { lat: la / RAD, lng: ((a.lng + Math.atan2(y, Math.cos(a.lat * RAD) + x) / RAD + 540) % 360) - 180 };
}
const gapHours = (e, asOf) => (Date.parse(e.end ? e.end.time : asOf) - Date.parse(e.start.time)) / 3600e3;
/* Straight-line speed the ship must at least have averaged between the two known positions. */
const minSpeedKn = (e) => (e.end ? distKm(e.start, e.end) / KM_PER_NM / gapHours(e) : null);

/* Everywhere the ship can have been during the gap at up to maxKn: a circle while the gap is open,
   an ellipse with the two known positions as foci once it is closed. null if the end is out of reach. */
function reachRegion(e, maxKn, asOf, n = 72) {
  const total = maxKn * KM_PER_NM * gapHours(e, asOf);
  const bearings = Array.from({ length: n }, (_, i) => (i / n) * 2 * Math.PI);
  if (!e.end) return bearings.map((b) => destination(e.start, b, total));
  if (distKm(e.start, e.end) > total) return null;
  const mid = midpoint(e.start, e.end);
  return bearings.map((b) => {
    let lo = 0, hi = total;
    for (let i = 0; i < 40; i++) {
      const m = (lo + hi) / 2, p = destination(mid, b, m);
      if (distKm(e.start, p) + distKm(p, e.end) <= total) lo = m; else hi = m;
    }
    return destination(mid, b, lo);
  });
}
/* Could the ship have been at a radar detection, given both known positions? */
function radarReachable(e, d, maxKn) {
  const t = Date.parse(d.time), t0 = Date.parse(e.start.time), t1 = e.end ? Date.parse(e.end.time) : Infinity;
  if (!(t >= t0 && t <= t1)) return false;
  const can = (from, ms) => distKm(from, d) <= maxKn * KM_PER_NM * (ms / 3600e3);
  return can(e.start, t - t0) && (!e.end || can(e.end, t1 - t));
}
/* A missing figure fails its rule: no data is never treated as evidence. */
function assess(e, asOf) {
  if (e.type === 'radar_only') return { verdict: 'radar', label: 'Radar echo without a matching broadcast', checks: [] };
  const h = gapHours(e, asOf);
  const num = (v) => typeof v === 'number' && Number.isFinite(v);
  const checks = [
    { ok: num(h) && h >= RULES.hours, text: `Lasted ${num(h) ? h.toFixed(0) : '?'} h (needs ${RULES.hours} h or more)` },
    { ok: num(e.shore_nm) && e.shore_nm >= RULES.shore_nm, text: `Began ${num(e.shore_nm) ? e.shore_nm : '?'} nautical miles from shore (needs ${RULES.shore_nm} or more)` },
    { ok: num(e.reception_per_day) && e.reception_per_day > RULES.reception_per_day, text: `Satellites normally pick up ${num(e.reception_per_day) ? e.reception_per_day : '?'} positions a day per ship there (needs more than ${RULES.reception_per_day})` },
    { ok: num(e.positions_12h_before) && e.positions_12h_before >= RULES.positions_12h_before, text: `${num(e.positions_12h_before) ? e.positions_12h_before : '?'} positions received in the 12 h before (needs ${RULES.positions_12h_before} or more)` },
  ];
  return checks.every((c) => c.ok)
    ? { verdict: 'unexplained', label: 'Poor reception is unlikely, cause unknown', checks }
    : { verdict: 'reception', label: 'Cannot be told apart from poor reception', checks };
}

module.exports = { RULES, distKm, destination, midpoint, gapHours, minSpeedKn, reachRegion, radarReachable, assess };
