/* The real page with every module in web/modules/ loaded: each one registers, and nothing errors
   on load, on the point, satellite and station panels. Module behaviour is tested by each module's own tests.
   Run: NODE_PATH=<dir with puppeteer-core> node tests/page/modules.test.js */
const fs = require('fs');
const L = require('./_lib');
const { sleep, check } = L;

(async () => {
  const names = ['interpreters', 'comms', 'gapmap', 'telemetry', 'images', 'nav', 'mesh', 'shadow'] // MODULES in web/app.js
    .filter((n) => fs.existsSync(L.path.join(__dirname, '..', '..', 'web', 'modules', n + '.js')));
  const b = await L.launch();
  try {
    const loaded = new Set();
    const page = await L.open(b, { modules: true });
    // Modules are added after the snapshot, so reload with a listener already in place to see each one register.
    page.on('console', (m) => { const x = m.text().match(/^module loaded: (.+)/); if (x) loaded.add(x[1]); });
    await page.reload({ waitUntil: 'domcontentloaded', timeout: 90000 });
    await page.waitForFunction(() => window.aoslos && window.aoslos.api, { timeout: 90000 });
    await sleep(8000);
    for (const n of names) check(loaded.has(n), 'module registers: ' + n);
    for (const hash of ['#at=52.23,21.01', '#sat=25544', '#station=2']) {
      await page.evaluate((h) => { location.hash = h; dispatchEvent(new HashChangeEvent('hashchange')); }, hash);
      await sleep(5000);
    }
    await page.screenshot({ path: L.path.join(L.SHOTS, 'page-modules.png') });
    // The comms module tries a live feed at /events; the static test server has none, and Chromium logs that itself.
    const noLive = (e) => /WebSocket connection to 'ws:[^']*\/events' failed/.test(e);
    const errs = page.errs.filter((e) => !noLive(e));
    if (errs.length < page.errs.length) console.log('note: no live server at /events (expected on the static server)');
    check(errs.length === 0, 'no page errors with all modules', errs.length ? errs : `${names.length} modules`);
    check(!page.requests.some((u) => /satnogs\.org\/api/.test(u)), 'no SatNOGS API request');
    await page.done();
  } catch (e) { check(false, 'threw', e.message.slice(0, 300)); } finally { await b.close(); }
  L.finish();
})();
