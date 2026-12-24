/* End to end against the real live server (server/app.py): a recording is fed with server.feed, the server's
   WebSocket events must appear on the page (static server on 8765, page opened with ?events=<port>).
   Needs .venvs/live. Run: NODE_PATH=<dir with puppeteer-core> node tests/comms-page/live_server.js */
const p = require('puppeteer-core');
const fs = require('fs');
const path = require('path');
const { spawn, execFile } = require('child_process');

const ROOT = path.join(__dirname, '..', '..');
const PORT = process.env.LIVE_PORT || '8791';
const BASE = process.env.AOSLOS_URL || 'http://127.0.0.1:8765/';
const PY = path.join(ROOT, '.venvs', 'live', 'bin', 'python');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fail = 0, pass = 0;
const check = (ok, msg, extra) => { if (ok) { pass++; console.log('ok  ', msg); } else { fail++; console.log('FAIL', msg, extra !== undefined ? JSON.stringify(extra).slice(0, 600) : ''); } };

(async () => {
  const srv = spawn(PY, ['-m', 'uvicorn', 'server.app:app', '--host', '127.0.0.1', '--port', PORT],
    { cwd: ROOT, env: { ...process.env, AOSLOS_INGEST_OPEN: '1', AOSLOS_INGEST_TOKEN: '', AOSLOS_EVENTS_LOG: '' }, stdio: 'ignore' });
  let b;
  try {
    for (let i = 0; i < 60; i++) { try { if ((await fetch(`http://127.0.0.1:${PORT}/api/status`)).ok) break; } catch { /* starting */ } await sleep(500); }
    b = await p.launch({ executablePath: '/snap/bin/chromium', headless: 'new', args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--window-size=1400,850'] });
    const pg = await b.newPage(); await pg.setViewport({ width: 1400, height: 850 });
    const errs = []; pg.on('pageerror', (e) => errs.push(e.message.slice(0, 200)));
    // a local comms.json must not change what this test sees
    await pg.setRequestInterception(true);
    pg.on('request', (r) => (/\/data\/comms\.json/.test(r.url()) ? r.respond({ status: 404, body: '' }) : r.continue()));
    await pg.goto(BASE + '?events=' + PORT, { waitUntil: 'networkidle2', timeout: 90000 });
    await pg.waitForFunction('window.aoslos && window.aoslos.comms && window.aoslos.comms.state.ws === "open"', { timeout: 30000 });
    check(true, 'page connects to the live server WebSocket');

    const snap = JSON.parse(fs.readFileSync(path.join(ROOT, 'web', 'data', 'snapshot.json')));
    const sat = snap.satellites.find((s) => s.norad === 28895), st = snap.stations.find((g) => g.id === 6);
    const meta = JSON.stringify({ sat: sat.id, station: st.id, station_name: st.name });
    const summary = await new Promise((res, rej) => execFile(PY, ['-m', 'server.feed', '--fixture', '15701500', '--max-s', '40', '--speed', '4', '--meta', meta,
      '--url', `ws://127.0.0.1:${PORT}/ingest`], { cwd: ROOT, timeout: 240000 }, (e, out, err) => (e ? rej(new Error(err || e.message)) : res(out))));
    console.log('     feed summary:', summary.trim());
    await sleep(3000);
    const ev = await pg.evaluate(() => aoslos.comms.state.events.map((e) => ({ kind: e.kind, text: e.text, conf: e.conf, sat: e.sat_name, st: e.station, live: e.live })));
    console.log('     events on the page:', JSON.stringify(ev).slice(0, 700));
    check(ev.length >= 1 && ev.every((e) => e.live), 'events from the server replace the archive extract on the page', ev);
    const toasts = await pg.evaluate(() => [...document.querySelectorAll('#toasts .toast')].map((t) => t.innerText.replace(/\s+/g, ' ')));
    check(toasts.some((t) => /CUBESAT XI/.test(t) && /LIVE/.test(t) && /may be wrong/.test(t)), 'live event raises a toast', toasts);
    await pg.click('#comms-btn'); await pg.evaluate(() => { aoslos.comms.state.filter = 'all'; aoslos.comms.showFeed(); }); await sleep(800);
    const text = await pg.evaluate(() => { document.querySelectorAll('#comms-feed details').forEach((d) => { d.open = true; }); return document.getElementById('body').innerText.replace(/\s+/g, ' '); });
    check(/the Aoslos live server/.test(text) && !/archived|null|undefined/.test(text), 'feed shows the live events', text.slice(0, 500));
    await pg.screenshot({ path: path.join(process.env.HOME, 'aoslos-shots', 'comms-live-server.png') });
    check(errs.length === 0, 'no page errors', errs);
  } finally {
    if (b) await b.close();
    srv.kill();
  }
  console.log(`${pass} passed, ${fail} failed`);
  process.exit(fail ? 1 : 0);
})().catch((e) => { console.log('FAIL', e.stack); process.exit(1); });
