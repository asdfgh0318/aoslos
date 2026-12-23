/* Measurements, not a test (run.sh skips "_" files): time of the 2-hour pass computation and frame rate.
   Run: NODE_PATH=<dir with puppeteer-core> node tests/page/_measure.js [gpu|swiftshader]
   "gpu" asks headless Chromium for the real GPU through EGL; the renderer in use is printed. */
const L = require('./_lib');
const { sleep } = L;
const GL = process.argv[2] === 'swiftshader' ? L.SWIFTSHADER : ['--use-angle=gl-egl', '--enable-gpu', '--ignore-gpu-blocklist'];
const med = (a) => [...a].sort((x, y) => x - y)[Math.floor(a.length / 2)];

async function fps(page, seconds = 10) { // frames Cesium rendered, and the longest gaps between them
  return page.evaluate((s) => new Promise((done) => {
    const gaps = []; let last = performance.now();
    const off = __viewer.scene.postRender.addEventListener(() => { const t = performance.now(); gaps.push(t - last); last = t; });
    setTimeout(() => { off(); gaps.sort((a, b) => a - b); const at = (q) => Math.round(gaps[Math.floor((gaps.length - 1) * q)] || 0);
      done({ fps: +(gaps.length / s).toFixed(1), median_ms: at(0.5), p95_ms: at(0.95), max_ms: at(1) }); }, s * 1000);
  }), seconds);
}

(async () => {
  const os = require('os');
  console.log('cpu', os.cpus()[0].model, '·', os.cpus().length, 'threads · load average', os.loadavg().map((x) => x.toFixed(1)).join(' '));
  const b = await L.launch(GL);
  const page = await L.open(b, { modules: true });
  await L.waitReceivers(page);
  await sleep(10000);
  console.log('renderer', await page.evaluate(() => { const gl = __viewer.scene.context._gl; const x = gl.getExtension('WEBGL_debug_renderer_info'); return x ? gl.getParameter(x.UNMASKED_RENDERER_WEBGL) : '?'; }));
  const client = await page.createCDPSession();

  for (const rate of [1, 4]) {
    await client.send('Emulation.setCPUThrottlingRate', { rate });
    const r = await page.evaluate(() => {
      const time = (fn, n = 5) => { const t = []; let out; for (let i = 0; i < n; i++) { const a = performance.now(); out = fn(); t.push(performance.now() - a); } return { t, out }; };
      const place = { lat: 52.23, lng: 21.01, alt: 0, horizon: 10, ant: [{ f0: 0, f1: 1e12 }] };
      const station = aoslos.api.stations.find((g) => g.status === 'Online' && g.ant.length);
      const a = time(() => passes(place)), c = time(() => passes(station)), u = time(() => updateSatellites(), 9);
      select('sat', aoslos.api.sats.find((s) => s.norad === 25544), false);
      const s = time(() => refreshSelection(), 9);
      select(null, null);
      return { place: a.t, placeN: a.out.length, station: c.t, stationN: c.out.length, tick: u.t, sel: s.t };
    });
    console.log(`\nCPU throttling x${rate}`);
    console.log(`  passes(), clicked point (any frequency): median ${med(r.place).toFixed(0)} ms, max ${Math.max(...r.place).toFixed(0)} ms, ${r.placeN} passes`);
    console.log(`  passes(), one station (its antennas):    median ${med(r.station).toFixed(0)} ms, ${r.stationN} passes`);
    console.log(`  1 s tick: updateSatellites() median ${med(r.tick).toFixed(1)} ms; with a satellite selected, refreshSelection() +${med(r.sel).toFixed(1)} ms`);
    // Click to filled table, including the panel and the 30 ms delay in showPasses().
    const click = await page.evaluate(() => new Promise((done) => {
      select(null, null);
      const t0 = performance.now();
      new MutationObserver((m, o) => { const e = document.getElementById('passes'); if (e && !/Computing/.test(e.textContent)) { o.disconnect(); done(performance.now() - t0); } })
        .observe(document.getElementById('body'), { childList: true, subtree: true, characterData: true });
      select('place', placeAt(52.23, 21.01), false);
    }));
    console.log(`  selecting a point -> passes table on screen: ${click.toFixed(0)} ms`);
    await page.evaluate(() => select(null, null));
  }
  await client.send('Emulation.setCPUThrottlingRate', { rate: 1 });

  console.log('\nframes (10 s each, 1400x850)');
  console.log('  as loaded:', JSON.stringify(await fps(page)));
  const on = await page.evaluate(() => { const names = []; for (const l of document.querySelectorAll('#top label.chk')) { const i = l.querySelector('input'); if (!i.checked) i.click(); names.push(l.textContent.trim()); } return names; });
  await sleep(20000);
  console.log('  layers on:', on.join(' | '));
  console.log('  all layers:', JSON.stringify(await fps(page)));
  await page.screenshot({ path: L.path.join(L.SHOTS, 'page-all-layers.png') });
  await page.evaluate(() => select('place', placeAt(52.23, 21.01), false));
  await sleep(3000);
  console.log('  all layers, "From here" open:', JSON.stringify(await fps(page)));
  console.log('load average at end', os.loadavg().map((x) => x.toFixed(1)).join(' '));
  if (page.errs.length) console.log('errors seen:', JSON.stringify(page.errs.slice(0, 5)));
  await b.close();
})().catch((e) => { console.log('FAIL', e.message); process.exit(1); });
