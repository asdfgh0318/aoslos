// NODE_PATH=<puppeteer-core node_modules> node tests/shadow/page.test.js   (page served on :8765)
const p = require('puppeteer-core'), assert = require('node:assert'), fs = require('fs');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const shots = process.env.HOME + '/aoslos-shots/';
const real = JSON.parse(fs.readFileSync(__dirname + '/../../web/data/shadow.json'));
const open = async (b, body) => {
  const pg = await b.newPage(); await pg.setViewport({ width: 1400, height: 850 });
  pg.errs = []; pg.reqs = [];
  pg.on('pageerror', (e) => pg.errs.push(e.message.slice(0, 200)));
  pg.on('console', (m) => { if (/module failed: shadow/.test(m.text())) pg.errs.push(m.text()); });
  pg.on('request', (r) => { if (/data\/shadow/.test(r.url())) pg.reqs.push(r.url()); });
  if (body) {
    await pg.setRequestInterception(true);
    pg.on('request', (r) => (/data\/shadow\.json/.test(r.url()) ? r.respond({ contentType: 'application/json', body }) : r.continue()));
  }
  await pg.goto('http://127.0.0.1:8765/', { waitUntil: 'domcontentloaded', timeout: 90000 });
  await pg.waitForFunction(() => [...document.querySelectorAll('#modbuttons button')].some((x) => x.textContent === 'Do ships report truthfully?'), { timeout: 90000 });
  return pg;
};
const text = (pg) => pg.evaluate(() => document.getElementById('body').innerText);
const toggle = (pg) => pg.evaluate(() => [...document.querySelectorAll('#modules label')].find((x) => /checked by radar/.test(x.textContent)).querySelector('input').click());
(async () => {
  assert.doesNotMatch(JSON.stringify(real), /mmsi|icao24|"name"|callsign/i);
  assert.doesNotMatch(JSON.stringify(real).replace(/S[12][A-D]_\w+/g, ''), /\d{9,}/);
  console.log('ok the data file holds no ship or aircraft identities');
  const b = await p.launch({ executablePath: '/snap/bin/chromium', headless: 'new', protocolTimeout: 240000, args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--window-size=1400,850'] });
  try {
    let pg = await open(b);
    assert.equal(pg.reqs.length, 0, 'nothing is fetched before the layer is used');
    await toggle(pg);
    await pg.waitForFunction(() => window.__viewer.dataSources.getByName('shadow').length === 1);
    await sleep(500);
    assert.equal(await pg.evaluate(() => document.querySelectorAll('#shadow-panel [data-shadow]').length), real.scenes.length);
    console.log('ok loads on demand and lists', real.scenes.length, 'scenes');
    const si = 0, s = real.scenes[si];
    await pg.evaluate((i) => document.querySelector(`[data-shadow="${i}"]`).click(), si);
    await sleep(9000);
    let t = await text(pg);
    assert.match(t, /no broadcast found/); assert.match(t, /after correcting for that/); assert.match(t, /Danish Maritime Authority/); assert.match(t, /not proof of a hidden ship/);
    await pg.screenshot({ path: shots + 'shadow-scene.png' });
    console.log('ok scene panel');
    const echo = s.targets.find((x) => x.class === 'radar_only');
    const xy = await pg.evaluate((e) => { const w = __viewer.scene.cartesianToCanvasCoordinates(Cesium.Cartesian3.fromDegrees(e.lng, e.lat, 50)); return [w.x, w.y]; }, echo);
    await pg.mouse.click(...xy); await sleep(2500);
    t = await text(pg);
    assert.match(t, /Unidentified radar echo/);
    await pg.screenshot({ path: shots + 'shadow-target.png' });
    console.log('ok click on an echo opens its panel');
    await toggle(pg);
    assert.equal(await pg.evaluate(() => __viewer.dataSources.getByName('shadow')[0].show), false);
    assert.equal(await pg.evaluate(() => document.getElementById('info').style.display), 'none');
    assert.deepEqual(pg.errs, []);
    console.log('ok layer hides, no page errors');
    await pg.close();

    const x = '<img src=x onerror="window.pwned=1">', evil = structuredClone(real);
    Object.assign(evil.scenes[0], { sensor: x, broadcast_source: x, attribution: [x], time: x });
    pg = await open(b, JSON.stringify(evil));
    await toggle(pg); await sleep(1500);
    await pg.evaluate(() => document.querySelector('[data-shadow="0"]').click()); await sleep(1500);
    assert.match(await text(pg), /<img src=x/);
    assert.equal(await pg.evaluate(() => window.pwned), undefined);
    console.log('ok data is escaped');
  } finally { await b.close(); }
})().catch((e) => { console.log('FAIL', e.message); process.exit(1); });
