/* Browser test of web/modules/comms.js.
   Phase A uses the running static server (http://127.0.0.1:8765): fallback to comms.sample.json (replaced by the invented fixture.json here), feed, help section,
   panels, listen-live helper, toasts, lines, escaping, switch to a real comms.json, no SatNOGS requests.
   Phase B starts a small Node server of its own (static files + a WebSocket at /events) and checks that
   events pushed over the socket appear.
   Run: NODE_PATH=<dir with puppeteer-core> node tests/comms-page/browser.js
   Screenshots go to ~/aoslos-shots/comms-*.png */
const p = require('puppeteer-core');
const http = require('http');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

const WEB = path.join(__dirname, '..', '..', 'web');
const SHOTS = path.join(process.env.HOME, 'aoslos-shots');
const BASE_A = process.env.AOSLOS_URL || 'http://127.0.0.1:8765/';
const PORT_B = 8799;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fail = 0, pass = 0;
const check = (ok, msg, extra) => { if (ok) { pass++; console.log('ok  ', msg); } else { fail++; console.log('FAIL', msg, extra !== undefined ? JSON.stringify(extra).slice(0, 300) : ''); } };
const now = () => new Date().toISOString().replace(/\.\d+Z$/, 'Z');
const ev = (id, extra = {}) => ({ id, time: now(), duration_s: 5, kind: 'voice', sat: 'XSKZ-5603-1870-9019-3066', norad: 25544, sat_name: 'ISS',
  station: 37, station_name: 'DL4PD', freq: 145800000, mode: 'FM', text: 'test event ' + id, lang: 'en', conf: 0.6, callsigns: ['Q1TST'],
  help: false, help_terms: [], snr_db: 10, live: true, source: '', ...extra });

