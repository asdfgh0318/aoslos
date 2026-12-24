/* The six modes: each says what it is for, shows only its own controls and only its own things on the globe. */
const L = require('./_lib');
const { sleep, check } = L;
const state = (page) => page.evaluate(() => {
  const shown = (list) => list.filter((x) => x.point && x.point.show).length;
  return { mode: aoslos.mode, title: document.getElementById('modetitle').textContent, todo: document.getElementById('modedo').textContent,
    current: [...document.querySelectorAll('#modes [aria-current=true]')].map((b) => b.textContent), hash: location.hash,
    controls: [...document.querySelectorAll('#modecard [data-modes]')].filter((e) => e.offsetParent).map((e) => e.dataset.modes),
    on: [...document.querySelectorAll('#modules input:checked')].map((i) => i.closest('label').textContent.trim()),
    sats: shown(aoslos.sats), stations: shown(aoslos.stations), info: getComputedStyle(document.getElementById('info')).display !== 'none', hint: !document.getElementById('hint').hidden };
});
(async () => {
  const b = await L.launch();
  try {
    let page = await L.open(b, { hash: '', modules: true });
    await page.waitForFunction(() => aoslos.comms && aoslos.comms.state.loaded && document.getElementById('comms-feed'), { timeout: 60000 });
    let s = await state(page);
    check(s.mode === 'listen' && s.info && s.current.join() === 'Listen', 'a first visit starts in Listen with the messages open');
    check(s.sats > 0 && s.sats < 80 && s.stations > 0 && s.stations < 120, 'Listen shows only what was heard', `${s.sats} satellites, ${s.stations} stations`);
    check(await page.evaluate(() => { const n = [...document.querySelectorAll('.tag3d')]; return n.length > 3 && n.every((x) => x.textContent.length > 1); }), 'satellites carry their names as page text (canvas text is noise in Brave)');
    await page.type('#q', 'Warsaw'); await sleep(800); await page.keyboard.press('Enter'); await sleep(2500);
    check(await page.evaluate(() => aoslos.mode === 'sky' && document.querySelector('#body h2').textContent === 'Warsaw' && document.querySelectorAll('#tonight [data-sat]').length > 2), 'searching a city answers what can be heard there tonight');
    await page.evaluate(() => history.back()); await sleep(2500);
    check((await state(page)).mode === 'listen' && await page.evaluate(() => !!document.getElementById('comms-feed')), 'the Back button returns to the messages');
    const titles = new Set([s.title]);
    for (const [key, sats, stations] of [['sky', true, true], ['explore', true, true], ['earth', false, false], ['track', false, false], ['network', false, true]]) {
      await page.click(`#modes [data-key=${key}]`); await sleep(3500);
      s = await state(page); titles.add(s.title);
      check(s.mode === key && s.current.length === 1 && s.todo.length > 10 && s.hash === '#mode=' + key, `${key}: named, one current button, says what to do, has its own link`);
      check(s.controls.every((c) => c.split(' ').includes(key)), `${key}: only its own controls`, s.controls.length);
      check((s.sats > 0) === sats && (s.stations > 0) === stations, `${key}: only its own things on the globe`, `${s.sats} satellites, ${s.stations} stations`);
      check(s.hint === (key === 'sky'), `${key}: ${key === 'sky' ? 'a hint on the globe' : 'no hint'}`);
      if (key === 'track') check(s.on.length === 3 && !s.info, 'Traffic: its three layers are on, no wall of text');
      if (key === 'network') check(s.on.length === 0, 'Network: the layers of other modes are off', s.on.join());
    }
    check(titles.size === 6, 'six different questions');
    await page.click('#modes [data-key=network]'); await page.click('#offline');
    await page.click('#modes [data-key=listen]'); await sleep(500);
    await page.click('#modes [data-key=network]'); await sleep(500);
    check((await state(page)).on.join() === 'Offline stations too', 'a mode remembers its layers');
    await page.click('#modes [data-key=explore]'); await sleep(500);
    await page.mouse.click(700, 500); await sleep(500);
    check((await page.evaluate(() => !aoslos.api.selected || aoslos.api.selected.kind !== 'place')), 'a click on the ground does nothing outside My sky and Network');
    check(!page.errs.filter((e) => !/WebSocket/.test(e)).length, 'no page errors', page.errs.filter((e) => !/WebSocket/.test(e)));
    await page.done();
    for (const [hash, mode] of [['#sat=25544', 'explore'], ['#station=6', 'network'], ['#at=52.2,21.0', 'sky'], ['#mode=earth', 'earth']]) {
      page = await L.open(b, { hash, modules: true }); await sleep(2500);
      s = await state(page);
      check(s.mode === mode && s.info, `link ${hash} opens in ${mode}`, s.mode);
      await page.done();
    }
    // the public site has no receiver list
    page = await L.open(b, { hash: '', modules: true, without: /receivers\.json/ });
    await page.waitForFunction(() => document.getElementById('comms-feed'), { timeout: 60000 }).catch(() => {});
    await page.click('#modes [data-key=network]'); await sleep(1500);
    s = await state(page);
    check(s.stations > 0 && !page.errs.filter((e) => !/WebSocket/.test(e)).length, 'works without the receiver list', page.errs);
    await page.done();
  } finally { await b.close(); }
  L.finish();
})().catch((e) => { console.log('FAIL', e.message); process.exit(1); });
