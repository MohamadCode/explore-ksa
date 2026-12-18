/*
 * Maps. With an internet connection: an interactive street map (Leaflet + OpenStreetMap/CARTO tiles —
 * pan, zoom, street names, like Google Maps) with our places, areas and routes on top, plus a button
 * that opens the same view in Google Maps. Offline (or if the tiles can't load) it falls back to the
 * small vector map drawn from our own data (Jeddah's OSM coastline, the Gulf coast from Natural Earth).
 */
(function (root) {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  const el = (tag, attrs, parent) => { const n = document.createElementNS(NS, tag); for (const k in attrs) n.setAttribute(k, attrs[k]); if (parent) parent.appendChild(n); return n; };
  const boxes = new Set();
  const observers = new WeakMap();
  const tiles = { ok: false, errors: 0, offline: !root.maplibregl || root.EJ_MAP_MODE === "svg" };
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const isDark = () => { const t = document.documentElement.dataset.theme; return t === "dark" || (t !== "light" && root.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches); };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function render(box, opts) {
    box._opts = opts;
    boxes.add(box);
    draw(box);
    if (!observers.has(box) && root.ResizeObserver) {
      let raf = 0, lastW = box.clientWidth, lastH = box.clientHeight;
      const ro = new ResizeObserver(() => {
        cancelAnimationFrame(raf);
        raf = requestAnimationFrame(() => {
          const w = box.clientWidth, h = box.clientHeight;
          if (w === lastW && h === lastH) return;
          const wasHidden = !lastW || !lastH; lastW = w; lastH = h;
          if (box._lf) { box._lf.resize(); if (wasHidden && box._bounds) fitTo(box._lf, box._bounds); } else draw(box);
        });
      });
      ro.observe(box); observers.set(box, ro);
    }
  }
  const draw = (box) => (tiles.offline ? drawSvg(box) : drawLeaflet(box));

  // ------------------------------------------------------------------ interactive street map (MapLibre GL)
  // Vector map from OpenFreeMap (OpenStreetMap data via OpenMapTiles, no API key) drawn with MapLibre GL JS.
  // Light and dark are real map styles painted with the site's own land and water colours, street and
  // district labels follow the interface language (name:ar / name:en in the tiles), a 3D button tilts the
  // map and raises the buildings, and a route can be played stop by stop. Without WebGL, or if the map
  // server can't be reached, the small vector map below is drawn instead.
  const STYLE_LIGHT = "https://tiles.openfreemap.org/styles/liberty";
  const STYLE_DARK = "https://tiles.openfreemap.org/styles/dark";
  const RTL_PLUGIN = location.protocol === "file:" ? "https://unpkg.com/@mapbox/mapbox-gl-rtl-text@0.2.3/mapbox-gl-rtl-text.min.js" : "/static/vendor/maplibre/rtl-text.js";
  const lang = () => (document.documentElement.lang === "en" ? "en" : "ar");
  const UI = {
    ar: { d3: "عرض ثلاثي الأبعاد", d2: "عرض مسطح", day: "▶ شغّل اليوم", route: "▶ شغّل المسار", stop: "■ إيقاف" },
    en: { d3: "3D view", d2: "Flat view", day: "▶ Play the day", route: "▶ Play the route", stop: "■ Stop" },
  };
  const t = (k) => UI[lang()][k];
  let rtlReady = false;
  function rtlPlugin() {
    if (rtlReady) return;
    rtlReady = true;  // Arabic shaping (joined letters, right to left) for map labels
    try { const r = maplibregl.setRTLTextPlugin(RTL_PLUGIN, false); if (r && r.catch) r.catch(() => {}); } catch (e) { /* already set */ }
  }
  function webgl() {
    try { const c = document.createElement("canvas"); return !!(c.getContext("webgl2") || c.getContext("webgl")); } catch (e) { return false; }
  }
  if (!tiles.offline && !webgl()) tiles.offline = true;

  function goOffline() {
    if (tiles.offline) return;
    tiles.offline = true;
    boxes.forEach((b) => { if (b._lf) { stopTour(b); b._lf.remove(); b._lf = null; } b.classList.remove("lf", "gl"); drawSvg(b); });
  }

  function fitTo(m, b, animate) {
    if (!m.getContainer().clientWidth) return;
    m.resize();
    m.fitBounds(b, { padding: 28, maxZoom: 16, animate: !!animate, duration: 900, pitch: m._3d ? 55 : 0, bearing: m._3d ? -15 : 0 });
  }

  // Labels in the visitor's language. Saudi streets carry their Arabic name in "name", so Arabic falls back
  // to it; English tries name:en first. Land and water take the site's map colours (--land, --water).
  function localize(m) {
    const field = lang() === "en"
      ? ["coalesce", ["get", "name:en"], ["get", "name_en"], ["get", "name:latin"], ["get", "name"]]
      : ["coalesce", ["get", "name:ar"], ["get", "name"]];
    const land = css("--land"), water = css("--water");
    m.getStyle().layers.forEach((l) => {
      if (l.type === "symbol" && l.layout && l.layout["text-field"] && !/shield|ref|housenumber|oneway/.test(l.id)) m.setLayoutProperty(l.id, "text-field", field);
      if (l.type === "background" && land) m.setPaintProperty(l.id, "background-color", land);
      else if (l["source-layer"] === "water" && l.type === "fill" && water) m.setPaintProperty(l.id, "fill-color", water);
      else if (l["source-layer"] === "waterway" && l.type === "line" && water) m.setPaintProperty(l.id, "line-color", water);
    });
    // The dark style has flat buildings only: add raised ones for the 3D view.
    if (!m.getStyle().layers.some((l) => l.type === "fill-extrusion")) {
      const src = Object.keys(m.getStyle().sources).find((k) => m.getStyle().sources[k].type === "vector");
      if (src) m.addLayer({ id: "ej-buildings", type: "fill-extrusion", source: src, "source-layer": "building", minzoom: 14,
        paint: { "fill-extrusion-color": "#2a2724", "fill-extrusion-height": ["get", "render_height"], "fill-extrusion-base": ["get", "render_min_height"], "fill-extrusion-opacity": 0.85 } });
    }
  }

  function overlays(box) {
    const m = box._lf, opts = box._opts || {};
    const col = { attr: css("--sea"), hotel: css("--roshan"), pt: css("--ink-2"), sel: css("--bad") || "#c0392b" };
    (m._markers || []).forEach((x) => x.remove());
    m._markers = []; m._stops = [];
    ["ej-route", "ej-walk", "ej-pts"].forEach((id) => { if (m.getLayer(id)) m.removeLayer(id); });
    ["ej-route", "ej-pts"].forEach((id) => { if (m.getSource(id)) m.removeSource(id); });
    const add = (lat, lng, node) => { const mk = new maplibregl.Marker({ element: node }).setLngLat([lng, lat]).addTo(m); m._markers.push(mk); return mk; };

    (opts.areas || []).slice().sort((a, b) => a.order - b.order).forEach((a, i) => {
      const d = document.createElement("div"); d.className = "lf-area gl";
      d.innerHTML = `<span class="d"></span><span class="t"><b>${i + 1}</b> ${esc(a.name)}</span>`;
      if (opts.onArea) d.addEventListener("click", () => opts.onArea(a.id));
      add(a.lat, a.lng, d);
    });
    const route = opts.route || [];
    const legs = [];
    for (let i = 1; i < route.length; i++) legs.push({ type: "Feature", properties: { walk: !!route[i].walk }, geometry: { type: "LineString", coordinates: [[route[i - 1].lng, route[i - 1].lat], [route[i].lng, route[i].lat]] } });
    m.addSource("ej-route", { type: "geojson", data: { type: "FeatureCollection", features: legs } });
    m.addLayer({ id: "ej-route", type: "line", source: "ej-route", filter: ["!", ["get", "walk"]], layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": col.attr, "line-width": 4, "line-opacity": 0.9 } });
    m.addLayer({ id: "ej-walk", type: "line", source: "ej-route", filter: ["get", "walk"], layout: { "line-cap": "round" }, paint: { "line-color": col.attr, "line-width": 4, "line-dasharray": [0.5, 2] } });
    const pts = (opts.points || []).map((p) => ({ type: "Feature", properties: { id: p.id, label: p.label || "", r: (p.r || 4) + (p.id === opts.selected ? 2 : 1),
      fill: p.id === opts.selected ? col.sel : p.cls === "pt-attr" ? col.attr : p.cls === "pt-hotel" ? col.hotel : col.pt }, geometry: { type: "Point", coordinates: [p.lng, p.lat] } }));
    m.addSource("ej-pts", { type: "geojson", data: { type: "FeatureCollection", features: pts } });
    m.addLayer({ id: "ej-pts", type: "circle", source: "ej-pts", paint: { "circle-radius": ["get", "r"], "circle-color": ["get", "fill"], "circle-stroke-color": "#fff", "circle-stroke-width": 1.5 } });
    route.forEach((s) => {
      if (s.skipMarker) return;
      const d = document.createElement("div"); d.className = `lf-stop gl${s.hotel ? " hotel" : ""}`;
      d.textContent = s.hotel ? (opts.hotelGlyph || "H") : String(s.n);
      const mk = add(s.lat, s.lng, d);
      if (s.label) mk.setPopup(new maplibregl.Popup({ offset: 14, closeButton: false, className: "ej-pop" }).setText(s.label));
      m._stops.push({ s, mk });
    });
    tourButton(box);
  }

  // Hover labels and clicks for the small place dots (same behaviour as the old tooltips).
  function pointEvents(box) {
    const m = box._lf, pop = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 8, className: "ej-pop" });
    m.on("mouseenter", "ej-pts", (e) => { m.getCanvas().style.cursor = "pointer"; const f = e.features[0];
      if (f.properties.label) pop.setLngLat(f.geometry.coordinates).setText(f.properties.label).addTo(m); });
    m.on("mouseleave", "ej-pts", () => { m.getCanvas().style.cursor = ""; pop.remove(); });
    m.on("click", "ej-pts", (e) => { const o = box._opts || {}; if (o.onSelect) o.onSelect(e.features[0].properties.id); });
  }

  // ---- 3D button
  function set3d(box, on) {
    const m = box._lf; m._3d = on;
    box.classList.toggle("is-3d", on);
    if (on) { m.dragRotate.enable(); m.touchZoomRotate.enableRotation(); } else { m.dragRotate.disable(); m.touchZoomRotate.disableRotation(); }
    // Tilt over the same view (buildings rise from zoom 14; zoom in or play the day to see them up close).
    if (box._bounds) m.fitBounds(box._bounds, { padding: 28, maxZoom: 16, pitch: on ? 55 : 0, bearing: on ? -15 : 0, duration: 1000 });
    else m.easeTo({ pitch: on ? 55 : 0, bearing: on ? -15 : 0, duration: 1000 });
    if (m._btn3d) { m._btn3d.textContent = on ? "2D" : "3D"; m._btn3d.title = on ? t("d2") : t("d3"); m._btn3d.setAttribute("aria-pressed", String(on)); }
  }

  // ---- play the route: fly from stop to stop, then back to the whole day
  function tourButton(box) {
    const m = box._lf, opts = box._opts || {};
    const stops = (m._stops || []);
    if (!m._tourBtn) return;
    m._tourBtn.hidden = !(opts.tour && stops.length >= 2);
    if (!box._touring) m._tourBtn.textContent = t(opts.tour === "day" ? "day" : "route");
  }
  function stopTour(box) {
    if (!box._touring) return;
    box._touring = false; clearTimeout(box._tourT);
    const m = box._lf; if (!m) return;
    (m._stops || []).forEach((x) => { x.mk.getElement().classList.remove("on"); if (x.mk.getPopup().isOpen && x.mk.getPopup().isOpen()) x.mk.togglePopup(); });
    m.stop(); tourButton(box);
  }
  function playTour(box) {
    const m = box._lf; if (!m) return;
    if (box._touring) { stopTour(box); if (box._bounds) fitTo(m, box._bounds, true); return; }
    const stops = (m._stops || []).filter((x) => x.s.lat && x.s.lng);
    if (stops.length < 2) return;
    box._touring = true; m._tourBtn.textContent = t("stop");
    const bearing = (a, b) => { const y = Math.sin((b.lng - a.lng) * Math.PI / 180) * Math.cos(b.lat * Math.PI / 180);
      const x = Math.cos(a.lat * Math.PI / 180) * Math.sin(b.lat * Math.PI / 180) - Math.sin(a.lat * Math.PI / 180) * Math.cos(b.lat * Math.PI / 180) * Math.cos((b.lng - a.lng) * Math.PI / 180);
      return Math.atan2(y, x) * 180 / Math.PI; };
    let i = 0;
    const step = () => {
      if (!box._touring) return;
      stops.forEach((x) => { x.mk.getElement().classList.remove("on"); const p = x.mk.getPopup(); if (p && p.isOpen()) x.mk.togglePopup(); });
      if (i >= stops.length) {
        box._touring = false; tourButton(box);
        m.easeTo({ pitch: m._3d ? 55 : 0, bearing: m._3d ? -15 : 0, duration: 800 });
        if (box._bounds) box._tourT = setTimeout(() => fitTo(m, box._bounds, true), 820);
        return;
      }
      const cur = stops[i].s, nxt = stops[i + 1] ? stops[i + 1].s : null, prev = stops[i - 1] ? stops[i - 1].s : null;
      const brg = nxt ? bearing(cur, nxt) : prev ? bearing(prev, cur) : 0;
      m.flyTo({ center: [cur.lng, cur.lat], zoom: 16, pitch: 60, bearing: brg, duration: i === 0 ? 1800 : 2600, essential: true });
      m.once("moveend", () => {
        if (!box._touring) return;
        stops[i].mk.getElement().classList.add("on");
        if (stops[i].mk.getPopup()) stops[i].mk.togglePopup();
        i += 1; box._tourT = setTimeout(step, 1600);
      });
    };
    step();
  }

  function drawLeaflet(box) {
    const opts = box._opts || {};
    rtlPlugin();
    const style = isDark() ? STYLE_DARK : STYLE_LIGHT;
    let m = box._lf;
    stopTour(box);
    if (!m) {
      box.innerHTML = ""; box.classList.add("lf", "gl"); box.setAttribute("dir", "ltr");
      m = new maplibregl.Map({ container: box, style, attributionControl: { compact: false }, scrollZoom: false, dragRotate: false, pitchWithRotate: true, maxPitch: 70, fadeDuration: 150 });
      m.touchZoomRotate.disableRotation();
      box._lf = m; m._style = style; m._3d = false;
      m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-left");
      const ctl = (build, pos) => m.addControl({ onAdd() { const w = document.createElement("div"); w.className = "maplibregl-ctrl ej-ctrl"; build(w); return w; }, onRemove() {} }, pos);
      ctl((w) => { const b = document.createElement("button"); b.type = "button"; b.className = "ej-3d"; b.textContent = "3D"; b.title = t("d3"); b.setAttribute("aria-pressed", "false");
        b.addEventListener("click", () => set3d(box, !m._3d)); m._btn3d = b; w.appendChild(b); }, "top-left");
      const a = document.createElement("a"); a.className = "lf-gmaps"; a.target = "_blank"; a.rel = "noopener";
      a.addEventListener("click", () => { const c = m.getCenter(); a.href = `https://www.google.com/maps/@${c.lat.toFixed(5)},${c.lng.toFixed(5)},${Math.round(m.getZoom() + 1)}z`; });
      m._gbtn = a;
      ctl((w) => w.appendChild(a), "top-right");
      ctl((w) => { const b = document.createElement("button"); b.type = "button"; b.className = "ej-tour"; b.hidden = true;
        b.addEventListener("click", () => playTour(box)); m._tourBtn = b; w.appendChild(b); }, "top-right");
      m.on("click", () => m.scrollZoom.enable());
      m.on("mouseout", () => m.scrollZoom.disable());
      ["dragstart", "wheel", "touchstart"].forEach((ev) => m.on(ev, (e) => { if (e.originalEvent && box._touring) stopTour(box); }));
      m.on("data", (e) => { if (e.dataType === "source" && e.isSourceLoaded && e.sourceId !== "ej-route" && e.sourceId !== "ej-pts") tiles.ok = true; });
      m.on("error", () => { tiles.errors += 1; if (!tiles.ok && tiles.errors >= 4) goOffline(); });
      // No map at all after 12 s (map server unreachable): draw our own small map instead.
      setTimeout(() => { if (!tiles.ok && box._lf === m && !m.isStyleLoaded()) goOffline(); }, 12000);
      pointEvents(box);
    } else if (m._style !== style) {
      m._style = style; m._lang = null; m.setStyle(style, { diff: false });
    }
    if (m._gbtn) { m._gbtn.textContent = opts.gmapsLabel || "Google Maps ↗"; m._gbtn.parentElement.style.display = opts.gmaps === false ? "none" : ""; }
    if (m._btn3d) m._btn3d.title = m._3d ? t("d2") : t("d3");
    const ready = () => {
      m._wait = false;
      if (m._lang !== lang() + m._style) { localize(m); m._lang = lang() + m._style; }
      overlays(box);
    };
    if (m.isStyleLoaded()) ready(); else if (!m._wait) { m._wait = true; m.once("style.load", ready); }

    const pts = opts.fit && opts.fit.length ? opts.fit : ((opts.city || {}).bbox || [[21.45, 39.08], [21.8, 39.24]]);
    let s = 90, w = 180, n = -90, e = -180;
    pts.forEach(([la, ln]) => { s = Math.min(s, la); n = Math.max(n, la); w = Math.min(w, ln); e = Math.max(e, ln); });
    const minKm = opts.minSpanKm || 1, cLat = (s + n) / 2, cLng = (w + e) / 2;
    const dLat = minKm / 111.32 / 2, dLng = dLat / Math.cos(cLat * Math.PI / 180);
    const b = [[Math.min(w, cLng - dLng), Math.min(s, cLat - dLat)], [Math.max(e, cLng + dLng), Math.max(n, cLat + dLat)]];
    box._bounds = b;
    fitTo(m, b);
  }

  // ------------------------------------------------------------------ offline vector map (fallback)
  function drawSvg(box) {
    const opts = box._opts || {};
    const city = opts.city || {};
    box.removeAttribute("dir");
    const W = box.clientWidth || 600, H = box.clientHeight || 400;
    const pts = (opts.fit && opts.fit.length ? opts.fit : (city.bbox || [[21.45, 39.08], [21.80, 39.24]]));
    const lat0 = pts.reduce((s, p) => s + p[0], 0) / pts.length;
    const kx = Math.cos(lat0 * Math.PI / 180);
    const X = (lng) => lng * kx, Y = (lat) => -lat;
    let minx = Infinity, maxx = -Infinity, miny = Infinity, maxy = -Infinity;
    pts.forEach(([la, ln]) => { minx = Math.min(minx, X(ln)); maxx = Math.max(maxx, X(ln)); miny = Math.min(miny, Y(la)); maxy = Math.max(maxy, Y(la)); });
    const minSpan = (opts.minSpanKm || 2.5) / 111.32;
    let w = Math.max(maxx - minx, minSpan), h = Math.max(maxy - miny, minSpan);
    const cx = (minx + maxx) / 2, cy = (miny + maxy) / 2;
    const pad = opts.pad ?? 0.16;
    w *= 1 + pad * 2; h *= 1 + pad * 2;
    if (w / h > W / H) h = w * H / W; else w = h * W / H;
    const vb = [cx - w / 2, cy - h / 2, w, h];
    const u = w / W;
    const rtl = document.documentElement.dir === "rtl";

    box.innerHTML = "";
    const svg = el("svg", { viewBox: vb.join(" "), preserveAspectRatio: "xMidYMid meet", "aria-hidden": "true" }, box);
    const sea = city.sea || [];
    if (sea.length) {
      const d = sea.map((ring) => "M" + ring.map(([ln, la]) => `${X(ln).toFixed(5)},${Y(la).toFixed(5)}`).join("L") + "Z").join("");
      el("path", { d, class: "sea", "fill-rule": "evenodd", "stroke-width": u * 1 }, svg);
      if (opts.seaLabel && w / kx > 0.07) {
        const east = city.sea_side === "east";
        const t = el("text", { x: east ? vb[0] + vb[2] - 14 * u : vb[0] + 14 * u, y: cy, class: "sea-lbl", "font-size": 15 * u, direction: "ltr", "text-anchor": east ? "end" : "start" }, svg);
        t.textContent = opts.seaLabel;
      }
    }
    (opts.areas || []).slice().sort((a, b) => a.order - b.order).forEach((a, i) => {
      const g = el("g", { class: "hit", "data-area": a.id }, svg);
      el("circle", { cx: X(a.lng), cy: Y(a.lat), r: 5 * u, class: "area-dot" }, g);
      const t = el("text", { x: X(a.lng) + (rtl ? -10 : 10) * u, y: Y(a.lat), "font-size": (opts.areaSize || 15) * u, "stroke-width": 4 * u, class: "area-lbl", "dominant-baseline": "central", direction: rtl ? "rtl" : "ltr", "text-anchor": "start" }, g);
      t.textContent = `${i + 1}  ${a.name}`;
      if (opts.onArea) g.addEventListener("click", () => opts.onArea(a.id));
    });
    (opts.points || []).forEach((p) => {
      const c = el("circle", { cx: X(p.lng), cy: Y(p.lat), r: (p.r || 4) * u, class: `${p.cls || "pt"}${p.id === opts.selected ? " sel" : ""}${opts.onSelect ? " hit" : ""}` }, svg);
      if (p.label) { const tt = el("title", {}, c); tt.textContent = p.label; }
      if (opts.onSelect) {
        c.addEventListener("click", () => opts.onSelect(p.id));
        c.addEventListener("mouseenter", () => tip(box, p.label));
        c.addEventListener("mouseleave", () => tip(box, null));
      }
    });
    const route = opts.route || [];
    for (let i = 1; i < route.length; i++) {
      const a = route[i - 1], b = route[i];
      el("line", { x1: X(a.lng), y1: Y(a.lat), x2: X(b.lng), y2: Y(b.lat), class: `route${b.walk ? " walk" : ""}`, "stroke-width": 3 * u }, svg);
    }
    route.forEach((s) => {
      if (s.skipMarker) return;
      const g = el("g", {}, svg);
      el("circle", { cx: X(s.lng), cy: Y(s.lat), r: 11 * u, class: `stop${s.hotel ? " stop-hotel" : ""}`, "stroke-width": 2 * u }, g);
      const t = el("text", { x: X(s.lng), y: Y(s.lat), "font-size": 11 * u, class: "stop-n" }, g);
      t.textContent = s.hotel ? (opts.hotelGlyph || "H") : String(s.n);
      if (s.label) { const tt = el("title", {}, g); tt.textContent = s.label; }
    });
    const kmW = w / kx * 111.32, target = kmW * 0.22;
    const nice = [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50].reduce((best, v) => (Math.abs(v - target) < Math.abs(best - target) ? v : best), 1);
    const len = nice / 111.32 * kx;
    const sx = vb[0] + 14 * u, sy = vb[1] + vb[3] - 16 * u;
    const sg = el("g", { class: "scale", direction: "ltr" }, svg);
    el("line", { x1: sx, y1: sy, x2: sx + len, y2: sy, "stroke-width": 2 * u }, sg);
    el("line", { x1: sx, y1: sy - 4 * u, x2: sx, y2: sy + 1 * u, "stroke-width": 2 * u }, sg);
    el("line", { x1: sx + len, y1: sy - 4 * u, x2: sx + len, y2: sy + 1 * u, "stroke-width": 2 * u }, sg);
    const st = el("text", { x: sx + len / 2, y: sy - 7 * u, "font-size": 11 * u, "text-anchor": "middle" }, sg);
    st.textContent = nice < 1 ? `${nice * 1000} ${opts.mLabel || "m"}` : `${nice} ${opts.kmLabel || "km"}`;
    const n = el("text", { x: vb[0] + 14 * u, y: vb[1] + 20 * u, "font-size": 11 * u, class: "north", direction: "ltr", "text-anchor": "start" }, svg);
    n.textContent = opts.northLabel || "↑ N";
  }

  function tip(box, text) {
    let t = box.querySelector(".map-tip");
    if (!text) { if (t) t.remove(); return; }
    if (!t) { t = document.createElement("div"); t.className = "map-tip"; box.appendChild(t); }
    t.textContent = text;
  }

  root.EJMap = { render, redrawAll: () => boxes.forEach((b) => { if (b._opts) draw(b); }), get offline() { return tiles.offline; } };
})(window);
