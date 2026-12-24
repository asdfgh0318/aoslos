/* Page tests of web/app.js (modules are blocked here; see modules.test.js).
   Run: NODE_PATH=<dir with puppeteer-core> node tests/page/core.test.js [name filter] */
const L = require('./_lib');
const { sleep, check, text, camera, frames } = L;
const snap = L.readJson('snapshot.json');
const shot = (page, name) => page.screenshot({ path: L.path.join(L.SHOTS, `page-${name}.png`) });
const tests = [];
const test = (name, fn) => tests.push([name, fn]);
const noErrors = (page) => check(page.errs.length === 0, 'no page errors', page.errs.length ? page.errs : undefined);
const panelOpen = (page) => page.evaluate(() => getComputedStyle(document.getElementById('info')).display !== 'none');
const passesDone = (page) => page.waitForFunction(() => { const e = document.getElementById('passes'); return e && !/Computing/.test(e.textContent); }, { timeout: 120000 });

test('load and counts line', async (b) => {
  const page = await L.open(b);
  const rx = await L.waitReceivers(page);
  await sleep(2500);
  const line = await text(page, '#counts');
  const m = line.match(/^(\d+) of (\d+) satellites shown · (\d+) stations online of (\d+) registered/);
  check(!!m, 'counts line has the expected form', line);
  if (m) {
    const [, shown, withOrbit, online, total] = m.map(Number);
    check(total === snap.stations.length, 'registered stations match the snapshot', total);
    check(online === snap.stations.filter((s) => s.status === 'Online').length, 'online stations match the snapshot', online);
    check(shown > 0 && shown <= withOrbit && withOrbit <= snap.satellites.length, 'satellite counts are consistent', `${shown}/${withOrbit}, ${snap.satellites.length} in snapshot`);
  }
  if (rx) {
    const d = L.readJson('receivers.json');
    const vu = d.sites.filter((s) => !s.rx.every((r) => r.type === 'KiwiSDR')).length;
    check(line.includes(`${vu} public web receivers (+${d.sites.length - vu} shortwave)`), 'receiver counts match receivers.json');
  }
  check(await frames(page) > 0, 'the globe renders');
  check(!page.requests.some((u) => /satnogs\.org\/api/.test(u)), 'the browser makes no SatNOGS API request');
  await shot(page, 'load');
  noErrors(page);
  await page.done();
});

test('wheel zoom changes the camera height and does not crash', async (b) => {
  const page = await L.open(b);
  await sleep(2500);
  // The old crash needed a satellite dot under the cursor, so aim at one that is on the near side of the globe.
  const target = await page.evaluate(() => {
    const C = Cesium, scene = __viewer.scene, list = [];
    scene.primitives._primitives.forEach((col) => {
      if (!(col instanceof C.PointPrimitiveCollection)) return;
      for (let i = 0; i < col.length; i++) {
        const pt = col.get(i);
        if (!pt.id || pt.id.kind !== 'sat' || !pt.show) continue;
        const w = C.SceneTransforms.worldToWindowCoordinates(scene, pt.position);
        if (w && w.x > 450 && w.x < 900 && w.y > 200 && w.y < 650) list.push({ x: w.x, y: w.y });
      }
    });
    return list.find((w) => { const h = scene.pick(new C.Cartesian2(w.x, w.y)); return h && h.id && h.id.kind === 'sat'; }) || null;
  });
  check(!!target, 'found a satellite dot to put the cursor on');
  // Guard for the fix itself: the dot collections must stay out of the depth pick that wheel zoom uses.
  check(await page.evaluate(() => __viewer.scene.primitives._primitives.filter((c) => c instanceof Cesium.PointPrimitiveCollection)
    .every((c) => c.blendOption === Cesium.BlendOption.TRANSLUCENT)), 'dot layers are drawn translucent (the zoom-crash fix)');
  if (target) await page.mouse.move(target.x, target.y);
  const wheel = async (dy, n) => { for (let i = 0; i < n; i++) { await page.mouse.wheel({ deltaY: dy }); await sleep(250); } await sleep(1500); };
  const h0 = (await camera(page)).height;
  await wheel(-240, 6);
  const near = await camera(page);
  check(near.finite && Number.isFinite(near.height), 'camera is finite after zooming in', near.finite ? undefined : near);
  check(near.height < h0 * 0.95, 'zooming in lowers the camera', `${Math.round(h0 / 1000)} -> ${Math.round(near.height / 1000)} km`);
  await wheel(240, 6);
  const far = await camera(page);
  check(far.finite && far.height > near.height * 1.05, 'zooming out raises the camera', `${Math.round(near.height / 1000)} -> ${Math.round(far.height / 1000)} km`);
  const f0 = await frames(page);
  await sleep(2000);
  check(await frames(page) > f0, 'rendering continues after zooming');
  check(!(await page.$('.cesium-widget-errorPanel')), 'no Cesium error panel');
  await shot(page, 'zoom');
  noErrors(page);
  await page.done();
});

