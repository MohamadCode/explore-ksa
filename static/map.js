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
  const tiles = { ok: false, errors: 0, offline: !root.L || root.EJ_MAP_MODE === "svg" };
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
          if (box._lf) { box._lf.invalidateSize(); if ((wasHidden || !box._lf._loaded) && box._bounds) fitTo(box._lf, box._bounds); } else draw(box);
        });
      });
      ro.observe(box); observers.set(box, ro);
    }
  }
  const draw = (box) => (tiles.offline ? drawSvg(box) : drawLeaflet(box));

  // ------------------------------------------------------------------ interactive street map
  // OpenStreetMap standard tiles (CARTO basemaps now require an API key). Dark mode = CSS filter on the tile pane.
  const TILE_LIGHT = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
  const TILE_DARK = TILE_LIGHT;
  const ATTR = '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors';

  function goOffline() {
    if (tiles.offline) return;
    tiles.offline = true;
    boxes.forEach((b) => { if (b._lf) { b._lf.remove(); b._lf = null; } b.classList.remove("lf"); drawSvg(b); });
  }

  function fitTo(m, b) {
    // Leaflet caches the container size and ignores invalidateSize() until the map has a view, so a map
    // created while its box had no width (hidden pane, narrow layout) stayed blank. Re-measure every time.
    m._sizeChanged = true;
    if (!m.getSize().x) return;
    m.fitBounds(b, { padding: [28, 28], maxZoom: 16, animate: false });
  }

  function drawLeaflet(box) {
    const opts = box._opts || {}, L = root.L;
    let m = box._lf;
    if (!m) {
      box.innerHTML = ""; box.classList.add("lf"); box.setAttribute("dir", "ltr");
      m = L.map(box, { zoomControl: true, scrollWheelZoom: false, attributionControl: true, worldCopyJump: false });
      box._lf = m;
      m.on("click focus", () => m.scrollWheelZoom.enable());
      m.on("mouseout blur", () => m.scrollWheelZoom.disable());
      const G = L.Control.extend({ options: { position: "topright" }, onAdd() {
        const a = L.DomUtil.create("a", "lf-gmaps"); a.target = "_blank"; a.rel = "noopener";
        a.addEventListener("click", () => { const c = m.getCenter(); a.href = `https://www.google.com/maps/@${c.lat.toFixed(5)},${c.lng.toFixed(5)},${m.getZoom()}z`; });
        L.DomEvent.disableClickPropagation(a); m._gbtn = a; return a; } });
      new G().addTo(m);
    }
    if (m._gbtn) m._gbtn.textContent = opts.gmapsLabel || "Google Maps ↗";
    const url = isDark() ? TILE_DARK : TILE_LIGHT;
    box.classList.toggle("lf-dark", isDark());
    if (!m._tiles || m._tiles._url !== url) {
      if (m._tiles) m.removeLayer(m._tiles);
      m._tiles = L.tileLayer(url, { maxZoom: 19, attribution: ATTR }).addTo(m);
      m._tiles.on("tileload", () => { tiles.ok = true; });
      m._tiles.on("tileerror", () => { tiles.errors += 1; if (!tiles.ok && tiles.errors >= 4) goOffline(); });
    }
    if (m._layer) m.removeLayer(m._layer);
    const g = L.layerGroup().addTo(m); m._layer = g;
    const col = { attr: css("--sea"), hotel: css("--roshan"), pt: css("--ink-2"), sel: css("--bad"), area: css("--roshan") };

    (opts.areas || []).slice().sort((a, b) => a.order - b.order).forEach((a, i) => {
      const mk = L.marker([a.lat, a.lng], { icon: L.divIcon({ className: "lf-area", html: `<span class="d"></span><span class="t"><b>${i + 1}</b> ${esc(a.name)}</span>`, iconSize: null, iconAnchor: [6, 6] }), keyboard: false });
      if (opts.onArea) mk.on("click", () => opts.onArea(a.id));
      mk.addTo(g);
    });
    (opts.points || []).forEach((p) => {
      const sel = p.id === opts.selected;
      const fill = sel ? col.sel : p.cls === "pt-attr" ? col.attr : p.cls === "pt-hotel" ? col.hotel : col.pt;
      const c = L.circleMarker([p.lat, p.lng], { radius: (p.r || 4) + (sel ? 2 : 1), color: "#fff", weight: 1.5, fillColor: fill, fillOpacity: p.cls === "pt" ? 0.8 : 0.95 });
      if (p.label) c.bindTooltip(esc(p.label), { direction: "top", offset: [0, -4] });
      if (opts.onSelect) c.on("click", () => opts.onSelect(p.id));
      c.addTo(g);
    });
    const route = opts.route || [];
    for (let i = 1; i < route.length; i++) {
      const a = route[i - 1], b = route[i];
      L.polyline([[a.lat, a.lng], [b.lat, b.lng]], { color: col.attr, weight: 4, opacity: 0.85, dashArray: b.walk ? "2 8" : null, lineCap: "round" }).addTo(g);
    }
    route.forEach((s) => {
      if (s.skipMarker) return;
      const mk = L.marker([s.lat, s.lng], { icon: L.divIcon({ className: `lf-stop${s.hotel ? " hotel" : ""}`, html: s.hotel ? (opts.hotelGlyph || "H") : String(s.n), iconSize: [24, 24], iconAnchor: [12, 12] }) });
      if (s.label) mk.bindTooltip(esc(s.label), { direction: "top", offset: [0, -12] });
      mk.addTo(g);
    });

    const pts = opts.fit && opts.fit.length ? opts.fit : ((opts.city || {}).bbox || [[21.45, 39.08], [21.8, 39.24]]);
    let b = L.latLngBounds(pts);
    const minKm = opts.minSpanKm || 1;
    const c = b.getCenter(), dLat = minKm / 111.32 / 2, dLng = dLat / Math.cos(c.lat * Math.PI / 180);
    b = b.extend([[c.lat - dLat, c.lng - dLng], [c.lat + dLat, c.lng + dLng]]);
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