async function launch() {
  return p.launch({ executablePath: '/snap/bin/chromium', headless: 'new',
    args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--window-size=1400,850'] });
}
async function open(b, url, comms) {
  const pg = await b.newPage(); await pg.setViewport({ width: 1400, height: 850 });
  const errs = [], reqs = [];
  pg.on('pageerror', (e) => errs.push(e.message.slice(0, 200)));
  pg.on('console', (m) => { if (m.type() === 'error' && /comms|module failed|panel hook/.test(m.text())) errs.push(m.text().slice(0, 200)); });
  await pg.setRequestInterception(true);
  pg.on('request', (r) => {
    reqs.push(r.url());
    if (/\/data\/comms\.json/.test(r.url())) {
      if (comms.raw) return r.respond({ status: 200, contentType: 'application/json', body: comms.raw });
      if (comms.body) return r.respond({ status: 200, contentType: 'application/json', body: JSON.stringify(comms.body) });
      return r.respond({ status: 404, contentType: 'text/plain', body: 'not found' });
    }
    if (/\/data\/comms\.sample\.json/.test(r.url())) return r.respond({ status: 200, contentType: 'application/json', body: fs.readFileSync(path.join(__dirname, 'fixture.json')) });
    r.continue();
  });
  await pg.goto(url, { waitUntil: 'networkidle2', timeout: 90000 });
  await pg.waitForFunction('window.aoslos && window.aoslos.comms && window.aoslos.comms.state.loaded && window.aoslos.receivers', { timeout: 60000 });
  return { pg, errs, reqs };
}
const text = (pg) => pg.evaluate(() => { document.querySelectorAll('#body details').forEach((d) => { d.open = true; }); return document.getElementById('body').innerText.replace(/\s+/g, ' '); });
const toasts = (pg) => pg.evaluate(() => [...document.querySelectorAll('#toasts .toast')].map((t) => ({ cls: t.className, text: t.innerText.replace(/\s+/g, ' ') })));

async function phaseA(b) {
  console.log('--- phase A: static server', BASE_A);
  const comms = { body: null };
  const { pg, errs, reqs } = await open(b, BASE_A, comms);
  await sleep(3000);
  const st = await pg.evaluate(() => ({ src: aoslos.comms.state.source, n: aoslos.comms.state.events.length, ws: aoslos.comms.state.ws,
    btn: document.getElementById('comms-btn').textContent, marks: aoslos.comms.helpMarkers.size }));
  check(st.src === 'comms.sample.json' && st.n === 16, 'falls back to comms.sample.json with 16 events', st);
  check(/1 possible call for help/.test(st.btn), 'button shows the call-for-help count', st.btn);
  check(st.ws === 'unavailable', 'WebSocket gives up quietly on a static server', st.ws);
  check(st.marks === 1, 'one call-for-help marker on the globe', st.marks);
  check((await toasts(pg)).length === 0, 'no toasts on first load of old events');

  await pg.click('#comms-btn'); await sleep(800);
  let t = await text(pg);
  const mainKinds = await pg.evaluate(() => { const s = aoslos.comms.state.events; return [document.querySelectorAll('#comms-feed .comms-pass .comms-ev').length, s.filter((e) => e.help || (e.kind !== 'carrier' && (e.kind !== 'data' || e.text) && !(e.kind === 'morse' && (e.uncertain || !e.text)))).length]; });
  check(mainKinds[0] === mainKinds[1] - 1 && await pg.evaluate(() => [...document.querySelectorAll('.comms-pass [data-evid]')].every((x) => aoslos.comms.state.events.find((e) => e.id === x.dataset.evid).kind !== 'carrier')), 'bare carriers and unreadable data are hidden at first', mainKinds);
  await pg.evaluate(() => { aoslos.comms.state.filter = 'all'; aoslos.comms.showFeed(); }); await sleep(300); t = await text(pg);
  check(/^What are satellites saying/.test(t) && /archived recordings, without what people said/.test(t), 'feed opens and says what the data is', t.slice(0, 120));
  check(/Possible call for help \(1\)/i.test(t) && /not an emergency service/.test(t) && /112/.test(t), 'pinned call-for-help section with the notice');
  const order = await pg.evaluate(() => [...document.querySelectorAll('#comms-feed .comms-pass .comms-ev')].map((x) => x.dataset.evid));
  check(order.length === 15 && order[0] === '16000016-0' && order[14] === '16000015-0' && /Also heard by/.test(t), 'one card per pass, newest first; the live one stays on top and the second station is named', order);
  const helpFirst = await pg.evaluate(() => document.querySelector('#comms-help .comms-ev').dataset.evid);
  check(helpFirst === '16000002-0', 'help section holds the help event', helpFirst);
  check(/Read by machine from noisy radio: may be wrong/.test(t) && await pg.evaluate(() => document.querySelectorAll('.comms-pass').length) > 5, 'the feed says it may be wrong and groups events by pass');
  check(/confidence 48%/.test(t) && /Q0TST/.test(t) && /source observation/.test(t), 'confidence, callsigns and source link shown');
  check(/LIVE/.test(t), 'live event marked LIVE');
  await pg.screenshot({ path: path.join(SHOTS, 'comms-feed.png') });

  await pg.evaluate(() => { aoslos.comms.state.filter = 'morse'; aoslos.comms.showFeed(); }); await sleep(300);
  const nMorse = await pg.evaluate(() => document.querySelectorAll('#comms-feed .comms-pass .comms-ev').length);
  check(nMorse === 3, 'filter by kind (3 Morse events)', nMorse);
  await pg.evaluate(() => { aoslos.comms.state.filter = 'all'; aoslos.comms.showFeed(); });

  // "show on globe" draws a line for a few seconds
  await pg.evaluate(() => document.querySelector('#comms-feed .comms-pass [data-cline]').click());
  await sleep(500);
  const nl = await pg.evaluate(() => aoslos.comms.lines.length);
  check(nl === 1, '"show on globe" draws a line station -> satellite', nl);

  const pastLine = await pg.evaluate(() => { const e = aoslos.comms.lines[0], C = aoslos.api.C, t = new Date(aoslos.comms.state.events[0].time);
    const p = e.position && e.position.getValue(C.JulianDate.now()); if (!p) return null;
    const s = aoslos.sats.find((x) => x.norad === 25544), q = aoslos.api.ecfOf(s, t, satellite.gstime(t));
    return { km: Math.hypot(p.x / 1000 - q.x, p.y / 1000 - q.y, p.z / 1000 - q.z), label: e.tag.el.textContent }; });
  check(pastLine && pastLine.km < 1 && /^ISS at 2026-12-22 07:21 UTC$/.test(pastLine.label), 'line of an old event ends where the satellite was at that time', pastLine);
  await sleep(2500); await pg.screenshot({ path: path.join(SHOTS, 'comms-past-line.png') });

  // satellite link in the feed selects the satellite
  await pg.evaluate(() => document.querySelector('#comms-help [data-sat]').click());
  await sleep(2500);
  t = await text(pg);
  check(/^SAUDISAT 1C/.test(t), 'satellite link selects SAUDISAT 1C', t.slice(0, 60));
  check(/Heard through this satellite/i.test(t) && /2 events/.test(t), 'satellite panel: "Heard through this satellite" with 2 events');
  check(/Listen live/i.test(t) && /436\.795 MHz/.test(t) && /open (OpenWebRX|WebSDR|KiwiSDR) receiver/.test(t), 'satellite panel: listen-live helper with downlink and receivers', t.slice(t.toLowerCase().indexOf('listen live'), t.toLowerCase().indexOf('listen live') + 400));
  await pg.screenshot({ path: path.join(SHOTS, 'comms-sat-panel.png') });
  await pg.evaluate(() => { const b = document.getElementById('body'); b.scrollTop = b.scrollHeight; });
  await sleep(300);
  await pg.screenshot({ path: path.join(SHOTS, 'comms-sat-listen.png') });

  // app.js empties viewer.entities on every selection: our marks must survive that
  const onGlobe = await pg.evaluate(() => [...aoslos.comms.helpMarkers.values()].every((m) => aoslos.comms.layer.entities.contains(m) && aoslos.api.viewer.dataSources.contains(aoslos.comms.layer)));
  check(onGlobe, 'call-for-help marker still on the globe after selecting a satellite');
  const fits = await pg.evaluate(() => { const b = document.getElementById('comms-btn').getBoundingClientRect(), t = document.getElementById('top').getBoundingClientRect(); return b.right <= t.right; });
  check(fits, 'Communications button stays inside the box with the help count');

  // a satellite with no voice transmitter gets no listen helper
  await pg.evaluate(() => aoslos.select('sat', aoslos.sats.find((s) => s.norad === 28895), false));
  await sleep(800); t = await text(pg);
  check(/Heard through this satellite/i.test(t) && !/Listen live/i.test(t), 'CUBESAT XI-V: heard section, no listen helper (CW only, no voice downlink)');

  // station panel
  await pg.evaluate(() => aoslos.select('station', aoslos.stations.find((g) => g.id === 34), false));
  await sleep(1500); t = await text(pg);
  check(/Heard by this station/i.test(t) && /2 events/.test(t), 'station M0SZT: "Heard by this station" with 2 events');
  await pg.screenshot({ path: path.join(SHOTS, 'comms-station-panel.png') });

  // live events: toast + line, then line removed
  await pg.evaluate(() => aoslos.select(null, null));
  await pg.evaluate(() => { const iss = aoslos.sats.find((s) => s.norad === 25544); const c = aoslos.api.C.Cartographic.fromCartesian(iss.point.position);
    aoslos.api.viewer.camera.setView({ destination: aoslos.api.C.Cartesian3.fromRadians(c.longitude, c.latitude, 2.2e7) }); });
  await sleep(1500);
  const iss = await pg.evaluate(() => { const iss = aoslos.sats.find((s) => s.norad === 25544); return aoslos.stationsSeeing(iss).slice(0, 1).map((o) => o.st.id)[0] || 37; });
  const fresh = await pg.evaluate((e) => aoslos.comms.ingest(e).length, ev('T-1', { station: iss, station_name: 'test' }));
  await sleep(1500);
  let ts = await toasts(pg);
  check(fresh === 1 && ts.length === 1 && /ISS/.test(ts[0].text) && /machine interpretation/.test(ts[0].text), 'ingested event raises a toast', ts);
  check(await pg.evaluate(() => aoslos.comms.lines.length) >= 1, 'ingested event draws a line');
  await pg.screenshot({ path: path.join(SHOTS, 'comms-toast-line.png') });
  check((await pg.evaluate((e) => aoslos.comms.ingest(e).length, ev('T-1'))) === 0, 'same id is not announced twice');

  await pg.evaluate((e) => aoslos.comms.ingest({ events: [e] }), ev('T-2', { kind: 'morse', text: '... --- ... SOS DE Q9ZZZ', help: true, help_terms: ['SOS'], station: 6, station_name: 'Apomahon' }));
  await sleep(500);
  ts = await toasts(pg);
  check(ts.some((x) => /alert/.test(x.cls) && /Possible call for help/.test(x.text) && /not an emergency service/.test(x.text)), 'help event raises a red sticky toast', ts);
  const st2 = await pg.evaluate(() => ({ btn: document.getElementById('comms-btn').textContent, marks: aoslos.comms.helpMarkers.size }));
  check(/2 possible calls for help/.test(st2.btn) && st2.marks === 2, 'button and globe markers updated', st2);

  // an event without satellite or station names (possible from a live feeder) never prints "null"
  await pg.evaluate((e) => aoslos.comms.ingest(e), ev('N-1', { sat: null, norad: null, sat_name: null, station: null, station_name: null }));
  await pg.click('#comms-btn'); await sleep(800);
  const nul = await pg.evaluate(() => document.querySelector('.comms-pass [data-evid="N-1"]').closest('.comms-pass').innerText);
  check(/unknown satellite[\s\S]*heard by unknown receiver/.test(nul) && !/null|undefined/.test(nul), 'missing names shown as unknown, not "null"', nul);

  // malformed events are ignored, data is escaped
  check((await pg.evaluate(() => aoslos.comms.ingest([{ id: 'bad' }, { id: 'bad2', kind: 'voice', time: 'never' }, null, 'x']).length)) === 0, 'malformed events are ignored');
  await pg.evaluate((e) => aoslos.comms.ingest(e), ev('T-3', { text: '<img src=x onerror="window.__xss=1">', sat_name: '<b id=xss2>x</b>', source: 'javascript:alert(1)' }));
  await pg.click('#comms-btn'); await sleep(800);
  const x = await pg.evaluate(() => ({ xss: window.__xss, b: !!document.getElementById('xss2'), shown: document.getElementById('body').innerText.includes('<img src=x'),
    js: [...document.querySelectorAll('#body a')].some((a) => /^javascript:/i.test(a.getAttribute('href'))) }));
  check(!x.xss && !x.b && x.shown && !x.js, 'event text is escaped and unsafe links dropped', x);

  await sleep(LINE_WAIT);
  check(await pg.evaluate(() => aoslos.comms.lines.length) === 0, `lines removed after ${LINE_WAIT / 1000} s`);

  // switch from the sample to a real comms.json: reset, no toasts; then a new event is announced
  await pg.evaluate(() => document.querySelectorAll('#toasts .toast').forEach((t) => t.remove()));
  comms.body = { generated: now(), events: [ev('R-2', { time: '2026-12-22T10:00:00Z' }), ev('R-1', { time: '2026-12-22T09:00:00Z' })] };
  let r = await pg.evaluate(async () => (await aoslos.comms.poll()).length);
  let s3 = await pg.evaluate(() => ({ src: aoslos.comms.state.source, n: aoslos.comms.state.events.length, marks: aoslos.comms.helpMarkers.size }));
  check(r === 0 && s3.src === 'comms.json' && s3.n === 2 && s3.marks === 0 && (await toasts(pg)).length === 0, 'switch to comms.json resets the feed without toasts', s3);
  comms.body.events.unshift(ev('R-3'));
  r = await pg.evaluate(async () => (await aoslos.comms.poll()).map((e) => e.id));
  check(r.length === 1 && r[0] === 'R-3' && (await toasts(pg)).length === 1, 'poll announces the new event in comms.json', r);
  t = await text(pg);
  check(/recordings read by Aoslos/.test(t), 'feed now says the data comes from the pipeline');
  // a broken comms.json must not bring the fictitious sample back
  const good = comms.body; comms.body = null;
  await pg.evaluate(async () => aoslos.comms.poll());
  s3 = await pg.evaluate(() => ({ src: aoslos.comms.state.source, n: aoslos.comms.state.events.length }));
  check(s3.src === 'comms.json' && s3.n === 3, 'missing comms.json keeps the real events, no fallback to the archive extract', s3);
  // a corrected file reaches an open page: changed text, a withdrawn call for help, a removed event
  comms.body = { generated: now(), events: [ev('R-3', { help: true, help_terms: ['mayday'], text: 'mayday?' }), ev('R-2')] };
  await pg.evaluate(async () => aoslos.comms.poll());
  const before = await pg.evaluate(() => [aoslos.comms.helpMarkers.size, document.getElementById('comms-btn').textContent]);
  comms.body = { generated: now(), events: [ev('R-3', { text: 'my day' })] };
  await pg.evaluate(async () => aoslos.comms.poll());
  const after = await pg.evaluate(() => [aoslos.comms.helpMarkers.size, document.getElementById('comms-btn').textContent, aoslos.comms.state.events.map((e) => e.text).join()]);
  check(before[0] === 1 && after[0] === 0 && after[1] === 'Show messages' && after[2] === 'my day', 'a correction in comms.json removes the call for help and the dropped events', { before, after });
  // a call for help survives a flood of newer events, long words wrap, odd values are cleaned
  comms.body = { generated: now(), events: [...Array.from({ length: 700 }, (_, i) => ev('F-' + i, i ? {} : { text: 'x'.repeat(4000), conf: 87 })), ev('H-0', { help: true, text: 'mayday', time: '2026-12-22T01:00:00Z' }), ev('H-9', { help: 'false' }), ev('OLD', { time: new Date(Date.now() - 8 * 86400e3).toISOString() }), ev('Y-1', { time: '2099-01-01T00:00:00Z' })] };
  await pg.evaluate(async () => aoslos.comms.poll()); await pg.click('#comms-btn'); await sleep(800);
  const flood = await pg.evaluate(() => { const b = document.getElementById('body'), t = document.querySelector('#toasts .toast'); return { help: document.querySelectorAll('#comms-help .comms-ev').length, wide: b.scrollWidth - b.clientWidth, toast: t ? t.scrollWidth - t.clientWidth : 0, n: aoslos.comms.state.events.length, old: aoslos.comms.state.events.some((e) => e.id === 'OLD'), future: aoslos.comms.state.events.some((e) => e.id === 'Y-1'), conf: aoslos.comms.state.events.some((e) => e.conf > 1) }; });
  check(flood.help === 1 && flood.wide <= 0 && flood.toast <= 0 && flood.n === 501 && !flood.future && !flood.old && !flood.conf, 'help kept among 700 newer events; long text wraps; odd values cleaned', flood);
  comms.raw = 'null'; await pg.evaluate(async () => aoslos.comms.poll()); comms.raw = null;
  check(await pg.evaluate(() => aoslos.comms.state.events.length) === 501, 'a comms.json holding only null changes nothing');
  comms.body = good;
  // a recent call for help in a freshly loaded real file is announced on first load
  comms.body = { generated: now(), events: [ev('H-1', { help: true, help_terms: ['mayday'], text: 'mayday test' })] };
  await pg.evaluate(() => { aoslos.comms.state.source = 'other'; });
  await pg.evaluate(async () => aoslos.comms.poll());
  ts = await toasts(pg);
  check(ts.some((x) => /alert/.test(x.cls)), 'recent call for help in a real file pops up on first load', ts);

  const bad = reqs.filter((u) => /satnogs\.org/.test(u));
  check(bad.length === 0, 'no request from the browser to satnogs.org', bad.slice(0, 5));
  const hosts = [...new Set(reqs.map((u) => new URL(u).host))];
  console.log('     hosts contacted:', hosts.join(', '));
  check(errs.length === 0, 'no page errors', errs);
  await pg.close();
}
const LINE_WAIT = 9000;

/* ---------- phase B: our own server with a WebSocket at /events ---------- */
function serve() {
  const types = { '.html': 'text/html', '.js': 'text/javascript', '.json': 'application/json', '.css': 'text/css', '.png': 'image/png' };
  const sockets = [];
  const srv = http.createServer((req, res) => {
    const u = decodeURIComponent(new URL(req.url, 'http://x').pathname);
    const f = path.join(WEB, u.endsWith('/') ? u + 'index.html' : u);
    if (!f.startsWith(WEB) || !fs.existsSync(f) || !fs.statSync(f).isFile()) { res.writeHead(404); return res.end('not found'); }
    res.writeHead(200, { 'Content-Type': types[path.extname(f)] || 'application/octet-stream' });
    fs.createReadStream(f).pipe(res);
  });
  srv.on('upgrade', (req, sock) => {
    if (req.url !== '/events') return sock.destroy();
    const accept = crypto.createHash('sha1').update(req.headers['sec-websocket-key'] + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest('base64');
    sock.write(`HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${accept}\r\n\r\n`);
    sock.on('error', () => {});
    sockets.push(sock);
  });
  const send = (obj) => {
    const data = Buffer.from(JSON.stringify(obj));
    const head = data.length < 126 ? Buffer.from([0x81, data.length]) : Buffer.from([0x81, 126, data.length >> 8, data.length & 255]);
    for (const s of sockets) s.write(Buffer.concat([head, data]));
    return sockets.length;
  };
  return new Promise((r) => srv.listen(PORT_B, '127.0.0.1', () => r({ srv, send, sockets })));
}
async function phaseB(b) {
  console.log('--- phase B: own server with WebSocket on port', PORT_B);
  const server = await serve();
  const { pg, errs } = await open(b, `http://127.0.0.1:${PORT_B}/`, { body: null });
  await pg.waitForFunction('aoslos.comms.state.ws === "open"', { timeout: 10000 }).catch(() => {});
  check(await pg.evaluate(() => aoslos.comms.state.ws) === 'open', 'WebSocket to /events opens');
  server.send(ev('W-0', { text: 'old one', replayed: true }));
  await sleep(800);
  const rp = await pg.evaluate(() => ({ src: aoslos.comms.state.source, n: aoslos.comms.state.events.length, marks: aoslos.comms.helpMarkers.size }));
  check(rp.src === 'live' && rp.n === 1 && rp.marks === 0 && (await toasts(pg)).length === 0, 'first socket event replaces the archive extract; replayed events raise no toast', rp);
  await pg.evaluate(async () => aoslos.comms.poll());
  check(await pg.evaluate(() => aoslos.comms.state.events.length) === 1, 'polling does not bring the extract back over live events');
  const n = server.send({ events: [ev('W-1', { text: 'pushed over the socket' })] });
  server.send(ev('W-2', { kind: 'packet', text: 'Q5TAA>APRS:single event form' }));
  await sleep(1500);
  const got = await pg.evaluate(() => aoslos.comms.state.events.filter((e) => /^W-/.test(e.id)).map((e) => e.id));
  const ts = await toasts(pg);
  check(n === 1 && got.length === 3 && ts.some((x) => /pushed over the socket/.test(x.text)), 'events pushed over the WebSocket appear as toasts', { n, got, ts });
  await pg.screenshot({ path: path.join(SHOTS, 'comms-ws-toast.png') });
  check(errs.length === 0, 'no page errors (phase B)', errs);
  await pg.close();
  for (const s of server.sockets) s.destroy();
  server.srv.close();
}

(async () => {
  fs.mkdirSync(SHOTS, { recursive: true });
  const b = await launch();
  try { await phaseA(b); await phaseB(b); } finally { await b.close(); }
  console.log(`${pass} passed, ${fail} failed`);
  process.exit(fail ? 1 : 0);
})().catch((e) => { console.log('FAIL', e.stack); process.exit(1); });
