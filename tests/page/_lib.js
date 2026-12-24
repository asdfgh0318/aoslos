/* Shared helpers for the page tests. Files starting with "_" are not run by tests/run.sh. */
const p = require('puppeteer-core');
const fs = require('fs');
const path = require('path');

const BASE = process.env.AOSLOS_URL || 'http://127.0.0.1:8765/';
const SHOTS = path.join(process.env.HOME, 'aoslos-shots');
const DATA = path.join(__dirname, '..', '..', 'web', 'data');
const CHROMIUM = process.env.CHROMIUM || '/snap/bin/chromium';
const SWIFTSHADER = ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const readJson = (name) => { try { return JSON.parse(fs.readFileSync(path.join(DATA, name), 'utf8')); } catch { return null; } };

const launch = (gl = SWIFTSHADER) => p.launch({ executablePath: CHROMIUM, headless: 'new', protocolTimeout: 300000,
  args: ['--no-sandbox', ...gl, '--window-size=1400,850'] });

/* A loaded page. modules:false answers 404 for web/modules/*, so that only app.js is under test.
   page.errs collects page errors, console errors and Cesium render errors; page.requests every URL. */
async function open(browser, { hash = '#mode=explore', modules = false, without = null } = {}) {
  const context = await browser.createBrowserContext();
  const page = await context.newPage();
  await page.setViewport({ width: 1400, height: 850 });
  page.errs = []; page.requests = []; page.responses = [];
  page.on('pageerror', (e) => page.errs.push('pageerror: ' + e.message.slice(0, 200)));
  page.on('console', (m) => {
    // A missing optional file is logged by the browser itself; it is not a page error.
    if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) page.errs.push('console: ' + m.text().slice(0, 200));
  });
  page.on('request', (r) => page.requests.push(r.url()));
  page.on('response', (r) => page.responses.push({ url: r.url(), status: r.status() }));
  if (!modules || without) { // without: a pattern of files this site does not have
    await page.setRequestInterception(true);
    page.on('request', (r) => ((!modules && /\/modules\/[\w-]+\.js(\?|$)/.test(r.url())) || (without && without.test(r.url())) ? r.respond({ status: 404, body: '' }) : r.continue()));
  }
  await page.goto(BASE + hash, { waitUntil: 'domcontentloaded', timeout: 90000 });
  await page.waitForFunction(() => /satellites shown/.test(document.getElementById('counts').textContent), { timeout: 90000 });
  await page.evaluate(() => {
    window.__frames = 0;
    __viewer.scene.postRender.addEventListener(() => { window.__frames++; });
    __viewer.scene.renderError.addEventListener((s, e) => console.error('renderError ' + e));
  });
  page.done = () => context.close();
  return page;
}

/* The receivers list arrives after the snapshot; resolves false if there is none on this machine. */
async function waitReceivers(page) {
  if (!readJson('receivers.json')) return false;
  await page.waitForFunction(() => /public web receivers/.test(document.getElementById('counts').textContent), { timeout: 60000 });
  return true;
}

const text = (page, sel = '#body') => page.evaluate((s) => { document.querySelectorAll('#body details').forEach((d) => { d.open = true; }); return document.querySelector(s).innerText; }, sel); // folded sections count too
const frames = (page) => page.evaluate(() => window.__frames);
const camera = (page) => page.evaluate(() => {
  const c = __viewer.camera, q = c.positionCartographic;
  return { height: q ? q.height : NaN, finite: [c.position, c.direction, c.up].every((v) => [v.x, v.y, v.z].every(Number.isFinite)) };
});

let failed = 0, passed = 0;
function check(ok, what, extra) {
  if (ok) { passed++; console.log('ok   ' + what + (extra !== undefined ? '  [' + extra + ']' : '')); }
  else { failed++; console.log('FAIL ' + what + (extra !== undefined ? '  [' + String(JSON.stringify(extra)).slice(0, 400) + ']' : '')); }
}
function finish() { console.log(`${passed} passed, ${failed} failed`); process.exitCode = failed ? 1 : 0; }

module.exports = { BASE, SHOTS, SWIFTSHADER, sleep, readJson, launch, open, waitReceivers, text, frames, camera, check, finish, path };
