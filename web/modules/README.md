# Page modules

One file per module: `web/modules/<name>.js`, loaded by `app.js` if it exists. Names are fixed in the
`MODULES` list in `app.js`: interpreters, comms, gapmap, telemetry, images, nav, mesh, shadow.

```js
aoslos.register({
  id: 'example',
  init(api) {
    api.addToggle('My layer', false, (on) => { /* show or hide */ });
    api.addButton('My feed', () => api.showPanel('<h2>My feed</h2>…'));
    api.onPanel('sat', (sat) => `<h3>My section</h3><div class="sub">${api.esc(sat.name)}</div>`);
    api.toast('Something happened', { onClick: () => api.select('sat', api.sats[0], true) });
  },
});
```

`api` gives: `C` (Cesium), `viewer`, `scene`, `sats`, `stations`, `receivers`, `recent`, `selected`,
`select(kind, item, fly)`, `showPanel(html)`, `addToggle`, `addButton`, `onPanel(kind, fn)`, `toast`,
`overhead(station)`, `passes(station)`, `stationsSeeing(sat)`, `nearest(list, lat, lng)`, `ecfOf`, `esc`, `mhz`.
`passes` blocks the page for up to a second or two on a point with a wide antenna range; call it sparingly.
Object shapes are those of `web/data/snapshot.json` (see `ingest/snapshot.py`).

A module's controls appear only in its mode: `MODULE_MODE` in `app.js` says which. The modes are in `MODES` there, each with the
question it answers. A new module either belongs to one of those questions or needs a new one; there are no loose toggles.

Rules: a module reads only files under `web/data/` or our own server; the browser never calls SatNOGS.
Escape everything that comes from data with `api.esc`. Do not edit `app.js` or `index.html`.
