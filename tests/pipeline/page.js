/* Opens the page with the real web/data/comms.json and checks the Communications feed.
   Run: NODE_PATH=<dir with puppeteer-core> node tests/pipeline/page.js   (page served at http://127.0.0.1:8765/)
   Screenshots: ~/aoslos-shots/pipeline-*.png */
const p = require('puppeteer-core');
const fs = require('fs');
const path = require('path');
const file = path.join(__dirname, '..', '..', 'web', 'data', 'comms.json');
if (!fs.existsSync(file)) { console.log('skipped: no web/data/comms.json, run python3 -m comms.pipeline'); process.exit(0); }
const data = JSON.parse(fs.readFileSync(file, 'utf8'));
const shots = path.join(process.env.HOME, 'aoslos-shots');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fail = 0;
const check = (ok, msg, extra) => { if (!ok) fail++; console.log(ok ? 'ok  ' : 'FAIL', msg, ok || extra === undefined ? '' : JSON.stringify(extra).slice(0, 400)); };
(async () => {
  const b = await p.launch({ executablePath: '/snap/bin/chromium', headless: 'new', args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--window-size=1400,850'] });
  const pg = await b.newPage(); await pg.setViewport({ width: 1400, height: 850 });
  const errs = [], reqs = [];
  pg.on('pageerror', (e) => errs.push(e.message.slice(0, 200)));
  pg.on('request', (r) => reqs.push(r.url()));
  await pg.goto(process.env.AOSLOS_URL || 'http://127.0.0.1:8765/', { waitUntil: 'networkidle2', timeout: 90000 });
  await pg.waitForFunction('window.aoslos && window.aoslos.comms && window.aoslos.comms.state.loaded && window.aoslos.receivers', { timeout: 60000 });
  await sleep(3000);
  const st = await pg.evaluate(() => ({ src: aoslos.comms.state.source, ids: aoslos.comms.state.events.map((e) => e.id) }));
  check(st.src === 'comms.json', 'the page reads comms.json, not the sample', st.src);
  check(st.ids.length === data.events.length, `all ${data.events.length} events loaded`, st.ids.length);
  await pg.click('#comms-btn'); await sleep(1500);
  const text = () => pg.evaluate(() => document.getElementById('body').innerText.replace(/\s+/g, ' '));
  const cards = () => pg.evaluate(() => [...document.querySelectorAll('#comms-feed .comms-ev')].map((x) => x.dataset.evid));
  await pg.evaluate(() => { aoslos.comms.state.filter = 'all'; aoslos.comms.showFeed(); }); await sleep(800);
  const t = await text();
  check((await cards()).length > 50 && (await cards()).length <= 200, 'cards for the newest 200 events, stations of one pass merged', (await cards()).length);
  check(!/fictitious/.test(t), 'not labelled as sample data');
  check(!/undefined|NaN|\bnull\b/.test(t), 'no undefined, NaN or null shown', (t.match(/.{40}(undefined|NaN|\bnull\b).{40}/) || [])[0]);
  const words = data.events.filter((e) => e.text).slice(0, 5).map((e) => e.text.replace(/\s+/g, ' ').trim().slice(0, 40));
  for (const w of words) check(t.includes(w), 'the feed shows the text of an event');
  await pg.screenshot({ path: path.join(shots, 'pipeline-feed.png') });
  for (const id of process.env.SHOW ? process.env.SHOW.split(',') : data.events.filter((e) => e.text).slice(0, 2).map((e) => e.id)) {
    await pg.evaluate((i) => document.querySelector(`#comms-feed [data-evid="${i}"]`).scrollIntoView({ block: 'center' }), id);
    await sleep(500); await pg.screenshot({ path: path.join(shots, `pipeline-${id}.png`) });
  }
  check(!reqs.some((u) => /satnogs/i.test(new URL(u).hostname)), 'no request to SatNOGS');
  check(errs.length === 0, 'no page errors', errs);
  await b.close();
  console.log(fail ? `${fail} FAILED` : 'all checks ok');
  process.exit(fail ? 1 : 0);
})().catch((e) => { console.log('FAIL', e.message); process.exit(1); });
