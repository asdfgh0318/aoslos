/* Browser check. NODE_PATH=<dir with puppeteer-core> node tests/interpreters/page.js  (server on :8765) */
const p = require('puppeteer-core');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const shots = process.env.HOME + '/aoslos-shots/';
let bad = 0;
const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) bad++; };
(async () => {
  const b = await p.launch({ executablePath: '/snap/bin/chromium', headless: 'new', protocolTimeout: 300000,
    args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--window-size=1400,850'] });
  const pg = await b.newPage(); await pg.setViewport({ width: 1400, height: 850 });
  const errs = [], hosts = new Set();
  pg.on('pageerror', (e) => errs.push(e.message.slice(0, 200)));
  pg.on('request', (r) => hosts.add(new URL(r.url()).host));
  // deep link: the panel opens before the module's table has arrived
  await pg.goto('http://127.0.0.1:8765/#sat=25544', { waitUntil: 'domcontentloaded', timeout: 90000 });
  await pg.waitForFunction("document.querySelector('#interp-sec table') && window.aoslos.api", { timeout: 90000 });
  await sleep(4000);
  const sec = await pg.evaluate(() => ({ n: document.querySelectorAll('#interp-sec').length,
    rows: document.querySelectorAll('#interp-sec tr').length - 1,
    active: aoslos.api.selected.item.tx.filter((t) => t.active).length,
    next: document.querySelector('#interp-sec').nextElementSibling.textContent, text: document.querySelector('#interp-sec').innerText }));
  ok(sec.n === 1 && sec.rows === sec.active, `ISS section: ${sec.rows} rows for ${sec.active} active transmitters`);
  ok(sec.next === 'Links', 'section sits between the transmitters and Links');
  ok(/speech interpreter/.test(sec.text) && /packets interpreter/.test(sec.text), 'ISS shows speech and packets');
  await pg.evaluate(() => document.querySelector('#interp-sec').scrollIntoView());
  await pg.screenshot({ path: shots + 'interpreters-sat.png' });

  ok(await pg.evaluate(() => document.querySelector('#interp-kind').getBoundingClientRect().right <= document.querySelector('#top').getBoundingClientRect().right), 'kind selector stays inside the control box');

  const state = () => pg.evaluate(() => aoslos.api.sats.filter((s) => s.point).map((s) => [s.point.color.toCssColorString(), s.point.pixelSize]));
  await pg.evaluate(() => aoslos.api.select(null, null));
  const before = await state();
  await pg.evaluate(() => aoslos.api.select('sat', aoslos.api.sats.find((s) => s.norad === 25544))); // selected while highlighting
  await pg.select('#interp-kind', 'voice');
  const lit = await state();
  const n = lit.filter((x) => x[1] === 7).length, dim = lit.filter((x) => x[1] === 2).length;
  ok(n > 5 && n < 60 && dim > 1000, `voice highlight: ${n} highlighted, ${dim} dimmed (ISS selected)`);
  await pg.evaluate(() => aoslos.api.select(null, null));
  await sleep(4000);
  await pg.screenshot({ path: shots + 'interpreters-voice.png' });
  await pg.evaluate(() => document.querySelector('#interp-kind').previousSibling.parentNode.querySelector('input').click());
  const after = await state();
  ok(JSON.stringify(after) === JSON.stringify(before), 'switching off restores every point colour and size');

  await pg.evaluate(() => [...document.querySelectorAll('#modbuttons button')].find((x) => x.textContent === 'What can we read?').click());
  await sleep(1500);
  const mx = await pg.evaluate(() => ({ modes: document.querySelectorAll('#interp-modes tr[data-mode]').length,
    cov: [...document.querySelectorAll('#interp-modes tr[data-mode]')].map((r) => +r.cells[3].textContent),
    tx: [...document.querySelectorAll('#interp-modes tr[data-mode]')].reduce((a, r) => a + +r.cells[2].textContent, 0),
    gaps: document.querySelectorAll('#interp-gaps .tag').length, head: document.querySelector('#body .sub').innerText }));
  console.log('     ' + mx.head);
  ok(mx.modes === await pg.evaluate(async () => (await (await fetch('data/interpreters.json')).json()).totals.modes), `matrix lists ${mx.modes} modes, ${mx.tx} transmitters`);
  ok(mx.cov.every((v, i) => !i || v <= mx.cov[i - 1]), 'sorted by covered count');
  ok(mx.gaps === mx.cov.filter((v) => !v).length, `${mx.gaps} uncovered modes listed`);
  await pg.screenshot({ path: shots + 'interpreters-matrix.png' });
  await pg.evaluate(() => document.querySelector('#interp-kinds [data-kind="image"]').click());
  ok((await state()).some((x) => x[1] === 7), 'clicking a kind in the matrix highlights it');
  await pg.evaluate(() => document.querySelector('#interp-modes').scrollIntoView());
  await sleep(4000);
  await pg.screenshot({ path: shots + 'interpreters-modes.png' });

  // hostile catalogue text must stay text
  await pg.evaluate(() => { const s = aoslos.api.sats.find((x) => x.norad === 25544); s.tx[0].d = '<img src=x onerror="window.pwned=1">'; s.tx[0].mode = '<b>m</b>'; s.tx[0].active = true; aoslos.api.select('sat', s); });
  await sleep(1000);
  ok(await pg.evaluate(() => !window.pwned && !document.querySelector('#interp-sec img, #interp-sec b')), 'hostile text is escaped');
  ok(![...hosts].some((h) => /satnogs/.test(h)), 'no request to SatNOGS');
  ok(!errs.length, 'page errors: ' + JSON.stringify(errs));
  await b.close();
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.log('FAIL', e.message); process.exit(1); });
