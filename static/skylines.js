/* Line-art landmark banners, one per city, drawn in the city's theme colours (CSS classes in styles.css).
   Makkah: the Kaaba and the Clock Tower · Madinah: the Green Dome and the umbrellas of the Prophet's Mosque ·
   Riyadh: Kingdom Centre and Al Faisaliah · Jeddah: King Fahd's Fountain and roshan houses ·
   Dammam: a dhow and Tarut Castle · Khobar: the Water Tower and the King Fahd Causeway ·
   Abha: fog over the Sarawat, a cable car and the stone towers of Rijal Almaa on an Al-Qatt band ·
   Taif: the switchback road up Al-Hada, Al-Kaaki Palace and Taif roses. */
(function (root) {
  "use strict";
  const waves = (y, x0 = 0, x1 = 640, step = 40) => { let d = `M${x0} ${y}`; for (let x = x0; x < x1; x += step) d += ` q${step / 4} -5 ${step / 2} 0 t${step / 2} 0`; return `<path class="sk-wave" d="${d}"/>`; };
  const minaret = (x, top, w = 8) => `<path class="sk-line sk-light" d="M${x - w / 2} 140 V${top + 26} h${w} V140"/><path class="sk-line sk-light" d="M${x - w / 2 - 2} ${top + 26} h${w + 4} l-${w / 2 + 2} -16 z"/><path class="sk-line" d="M${x} ${top + 10} V${top}"/><circle class="sk-accent" cx="${x}" cy="${top - 2}" r="2"/>`;
  const arches = (x0, x1, y, h = 16, w = 20) => { let d = ""; for (let x = x0; x + w <= x1; x += w) d += `M${x} ${y + h} V${y + 6} q${w / 2} -10 ${w} 0 V${y + h} `; return `<path class="sk-line" d="${d}"/>`; };
  const umbrella = (x) => `<path class="sk-line sk-light" d="M${x - 24} 104 Q${x - 12} 86 ${x} 84 Q${x + 12} 86 ${x + 24} 104 Q${x + 12} 98 ${x} 100 Q${x - 12} 98 ${x - 24} 104 Z"/><path class="sk-line" d="M${x} 100 V140"/>`;
  const najdi = (x, w, h) => { let crest = ""; for (let i = x + 4; i + 8 <= x + w; i += 10) crest += `M${i} ${140 - h} l4 -7 l4 7 `; return `<path class="sk-line sk-sand" d="M${x} 140 V${140 - h} H${x + w} V140"/><path class="sk-line" d="${crest}"/><path class="sk-line" d="M${x + w / 2 - 4} 140 v-12 h8 v12"/>`; };
  const roshan = (x, w, h) => { let grid = ""; for (let i = 1; i < 4; i++) grid += `M${x + 8} ${140 - h + 14 + i * 9} h${w - 16} `; return `<path class="sk-line sk-light" d="M${x} 140 V${140 - h} H${x + w} V140"/><path class="sk-line sk-accent-f" d="M${x + 8} ${140 - h + 12} h${w - 16} v36 h-${w - 16} z"/><path class="sk-line" d="${grid}"/>`; };

  const tower = (x, w, h, floors) => { let bands = "", wins = ""; for (let i = 1; i < floors; i++) bands += `M${x + 2} ${140 - (i * h) / floors} h${w - 4} `;
    for (let i = 0; i < floors; i++) wins += `<rect class="sk-win" x="${x + w / 2 - 4}" y="${140 - ((i + 1) * h) / floors + 5}" width="8" height="7"/>`;
    return `<path class="sk-line sk-stone" d="M${x} 140 V${140 - h} H${x + w} V140"/><path class="sk-band" d="${bands}"/>${wins}`; };
  const qatt = (x0, x1) => { let d = ""; for (let x = x0; x + 12 <= x1; x += 12) d += `M${x} 148 l6 -7 l6 7 z `; return `<path class="sk-qatt" d="${d}"/>`; };
  const rose = (x, y) => `<path class="sk-line" d="M${x} ${y + 7} Q${x + 3} ${(y + 140) / 2} ${x} 140"/><path class="sk-leaf" d="M${x + 1} ${y + 24} q9 -6 12 2 q-8 4 -12 -2z"/><circle class="sk-rose" cx="${x}" cy="${y}" r="8"/><path class="sk-line" d="M${x - 3} ${y} q3 -4 6 0 q-3 4 -6 0"/>`;

  const S = {
    makkah: `
      ${arches(60, 240, 118)}${arches(400, 580, 118)}
      ${minaret(150, 50)}${minaret(500, 50)}
      <path class="sk-line sk-light" d="M372 140 V42 h32 V140"/><path class="sk-line sk-light" d="M368 42 h40 l-6 -12 h-28 z"/>
      <circle class="sk-line sk-light" cx="388" cy="62" r="11"/><path class="sk-line" d="M388 62 v-6 M388 62 h5"/>
      <path class="sk-line" d="M388 30 V10"/><path class="sk-accent" d="M384 8 a5 5 0 1 0 8 -4 a4 4 0 1 1 -8 4z"/>
      <rect class="sk-kaaba" x="266" y="80" width="78" height="60"/>
      <rect class="sk-gold" x="266" y="91" width="78" height="7"/>
      <rect class="sk-gold" x="318" y="108" width="12" height="24" rx="1"/>
      <path class="sk-line" d="M30 140 H610"/>`,
    madinah: `
      ${umbrella(70)}${umbrella(125)}${umbrella(515)}${umbrella(570)}
      ${minaret(210, 34)}${minaret(430, 34)}${minaret(250, 56, 7)}${minaret(390, 56, 7)}
      <path class="sk-line sk-light" d="M270 140 V96 H370 V140"/>${arches(274, 368, 118, 22, 23)}
      <path class="sk-dome" d="M284 96 Q284 50 320 44 Q356 50 356 96 Z"/>
      <path class="sk-line" d="M320 44 V30"/><path class="sk-accent" d="M316 28 a5 5 0 1 0 8 -4 a4 4 0 1 1 -8 4z"/>
      <path class="sk-line" d="M30 140 H610"/>`,
    riyadh: `
      ${najdi(40, 60, 34)}${najdi(104, 46, 24)}${najdi(156, 52, 30)}
      <path class="sk-line sk-light" d="M226 140 L252 36 L278 140 Z"/><circle class="sk-gold" cx="252" cy="60" r="10"/><path class="sk-line" d="M252 36 V16"/>
      <path class="sk-tower" d="M352 140 C356 92 358 52 362 22 L398 22 C402 52 404 92 408 140 Z"/>
      <path class="sk-hole" d="M366 22 Q380 74 394 22 Z"/><path class="sk-bridge" d="M368 33 H392"/>
      <path class="sk-line sk-light" d="M440 140 V86 h26 V140 M476 140 V70 h22 V140 M508 140 V96 h40 V140"/>
      <path class="sk-line" d="M30 140 H610"/>`,
    jeddah: `
      ${roshan(48, 58, 74)}${roshan(112, 50, 60)}${minaret(190, 48)}
      <path class="sk-jet" d="M468 136 Q466 70 471 6 Q476 70 474 136 Z"/>
      <path class="sk-spray" d="M471 8 q-18 8 -30 46 M471 8 q18 8 30 46 M471 14 q-10 10 -16 30 M471 14 q10 10 16 30"/>
      <path class="sk-line" d="M30 140 H250"/>${waves(134, 250, 640)}${waves(146, 220, 640, 52)}`,
    dammam: `
      <path class="sk-line sk-sand" d="M460 140 V92 H540 V140"/><path class="sk-line sk-sand" d="M452 140 V80 a12 6 0 0 1 24 0 V140 M524 140 V80 a12 6 0 0 1 24 0 V140"/>
      <path class="sk-line" d="M492 140 v-14 a8 8 0 0 1 16 0 v14"/>
      <path class="sk-sail" d="M300 34 L370 104 L300 104 Z"/><path class="sk-line" d="M298 108 V26"/>
      <path class="sk-hull" d="M236 110 Q300 128 384 104 L372 120 Q300 136 248 122 Z"/>
      <path class="sk-line" d="M30 140 H200"/>${waves(134, 200, 640)}${waves(146, 170, 640, 52)}`,
    khobar: `
      <path class="sk-line" d="M0 110 H300"/>${[20, 70, 120, 170, 220, 270].map((x) => `<path class="sk-line" d="M${x} 110 V140"/>`).join("")}
      <path class="sk-tower" d="M412 140 L416 76 H426 L430 140 Z"/>
      <path class="sk-dome" d="M392 70 Q392 44 421 40 Q450 44 450 70 Q421 80 392 70 Z"/>
      <path class="sk-line" d="M421 40 V14"/><circle class="sk-gold" cx="421" cy="12" r="3"/>
      <path class="sk-line sk-light" d="M480 140 V100 h30 V140 M520 140 V88 h26 V140"/>
      ${waves(134, 300, 640)}${waves(146, 0, 640, 52)}`,
    abha: `
      <path class="sk-mount" d="M0 140 L58 84 L92 106 L172 36 L236 104 L268 92 L318 140 Z"/>
      <path class="sk-fog" d="M14 104 q30 -10 60 0 t60 0 M150 76 q24 -8 48 0 t48 0 M210 118 q26 -9 52 0 t52 0"/>
      <path class="sk-line" d="M172 36 L620 10"/><path class="sk-line" d="M300 29 v8"/><rect class="sk-cabin" x="290" y="37" width="20" height="15" rx="3"/>
      ${tower(344, 44, 96, 5)}${tower(392, 38, 72, 4)}${tower(434, 50, 112, 6)}${tower(488, 36, 60, 3)}${tower(528, 44, 86, 4)}
      <path class="sk-line" d="M20 140 H620"/>${qatt(330, 584)}`,
    taif: `
      <path class="sk-mount" d="M0 140 L84 58 L128 82 L204 26 L320 140 Z"/>
      <path class="sk-road" d="M52 136 L176 122 L98 108 L196 92 L130 76 L204 52"/>
      <path class="sk-line sk-light" d="M356 140 V80 H500 V140"/>${arches(364, 494, 114, 20, 20)}
      <path class="sk-line sk-light" d="M394 80 V52 H462 V80"/>${arches(400, 458, 58, 16, 14)}
      <path class="sk-line" d="M388 52 H468 M428 52 V34"/><circle class="sk-accent" cx="428" cy="32" r="3"/>
      ${rose(528, 108)}${rose(556, 92)}${rose(586, 112)}${rose(612, 98)}
      <path class="sk-line" d="M20 140 H630"/>`,
  };

  root.EJSkyline = (slug, label) => `<svg viewBox="0 0 640 150" role="img" aria-label="${label || ""}" preserveAspectRatio="xMidYMax meet">${S[slug] || ""}</svg>`;
})(window);
