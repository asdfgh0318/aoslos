/* Browser test of the gap map module.
   Run: NODE_PATH=<dir with puppeteer-core> node tests/gapmap/page.test.js
   Needs the page served at http://127.0.0.1:8765 and chromium at /snap/bin/chromium. */
const p = require('puppeteer-core');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const SHOTS = process.env.HOME + '/aoslos-shots/';
let fails = 0;
const check = (name, ok, detail = '') => { console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  — ' + detail : ''}`); if (!ok) fails++; };
(async () => {
  const b = await p.launch({ executablePath: '/snap/bin/chromium', headless: 'new', args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--window-size=1400,850'] });
  const pg = await b.newPage(); await pg.setViewport({ width: 1400, height: 850 });
  const errs = [], thirdParty = [];
  pg.on('pageerror', (e) => errs.push(e.message.slice(0, 200)));
  pg.on('console', (m) => { if (m.type() === 'error' && /gapmap|module failed/.test(m.text())) errs.push(m.text().slice(0, 200)); });
  pg.on('request', (r) => { if (/satnogs\.org\/api/.test(r.url())) thirdParty.push(r.url()); });
  await pg.goto('http://127.0.0.1:8765/', { waitUntil: 'networkidle2', timeout: 90000 });
  await pg.waitForFunction('window.aoslos && window.aoslos.gapmap', { timeout: 60000 });
  await pg.waitForFunction('window.aoslos.receivers', { timeout: 30000 }).catch(() => {});
  await sleep(2000);
  // Turn the layer on through its checkbox.
  await pg.evaluate(() => { aoslos.setMode('network'); const w = document.getElementById('websdr'); if (!w.checked) w.click(); });
  const label = await pg.evaluateHandle(() => [...document.querySelectorAll('#modules label')].find((l) => /Coverage gap map/.test(l.textContent)));
  check('toggle exists', !!(await label.evaluate((l) => !!l)));
  await (await label.$('input')).click();
  await pg.waitForFunction('window.aoslos.gapmap.out && !window.aoslos.gapmap.busy', { timeout: 30000 });
  const info = await pg.evaluate(() => { const s = aoslos.gapmap; return { where: s.out.where, ms: s.out.ms, n: s.list.length, cov: s.out.coveredShare, prim: !!s.prim, status: document.getElementById('gapmap-status').textContent.replace(/\s+/g, ' ') }; });
  check('computed in a Web Worker', info.where === 'worker', `${info.where}, ${info.ms} ms, ${info.n} stations`);
  check('raster primitive added', info.prim);
  console.log('INFO  status line:', info.status);
  await pg.evaluate(() => __viewer.camera.setView({ destination: Cesium.Cartesian3.fromDegrees(10, 20, 2.4e7) }));
  await sleep(5000);
  await pg.screenshot({ path: SHOTS + 'gapmap-gain.png' });
  // Responsive while computing: time a recompute with receivers and measure the longest main-thread stall.
  const stall = await pg.evaluate(async () => {
    let worst = 0, last = performance.now();
    const iv = setInterval(() => { const t = performance.now(); worst = Math.max(worst, t - last); last = t; }, 5);
    document.getElementById('gapmap-rx').click();
    await new Promise((r) => { const w = setInterval(() => { if (!aoslos.gapmap.busy) { clearInterval(w); r(); } }, 20); });
    await new Promise((r) => setTimeout(r, 5000)); clearInterval(iv);
    return { worst: Math.round(worst), draw: aoslos.gapmap.drawMs, n: aoslos.gapmap.list.length, rx: aoslos.gapmap.list.filter((x) => x.kind === 'rx').length };
  });
  check('receivers included after ticking the box', stall.rx > 0, `${stall.n} counted, ${stall.rx} web receivers`);
  check('page stays responsive during a recompute', stall.worst < 1000, `main thread blocked at most ${stall.worst} ms, drawing ${stall.draw} ms`);
  // Two quick clicks: the result must match the last state of the box, not the slower worker.
  const race = await pg.evaluate(async () => {
    const cb = document.getElementById('gapmap-rx'); cb.click(); cb.click(); cb.click(); // ends unticked
    await new Promise((r) => setTimeout(r, 4000));
    const off = { ticked: cb.checked, rx: aoslos.gapmap.list.filter((x) => x.kind === 'rx').length, busy: aoslos.gapmap.busy };
    cb.click(); await new Promise((r) => setTimeout(r, 3000));
    return off;
  });
  check('quick clicks end in the state of the box', !race.ticked && race.rx === 0 && !race.busy, JSON.stringify(race));
  // Raster orientation: decode the texture drawn on the globe and compare pixels with the grid.
  const orient = await pg.evaluate(async () => {
    const s = aoslos.gapmap, cv = s.canvas;
    const d = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data; let bad = 0;
    for (let r = 0; r < s.out.nLat; r++) for (let j = 0; j < s.out.nLng; j++)
      if ((d[((s.out.nLat - 1 - r) * s.out.nLng + j) * 4 + 3] > 0) !== (s.out.gain[r * s.out.nLng + j] >= 0.5)) bad++;
    return bad;
  });
  check('raster has north at the top and matches the grid', orient === 0, `${orient} pixels differ`);
  // Served view.
  await pg.select('#gapmap-mode', 'served');
  await sleep(4000);
  await pg.screenshot({ path: SHOTS + 'gapmap-served.png' });
  // Dots must lie on top of the raster: count pixels of the exact receiver colour (#c084fc).
  const shot = 'data:image/png;base64,' + await pg.screenshot({ encoding: 'base64' });
  const dots = await pg.evaluate(async (u) => {
    const im = new Image(); im.src = u; await im.decode();
    const cv = document.createElement('canvas'); cv.width = im.width; cv.height = im.height; const x = cv.getContext('2d'); x.drawImage(im, 0, 0);
    const d = x.getImageData(560, 200, 260, 160).data; let n = 0; // Europe, under the strongest colour
    for (let k = 0; k < d.length; k += 4) if (Math.abs(d[k] - 192) < 8 && Math.abs(d[k + 1] - 132) < 8 && Math.abs(d[k + 2] - 252) < 8) n++;
    return n;
  }, shot);
  check('station and receiver dots are drawn over the raster', dots > 200, `${dots} untinted receiver pixels over Europe`);
  const legendServed = await pg.evaluate(() => document.getElementById('gapmap-legend').textContent.replace(/\s+/g, ' '));
  check('legend switches to the served view', /stations/.test(legendServed), legendServed.slice(0, 80));
  await pg.select('#gapmap-mode', 'gain');
  // Click on the globe at the screen centre: the place panel must carry the gap section.
  await pg.mouse.click(700, 425);
  await sleep(2500);
  const body = await pg.evaluate(() => document.getElementById('body').innerText.replace(/\s+/g, ' '));
  check('clicking the globe shows the gap section', /Coverage gap \(model\)/i.test(body) && /min\/day/.test(body));
  console.log('INFO  panel:', body.slice(body.search(/COVERAGE GAP|Coverage gap/), body.search(/COVERAGE GAP|Coverage gap/) + 500));
  await pg.evaluate(() => [...document.querySelectorAll('#body h3')].find((h) => /Coverage gap/.test(h.textContent)).scrollIntoView());
  await pg.screenshot({ path: SHOTS + 'gapmap-cell.png' });
  // Best places list, then open the first one.
  await pg.evaluate(() => [...document.querySelectorAll('#modbuttons button')].find((x) => x.textContent === 'Where is a station needed?').click());
  await sleep(1500);
  const best = await pg.evaluate(() => document.getElementById('body').innerText.replace(/\s+/g, ' '));
  check('best places: offline stations listed', (await pg.evaluate(() => document.querySelectorAll('#body [data-st]').length)) === 10);
  const junk = await pg.evaluate(() => [...document.querySelectorAll('#body [data-st]')].map((e) => aoslos.stations.find((g) => String(g.id) === e.dataset.st)).filter((g) => !g.seen || !(g.obs > 0) || g.status !== 'Offline' || (!g.lat && !g.lng)).length);
  check('offline list holds only stations that once worked', junk === 0);
  check('best places list', /Where is a station needed/.test(best) && /min\/day/.test(best), best.slice(best.search(/PEAKS/i)));
  await pg.screenshot({ path: SHOTS + 'gapmap-best.png' });
  await pg.evaluate(() => document.querySelector('[data-gapcell="2"]').click());
  await sleep(3000);
  const after = await pg.evaluate(() => ({ kind: aoslos.select && document.getElementById('body').innerText.slice(0, 40), hash: location.hash }));
  check('clicking a best place opens its panel', /^#at=/.test(after.hash), after.hash);
  await pg.screenshot({ path: SHOTS + 'gapmap-bestplace.png' });
  // A station panel gets the "only this station" line.
  await pg.evaluate(() => aoslos.select('station', aoslos.stations.find((g) => g.status === 'Online'), false));
  await sleep(1500);
  const stBody = await pg.evaluate(() => document.getElementById('body').innerText.replace(/\s+/g, ' '));
  const m = stBody.match(/For one satellite at 550 km[^.]*\.[^.]*\./);
  check('station panel shows its unique coverage', !!m, m ? m[0] : '');
  // Rendering must still be running (Cesium stops its loop for good after a render error).
  const alive = await pg.evaluate(async () => {
    let n = 0; const off = __viewer.scene.postRender.addEventListener(() => n++);
    await new Promise((r) => setTimeout(r, 10000)); off();
    return { n, loop: __viewer.useDefaultRenderLoop, errorPanel: !!document.querySelector('.cesium-widget-errorPanel'), ready: aoslos.gapmap.prim.ready };
  });
  check('globe still renders with the layer on', alive.n > 0 && alive.loop && !alive.errorPanel && alive.ready, JSON.stringify(alive));
  // Off again: primitive removed.
  await (await label.$('input')).click();
  await sleep(500);
  check('turning off removes the raster', await pg.evaluate(() => !aoslos.gapmap.prim));
  check('no requests to SatNOGS APIs', thirdParty.length === 0, String(thirdParty.length));
  check('no page errors', errs.length === 0, JSON.stringify(errs));
  await b.close();
  console.log(fails ? `\n${fails} FAILED` : '\nall passed');
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('FAIL', e.message); process.exit(1); });