test('click on the ground opens "From here" with passes', async (b) => {
  const page = await L.open(b);
  await L.waitReceivers(page);
  await page.evaluate(() => __viewer.camera.setView({ destination: Cesium.Cartesian3.fromDegrees(21, 52.2, 4e6) }));
  await sleep(2500);
  const spot = await page.evaluate(() => { // a pixel with no dot under it
    const C = Cesium;
    for (let r = 0; r < 200; r += 7) for (let a = 0; a < 6.28; a += 0.5) {
      const x = Math.round(700 + r * Math.cos(a)), y = Math.round(425 + r * Math.sin(a));
      const h = __viewer.scene.pick(new C.Cartesian2(x, y));
      if (!(h && h.id && h.id.kind)) return { x, y };
    }
    return null;
  });
  await page.click('#modes [data-key=sky]'); await sleep(500);
  await page.mouse.click(spot.x, spot.y);
  await page.waitForFunction(() => /best in the next/i.test(document.getElementById('body').innerText), { timeout: 30000 });
  check(await panelOpen(page), 'panel is open');
  await passesDone(page);
  const body = await text(page);
  check(/#at=-?[\d.]+,-?[\d.]+$/.test(page.url()), 'the address holds the clicked point', page.url().split('#')[1]);
  check(/nearest active stations/i.test(body) && /Receivable right now/i.test(body), 'stations and "receivable now" are listed');
  const passes = await page.evaluate(() => [...document.querySelectorAll('#passes table tr')].slice(1).map((tr) => [...tr.cells].map((c) => c.innerText.trim())));
  check(passes.length > 0, 'passes are listed', passes.length + ' rows');
  check(passes.every((r) => /^\d\d:\d\d/.test(r[0]) && parseInt(r[2], 10) >= 10), 'every pass has a UTC time and reaches 10 degrees');
  await shot(page, 'from-here');
  await page.click('#close');
  check(!(await panelOpen(page)), 'the close button hides the panel');
  noErrors(page);
  await page.done();
});

test('satellite by hash shows its transmitters', async (b) => {
  const sat = snap.satellites.find((s) => s.norad === 25544);
  const page = await L.open(b, { hash: '#sat=25544' });
  await page.waitForFunction(() => /its signals in the catalogue/i.test(document.getElementById('body').textContent), { timeout: 30000 });
  const rows = await page.evaluate(() => [...document.querySelectorAll('#body details')].find((d) => /in the catalogue/.test(d.textContent)).querySelectorAll('tr').length - 1);
  check(rows === sat.tx.length, 'one row per transmitter in the snapshot', `${rows} of ${sat.tx.length}`);
  check((await text(page, "#body h2")).toLowerCase() === sat.name.toLowerCase(), 'panel is titled with the satellite name', sat.name);
  await page.waitForFunction(() => / km up/.test(document.getElementById('live').textContent), { timeout: 30000 });
  check(true, 'live position is shown');
  await sleep(2500);
  await shot(page, 'sat');
  noErrors(page);
  await page.done();
});

test('station and point by hash', async (b) => {
  const st = snap.stations.find((s) => s.status === 'Online');
  let page = await L.open(b, { hash: '#station=' + st.id });
  await passesDone(page);
  check((await text(page, "#body h2")).toLowerCase() === st.name.trim().replace(/\s+/g, ' ').toLowerCase(), 'station panel opens', st.id);
  noErrors(page);
  await page.done();
  page = await L.open(b, { hash: '#at=52.23,21.01' });
  await passesDone(page);
  check(/from here/i.test(await text(page)), '#at= opens "From here"');
  noErrors(page);
  await page.done();
});

test('recently heard feed', async (b) => {
  const page = await L.open(b);
  await page.click('#modes [data-key=network]');
  await page.click('#recent');
  const body = await text(page);
  check(/recently heard/i.test(body) && await panelOpen(page), 'feed opens');
  const n = (snap.recent || []).length;
  const rows = await page.evaluate(() => Math.max(0, document.querySelectorAll('#body table tr').length - 1));
  check(rows === n, 'one row per observation in the snapshot', `${rows} of ${n}`);
  if (n && await page.$('#body [data-sat]')) {
    await page.evaluate(() => document.querySelector('#body [data-sat]').click());
    check(/its signals in the catalogue/i.test(await text(page)), 'a satellite name in the feed opens that satellite');
  }
  await shot(page, 'recent');
  noErrors(page);
  await page.done();
});

test('search box finds a satellite', async (b) => {
  const page = await L.open(b);
  await page.type('#q', '25544');
  await page.click('#results [data-i="0"]');
  check(/NORAD 25544/.test(await text(page)), 'search result opens the satellite');
  noErrors(page);
  await page.done();
});

test('web receiver layer', async (b) => {
  if (!L.readJson('receivers.json')) { console.log('skip: no web/data/receivers.json (python3 ingest/receivers.py)'); return; }
  const page = await L.open(b);
  await L.waitReceivers(page);
  const layer = () => page.evaluate(() => {
    const col = __viewer.scene.primitives._primitives.find((c) => c instanceof Cesium.PointPrimitiveCollection && c.length && c.get(0).id && c.get(0).id.kind === 'rx');
    return col ? { n: col.length, show: col.show } : null;
  });
  let l = await layer();
  check(l && l.n === L.readJson('receivers.json').sites.length, 'one point per receiver site', l && l.n);
  if (await page.evaluate(() => aoslos.mode) !== 'network') await page.click('#modes [data-key=network]');
  await page.click('#websdr');
  check((await layer()).show === true, 'the checkbox shows the layer');
  await page.click('#websdr');
  check((await layer()).show === false, 'and hides it again');
  await page.goto(L.BASE + '#at=52.23,21.01');
  await page.waitForFunction(() => document.querySelector('#body [data-rx]') || false, { timeout: 60000 }).catch(() => {});
  if (!(await page.$('#body [data-rx]'))) { // the point panel was drawn before the receivers arrived: redraw it
    await page.click('#close');
    await page.evaluate(() => { location.hash = '#at=52.3,21.1'; dispatchEvent(new HashChangeEvent('hashchange')); });
  }
  const link = await page.waitForSelector('#body [data-rx]', { timeout: 15000 }).catch(() => null);
  check(!!link, '"From here" lists nearest web receivers');
  if (link) {
    await link.evaluate((e) => e.click());
    check(/Listen live/i.test(await text(page)), 'a receiver panel opens with its links');
    await shot(page, 'receiver');
  }
  noErrors(page);
  await page.done();
});

test('map layers, filters and toggles', async (b) => {
  const page = await L.open(b);
  await sleep(2000);
  for (const [key, credit, tiles] of [['viirs', /NASA GIBS/, /gibs\.earthdata\.nasa\.gov/], ['ne', /Natural Earth/, /NaturalEarthII/], ['s2', /Sentinel-2/, /tiles\.maps\.eox\.at/]]) {
    const before = page.errs.length, from = page.responses.length;
    await page.evaluate(() => { document.getElementById('mapbox').open = true; });
    await page.select('#base', key);
    await page.waitForFunction((re) => new RegExp(re).test(document.getElementById('basecredit').textContent), { timeout: 30000 }, credit.source);
    await sleep(5000);
    const n = await page.evaluate(() => __viewer.imageryLayers.length);
    // Tiles already fetched at start-up (s2) come from the cache, so count the whole page for those.
    const got = page.responses.slice(key === 's2' ? 0 : from).filter((r) => tiles.test(r.url));
    const ok = got.filter((r) => r.status < 400).length;
    check(n === (key === "viirs" ? 2 : 1) && ok > 0 && page.errs.length === before, `map "${key}": right number of layers, tiles loaded, no errors`, `${ok}/${got.length} tile responses ok`);
    await shot(page, 'map-' + key);
  }
  await page.click('#shade'); await page.click('#shade');
  await page.click('#modes [data-key=network]');
  for (const id of ['offline', 'cover']) { await page.click('#' + id); await sleep(1500); await page.click('#' + id); await sleep(300); }
  await page.click('#cover'); await sleep(2000);
  await page.click('#modes [data-key=explore]');
  const mode = await page.evaluate(() => document.querySelector('#mode option:nth-child(2)').value);
  const before = await text(page, '#counts');
  await page.select('#mode', mode);
  check((await text(page, '#counts')) !== before, 'the mode filter changes the shown count', `${mode}: ${(await text(page, '#counts')).split(' satellites')[0]}`);
  const f0 = await frames(page); await sleep(2000);
  check(await frames(page) > f0, 'still rendering with all layers');
  noErrors(page);
  await page.done();
});

(async () => {
  const only = process.argv[2];
  const b = await L.launch();
  try {
    for (const [name, fn] of tests) {
      if (only && !name.includes(only)) continue;
      console.log('# ' + name);
      try { await fn(b); } catch (e) { check(false, name + ' threw', e.message.slice(0, 300)); }
    }
  } finally { await b.close(); }
  L.finish();
})();
