const p = require('puppeteer-core');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const b = await p.launch({ executablePath: '/snap/bin/chromium', headless: 'new', args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--window-size=1400,850'] });
  const pg = await b.newPage(); await pg.setViewport({ width: 1400, height: 850 });
  const errs = []; pg.on('pageerror', (e) => errs.push(e.message.slice(0, 200)));
  await pg.goto('http://127.0.0.1:8765/', { waitUntil: 'networkidle2', timeout: 90000 });
  await pg.waitForFunction('window.aoslos && window.aoslos.receivers', { timeout: 60000 });
  await sleep(3000);
  console.log(await pg.evaluate(() => document.getElementById('counts').innerText));
  await pg.evaluate(() => { const r = aoslos.receivers.find((x) => !x.hf && x.rx.some((y) => y.vu)); aoslos.select('rx', r, true); });
  await sleep(5000);
  console.log((await pg.evaluate(() => document.getElementById('body').innerText)).replace(/\s+/g, ' ').slice(0, 600));
  await pg.screenshot({ path: process.env.HOME + '/aoslos-shots/m-rx.png' });
  console.log('page errors:', JSON.stringify(errs));
  await b.close();
})().catch((e) => { console.log('FAIL', e.message); process.exit(1); });
