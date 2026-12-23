// node --test tests/shadow/maths.test.js
const test = require('node:test'), assert = require('node:assert');
const fs = require('fs'), path = require('path');
const m = require('../../tools/ais_gaps.js');
const data = JSON.parse(fs.readFileSync(path.join(__dirname, 'gaps.fixture.json')));
const gaps = data.events.filter((e) => e.type === 'gap');
const byId = (id) => data.events.find((e) => e.id === id);

test('distance: one degree of latitude is 60 nautical miles', () => {
  assert.ok(Math.abs(m.distKm({ lat: 0, lng: 0 }, { lat: 1, lng: 0 }) / 1.852 - 60) < 0.1);
  assert.ok(m.distKm({ lat: 0, lng: 179.5 }, { lat: 0, lng: -179.5 }) < 112); // across the date line
});

test('assessment of the sample', () => {
  const v = Object.fromEntries(data.events.map((e) => [e.id, m.assess(e, data.as_of).verdict]));
  assert.deepEqual(v, { 'syn-gap-1': 'unexplained', 'syn-gap-2': 'reception', 'syn-gap-3': 'unexplained', 'syn-gap-4': 'unexplained', 'syn-radar-1': 'radar' });
});

test('each rule alone, or a missing figure, stops a gap being called unexplained', () => {
  const g = byId('syn-gap-1');
  for (const bad of [{ shore_nm: 49 }, { reception_per_day: 10 }, { positions_12h_before: 13 }, { shore_nm: undefined }, { reception_per_day: null },
    { end: { ...g.end, time: '2026-12-16T17:00:00Z' } }]) {
    const a = m.assess({ ...g, ...bad }, data.as_of);
    assert.equal(a.verdict, 'reception', JSON.stringify(bad));
    assert.equal(a.checks.filter((c) => !c.ok).length, 1);
  }
});

test('a sanctions entry never changes the assessment', () => {
  const g = byId('syn-gap-2');
  assert.equal(m.assess({ ...g, lists: byId('syn-gap-4').lists }, data.as_of).verdict, m.assess(g, data.as_of).verdict);
});

test('closed gap: every edge point uses exactly the available distance', () => {
  const g = byId('syn-gap-1'), total = 15 * 1.852 * m.gapHours(g);
  const r = m.reachRegion(g, 15, data.as_of);
  for (const p of r) assert.ok(Math.abs(m.distKm(g.start, p) + m.distKm(p, g.end) - total) < 0.01);
  assert.equal(m.reachRegion(g, 5, data.as_of), null); // cannot have covered the distance at 5 knots
});

test('open gap: circle grows with time', () => {
  const g = byId('syn-gap-3');
  for (const p of m.reachRegion(g, 15, data.as_of)) assert.ok(Math.abs(m.distKm(g.start, p) - 15 * 1.852 * 36) < 0.01);
});

test('radar match needs both ends to be reachable and the time to be inside the gap', () => {
  const g = byId('syn-gap-4'), d = g.radar[0];
  assert.equal(m.radarReachable(g, d, 15), true);
  assert.equal(m.radarReachable(g, { ...d, lat: 45 }, 15), false);
  assert.equal(m.radarReachable(g, { ...d, time: '2026-12-19T00:00:00Z' }, 15), false);
  assert.equal(m.radarReachable(g, { ...d, time: 'bad' }, 15), false);
});

test('sample is synthetic and consistent', () => {
  assert.equal(data.synthetic, true);
  for (const e of data.events) if (e.vessel) { assert.match(e.vessel.id, /^SYN-/); assert.match(e.vessel.imo, /^SYN-/); assert.match(e.vessel.name, /^EXAMPLE /); }
  for (const e of data.events) for (const l of e.lists) assert.match(l.list, /invented/);
  assert.doesNotMatch(JSON.stringify(data), /\d{7,}/); // nothing shaped like an IMO number or MMSI
  for (const e of gaps) {
    const last = e.track.at(-1);
    assert.deepEqual(last, [e.start.time, e.start.lat, e.start.lng]);
    if (e.end) assert.deepEqual(e.after[0], [e.end.time, e.end.lat, e.end.lng]);
    for (const list of [e.track, e.after]) for (let i = 1; i < list.length; i++) {
      const [t0, a, b] = list[i - 1], [t1, c, d] = list[i];
      const kn = m.distKm({ lat: a, lng: b }, { lat: c, lng: d }) / 1.852 / ((Date.parse(t1) - Date.parse(t0)) / 3600e3);
      assert.ok(kn > 0 && kn <= data.max_speed_kn, `${e.id} ${kn}`);
    }
    assert.ok(m.reachRegion(e, data.max_speed_kn, data.as_of));
  }
});
