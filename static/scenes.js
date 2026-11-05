/* Illustrated dusk scenes, one per city, drawn as flat layered silhouettes (no photographs are bundled).
   Colours come from CSS ([data-sky="<city>"] in styles.css), so a scene re-skies with its city.
   EJScene.hero(slug)        full-bleed scene for the home hero (1600x800, anchored to the bottom)
   EJScene.tile(seed, slug)  small landscape used as the picture on cards (400x300)
   EJScene.PHOTOS            optional { slug: "img/jeddah.jpg" }: when set, the hero uses the photo instead of the scene. */
(function (root) {
  "use strict";
  const W = 1600, H = 800;
  const hash = (s) => [...String(s)].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7);
  const rnd = (seed) => { let a = (seed >>> 0) || 1; return () => ((a = (a * 1664525 + 1013904223) >>> 0) / 4294967296); };
  const n1 = (v) => Math.round(v * 10) / 10;

  /* a smooth dune / hill line filled down to the bottom; jag > 0 makes it rocky */
  function ridge(seed, y, amp, { step = 16, rough = 1, jag = 0, w = W, h = H } = {}) {
    const r = rnd(seed), ph = [r() * 6, r() * 6, r() * 6];
    let d = `M0 ${h} L0 ${n1(y)}`;
    for (let x = 0; x <= w; x += step) {
      let v = Math.sin(x / (w / 6) + ph[0]) * amp + Math.sin(x / (w / 14) + ph[1]) * amp * 0.45 * rough + Math.sin(x / (w / 34) + ph[2]) * amp * 0.12 * rough;
      if (jag) v += (r() - 0.5) * amp * jag;
      d += ` L${x} ${n1(y + v)}`;
    }
    return `${d} L${w} ${h}Z`;
  }
  const stars = (seed, n, maxY) => { const r = rnd(seed); let s = ""; for (let i = 0; i < n; i++) s += `<circle class="sc-star" cx="${n1(r() * W)}" cy="${n1(r() * maxY)}" r="${n1(0.8 + r() * 1.6)}" opacity="${n1(0.35 + r() * 0.6)}"/>`; return s; };
  const sun = (x, y, r = 58) => `<circle class="sc-sun" cx="${x}" cy="${y}" r="${r * 3.2}" opacity=".1"/><circle class="sc-sun" cx="${x}" cy="${y}" r="${r * 1.9}" opacity=".16"/><circle class="sc-sun" cx="${x}" cy="${y}" r="${r}"/>`;
  const wins = (seed, x, y, w, h, gx = 20, gy = 28, p = 0.32) => { const r = rnd(seed); let s = ""; for (let i = x + 8; i + 9 < x + w; i += gx) for (let j = y + 14; j + 12 < y + h; j += gy) if (r() < p) s += `<rect class="sc-win" x="${i}" y="${j}" width="9" height="13" rx="1.5"/>`; return s; };
  const block = (seed, x, w, base, h, cls = "sc-near", lit = true) => `<rect class="${cls}" x="${x}" y="${base - h}" width="${w}" height="${h}"/>${lit ? wins(seed, x, base - h, w, h) : ""}`;
  const crenel = (x, w, y, cls = "sc-near") => { let d = ""; for (let i = x; i + 12 <= x + w; i += 24) d += `M${i} ${y} h12 v-14 h-12z`; return `<path class="${cls}" d="${d}"/>`; };
  const minaret = (x, base, h, w = 15, cls = "sc-near") => {
    const b = base - h * 0.66, t = base - h * 0.86;
    return `<path class="${cls}" d="M${x - w / 2} ${base} V${b} h-${w * 0.35} v-7 h${w * 1.7} v7 h-${w * 0.35} V${t} h${w * 0.2} V${t - 4} h-${w * 1.4} v4 h${w * 0.2}"/>` +
      `<path class="${cls}" d="M${x - w * 0.55} ${t - 4} h${w * 1.1} L${x} ${base - h}Z"/><rect class="sc-gold" x="${x - 1.2}" y="${base - h - 26}" width="2.4" height="26"/><circle class="sc-gold" cx="${x}" cy="${base - h - 26}" r="3.6"/>` +
      `<rect class="sc-win" x="${x - 2.2}" y="${n1(b - h * 0.2)}" width="4.4" height="12" rx="2"/>`;
  };
  const dome = (x, base, r, cls = "sc-dome") => `<rect class="sc-near" x="${x - r * 0.62}" y="${base - r * 0.35}" width="${r * 1.24}" height="${r * 0.35}"/><path class="${cls}" d="M${x - r} ${base - r * 0.35} A${r} ${r * 1.05} 0 0 1 ${x + r} ${base - r * 0.35}Z"/><rect class="sc-gold" x="${x - 1.5}" y="${base - r * 1.4 - 24}" width="3" height="24"/><circle class="sc-gold" cx="${x}" cy="${base - r * 1.4 - 24}" r="4.5"/>`;
  const crescent = (x, y, s = 1) => `<path class="sc-gold" d="M${x} ${y} a${9 * s} ${9 * s} 0 1 0 ${9 * s} ${-12 * s} a${7 * s} ${7 * s} 0 1 1 ${-9 * s} ${12 * s}z"/>`;
  const palm = (x, base, h) => `<path class="sc-near" d="M${x - 3} ${base} Q${x + 2} ${base - h / 2} ${x} ${base - h} L${x + 4} ${base - h} Q${x + 8} ${base - h / 2} ${x + 4} ${base}Z"/>` +
    [-70, -35, 0, 35, 70].map((a) => `<path class="sc-near" d="M${x + 2} ${base - h} q${a * 0.5} ${-36 + Math.abs(a) * 0.25} ${a} ${-6 + Math.abs(a) * 0.5} q${-a * 0.45} ${-18} ${-a} ${6 - Math.abs(a) * 0.5}z"/>`).join("");
  const glints = (seed, cx, y0, y1, n = 16) => { const r = rnd(seed); let s = ""; for (let i = 0; i < n; i++) { const y = y0 + (y1 - y0) * (i / n) ** 1.3, w = 20 + (y - y0) * 0.55 * (0.4 + r()); s += `<rect class="sc-glint" x="${n1(cx - w / 2 + (r() - 0.5) * 30)}" y="${n1(y)}" width="${n1(w)}" height="${n1(2 + r() * 2.5)}" rx="1.5" opacity="${n1(0.25 + r() * 0.45)}"/>`; } return s; };
  const sea = (y) => `<rect class="sc-sea" x="0" y="${y}" width="${W}" height="${H - y}"/>` + [0.18, 0.32, 0.5, 0.7].map((k, i) => `<rect class="sc-sea2" x="0" y="${n1(y + (H - y) * (i / 4 + 0.12))}" width="${W}" height="${n1((H - y) * 0.3)}" opacity="${k}"/>`).join("");
  const dhow = (x, y, k = 1) => `<g transform="translate(${x} ${y}) scale(${k})"><path class="sc-near" d="M-96 -2 Q-20 26 112 -16 L100 6 Q10 38 -84 14Z"/><rect class="sc-near" x="-6" y="-132" width="3.5" height="132"/><path class="sc-near" d="M-3 -134 L104 -18 L-3 -18Z"/><path class="sc-near" d="M-8 -96 L-76 -14 L-8 -14Z" opacity=".92"/></g>`;

  /* ----- one scene per city: the sky, sun and colours are in CSS; the shapes are here */
  const SCENES = {
    jeddah: () => sun(560, 470) + `<path class="sc-far" d="${ridge(11, 520, 12, { rough: 0.4 })}"/>` + sea(560) + glints(5, 560, 566, 760) +
      dhow(380, 640, 0.8) +
      /* King Fahd's Fountain: the tallest jet in the world, with its spray */
      `<path class="sc-fountain" d="M1076 640 Q1077 300 1080 70 Q1083 300 1084 640Z"/><path class="sc-spray" d="M1080 72 q-52 22 -86 134 M1080 72 q52 22 86 134 M1080 80 q-30 34 -50 100 M1080 80 q30 34 50 100"/>` +
      `<path class="sc-mid" d="${ridge(3, 668, 6, { rough: 0.3 })}"/>` +
      /* Al-Balad: roshan houses and a minaret */
      block(21, 1210, 92, 700, 150) + block(22, 1296, 74, 700, 118) + block(23, 1364, 110, 700, 176) + block(24, 1466, 90, 700, 132) + block(25, 1548, 80, 700, 160) +
      minaret(1346, 700, 260, 16) +
      `<path class="sc-near" d="M0 700 H${W} V${H} H0Z"/>`,

    riyadh: () => stars(2, 26, 190) + sun(430, 470, 52) + `<path class="sc-far" d="${ridge(7, 560, 38, { rough: 1 })}"/>` +
      `<path class="sc-mid" d="${ridge(8, 628, 26)}"/>` +
      /* Masmak fort */
      `<rect class="sc-near" x="760" y="612" width="170" height="70"/>${crenel(760, 170, 612)}<rect class="sc-near" x="752" y="580" width="34" height="102"/>${crenel(748, 42, 580)}<rect class="sc-near" x="906" y="590" width="34" height="92"/>${crenel(902, 42, 590)}<path class="sc-win" d="M836 682 v-26 a14 14 0 0 1 28 0 v26z"/>` +
      /* Al Faisaliah: shaft and its sphere */
      `<path class="sc-near" d="M1018 700 L1030 260 H1056 L1068 700Z"/><circle class="sc-near" cx="1043" cy="236" r="34"/><rect class="sc-near" x="1041" y="130" width="4" height="72"/><circle class="sc-gold" cx="1043" cy="226" r="9"/>` +
      /* Kingdom Centre: the opening at its crown */
      `<path class="sc-near" d="M1168 700 L1178 150 Q1238 330 1298 150 L1308 700Z"/><path class="sc-gold" d="M1212 190 H1264 v6 H1212z"/>` + wins(31, 1180, 360, 118, 330, 16, 26, 0.12) +
      block(41, 1340, 70, 700, 210) + block(42, 1418, 84, 700, 150) + block(43, 1510, 90, 700, 250) + block(44, 880, 60, 700, 120) + block(45, 940, 50, 700, 170) + block(46, 1100, 52, 700, 190) +
      palm(700, 700, 90) + palm(1460, 700, 70) +
      `<path class="sc-near" d="${ridge(9, 700, 8)}"/>`,

    makkah: () => stars(4, 80, 360) + `<circle class="sc-moon" cx="400" cy="210" r="46"/><circle class="sc-moon" cx="400" cy="210" r="112" opacity=".1"/>` +
      `<path class="sc-far" d="${ridge(13, 490, 70, { step: 28, jag: 1.6 })}"/>` + `<path class="sc-mid" d="${ridge(14, 580, 46, { step: 30, jag: 1.3 })}"/>` +
      /* the Clock Tower and the flanking wings */
      block(51, 1130, 70, 700, 330) + block(52, 1360, 70, 700, 330) +
      `<path class="sc-near" d="M1210 700 V300 H1218 L1236 150 H1294 L1312 300 H1320 V700Z"/>` +
      `<circle class="sc-glow" cx="1265" cy="250" r="44"/><circle class="sc-near" cx="1265" cy="250" r="34"/><path class="sc-hand" d="M1265 250 V226 M1265 250 l16 6"/>` +
      `<path class="sc-near" d="M1236 150 L1265 70 L1294 150Z"/><rect class="sc-gold" x="1263.5" y="30" width="3" height="42"/>${crescent(1260, 34, 1.2)}` + wins(53, 1210, 300, 110, 400, 18, 30, 0.3) +
      minaret(1060, 700, 360, 16) + minaret(1470, 700, 360, 16) +
      /* the Kaaba, with its gold belt, inside the white of the Haram */
      `<ellipse class="sc-ring" cx="860" cy="706" rx="190" ry="24"/><ellipse class="sc-ring" cx="860" cy="706" rx="132" ry="15"/>` +
      `<rect class="sc-kaaba" x="808" y="618" width="104" height="88"/><rect class="sc-gold" x="808" y="634" width="104" height="9"/><rect class="sc-gold" x="846" y="660" width="16" height="30" rx="1.5"/>` +
      `<path class="sc-near" d="M0 706 H${W} V${H} H0Z"/>`,

    madinah: () => sun(470, 440, 52) + `<path class="sc-far" d="${ridge(17, 540, 34)}"/>` + `<path class="sc-mid" d="${ridge(18, 620, 22)}"/>` +
      palm(120, 700, 120) + palm(205, 700, 90) +
      /* courtyard umbrellas */
      [640, 700, 760, 1420, 1480, 1540].map((x) => `<path class="sc-near" d="M${x - 24} 630 Q${x} 596 ${x + 24} 630Z"/><rect class="sc-near" x="${x - 2}" y="630" width="4" height="70"/>`).join("") +
      minaret(1000, 700, 380, 16) + minaret(1380, 700, 380, 16) + minaret(1060, 700, 300, 14) + minaret(1320, 700, 300, 14) +
      `<rect class="sc-near" x="1076" y="560" width="228" height="140"/>${wins(61, 1076, 560, 228, 140, 22, 30, 0.28)}` +
      dome(1190, 560, 88) + `<rect class="sc-dome" x="1110" y="548" width="26" height="12"/><rect class="sc-dome" x="1244" y="548" width="26" height="12"/>` +
      `<path class="sc-near" d="M0 700 H${W} V${H} H0Z"/>`,

    dammam: () => sun(520, 500, 62) + `<path class="sc-far" d="${ridge(19, 535, 8, { rough: 0.3 })}"/>` + sea(540) + glints(9, 520, 548, 760, 18) +
      dhow(1010, 620, 1.35) + dhow(300, 600, 0.55) +
      /* Tarut castle on the shore */
      `<path class="sc-mid" d="${ridge(20, 655, 6, { rough: 0.3 })}"/>` +
      `<rect class="sc-near" x="1330" y="590" width="230" height="110"/>${crenel(1330, 230, 590)}<rect class="sc-near" x="1316" y="540" width="52" height="160"/>${crenel(1312, 60, 540)}<rect class="sc-near" x="1524" y="556" width="46" height="144"/>${crenel(1520, 54, 556)}<path class="sc-win" d="M1424 700 v-34 a18 18 0 0 1 36 0 v34z"/>` +
      palm(1250, 700, 100) + palm(1600, 700, 80) +
      `<path class="sc-near" d="M0 700 H${W} V${H} H0Z"/>`,

    khobar: () => sun(560, 470, 60) + `<path class="sc-far" d="${ridge(23, 530, 10, { rough: 0.3 })}"/>` + sea(556) + glints(12, 560, 562, 760, 18) +
      /* the King Fahd Causeway running out to sea */
      `<rect class="sc-mid" x="0" y="560" width="900" height="9"/>` + Array.from({ length: 10 }, (_, i) => `<rect class="sc-mid" x="${30 + i * 90}" y="569" width="9" height="40"/>`).join("") +
      Array.from({ length: 10 }, (_, i) => `<rect class="sc-mid" x="${64 + i * 90}" y="536" width="2.5" height="24"/><circle class="sc-glow" cx="${65 + i * 90}" cy="534" r="4"/>`).join("") +
      `<path class="sc-mid" d="${ridge(24, 664, 6, { rough: 0.3 })}"/>` +
      /* Al Khobar Water Tower */
      `<path class="sc-near" d="M1172 700 L1180 360 H1208 L1216 700Z"/><path class="sc-near" d="M1096 372 Q1096 270 1194 250 Q1292 270 1292 372 Q1194 398 1096 372Z"/>` +
      `<path class="sc-win" d="M1118 346 Q1194 366 1270 346 v6 Q1194 374 1118 352Z"/><rect class="sc-near" x="1192" y="150" width="4" height="106"/><circle class="sc-gold" cx="1194" cy="146" r="8"/>` +
      block(71, 1330, 74, 700, 170) + block(72, 1412, 90, 700, 120) + block(73, 1510, 90, 700, 200) + block(74, 880, 64, 700, 100) + block(75, 960, 60, 700, 150) +
      `<path class="sc-near" d="M0 700 H${W} V${H} H0Z"/>`,

    /* Abha: the Sarawat in mist, a cable car, and the banded stone towers of Rijal Almaa */
    abha: () => sun(470, 330, 52) + `<path class="sc-far" d="${ridge(31, 400, 70, { step: 26, jag: 1.1 })}"/>` +
      `<ellipse class="sc-fog" cx="420" cy="470" rx="420" ry="30"/><ellipse class="sc-fog" cx="1050" cy="430" rx="360" ry="24"/>` +
      `<path class="sc-mid" d="${ridge(32, 520, 52, { step: 26, jag: 0.9 })}"/>` +
      `<path class="sc-cable" d="M120 130 L1080 560"/><path class="sc-near" d="M598 335 v-12"/><rect class="sc-near" x="583" y="333" width="30" height="22" rx="5"/><rect class="sc-win" x="589" y="339" width="8" height="9" rx="1"/><rect class="sc-win" x="601" y="339" width="8" height="9" rx="1"/>` +
      `<ellipse class="sc-fog" cx="820" cy="560" rx="460" ry="26"/>` +
      [[1090, 70, 250], [1176, 84, 330], [1272, 66, 220], [1350, 92, 300], [1450, 70, 200]].map(([x, w, h], i) => {
        let t = `<rect class="sc-near" x="${x}" y="${700 - h}" width="${w}" height="${h}"/>`;
        for (let y = 700 - h + 22, k = 0; y < 690; y += 30, k++) t += `<rect class="sc-qatt${1 + ((k + i) % 3)}" x="${x}" y="${y}" width="${w}" height="6"/>`;
        return t + `<rect class="sc-win" x="${x + w / 2 - 5}" y="${700 - h + 52}" width="10" height="16" rx="2"/><path class="sc-near" d="M${x - 5} ${700 - h} h${w + 10} l-6 -12 h-${w - 2}z"/>`;
      }).join("") + `<path class="sc-near" d="${ridge(33, 700, 8)}"/>`,

    /* Taif: the switchback road up Al-Hada, Al-Kaaki Palace, and the roses */
    taif: () => sun(430, 380, 50) + `<path class="sc-far" d="${ridge(41, 410, 80, { step: 28, jag: 1.2 })}"/>` +
      `<path class="sc-mid" d="${ridge(42, 520, 56, { step: 28, jag: 0.8 })}"/>` +
      `<path class="sc-road" d="M700 650 L1060 612 L780 566 L1120 524 L860 484 L1160 446 L930 410 L1180 376"/>` +
      `<path class="sc-near" d="${ridge(43, 650, 18, { rough: 0.5 })}"/>` +
      `<rect class="sc-near" x="1250" y="560" width="190" height="140"/>${crenel(1250, 190, 560)}<rect class="sc-near" x="1230" y="500" width="44" height="200"/>${crenel(1226, 52, 500)}<path class="sc-win" d="M1316 700 v-30 a16 16 0 0 1 32 0 v30z"/>` + wins(81, 1250, 560, 190, 140, 24, 30, 0.2) +
      (() => { const r = rnd(5); let s = ""; for (let i = 0; i < 26; i++) { const x = 40 + r() * 1500, y = 690 + r() * 70, k = 7 + r() * 8; s += `<circle class="sc-rose" cx="${n1(x)}" cy="${n1(y)}" r="${n1(k)}"/><circle class="sc-near" cx="${n1(x)}" cy="${n1(y)}" r="${n1(k * 0.38)}"/>`; } return s; })() +
      `<path class="sc-near" d="M0 740 H${W} V${H} H0Z"/>`,

    /* the whole Kingdom: dunes, then Riyadh's towers, the Clock Tower and a green dome */
    ksa: () => stars(6, 24, 170) + sun(380, 440, 56) + `<path class="sc-far" d="${ridge(51, 540, 40, { rough: 1 })}"/>` + `<path class="sc-mid" d="${ridge(52, 620, 28)}"/>` +
      minaret(860, 700, 300, 15) + minaret(1060, 700, 300, 15) + dome(960, 640, 86) + `<rect class="sc-near" x="880" y="618" width="160" height="82"/>` + dome(960, 640, 70) +
      `<path class="sc-near" d="M1160 700 L1170 170 Q1230 340 1290 170 L1300 700Z"/><path class="sc-gold" d="M1204 208 H1256 v6 H1204z"/>` + wins(61, 1172, 380, 118, 300, 16, 26, 0.12) +
      `<path class="sc-near" d="M1340 700 V330 H1346 L1360 210 H1404 L1418 330 H1424 V700Z"/><circle class="sc-glow" cx="1382" cy="290" r="30"/><circle class="sc-near" cx="1382" cy="290" r="23"/><path class="sc-near" d="M1360 210 L1382 150 L1404 210Z"/><rect class="sc-gold" x="1380.5" y="118" width="3" height="34"/>` +
      `<path class="sc-near" d="M1000 700 L1014 270 H1040 L1054 700Z" opacity="0"/><circle class="sc-near" cx="700" cy="590" r="0"/>` +
      palm(620, 700, 96) + palm(1500, 700, 80) + `<path class="sc-near" d="${ridge(53, 700, 8)}"/>`,
  };

  const hero = (slug) => `<svg class="scene-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMaxYMax slice" aria-hidden="true" focusable="false">${(SCENES[slug] || SCENES.jeddah)()}</svg>`;

  /* a small landscape for cards: seeded, so each card is a little different but stays in its city's sky */
  const tile = (seed, slug) => {
    const h = hash(seed + slug), r = rnd(h), w = 400, ht = 300, sx = 60 + r() * 280, sy = 70 + r() * 70;
    const night = slug === "makkah" || slug === "ksa";
    const body = (night ? stars(h, 22, 130).replace(/cx="([\d.]+)"/g, (m, v) => `cx="${n1(v / 4)}"`) : "") +
      `<circle class="${night ? "sc-moon" : "sc-sun"}" cx="${n1(sx)}" cy="${n1(sy)}" r="${n1(night ? 15 : 20)}"/><circle class="sc-sun" cx="${n1(sx)}" cy="${n1(sy)}" r="52" opacity=".16"/>` +
      `<path class="sc-far" d="${ridge(h, 168, 22, { step: 10, w, h: ht, jag: slug === "makkah" ? 1.4 : slug === "abha" || slug === "taif" ? 1.2 : 0 })}"/>` +
      `<path class="sc-mid" d="${ridge(h + 1, 212, 18, { step: 10, w, h: ht, jag: slug === "makkah" ? 1 : 0 })}"/>` +
      `<path class="sc-near" d="${ridge(h + 2, 252, 12, { step: 10, w, h: ht })}"/>`;
    return `<svg class="tile-svg" viewBox="0 0 ${w} ${ht}" preserveAspectRatio="xMidYMax slice" aria-hidden="true" focusable="false">${body}</svg>`;
  };

  /* a real photo wins when one is licensed and landscape (set from app.js); the scene is the fallback */
  root.EJScene = { hero, tile, PHOTOS: {} };
})(window);
