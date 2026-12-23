/* Aoslos module: Meshtastic nodes, and what the mesh can carry for the ground segment.

   Reads data/mesh.json: nodes whose owners asked to be shown, written by ingest/mesh.py. Without that
   file the map stays empty. It never contacts a Meshtastic broker or node map. */
(() => {
  const COLOR = { gateway: '#facc15', router: '#a3e635', client: '#d6a46c' };
  let api = null, data = null, loading = null, points = null, on = false;

  const finite = (v) => typeof v === 'number' && Number.isFinite(v);
  const nodes = () => ((data && data.nodes) || []).filter((n) => n && finite(n.lat) && finite(n.lng));

  function load() {
    if (data) return Promise.resolve(data);
    if (loading) return loading;
    loading = fetch('data/mesh.json', { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).catch(() => null).then((d) => {
      data = d && Array.isArray(d.nodes) ? d : { nodes: [] };
      loading = null;
      return data;
    });
    return loading;
  }

  function draw() {
    const { C, scene } = api;
    // translucent pass, like the app's own points: keeps mouse-wheel zoom working over a point
    if (!points) points = scene.primitives.add(new C.PointPrimitiveCollection({ blendOption: C.BlendOption.TRANSLUCENT }));
    points.removeAll();
    points.show = on;
    if (!on) return;
    for (const n of nodes()) {
      points.add({ position: C.Cartesian3.fromDegrees(n.lng, n.lat, 100), pixelSize: n.role === 'gateway' ? 9 : 6,
        color: C.Color.fromCssColorString(COLOR[n.role] || COLOR.client), outlineColor: C.Color.BLACK, outlineWidth: 1,
        id: { mesh: n.id } }); // no .kind, so app.js does not treat it as its own object
    }
  }

  const banner = () => (nodes().length
    ? '<div class="sub">Only nodes whose owners asked to be shown.</div>'
    : '<p><b>No nodes to show yet.</b> Aoslos shows only nodes whose owners ask for it. It does not collect positions from the public Meshtastic broker or from node maps.</p>');

  function carryHtml() {
    return `<h3>What the mesh can carry for a ground station</h3>
      <table>
        <tr><th>Yes</th><td>a decoded callsign or Morse line, one telemetry line, "heard ISS at 14:02", a pass alert, a station heartbeat</td></tr>
        <tr><th>Shortened</th><td>a speech transcript or a long text frame: one packet holds at most 233 bytes, and Aoslos cuts alerts to 200</td></tr>
        <tr><th>No</th><td>audio, pictures, waterfalls, raw signal. A 1 MB weather image would be about 5,000 packets on a shared, slow channel.</td></tr>
      </table>
      <div class="sub">The mesh is backhaul, not a receiver: an 868 or 915 MHz Meshtastic radio does not hear satellites on 400–436 MHz, and satellite LoRa uses other settings.
        In the EU bands airtime is limited to 10%.</div>
      <div class="sub">Other people on the same channel can read what is sent, and a sender's node number can be forged. Use a private channel; nothing here is proof or an emergency service.</div>
      <div class="sub">Meshtastic® is a registered trademark of Meshtastic LLC. Aoslos is not affiliated with or endorsed by the <a href="https://meshtastic.org/" target="_blank" rel="noopener noreferrer">Meshtastic project</a>.</div>`;
  }

  function overviewHtml() {
    const e = api.esc, all = nodes();
    const count = (r) => all.filter((n) => n.role === r).length;
    return `<div data-mesh><h2>Meshtastic nodes</h2>${banner()}
      ${all.length ? `<div>${Object.keys(COLOR).map((r) => `<span class="dot" style="background:${COLOR[r]}"></span>${e(count(r))} ${e(r)}`).join(' · ')}</div>
      <div class="sub">Positions are deliberately coarse (up to a few kilometres off). A gateway is a node with internet access.</div>` : ''}
      ${carryHtml()}</div>`;
  }

  function nodeHtml(n) {
    const e = api.esc;
    const near = api.nearest(api.stations.filter((g) => g.status !== 'Offline'), n.lat, n.lng, 3);
    return `<div data-mesh style="overflow-wrap:anywhere"><h2>${e(n.name || n.id)}</h2>${banner()}
      <div class="sub"><span class="dot" style="background:${COLOR[n.role] || COLOR.client}"></span>Meshtastic ${e(n.role)}</div>
      <table><tr><th>Position</th><td>${e(n.lat.toFixed(2))}°, ${e(n.lng.toFixed(2))}° (within about ${e(finite(n.error_m) ? (n.error_m / 1000).toFixed(1) : '?')} km)</td></tr></table>
      <h3>Nearest ground stations that are not offline</h3>
      <table>${near.map((o) => `<tr><td><span class="link" data-st="${e(o.g.id)}">${e(o.g.name)}</span></td><td>${e(Math.round(o.km))} km</td></tr>`).join('')}</table>
      <div class="sub">Distance only: it does not mean the node and the station are connected.</div>
      ${carryHtml()}</div>`;
  }

  function toggle(v) {
    on = v;
    load().then(() => {
      draw();
      if (on) api.showPanel(overviewHtml());
      else if (document.querySelector('#body > [data-mesh]')) document.getElementById('close').click();
    });
  }

  aoslos.register({
    id: 'mesh',
    init(a) {
      api = a;
      api.addToggle('Meshtastic nodes', false, toggle);
      // app.js handles the same click first (as a click on the ground); this runs after it.
      new api.C.ScreenSpaceEventHandler(api.scene.canvas).setInputAction((ev) => {
        const hit = api.scene.pick(ev.position);
        const n = hit && hit.id && hit.id.mesh && nodes().find((x) => x.id === hit.id.mesh);
        if (n) api.showPanel(nodeHtml(n));
      }, api.C.ScreenSpaceEventType.LEFT_CLICK);
    },
  });
})();
