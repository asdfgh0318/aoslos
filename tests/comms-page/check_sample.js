/* Checks the invented test events (fixture.json) and the published extract (web/data/comms.sample.json)
   against docs/comms-format.md and the snapshot.
   Run: node tests/comms-page/check_sample.js   (no dependencies) */
const fs = require('fs');
const path = require('path');
const web = path.join(__dirname, '..', '..', 'web', 'data');
const d = JSON.parse(fs.readFileSync(path.join(__dirname, 'fixture.json'), 'utf8'));
const snap = JSON.parse(fs.readFileSync(path.join(web, 'snapshot.json'), 'utf8'));
const sats = new Map(snap.satellites.map((s) => [s.id, s]));
const stations = new Map(snap.stations.map((g) => [g.id, g]));
const KINDS = ['voice', 'morse', 'packet', 'data', 'carrier'];
const FIELDS = { id: 'string', time: 'string', duration_s: 'number', kind: 'string', sat: 'string', norad: 'number', sat_name: 'string',
  station: 'number', station_name: 'string', freq: 'number', mode: 'string', text: 'string', lang: 'string', conf: 'number',
  callsigns: 'object', help: 'boolean', help_terms: 'object', snr_db: 'number', live: 'boolean', source: 'string' };
let fail = 0;
const check = (ok, msg) => { if (!ok) { fail++; console.log('FAIL', msg); } };

check(typeof d.generated === 'string' && isFinite(Date.parse(d.generated)), 'generated is a time');
check(Array.isArray(d.events) && d.events.length >= 12 && d.events.length <= 20, 'about 15 events');
const ids = new Set();
let prev = Infinity;
for (const e of d.events) {
  for (const [k, t] of Object.entries(FIELDS)) check(typeof e[k] === t, `${e.id}: ${k} is ${t}`);
  check(!ids.has(e.id), `${e.id}: unique id`); ids.add(e.id);
  check(KINDS.includes(e.kind), `${e.id}: kind ${e.kind}`);
  const t = Date.parse(e.time); check(t <= prev, `${e.id}: sorted newest first`); prev = t;
  const s = sats.get(e.sat);
  check(s && s.norad === e.norad && s.name === e.sat_name, `${e.id}: satellite ${e.sat} exists with that NORAD and name`);
  check(s && s.tx.some((x) => x.dl === e.freq), `${e.id}: ${e.freq} is a downlink of ${e.sat_name}`);
  const g = stations.get(e.station);
  check(g && g.name === e.station_name, `${e.id}: station ${e.station} exists with that name`);
  check(['data', 'carrier'].includes(e.kind) ? e.text === '' : e.text.length > 0, `${e.id}: text empty only for data/carrier`);
  check(e.conf >= 0 && e.conf <= 1, `${e.id}: conf in 0..1`);
  // Fictitious callsigns only: the Q series is not allocated to any country by the ITU.
  for (const c of e.callsigns) check(/^Q\d[A-Z]{1,4}$/.test(c), `${e.id}: callsign ${c} is in the unallocated Q series`);
  for (const w of e.text.match(/\b[A-Z]{1,2}\d[A-Z]{1,4}\b/g) || []) check(/^Q/.test(w) || /^(XI|QRK)/.test(w), `${e.id}: text token ${w} looks like a real callsign`);
  check(e.source === '' || /^https:\/\/network\.satnogs\.org\/observations\/160000\d\d\/$/.test(e.source), `${e.id}: source is a placeholder observation link`);
  check(e.help === (e.help_terms.length > 0), `${e.id}: help_terms only when help`);
}
const kinds = new Set(d.events.map((e) => e.kind));
for (const k of KINDS) check(kinds.has(k), `has a ${k} event`);
check(d.events.filter((e) => e.help).length === 1, 'exactly one possible call for help');
check(d.events.some((e) => e.live), 'has a live event');
// The published extract: real, nothing that people said, no positions.
const pub = JSON.parse(fs.readFileSync(path.join(web, 'comms.sample.json'), 'utf8'));
check(pub.events.length > 20, 'extract has events');
for (const e of pub.events) {
  check(e.kind !== 'carrier', `${e.id}: no bare carriers`);
  if (e.kind === 'voice') check(e.text === '' && e.callsigns.length === 0, `${e.id}: speech is left out`);
  check(e.callsigns.length < 2 && !/: (message|ack|rej)|[}]|\d\.\d{4}[NS]/.test(e.text), `${e.id}: no messages between people, no positions`);
  check(sats.has(e.sat) && stations.has(e.station), `${e.id}: satellite and station exist`);
}
console.log(`${d.events.length} + ${pub.events.length} events, kinds ${[...kinds].join(',')}, ${fail ? fail + ' FAILED' : 'all checks passed'}`);
process.exit(fail ? 1 : 0);
