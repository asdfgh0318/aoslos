/* Communications: feed of interpreted signals heard through satellites.
   Reads web/data/comms.json (written by comms/pipeline.py), else web/data/comms.sample.json (real recordings from
   the archive, without what people said),
   polls it every 30 s and also listens on ws://<host>/events when our own server offers it.
   Shows toasts for new events, a line station -> satellite for a few seconds, a pinned section for
   possible calls for help, panel sections per satellite and station, and a "listen live" helper.
   Format: docs/comms-format.md. Everything shown is a machine interpretation and may be wrong. */
aoslos.register({
  id: 'comms',
  init(api) {
    const { esc } = api;
    const POLL_MS = 30000, LINE_MS = 8000, MAX_EVENTS = 500, FEED_MAX = 200, TEXT_MAX = 500, TOASTS_AT_ONCE = 5, HELP_FRESH_H = 6, LIVE_AGE_MS = 60000, KEEP_MS = 7 * 86400e3;
    const KINDS = ['voice', 'morse', 'packet', 'data', 'carrier'];
    const ICON = { voice: '((·))', morse: '-.-', packet: '[#]', data: '0101', carrier: '~~~' };
    const KIND_LABEL = { voice: 'Voice', morse: 'Morse', packet: 'Packet', data: 'Data', carrier: 'Carrier' };
    const VOICE_MODES = new Set(['FM', 'FMN', 'NFM', 'AM', 'USB', 'LSB', 'SSB']);
    const RED = '#f87171', AMBER = '#fbbf24';
    // Amateur-satellite downlink bands that public VHF/UHF web receivers can cover (Hz): 10 m, 6 m, 2 m, 70 cm.
    const HAM_BANDS = [[28e6, 29.7e6], [50e6, 54e6], [144e6, 148e6], [420e6, 450e6]];
    const state = { events: [], seen: new Set(), source: '', generated: '', loaded: false, filter: 'main', hasFile: false, hasLive: false, ws: 'none', wsTries: 0, polls: 0 };

    const el = (id) => document.getElementById(id);
    const satOf = (e) => api.sats.find((s) => s.id === e.sat) || (e.norad ? api.sats.find((s) => s.norad === e.norad) : undefined);
    const stOf = (e) => api.stations.find((g) => String(g.id) === String(e.station));
    /* Only links we expect: a SatNOGS observation page, or a path on our own server. */
    const safeSource = (u) => (typeof u === 'string' && (/^https:\/\/network\.satnogs\.org\/observations\/\d+\/?$/.test(u) || /^\/[\w\-./]*$/.test(u)) ? u : '');
    const safeHttp = (u) => (typeof u === 'string' && /^https?:\/\//i.test(u) ? u : '');
    const fmtTime = (t) => (t ? String(t).replace('T', ' ').replace('Z', '').slice(0, 16) + ' UTC' : '');
    const ago = (t) => {
      const m = Math.round((Date.now() - Date.parse(t)) / 60000);
      if (!isFinite(m)) return '';
      if (m < 1) return 'just now';
      if (m < 90) return m + ' min ago';
      if (m < 2880) return Math.round(m / 60) + ' h ago';
      return Math.round(m / 1440) + ' d ago';
    };
    const num = (x, d = 0) => (typeof x === 'number' && isFinite(x) ? x.toFixed(d) : '');
    const kindLabel = (k) => KIND_LABEL[k] || k;
    /* Live events may come without a satellite or station (the feeder did not say): never print "null". */
    const satName = (e, s) => e.sat_name || (s && s.name) || (e.norad != null ? 'NORAD ' + e.norad : 'unknown satellite');
    const stationName = (e, g) => e.station_name || (g && g.name) || (e.station != null ? 'station ' + e.station : 'unknown receiver');

    /* ---------- data ---------- */
    function sane(e) {
      const t = e && typeof e === 'object' ? Date.parse(e.time) : NaN;
      if (!isFinite(t) || t > Date.now() + 600e3 || t < Date.now() - KEEP_MS || e.id == null || !KINDS.includes(e.kind)) return null;
      return { ...e, time: new Date(t).toISOString(), text: typeof e.text === 'string' ? e.text : '', help: e.help === true,
        conf: typeof e.conf === 'number' && e.conf >= 0 && e.conf <= 1 ? e.conf : null };
    }
    function sortEvents() {
      state.events.sort((a, b) => Date.parse(b.time) - Date.parse(a.time));
      state.events = state.events.filter((e) => Date.now() - Date.parse(e.time) <= KEEP_MS); // the promise on the page
      let n = 0; // possible calls for help are never pushed out by newer events
      state.events = state.events.filter((e) => n++ < MAX_EVENTS || e.help);
    }
    /* Merge a list of events; returns the ones not seen before. An event with a known id replaces the old one.
       whole = the list is the complete file: events that came from the file and are no longer in it are withdrawn. */
    function merge(list, whole = false) {
      const fresh = [], at = new Map(state.events.map((e, i) => [String(e.id), i])), now = new Set();
      for (const raw of list) {
        const e = sane(raw);
        if (!e) continue;
        const id = String(e.id);
        e.fromFile = whole;
        now.add(id);
        if (at.has(id)) state.events[at.get(id)] = e;
        else { at.set(id, state.events.length); state.events.push(e); }
        if (!state.seen.has(id)) { state.seen.add(id); fresh.push(e); }
      }
      if (whole) state.events = state.events.filter((e) => !e.fromFile || now.has(String(e.id)));
      sortEvents(); markHelp();
      return fresh;
    }
    async function fetchJson(url) {
      const r = await fetch(url, { cache: 'no-store' });
      if (!r.ok) throw new Error(url + ' ' + r.status);
      const d = await r.json();
      if (!d || !Array.isArray(d.events)) throw new Error(url + ': unexpected content');
      return d;
    }
    function dropAll() { state.events = []; state.seen = new Set(); state.hasLive = false; clearHelpMarkers(); }
    /* Returns { fresh, reset }: reset is true when the source changed (sample -> real), which is not news. */
    async function load() {
      let d, source = 'comms.json';
      try { d = await fetchJson('data/comms.json'); } catch (err) {
        // The full feed must never be replaced by the archive extract because a file was briefly missing or half-written.
        if (state.source && !isSample()) throw err;
        d = await fetchJson('data/comms.sample.json'); source = 'comms.sample.json';
        if (state.source && !isSample()) throw err; // a live event arrived meanwhile
      }
      const reset = state.source !== source && state.source !== 'live';
      if (reset) dropAll();
      state.source = source; state.generated = typeof d.generated === 'string' ? d.generated : '';
      state.hasFile = true;
      return { fresh: merge(d.events, true), reset };
    }
    async function poll() {
      let r;
      try { r = await load(); } catch { return []; }
      state.polls++;
      if (!state.loaded || r.reset) {
        const arrived = !state.loaded;
        state.loaded = true;
        if (arrived && location.hash.startsWith('#msg=') && el('comms-feed')) setTimeout(showFeed);
        // On the first load only a recent possible call for help pops up; old events are history, not news.
        r.fresh.filter((e) => e.help && Date.now() - Date.parse(e.time) < HELP_FRESH_H * 3600e3).forEach((e) => { toastFor(e); drawLine(e); });
        refresh();
        return [];
      }
      announce(r.fresh);
      return r.fresh;
    }
    const isSample = () => state.source === 'comms.sample.json';

    /* ---------- on the globe ---------- */
    /* Our own layer: app.js empties viewer.entities on every selection, which would wipe the marks. */
    const layer = new api.C.CustomDataSource('comms');
    api.viewer.dataSources.add(layer);
    const lines = [];
    function positionAt(s, time) {
      const d = new Date(time);
      let p = null;
      try { p = s.rec && api.ecfOf(s, d, satellite.gstime(d)); } catch { /* orbit data not usable for that time */ }
      return p ? new api.C.Cartesian3(p.x * 1000, p.y * 1000, p.z * 1000) : null;
    }
    function drawLine(e) {
      const s = satOf(e), g = stOf(e);
      if (!s || !g || !s.point || !s.ecf || !g.point) return null;
      const C = api.C;
      // An event minutes or hours old was heard where the satellite was then, not where it is now.
      const past = Date.now() - Date.parse(e.time) > LIVE_AGE_MS ? positionAt(s, e.time) : null;
      if (!past && Date.now() - Date.parse(e.time) > LIVE_AGE_MS) return null;
      const ent = layer.entities.add({
        polyline: {
          positions: new C.CallbackProperty(() => [g.point.position, past || s.point.position], false),
          width: e.help ? 4 : 3, arcType: C.ArcType.NONE,
          material: new C.PolylineGlowMaterialProperty({ glowPower: 0.25, color: C.Color.fromCssColorString(e.help ? RED : AMBER) }),
        },
        ...(past ? {
          position: past,
          point: { pixelSize: 8, color: C.Color.fromCssColorString(e.help ? RED : AMBER) },
        } : {}),
      });
      if (past) ent.tag = api.addTag(`${s.name} at ${fmtTime(e.time)}`, () => past, { color: e.help ? RED : AMBER });
      lines.push(ent);
      setTimeout(() => { drop(ent); const i = lines.indexOf(ent); if (i >= 0) lines.splice(i, 1); }, LINE_MS);
      return ent;
    }
    /* Possible calls for help stay marked at the receiving station. */
    function drop(ent) { if (ent.tag) ent.tag.remove(); layer.entities.remove(ent); }
    const helpMarkers = new Map();
    function clearHelpMarkers() { for (const ent of helpMarkers.values()) drop(ent); helpMarkers.clear(); }
    function markHelp() {
      const C = api.C, wanted = new Set(state.events.filter((e) => e.help).map((e) => (stOf(e) || {}).id));
      for (const [id, ent] of helpMarkers) if (!wanted.has(id)) { drop(ent); helpMarkers.delete(id); }
      for (const e of state.events) {
        if (!e.help) continue;
        const g = stOf(e);
        if (!g || helpMarkers.has(g.id)) continue;
        const spot = C.Cartesian3.fromDegrees(g.lng, g.lat, (g.alt || 0) + 100);
        const mark = layer.entities.add({
          position: C.Cartesian3.fromDegrees(g.lng, g.lat, (g.alt || 0) + 100),
          point: { pixelSize: 18, color: C.Color.fromCssColorString(RED).withAlpha(0.35), outlineColor: C.Color.fromCssColorString(RED), outlineWidth: 3 },
        });
        mark.tag = api.addTag('possible call for help (receiving station)', () => spot, { color: RED, max: 2.5e7 });
        helpMarkers.set(g.id, mark);
      }
    }

    /* ---------- toasts ---------- */
    const short = (t, n) => (t.length > n ? t.slice(0, n) + '…' : t);
    const noText = (e) => (e.withheld ? 'Something people said was heard; it is not published here' : kindLabel(e.kind) + (e.frames ? `, ${num(e.frames)} unreadable frames` : ' activity, no text'));
    function toastFor(e) {
      const body = esc(e.text ? short(e.text, 100) : noText(e));
      const head = e.help ? `<b style="color:${RED}">Possible call for help</b> · ` : '';
      const conf = typeof e.conf === 'number' && e.text ? ` · confidence ${Math.round(e.conf * 100)}%` : '';
      return api.toast(`<div style="overflow-wrap:anywhere">${head}<code>${esc(ICON[e.kind])}</code> <b>${esc(satName(e, satOf(e)))}</b> via ${esc(stationName(e, stOf(e)))}${e.live ? ` <b style="color:${RED}">LIVE</b>` : ''}
        <br><small>${body}<br>machine interpretation, may be wrong${conf}${e.help ? '. Aoslos is not an emergency service: click for what to do.' : ''}</small></div>`, {
        cls: e.help ? 'alert' : '', ms: e.help ? 0 : 12000,
        onClick: () => { if (e.help) showFeed(); else { const s = satOf(e); if (s) api.select('sat', s, true); } drawLine(e); },
      });
    }
    function announce(fresh) {
      if (!fresh.length) return;
      // Calls for help first, then the newest.
      const order = [...fresh].sort((a, b) => (b.help ? 1 : 0) - (a.help ? 1 : 0) || Date.parse(b.time) - Date.parse(a.time));
      order.slice(0, TOASTS_AT_ONCE).forEach((e) => { toastFor(e); drawLine(e); });
      if (order.length > TOASTS_AT_ONCE) api.toast(`${order.length - TOASTS_AT_ONCE} more new events in Communications`, { onClick: showFeed });
      refresh();
    }
    /* For the console and tests. Accepts one event, a list, or {events:[…]}. */
    function ingest(d) {
      const list = Array.isArray(d) ? d : d && Array.isArray(d.events) ? d.events : [d];
      const fresh = merge(list);
      announce(fresh);
      return fresh;
    }

    /* ---------- feed panel ---------- */
    const helpNotice = `<div class="sub" style="margin:6px 0"><b>Aoslos is not an emergency service</b> and cannot send help.
      This is a machine reading of a noisy recording; it is often wrong, a test or a joke. If you believe someone may really be in danger,
      call your local emergency number (112 in Europe, 911 in North America) or, for something at sea, the coast guard, and tell them
      the satellite, the time (UTC) and the words heard; the source link lets them listen. Do not transmit a reply unless you hold a licence
      and it is appropriate. The red mark on the globe is the receiving station, not the caller, who can be thousands of km away.
      Aoslos never forwards anything to authorities by itself and shows nothing from 406 MHz distress beacons.</div>`;
    function eventHtml(e) {
      const s = satOf(e), g = stOf(e);
      const src = safeSource(e.source);
      const sName = satName(e, s), gName = stationName(e, g);
      const satHtml = s ? `<span class="link" data-sat="${esc(s.id)}">${esc(sName)}</span>` : esc(sName);
      const stHtml = g ? `<span class="link" data-st="${esc(g.id)}">${esc(gName)}</span>` : esc(gName);
      const conf = typeof e.conf === 'number' && e.text ? `${e.uncertain ? 'uncertain, ' : ''}confidence ${Math.round(e.conf * 100)}%` : '';
      const calls = Array.isArray(e.callsigns) && e.callsigns.length ? `<br><small>callsigns heard: ${e.callsigns.map((c) => `<b>${esc(c)}</b>`).join(', ')}</small>` : '';
      const terms = e.help && Array.isArray(e.help_terms) && e.help_terms.length ? `<br><small style="color:${RED}">matched: ${e.help_terms.map((t) => esc(t)).join(', ')}</small>` : '';
      const text = e.text ? `<div style="margin:2px 0">“${esc(short(e.text, TEXT_MAX))}”${e.lang && e.lang !== 'en' && e.lang !== 'und' ? ` <small>(${esc(e.lang)})</small>` : ''}</div>`
        : `<div class="sub">${esc(noText(e))}</div>`;
      const facts = [conf, num(e.snr_db, 1) ? 'SNR ' + num(e.snr_db, 1) + ' dB' : '', num(e.duration_s) ? num(e.duration_s) + ' s' : ''].filter(Boolean).join(' · ');
      const border = e.help ? `border-left:3px solid ${RED};padding-left:6px;` : 'border-left:3px solid transparent;padding-left:6px;';
      return `<div class="comms-ev" data-evid="${esc(e.id)}" style="margin:8px 0;overflow-wrap:anywhere;${border}">
        <div><code title="${esc(kindLabel(e.kind))}">${esc(ICON[e.kind])}</code> <b>${esc(kindLabel(e.kind))}</b>${e.live ? ` <b style="color:${RED}">LIVE</b>` : ''} <small>${esc(fmtTime(e.time))} (${esc(ago(e.time))})</small></div>
        <div>${satHtml} via ${stHtml} <small>${esc(e.mode || '')} ${e.freq ? esc(api.mhz(e.freq)) : ''}</small></div>
        ${text}<small>${esc(facts)}</small>${calls}${terms}
        <div><small><span class="link" data-cline="${esc(e.id)}">show on globe</span>${src ? ` · <a href="${esc(src)}" target="_blank" rel="noopener noreferrer">source observation (audio, waterfall)</a>` : ''} · <i>machine interpretation, may be wrong</i></small></div></div>`;
    }
    function feedHtml() {
      const helps = state.events.filter((e) => e.help);
      const shown = state.events.filter((e) => state.filter === 'all' || (state.filter === 'main' ? e.help || (e.kind !== 'carrier' && (e.kind !== 'data' || e.text) && !(e.kind === 'morse' && (e.uncertain || !e.text))) : e.kind === state.filter));
      const chips = [['main', 'Best'], ['voice', 'People talking'], ['morse', 'Morse'], ['packet', 'Text packets'], ['all', 'Everything']]
        .map(([k, t]) => `<button type="button" data-filter="${k}" aria-pressed="${k === state.filter}">${t}</button>`).join('');
      const live = state.ws === 'open' ? ' · live connection open' : '';
      const readable = (g) => (g.events.some((e) => e.kind === 'voice' && (e.text || e.withheld)) ? 0 : 1);
      const passes = byPass(shown.slice(0, FEED_MAX)), people = passes.filter((g) => isPeople(g) && g.events.some((e) => e.text || e.withheld)).sort((a, b) => readable(a) - readable(b) || b.last - a.last), rest = passes.filter((g) => !isPeople(g));
      const list = (l) => l.map(passHtml).join('');
      return `<div id="comms-feed"><h2>What are satellites saying?</h2>
        <div class="sub">Read by machine from noisy radio: <b>may be wrong</b>. A “?” marks what is uncertain.<br>Yours, and you want it gone? <a href="privacy.html" target="_blank" rel="noopener">Privacy and removal</a>
          <details style="margin-top:4px"><summary style="cursor:pointer">About these messages</summary>
          From ${isSample() ? 'archived recordings, without what people said' : [state.hasFile && state.source !== 'live' ? 'recordings read by Aoslos' : '', state.hasLive ? 'the Aoslos live server' : ''].filter(Boolean).join(' and ')}${state.generated ? ', generated ' + esc(fmtTime(state.generated)) : ''}${live}.
          Amateur-service and openly published signals only; callsigns are shown as heard, never looked up. This page shows them for 7 days.</details></div>
        ${helps.length ? `<div id="comms-help" style="border:1px solid ${RED};background:rgba(248,113,113,.10);border-radius:8px;padding:8px;margin:8px 0">
          <h3 style="color:${RED};margin:0 0 4px">Possible call for help (${helps.length})</h3>${helpNotice}${helps.map(eventHtml).join('')}</div>` : ''}
        <div class="chips" id="comms-filter">${chips}</div>
        ${!state.loaded && !passes.length ? '<p class="sub">Loading messages…</p>' : !passes.length ? '<p class="sub">Nothing of this kind in the last 7 days.</p>' : state.filter !== 'main' ? list(passes)
          : `${people.length ? `<h3>People talking</h3><div class="sub">“73” means best regards, “CQ” calls anyone who listens. Spelled words such as “Papa Bravo” are letters of callsigns.</div>${list(people)}` : ''}
             ${rest.length ? `<h3>Satellites on their own</h3>${list(rest)}` : ''}`}
        ${shown.length > FEED_MAX ? `<div class="sub">Showing the newest ${FEED_MAX}.</div>` : ''}</div>`;
    }
    /* People: speech, and packets or Morse that go through a repeater rather than from the satellite itself. */
    const isPeople = (g) => { const e = g.events[0]; return e.kind === 'voice' || (e.kind === 'packet' && g.events.some((x) => (x.callsigns || []).length > 1 || / via |: message to |cq/i.test(x.text)) && !/^(YB0X|RS43S)/.test(e.text)); };
    /* Events of one kind from one satellite during one pass are one conversation. When several stations heard it, the one that
       got the most text is shown and the others are named. */
    function byPass(list) {
      const byStation = new Map(), order = [];
      for (const e of list) {
        const t = Date.parse(e.time), key = [e.source || 'live', e.station ?? e.station_name, e.sat || e.sat_name, e.kind].join('|');
        let g = byStation.get(key);
        if (!g || g.first - t > 20 * 60000) { g = { events: [], first: t, last: t, sat: e.sat || e.sat_name, kind: e.kind, also: [] }; byStation.set(key, g); order.push(g); }
        g.events.push(e); g.first = t;
      }
      const amount = (g) => (g.events.some((e) => e.live) ? 1e9 : 0) + g.events.reduce( // what is live is never hidden behind a recording
        (n, e) => n + (e.text ? e.text.length * (e.conf ?? 0.9) : 0), 0);
      const out = [];
      for (const g of order) {
        const same = out.find((o) => o.sat && o.sat === g.sat && o.kind === g.kind && g.first < o.last + 6e5 && o.first < g.last + 6e5);
        if (!same) { out.push(g); continue; }
        if (amount(g) > amount(same)) { g.also = [...same.also, same]; same.also = []; out[out.indexOf(same)] = g; } else same.also.push(g);
      }
      return out;
    }
    const clock = (t) => String(t).slice(11, 19);
    function passHtml(g) {
      const e = g.events[0], s = satOf(e), st = stOf(e), src = safeSource(e.source);
      const first = [...g.events].reverse().find((x) => x.text) || e, at = Number.isFinite(first.offset_s) ? `${Math.floor(first.offset_s / 60)}:${String(Math.floor(first.offset_s % 60)).padStart(2, '0')}` : '';
      const said = [...g.events].reverse(); // oldest first, as it was said
      const quiet = said.filter((x) => !x.text), calls = [...new Set(said.flatMap((x) => (Array.isArray(x.callsigns) ? x.callsigns : [])))];
      const name = satName(e, s), by = stationName(e, st);
      return `<div class="comms-pass" data-pass="${esc(first.id)}" style="margin:12px 0;padding-top:10px;border-top:1px solid var(--line);overflow-wrap:anywhere">
        <div><b style="font-size:14.5px">${s ? `<span class="link" data-sat="${esc(s.id)}">${esc(name)}</span>` : esc(name)}</b>
          <span class="tag" style="margin-left:4px"><code>${esc(ICON[e.kind])}</code> ${esc(kindLabel(e.kind))}</span>${e.live ? `<b style="color:${RED}">LIVE</b>` : ''} <small>${esc(ago(e.time))}</small></div>
        <div class="sub" style="margin:2px 0 4px">heard by ${st ? `<span class="link" data-st="${esc(st.id)}">${esc(by)}</span>` : esc(by)} · ${esc(fmtTime(said[0].time))} · ${esc(e.mode || '')} ${e.freq ? esc(api.mhz(e.freq)) : ''}</div>
        ${e.kind === 'voice' && said.some((x) => x.text) ? `<div class="sub" style="margin:2px 0 4px;color:${AMBER}">Machine guess at speech. Words and names may be invented.</div>` : ''}
        ${said.map((x) => (x.text ? `<div class="comms-ev" data-evid="${esc(x.id)}" title="${x.conf == null ? '' : 'confidence ' + Math.round(x.conf * 100) + '%'}" style="margin:3px 0;">
          <small style="color:var(--dim)">${esc(clock(x.time))}</small> <span style="${x.uncertain ? 'color:#b9c4d1' : ''}">${x.uncertain ? '<b title="uncertain">?</b> ' : ''}${x.kind === 'voice' ? esc(short(x.text, TEXT_MAX)) : `“${esc(short(x.text, TEXT_MAX))}”`}</span></div>` : `<span class="comms-ev" data-evid="${esc(x.id)}" hidden></span>`)).join('')}
        ${quiet.length ? `<div class="sub" style="margin:3px 0">${quiet.some((x) => x.withheld) ? 'People talked here; what they said is not published on this copy.' : `${said.length > quiet.length ? 'and ' : ''}${quiet.length} more ${quiet.length === 1 ? 'signal' : 'signals'} without readable text`}</div>` : ''}
        ${calls.length ? `<small>callsigns heard: ${calls.map((c) => `<b>${esc(c)}</b>`).join(', ')}</small><br>` : ''}
        ${g.also.length ? `<div class="sub" style="margin:4px 0">Also heard by ${g.also.slice(0, 6).map((o) => { const x = o.events[0], h = stOf(x), l = safeSource(x.source); return `${h ? `<span class="link" data-st="${esc(h.id)}">${esc(stationName(x, h))}</span>` : esc(stationName(x, h))}${l ? ` (<a href="${esc(l)}" target="_blank" rel="noopener noreferrer">recording</a>)` : ''}`; }).join(', ')}${g.also.length > 6 ? ` and ${g.also.length - 6} more` : ''}</div>` : ''}
        <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:6px">${src ? `<a class="btn" href="${esc(src)}" target="_blank" rel="noopener noreferrer">Open the recording${at ? ` (starts at ${at})` : ''}</a>` : ''}
          <span class="btn link" data-cline="${esc(e.id)}">Show on globe</span> <span class="btn link" data-share="${esc(first.id)}">Copy link</span></div></div>`;
    }
    function bindFeed() {
      const f = el('comms-filter');
      if (f) f.onclick = (ev) => { const b = ev.target.closest('[data-filter]'); if (b) { state.filter = b.dataset.filter; refresh(); } };
    }
    function showFeed() {
      const want = (location.hash.match(/^#msg=([\w-]+)$/) || [])[1];
      api.showPanel(feedHtml()); bindFeed();
      if (want && state.loaded) goTo(want);
    }
    /* A shared link to one message. */
    function goTo(id) {
      const find = () => { const x = [...document.querySelectorAll('.comms-pass [data-evid]')].find((n) => n.dataset.evid === id); return x && x.closest('.comms-pass'); };
      if (!find()) { state.filter = 'all'; if (el('body')) { el('body').innerHTML = feedHtml(); bindFeed(); } }
      const card = find();
      if (!card) { api.toast('That message is gone: messages stay here for 7 days.'); return; }
      card.scrollIntoView({ block: 'start' });
      card.style.background = 'rgba(94,200,255,.12)';
    }
    function refresh() {
      if (api.redraw) api.redraw();
      if (btn) {
        const n = state.events.filter((e) => e.help).length;
        btn.textContent = 'Show messages' + (n ? ` (${n} possible call${n === 1 ? '' : 's'} for help)` : '');
        btn.style.color = n ? RED : '';
      }
      const body = el('body');
      if (el('comms-feed') && body) { const y = body.scrollTop; body.innerHTML = feedHtml(); bindFeed(); body.scrollTop = y; }
    }
    const btn = api.addButton('Show messages', showFeed);
    btn.id = 'comms-btn';
    btn.style.whiteSpace = 'normal'; // the call-for-help count makes it longer than the box

    /* "show on globe" in the feed and in the panels: draw the line, keep the panel. */
    const bodyEl = el('body');
    if (bodyEl) bodyEl.addEventListener('click', (ev) => {
      const sh = ev.target.closest('[data-share]');
      if (sh) {
        const url = location.origin + location.pathname + '#msg=' + sh.dataset.share;
        const done = () => { sh.textContent = 'Copied'; setTimeout(() => { sh.textContent = 'Copy link'; }, 2000); };
        if (navigator.share && matchMedia('(pointer:coarse)').matches) navigator.share({ url }).catch(() => {});
        else if (navigator.clipboard) navigator.clipboard.writeText(url).then(done, () => api.toast(esc(url))); else api.toast(esc(url), { ms: 0 });
        return;
      }
      const t = ev.target.closest('[data-cline]');
      if (!t) return;
      const e = state.events.find((x) => String(x.id) === t.dataset.cline);
      if (!e) return;
      const ent = drawLine(e);
      const g = stOf(e);
      if (g && g.point) {
        const c = api.C.Cartographic.fromCartesian(g.point.position);
        api.viewer.camera.flyTo({ destination: api.C.Cartesian3.fromRadians(c.longitude, c.latitude, 1.2e7), duration: 1.2 });
      }
      if (!ent) api.toast('Cannot draw this one: the satellite or the station is not on the globe.', { ms: 5000 });
    });

    /* ---------- panels ---------- */
    function heardHtml(list, title) {
      list = list.filter((e) => e.text || e.withheld || e.kind === 'voice').sort((a, b) => !!b.text - !!a.text || Date.parse(b.time) - Date.parse(a.time));
      if (!list.length) return '';
      return `<h3>${title}</h3><div class="sub">${list.length} event${list.length === 1 ? '' : 's'} in the communications data. Machine interpretation, may be wrong.</div>` +
        list.slice(0, 8).map(eventHtml).join('') +
        (list.length > 8 ? `<div class="sub">… ${list.length - 8} more under Listen.</div>` : '');
    }
    /* Geodetic sub-satellite point from the live position on the globe. */
    function subpoint(s) {
      if (!s.ecf || !s.point || !s.point.position) return null;
      const c = api.C.Cartographic.fromCartesian(s.point.position);
      if (!c) return null;
      return { lat: c.latitude * 180 / Math.PI, lng: c.longitude * 180 / Math.PI, alt: c.height / 1000 };
    }
    function voiceTx(s) {
      // Amateur bands only (scope: amateur service), e.g. not the Soyuz or space-suit channels of the ISS.
      return (s.tx || []).filter((t) => t.active && t.dl && HAM_BANDS.some(([a, b]) => t.dl >= a && t.dl <= b) && VOICE_MODES.has(String(t.mode || '').toUpperCase()));
    }
    function listenInner(s) {
      const voice = voiceTx(s);
      const sp = subpoint(s);
      if (!sp) return '<div class="sub">No live position for this satellite, so no nearby receivers can be listed.</div>';
      const recv = (api.receivers || []).filter((r) => !r.hf && r.rx.some((x) => x.vu));
      if (!recv.length) return '<div class="sub">The list of public web receivers is not loaded (web/data/receivers.json).</div>';
      const near = api.nearest(recv, sp.lat, sp.lng, 5);
      const footprintKm = 6371 * Math.acos(6371 / (6371 + Math.max(sp.alt, 1)));
      const freqs = [...new Map(voice.map((t) => [t.dl, t])).values()].slice(0, 4);
      // Doppler shift for a low orbit is up to about 2.5e-5 of the frequency (7.5 km/s), e.g. ±3.6 kHz at 145.8 MHz.
      const freqHtml = freqs.map((t) => `<b>${esc(api.mhz(t.dl))}</b> ${esc(t.mode)} <small>(${esc(t.d || '')}, Doppler up to ±${(t.dl * 2.5e-5 / 1000).toFixed(1)} kHz)</small>`).join('<br>');
      const inside = near.filter((o) => o.km <= footprintKm).length;
      return `<div class="sub">Voice downlink:</div><div>${freqHtml}</div>
        <div class="sub">Now over ${num(sp.lat, 1)}°, ${num(sp.lng, 1)}° at ${num(sp.alt)} km: above the horizon within about ${Math.round(footprintKm).toLocaleString()} km of that point.
          ${inside ? `${inside} of the receivers below ${inside === 1 ? 'has' : 'have'} it above the horizon now (whether one covers this frequency is not known).` : 'None of the nearest public receivers is under it right now; check again during a pass over one.'}</div>
        <table>${near.map((o) => {
          const r = o.g.rx.find((x) => x.vu) || o.g.rx[0];
          const url = safeHttp(r.url);
          const ok = o.km <= footprintKm;
          return `<tr><td><span class="link" data-rx="${esc(o.g.id)}">${esc(o.g.name)}</span><br><small>${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">open ${esc(r.type)} receiver</a>` : esc(r.type)}</small></td>
            <td>${Math.round(o.km).toLocaleString()} km<br><small style="color:${ok ? '#4ade80' : ''}">${ok ? 'satellite above its horizon' : 'too far right now'}</small></td></tr>`;
        }).join('')}</table>
        <div class="sub">Link only: it opens the owner's own page; tune it yourself to the frequency above and follow the Doppler shift. Respect the owner's rules. Receive only.</div>`;
    }
    function listenHtml(s) {
      if (!voiceTx(s).length) return '';
      return `<details><summary>Listen live: frequencies and web receivers nearby</summary><div id="comms-listen" data-csat="${esc(s.id)}">${listenInner(s)}</div></details>`;
    }
    // Keep the helper current while the satellite moves.
    setInterval(() => {
      const box = el('comms-listen'), sel = api.selected;
      if (!box || !sel || sel.kind !== 'sat' || String(sel.item.id) !== box.dataset.csat) return;
      box.innerHTML = listenInner(sel.item);
    }, 20000);

    api.onPanel('sat', (s) => heardHtml(state.events.filter((e) => e.sat === s.id || (s.norad && e.norad === s.norad)), 'Heard through this satellite') + listenHtml(s));
    api.onPanel('station', (g) => heardHtml(state.events.filter((e) => String(e.station) === String(g.id)), 'Heard by this station'));

    /* Live events replace the archive extract. The server replays recent events
       on connect ("replayed": true); those are history, so only a recent call for help among them pops up. */
    function fromSocket(d) {
      if (d && d.withdrawn === true) { state.events = state.events.filter((e) => String(e.id) !== String(d.id)); markHelp(); refresh(); return; }
      const list = (Array.isArray(d) ? d : d && Array.isArray(d.events) ? d.events : [d]).filter(sane);
      if (!list.length) return;
      if (isSample()) { dropAll(); state.source = 'live'; state.generated = ''; state.hasFile = false; }
      state.hasLive = true;
      const fresh = merge(list);
      announce(fresh.filter((e) => !e.replayed || (e.help && Date.now() - Date.parse(e.time) < HELP_FRESH_H * 3600e3)));
      refresh();
    }

    /* ---------- optional WebSocket at our own server ---------- */
    /* Same host as the page. When the live server runs beside a static one (server/app.py on 8766),
       ?events=8766 picks that port on the same host name; only a port number is accepted, never a host. */
    function eventsHost() {
      const port = new URLSearchParams(location.search).get('events');
      return /^\d{2,5}$/.test(port || '') ? location.hostname + ':' + port : location.host;
    }
    function connectWs() {
      if (!('WebSocket' in window) || !/^https?:$/.test(location.protocol)) return;
      let ws, opened = false;
      try { ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + eventsHost() + '/events'); } catch { state.ws = 'unavailable'; return; }
      state.ws = 'connecting';
      ws.onopen = () => { opened = true; state.ws = 'open'; state.wsTries = 0; refresh(); };
      ws.onmessage = (m) => { try { fromSocket(JSON.parse(m.data)); } catch { /* ignore a bad message */ } };
      ws.onclose = () => {
        // Never opened: the page is served by a static server without /events. Stay on polling, do not retry.
        if (!opened) { state.ws = 'unavailable'; return; }
        state.ws = 'closed'; state.wsTries++; refresh();
        if (state.wsTries <= 8) setTimeout(connectWs, Math.min(60000, 3000 * 2 ** state.wsTries));
      };
    }

    window.aoslos.comms = { state, poll, ingest, showFeed, drawLine, feedHtml, listenInner, get lines() { return lines; }, get helpMarkers() { return helpMarkers; }, layer };
    poll().then(() => { setInterval(poll, POLL_MS); connectWs(); });
  },
});
