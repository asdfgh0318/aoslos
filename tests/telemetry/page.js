/* Page test: NODE_PATH=<dir with puppeteer-core> node tests/telemetry/page.js */
const p = require('puppeteer-core');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let bad = 0;
const check = (ok, what) => { console.log(ok ? 'ok  ' : 'FAIL', what); if (!ok) bad++; };
async function open(b, sampleOnly) {
  const pg = await b.newPage(); await pg.setViewport({ width: 1400, height: 850 });
  pg.errs = []; pg.reqs = [];
  pg.on('pageerror', (e) => pg.errs.push(e.message.slice(0, 200)));
  pg.on('console', (m) => { if (/module failed|panel hook/.test(m.text())) pg.errs.push(m.text()); });
  await pg.setRequestInterception(true);
  pg.on('request', (r) => {
    pg.reqs.push(r.url());
    if (r.url().endsWith('/data/telemetry.json') && sampleOnly) return r.respond({ status: 404, body: '' });
    if (/\/data\/telemetry\.sample\.json$/.test(r.url()) && sampleOnly === 'xss') {
      return r.respond({ status: 200, contentType: 'application/json', body: JSON.stringify({ decoders: {}, satellites: [{ norad: 32791, decoders: ['<img src=x onerror=window.pwned=1>'], decoded: 1, morse_decoded: 0, status: 'decoded',
        groups: [{ time: '<b>2026', obs: 1, station: -5, station_name: '<img src=x onerror=window.pwned=1>', source: 'x', text: '<img src=x onerror=window.pwned=1>', suspect: [], units: {}, values: { '<img src=x onerror=window.pwned=1>': '<img src=x onerror=window.pwned=1>' } }] }] }) });
    }
    return r.continue();
  });
  await pg.goto('http://127.0.0.1:8765/', { waitUntil: 'domcontentloaded', timeout: 90000 });
  await pg.waitForFunction('window.aoslos && window.aoslos.api', { timeout: 90000 });
  await sleep(4000);
  return pg;
}
const show = async (pg, norad) => {
  await pg.evaluate((n) => aoslos.select('sat', aoslos.sats.find((s) => s.norad === n), false), norad);
  await sleep(700);
  return pg.evaluate(() => { const e = document.getElementById('telemetry'); if (e) e.scrollIntoView(); return e ? e.innerText.replace(/\s+/g, ' ') : null; });
};
(async () => {
  const b = await p.launch({ executablePath: '/snap/bin/chromium', headless: 'new', args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--window-size=1400,850'] });
  const shots = process.env.HOME + '/aoslos-shots/';
  let pg = await open(b, false);
  let t = await show(pg, 32791); console.log('   ', t && t.slice(0, 420));
  check(/batteries voltage 4\.0393 V/.test(t) && /OdysseyFive/.test(t) && /UTC/.test(t), 'SEEDS II: value, station, time');
  check(/Left out because a character was unreadable: mpu reset times fmr/.test(t), 'SEEDS II: lost field named');
  await pg.screenshot({ path: shots + 'telemetry-seeds.png' });
  t = await show(pg, 27848); check(/implausible/.test(t) && /batt v 4\.4146 V/.test(t), 'XI-IV: implausible value marked');
  await pg.screenshot({ path: shots + 'telemetry-xi4.png' });
  t = await show(pg, 68795); check(/more values/.test(t), 'OrigamiSat-2: long list folded');
  t = await show(pg, 27607); check(/No decoder exists/.test(t), 'SO-50: no-decoder note'); 
  await pg.screenshot({ path: shots + 'telemetry-none.png' });
  t = await show(pg, 59112); check(/relayed for people/.test(t), 'SONATE-2: only relayed messages');
  t = await show(pg, 67291); check(/no frames of this satellite/.test(t), 'QMR-KWT 2: decoder but no frames');
  check(!pg.reqs.some((u) => /satnogs\.org/.test(u)), 'browser made no request to SatNOGS');
  check(pg.errs.length === 0, 'no page errors ' + JSON.stringify(pg.errs));
  await pg.close();
  pg = await open(b, true);
  t = await show(pg, 32791); check(/Sample data/.test(t) && /4\.0393 V/.test(t) && /OdysseyFive/.test(t), 'falls back to the sample file');
  await pg.close();
  pg = await open(b, 'xss');
  t = await show(pg, 32791); await sleep(500);
  check(/<img src=x/.test(t) && !(await pg.evaluate(() => window.pwned)), 'hostile data shown as text, not run');
  await b.close();
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.log('FAIL', e.message); process.exit(1); });
