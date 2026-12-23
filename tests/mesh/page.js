// NODE_PATH=<dir with puppeteer-core> node tests/mesh/page.js   (server on :8765 serving web/)
const p = require('puppeteer-core');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const b = await p.launch({ executablePath: '/snap/bin/chromium', headless: 'new', protocolTimeout: 300000,
    args: ['--no-sandbox', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--window-size=1400,850'] });
  const pg = await b.newPage(); await pg.setViewport({ width: 1400, height: 850 });
  // Test nodes exist only inside this test: the page itself ships without any.
  const NODES = [{ id: 't1', name: 'TEST NODE', role: 'gateway', lat: 52.23, lng: 21.01, error_m: 1460 }];
  let served = null;
  await pg.setRequestInterception(true);
  pg.on('request', (r) => (/data\/mesh\.json/.test(r.url()) ? r.respond(served ? { contentType: 'application/json', body: JSON.stringify({ nodes: served }) } : { status: 404, body: '' }) : r.continue()));
  const errs = [], hosts = new Set(); let fails = 0;
  pg.on('pageerror', (e) => errs.push(e.message.slice(0, 200)));
  pg.on('request', (r) => { const u = new URL(r.url()); if (/meshtastic|meshmap|satnogs/.test(u.host)) hosts.add(u.host); });
  const check = (name, ok) => { console.log((ok ? 'ok   ' : 'FAIL ') + name); if (!ok) fails++; };
  const panel = () => pg.evaluate(() => document.getElementById('body').innerText);
  const shot = (n) => pg.screenshot({ path: `${process.env.HOME}/aoslos-shots/${n}.png` });
  const load = async () => {
  await pg.goto('http://127.0.0.1:8765/', { waitUntil: 'domcontentloaded', timeout: 90000 });
  await pg.waitForFunction('[...document.querySelectorAll("#modules label")].some((l) => l.textContent.includes("Meshtastic nodes"))', { timeout: 90000 });
  };
  await load();
  const toggle = () => pg.evaluate(() => [...document.querySelectorAll('#modules label')].find((l) => l.textContent.includes('Meshtastic nodes')).querySelector('input').click());
  await pg.evaluate(() => aoslos.api.viewer.camera.setView({ destination: aoslos.api.C.Cartesian3.fromDegrees(19, 51, 2500000) }));
  await toggle(); await sleep(6000);
  let t = await panel();
  check('without a node file the panel says there are none', t.includes('No nodes to show yet'));
  check('overview explains what the mesh cannot carry', t.includes('233 bytes') && t.includes('audio, pictures'));
  await shot('mesh-overview');
  served = NODES; await load(); await toggle(); await sleep(4000);
  const at = await pg.evaluate((n) => {
    const { C, scene } = aoslos.api;
    aoslos.api.viewer.camera.setView({ destination: C.Cartesian3.fromDegrees(n.lng, n.lat, 400000) });
    scene.render();
    const w = (C.SceneTransforms.worldToWindowCoordinates || C.SceneTransforms.wgs84ToWindowCoordinates)(scene, C.Cartesian3.fromDegrees(n.lng, n.lat, 100));
    const r = scene.canvas.getBoundingClientRect();
    return { x: r.left + w.x, y: r.top + w.y, name: n.name };
  }, NODES[0]);
  await sleep(4000);
  await pg.mouse.click(at.x, at.y); await sleep(3000);
  t = await panel();
  check(`clicking a node opens its panel (${at.name})`, t.includes(at.name) && /nearest ground stations/i.test(t));
  await shot('mesh-node');
  await toggle(); await sleep(2000);
  check('switching off closes the panel', await pg.evaluate(() => document.getElementById('info').style.display === 'none'));
  check('no page errors ' + JSON.stringify(errs), !errs.length);
  check('no request to meshtastic, meshmap or satnogs ' + JSON.stringify([...hosts]), !hosts.size);
  await b.close(); process.exit(fails ? 1 : 0);
})().catch((e) => { console.log('FAIL', e.message); process.exit(1); });
