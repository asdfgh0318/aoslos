/* Browser test of the images module.
   Run: NODE_PATH=<dir with puppeteer-core> node tests/images/page.test.js   (page served at http://127.0.0.1:8765) */
const p = require('puppeteer-core');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const SHOTS = process.env.HOME + '/aoslos-shots/';
let fails = 0;
const check = (name, ok, detail = '') => { console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail !== '' ? '  - ' + detail : ''}`); if (!ok) fails++; };
const clickText = (pg, sel, text) => pg.evaluate((s, t) => { const e = [...document.querySelectorAll(s)].find((x) => x.textContent.includes(t)); (e.querySelector('input') || e).click(); }, sel, text);
async function open(b, prep) {
  const pg = await b.newPage(); await pg.setViewport({ width: 1400, height: 850 });
  pg.errs = []; pg.api = [];
  pg.on('pageerror', (e) => pg.errs.push(e.message.slice(0, 200)));
  pg.on('console', (m) => { if (/module failed: images|DeveloperError|RuntimeError/.test(m.text())) pg.errs.push(m.text().slice(0, 200)); });
  pg.on('request', (r) => { if (/satnogs|wasabisys|fastly/.test(r.url())) pg.api.push(r.url()); });
  if (prep) await prep(pg);
  await pg.goto('http://127.0.0.1:8765/', { waitUntil: 'domcontentloaded', timeout: 90000 });
  await pg.waitForFunction('window.aoslos && window.aoslos.images && (window.aoslos.images.data || window.aoslos.images.error)', { timeout: 90000 });
  return pg;
}
(async () => {
  const b = await p.launch({ executablePath: '/snap/bin/chromium', headless: 'new', protocolTimeout: 300000, args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--window-size=1400,850'] });
  const pg = await open(b);
  const n = await pg.evaluate(() => aoslos.images.data.images.length);
  check('images loaded', n > 0, n);
  check('nothing drawn before the toggle', await pg.evaluate(() => !aoslos.images.source));
  await clickText(pg, '#modules label', 'Pictures on the globe');
  await pg.waitForFunction('aoslos.images.source && aoslos.images.source.show');
  check('one picture and one label per image', await pg.evaluate(() => aoslos.images.source.entities.values.length === aoslos.images.data.images.length && document.querySelectorAll('.tag3d').length >= aoslos.images.data.images.length));
  await clickText(pg, '#modbuttons button', 'Show pictures');
  await pg.waitForFunction(`document.querySelectorAll('#body [data-image] img').length === ${n}`);
  const text = await pg.evaluate(() => { document.querySelectorAll('#body details').forEach((d) => { d.open = true; }); return document.getElementById('body').innerText; });
  check('panel names station, time and position quality', /received by/.test(text) && /UTC/.test(text) && /Position:/.test(text));
  check('panel lists rejected pictures', /\d+ more were too damaged/i.test(text));
  const ids = await pg.evaluate(() => aoslos.images.data.images.map((i) => i.id));
  for (const id of ids) {
    await pg.evaluate((x) => document.querySelector(`#body [data-image="${x}"] img`).click(), id);
    await sleep(9000);
    await pg.screenshot({ path: `${SHOTS}images-${id}.png` });
  }
  const seen = await pg.evaluate(() => { // a picture's own centre is in it, a far point is not, also across the date line
    const { covers, data } = aoslos.images;
    return data.images.map((i) => {
      const w = ((i.rect[2] - i.rect[0]) % 360 + 360) % 360, mid = { lat: (i.rect[1] + i.rect[3]) / 2, lng: ((i.rect[0] + w / 2 + 540) % 360) - 180 };
      return covers(i, mid) && !covers(i, { lat: mid.lat, lng: ((mid.lng + 360) % 360) - 180 }) && !covers(i, { lat: -mid.lat, lng: mid.lng });
    });
  });
  check('place test, including across the date line', seen.every(Boolean), JSON.stringify(seen));
  await pg.evaluate(() => { const i = aoslos.images.data.images[0]; aoslos.select('station', aoslos.stations.find((g) => g.id === i.station), false); });
  check('station panel lists its pictures', /Pictures this station received/i.test(await pg.evaluate(() => document.getElementById('body').innerText)));
  await pg.evaluate(() => { const s = document.getElementById('base'); s.value = 'ne'; s.onchange({ target: s }); });
  await sleep(1500);
  check('pictures survive a base map change', await pg.evaluate(() => aoslos.images.source.show && __viewer.dataSources.contains(aoslos.images.source)));
  await clickText(pg, '#modules label', 'Pictures on the globe');
  await sleep(300);
  check('toggle hides them', await pg.evaluate(() => !aoslos.images.source.show));
  check('no request to SatNOGS', pg.api.length === 0, pg.api.join(' '));
  check('no page errors', pg.errs.length === 0, pg.errs.join(' | '));
  await pg.close();

  // Without images.json the sample is used; hostile text and a non-picture address do nothing.
  const evil = await open(b, async (q) => {
    await q.setRequestInterception(true);
    const sample = JSON.parse(require('fs').readFileSync(__dirname + '/../../web/data/images.sample.json', 'utf8'));
    sample.images[0].station_name = '<img src=x onerror="window.hacked=1">';
    sample.images[1].image = 'https://example.org/track.png';
    q.on('request', (r) => (r.url().endsWith('/data/images.json') ? r.respond({ status: 404 })
      : r.url().endsWith('images.sample.json') ? r.respond({ contentType: 'application/json', body: JSON.stringify(sample) }) : r.continue()));
  });
  await clickText(evil, '#modbuttons button', 'Show pictures');
  await sleep(1500);
  const r = await evil.evaluate(() => ({ hacked: !!window.hacked, n: aoslos.images.data.images.length, t: document.getElementById('body').innerText }));
  check('falls back to the sample and says so', /small sample/.test(r.t), r.n + ' images');
  check('text is escaped, foreign picture address dropped', !r.hacked && r.n === 3 && r.t.includes('<img src=x'));
  await b.close();
  console.log(fails ? `${fails} FAILED` : 'all passed');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('FAIL', e.message); process.exit(1); });
