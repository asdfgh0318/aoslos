/* Browser test of web/modules/nav.js against the served page (http://127.0.0.1:8765).
   NODE_PATH=<puppeteer-core> node tests/nav/browser.js [--sample]
   --sample makes data/nav.json answer 404, so the page must use the committed sample. */
const p = require('puppeteer-core');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const SAMPLE = process.argv.includes('--sample');
(async () => {
  const b = await p.launch({ executablePath: '/snap/bin/chromium', headless: 'new', protocolTimeout: 300000, args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--window-size=1400,850'] });
  let failed = 0;
  const check = (name, ok, extra = '') => { if (!ok) failed++; console.log(`${ok ? 'ok  ' : 'FAIL'} ${name} ${extra}`); };
  const pg = await b.newPage(); await pg.setViewport({ width: 1400, height: 850 });
  const errs = [], foreign = [], files = [];
  pg.on('pageerror', (e) => errs.push(e.message.slice(0, 200)));
  await pg.setRequestInterception(true);
  pg.on('request', (r) => {
    const u = r.url();
    if (/sondehub|adsb\.lol|digitraffic|satnogs\.org\/api/.test(u)) foreign.push(u);
    if (/data\/nav/.test(u)) files.push(u.split('/').pop());
    if (SAMPLE && /data\/nav\.json/.test(u)) return r.respond({ status: 404, body: '' });
    r.continue();
  });
  await pg.goto('http://127.0.0.1:8765/', { waitUntil: 'domcontentloaded', timeout: 90000 });
  const boxes = '#modules label.chk';
  await pg.waitForFunction((s) => [...document.querySelectorAll(s)].some((l) => /Digitraffic/.test(l.textContent)), { timeout: 90000 }, boxes);
  check('no nav file requested while the layers are off', files.length === 0, JSON.stringify(files));
  const click = (re) => pg.evaluate((s, src) => [...document.querySelectorAll(s)].find((l) => new RegExp(src).test(l.textContent)).querySelector('input').click(), boxes, re);
  const body = () => pg.evaluate(() => document.getElementById('body').innerText.replace(/\s+/g, ' '));
  const layerCounts = () => pg.evaluate(() => {
    const out = {}; const prims = aoslos.api.scene.primitives;
    for (let k = 0; k < prims.length; k++) {
      const c = prims.get(k);
      if (!c.length || !c.get || !c.get(0).id || !c.get(0).id.nav) continue;
      const name = c.get(0).id.nav + (c.get(0).positions ? '.lines' : '.points');
      out[name] = c.show ? c.length : 0;
    }
    return out;
  });
  for (const re of ['Weather balloons', 'Aircraft', 'Ships']) await click(re);
  await sleep(1500);
  await pg.evaluate(() => [...document.querySelectorAll('#modbuttons button')].find((x) => x.textContent === 'About this data').click());
  await pg.waitForFunction(() => /Navigation and tracking/.test(document.getElementById('body').innerText), { timeout: 60000 });
  await sleep(6000);
  const counts = await layerCounts();
  check('three layers drawn', ['sondes', 'aircraft', 'ships'].every((n) => counts[n + '.points'] > 0), JSON.stringify(counts));
  const text = await body();
  check('attribution for all sources', /SondeHub/.test(text) && /ODbL 1\.0/.test(text) && /Fintraffic \/ digitraffic\.fi, license CC 4\.0 BY/.test(text) && /CC BY-SA 2\.0/.test(text));
  check('receivability explained', (text.match(/Could a volunteer station receive this itself/g) || []).length === 3);
  check(SAMPLE ? 'sample is labelled' : 'live file is not labelled sample', /Sample file/.test(text) === SAMPLE);
  await pg.screenshot({ path: `${process.env.HOME}/aoslos-shots/nav-overview${SAMPLE ? '-sample' : ''}.png` });

  // real mouse click on a drawn point of each layer
  for (const name of ['sondes', 'aircraft', 'ships']) {
    const target = await pg.evaluate(async (name) => {
      const { C, scene, viewer } = aoslos.api; const prims = scene.primitives;
      let col; for (let k = 0; k < prims.length; k++) { const c = prims.get(k); if (c.length && c.get && c.get(0).id && c.get(0).id.nav === name && !c.get(0).positions) col = c; }
      const carto = C.Cartographic.fromCartesian(col.get(0).position);
      viewer.camera.setView({ destination: C.Cartesian3.fromRadians(carto.longitude, carto.latitude, name === 'sondes' ? 900000 : 250000) });
      await new Promise((r) => setTimeout(r, 3000));
      const w = C.SceneTransforms.worldToWindowCoordinates(scene, col.get(0).position);
      const hit = scene.pick(w);
      return { x: w.x, y: w.y, key: hit && hit.id && hit.id.key };
    }, name);
    await pg.mouse.click(target.x, target.y);
    await sleep(2500);
    const t = await body();
    check(`click on ${name} opens its details`, /stations that could be hearing it/i.test(t) && !!target.key && t.includes(target.key), `key=${target.key}`);
    console.log('     ' + t.slice(0, 260));
    await pg.screenshot({ path: `${process.env.HOME}/aoslos-shots/nav-${name}${SAMPLE ? '-sample' : ''}.png` });
  }
  await click('Aircraft');
  await sleep(2000);
  check('switching a layer off removes it', !(await layerCounts())['aircraft.points']);
  check('browser read only our own files', foreign.length === 0, JSON.stringify(foreign.slice(0, 3)));
  check('no page errors', errs.length === 0, JSON.stringify(errs));
  await b.close();
  console.log(failed ? `${failed} FAILED` : 'all passed');
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.log('FAIL', e.message); process.exit(1); });
