/* The real page (http://127.0.0.1:8765) against the real live server: replay a real beacon, see it pop up.
   Run: NODE_PATH=<dir with puppeteer-core> node tests/live/page_live.js [fixture id] [start s] [seconds]
   Starts its own server on a free-ish port with ingest open for localhost. Screenshots ~/aoslos-shots/live-*.png */
const p = require('puppeteer-core');
const { spawn } = require('child_process');
const path = require('path');
const ROOT = path.join(__dirname, '..', '..'), PY = path.join(ROOT, '.venvs/live/bin/python');
const [FIX = '15708580', START = '0', SECS = '60'] = process.argv.slice(2);
const PORT = 8791, sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const srv = spawn(PY, ['-m', 'uvicorn', 'server.app:app', '--host', '127.0.0.1', '--port', String(PORT), '--log-level', 'warning'],
    { cwd: ROOT, env: { ...process.env, AOSLOS_INGEST_OPEN: '1' }, stdio: 'inherit' });
  let b, ok = false;
  try {
    await sleep(3000);
    b = await p.launch({ executablePath: '/snap/bin/chromium', headless: 'new', args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--window-size=1400,850'] });
    const pg = await b.newPage(); await pg.setViewport({ width: 1400, height: 850 });
    const errs = [], bad = [];
    pg.on('pageerror', (e) => errs.push(e.message.slice(0, 200)));
    pg.on('request', (r) => { if (/satnogs\.org/.test(r.url())) bad.push(r.url()); });
    await pg.goto(`http://127.0.0.1:8765/?events=${PORT}`, { waitUntil: 'domcontentloaded', timeout: 90000 });
    await pg.waitForFunction("window.aoslos && window.aoslos.comms && window.aoslos.comms.state.ws === 'open'", { timeout: 90000 });
    console.log('page connected to the live server');
    const feed = spawn(PY, ['-m', 'server.feed', '--fixture', FIX, '--start', START, '--max-s', SECS, '--url', `ws://127.0.0.1:${PORT}/ingest`], { cwd: ROOT, stdio: 'inherit' });
    const feedDone = new Promise((r) => feed.on('exit', r));
    await pg.waitForFunction("window.aoslos.comms.state.events.some((e) => String(e.id).startsWith('live-') && e.text)", { timeout: (Number(SECS) + 60) * 1000, polling: 200 });
    await sleep(800);
    await pg.screenshot({ path: process.env.HOME + '/aoslos-shots/live-toast.png' });
    await feedDone;
    const evs = await pg.evaluate(() => window.aoslos.comms.state.events.filter((e) => String(e.id).startsWith('live-')).map((e) => [e.time, e.kind, e.sat_name, e.station_name, e.text, e.callsigns, e.delay_s]));
    evs.forEach((e) => console.log(JSON.stringify(e)));
    await pg.evaluate(() => window.aoslos.comms.showFeed());
    await sleep(1500);
    await pg.screenshot({ path: process.env.HOME + '/aoslos-shots/live-feed.png' });
    const txt = await pg.evaluate(() => document.getElementById('body').innerText);
    ok = evs.length > 0 && /LIVE/.test(txt) && !errs.length && !bad.length;
    console.log(ok ? 'PASS' : 'FAIL', 'events', evs.length, 'page errors', JSON.stringify(errs), 'requests to SatNOGS', bad.length);
  } catch (e) { console.log('FAIL', e.message); }
  if (b) await b.close();
  srv.kill();
  process.exit(ok ? 0 : 1);
})();
