/* Chart kit: SVG charts whose fills follow the look (dither cells, halftone dots or gradients). Prototype code. */
(() => {
  const NS = "http://www.w3.org/2000/svg";
  const el = (tag, attrs = {}, parent) => { const n = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); if (parent) parent.appendChild(n); return n; };
  const BAYER = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]];
  let defs, style = "dither", made = {};

  // fill(colour, density 0..1): a pattern or gradient in the current look's material
  function fill(color, density = 0.6) {
    const lvl = Math.round(density * 4) / 4; const key = `${style}-${color}-${lvl}`;
    if (made[key]) return `url(#${made[key]})`;
    const id = "f" + (Object.keys(made).length + 1); made[key] = id;
    if (style === "gradient") {
      const g = el("linearGradient", { id, x1: "0", x2: "1", y1: "0", y2: "0" }, defs);
      el("stop", { offset: "0", "stop-color": color, "stop-opacity": 0.35 + 0.3 * lvl }, g); el("stop", { offset: "1", "stop-color": color, "stop-opacity": 0.75 + 0.25 * lvl }, g);
    } else if (style === "halftone") {
      const s = 5; const p = el("pattern", { id, width: s, height: s, patternUnits: "userSpaceOnUse", patternTransform: "rotate(18)" }, defs);
      el("rect", { width: s, height: s, fill: color, "fill-opacity": 0.12 }, p);
      el("circle", { cx: s / 2, cy: s / 2, r: (0.9 + 1.5 * lvl).toFixed(2), fill: color }, p);
    } else {
      const p = el("pattern", { id, width: 4, height: 4, patternUnits: "userSpaceOnUse" }, defs);
      el("rect", { width: 4, height: 4, fill: color, "fill-opacity": 0.14 }, p);
      const n = Math.round(lvl * 16);
      for (let y = 0; y < 4; y++) for (let x = 0; x < 4; x++) if (BAYER[y][x] < n) el("rect", { x, y, width: 1, height: 1, fill: color }, p);
    }
    return `url(#${id})`;
  }
  function setStyle(s, host) { style = s; made = {}; defs = host; while (defs.firstChild) defs.firstChild.remove(); }

  const logx = (v, lo, hi, a, b) => a + (Math.log10(Math.max(v, lo)) - Math.log10(lo)) / (Math.log10(hi) - Math.log10(lo)) * (b - a);
  function textW(s, px = 11.5) { return String(s).length * px * 0.56; }

  // Quality against size. opts: {purpose, bands, colourOf(f), labelOf(f), onHover(f|null, x, y), onClick(f), settled}
  function scatter(host, fams, o) {
    host.innerHTML = ""; const r = host.getBoundingClientRect(); const W = Math.max(320, r.width), H = Math.max(240, r.height);
    const m = { l: 44, r: 14, t: 40, b: 34 }; const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Quality against size" }, host);
    const maxB = Math.max(1300, (o.bands.at(-1)?.max_b || 0) * 1.01);
    const x = (v) => logx(v, 0.8, maxB, m.l, W - m.r), y = (v) => H - m.b - v / 100 * (H - m.t - m.b);
    const edges = [0.8, ...o.bands.map((b) => Math.max(0.8, b.max_b)), maxB]; const names = [...o.bands.map((b) => b.label), "Too big"];
    let upper = true;
    edges.slice(0, -1).forEach((a, i) => {
      const x0 = x(a), bw = x(edges[i + 1]) - x0; const g = el("g", {}, svg);
      el("rect", { x: x0, y: m.t, width: bw, height: H - m.t - m.b, style: `fill:${o.bandFill(i)}` }, g);
      el("line", { x1: x0 + bw, x2: x0 + bw, y1: m.t - 4, y2: H - m.b, stroke: "var(--line-2)", "stroke-dasharray": "2 3" }, g);
      const shortName = { "One RTX 3090": "1× 3090", "One DGX Spark": "1 Spark", "Both Sparks": "2 Sparks" }[names[i]] || names[i];
      const label = [i < o.bands.length ? `${names[i]} · ${o.bands[i].max_b}B` : names[i], names[i], shortName].find((t) => textW(t, 10.5) + 10 <= bw) || shortName;
      const tight = textW(label, 10.5) + 10 > bw; upper = tight ? !upper : false;
      el("text", { x: Math.min(x0 + bw / 2, W - m.r - textW(label, 10.5) / 2), y: tight && upper ? m.t - 22 : m.t - 9, "text-anchor": "middle", class: "band-lbl" }, svg).textContent = label;
    });
    const ax = el("g", { class: "ax" }, svg);
    for (const v of [0, 25, 50, 75, 100]) { el("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), class: "gridl" }, ax); el("text", { x: m.l - 8, y: y(v) + 3.5, "text-anchor": "end" }, ax).textContent = v; }
    for (const v of [1, 3, 10, 30, 100, 300, 1000]) el("text", { x: x(v), y: H - m.b + 16, "text-anchor": "middle" }, ax).textContent = v >= 1000 ? "1T" : v + "B";
    el("text", { x: W - m.r, y: H - 4, "text-anchor": "end" }, ax).textContent = "parameters (log)";
    el("text", { x: 6, y: m.t - 24 }, ax).textContent = "score";
    const pts = fams.filter((f) => f.params_b && f.scores[o.purpose]);
    const order = { reference: 0, ignore: 1, dropped: 2, watch: 3, test: 4, current: 5 };
    pts.sort((a, b) => (order[a.status] || 0) - (order[b.status] || 0));
    const placed = []; const nodes = [];
    pts.forEach((f, i) => {
      const px = x(f.params_b), py = y(f.scores[o.purpose].v); const c = o.colourOf(f); const big = f.status !== "reference";
      const g = el("g", { class: "pt", "data-f": f.family, tabindex: big ? 0 : -1 }, svg);
      el("circle", { cx: px, cy: py, r: big ? 15 : 10, fill: c, opacity: 0.18, class: "halo" }, g);
      const star = f.proven && f.params_b > (o.bands[1]?.max_b ?? o.bands[0]?.max_b ?? 0);
      const shape = star ? el("path", { d: `M${px},${py - 9}L${px + 2.6},${py - 2.6}L${px + 9},${py - 2.6}L${px + 4},${py + 1.8}L${px + 6},${py + 8.6}L${px},${py + 4.6}L${px - 6},${py + 8.6}L${px - 4},${py + 1.8}L${px - 9},${py - 2.6}L${px - 2.6},${py - 2.6}Z`, fill: c }, g)
        : el("circle", { cx: px, cy: py, r: big ? 6 : 3.6, fill: big ? c : "var(--muted)", stroke: f.status === "current" ? "var(--text)" : "none", "stroke-width": 1.5, opacity: big ? 1 : 0.7 }, g);
      if (!o.settled) { shape.classList.add("pop"); shape.style.animationDelay = `${120 + i * 12}ms`; }
      if (f.scores[o.purpose].n < 2) el("circle", { cx: px, cy: py, r: big ? 9.5 : 6, fill: "none", stroke: c, "stroke-dasharray": "2 2", opacity: 0.8 }, g);
      g.addEventListener("pointerenter", (e) => o.onHover(f, e)); g.addEventListener("pointerleave", () => o.onHover(null));
      g.addEventListener("click", () => o.onClick(f)); g.addEventListener("keydown", (e) => { if (e.key === "Enter") o.onClick(f); });
      nodes.push([f, g, px, py, c, big]);
    });
    // labels: most important first, try right/left/above/below, skip a minor label rather than overlap
    const fits = (b) => b[0] >= m.l && b[2] <= W - m.r && b[1] >= m.t && b[3] <= H - m.b;
    const clash = (b) => placed.some((p) => b[0] < p[2] && p[0] < b[2] && b[1] < p[3] && p[1] < b[3]);
    for (const [f, g, px, py, c, big] of [...nodes].reverse()) {
      if (!big && f.scores[o.purpose].v < 62) continue;
      const name = o.labelOf(f), w = textW(name);
      for (const [tx, ty, an] of [[px + 12, py + 4, "start"], [px - 12, py + 4, "end"], [px, py - 14, "middle"], [px, py + 20, "middle"]]) {
        const x0 = an === "start" ? tx : an === "end" ? tx - w : tx - w / 2; const box = [x0, ty - 11, x0 + w, ty + 3];
        if (fits(box) && !clash(box)) { placed.push(box); const t = el("text", { x: tx, y: ty, "text-anchor": an, class: "plabel", fill: big ? c : "var(--muted)" }, g); t.textContent = name; break; }
      }
    }
    return { svg, count: pts.length };
  }

  // Ranked bars for one purpose; one dot per source so disagreement shows.
  function bars(host, fams, o) {
    host.innerHTML = ""; const r = host.getBoundingClientRect(); const W = Math.max(280, r.width);
    const rows = fams.filter((f) => f.scores[o.purpose]).sort((a, b) => b.scores[o.purpose].v - a.scores[o.purpose].v).slice(0, o.limit || 12);
    const rowH = Math.max(22, Math.min(46, (r.height - 30) / Math.max(rows.length, 1))); const H = rows.length * rowH + 26; const lab = Math.min(220, W * 0.5);
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "bars" }, host); const x = (v) => lab + v / 100 * (W - lab - 58);
    for (const v of [0, 50, 100]) { el("line", { x1: x(v), x2: x(v), y1: 0, y2: H - 18, class: "gridl" }, svg); el("text", { x: x(v), y: H - 4, "text-anchor": "middle", class: "ax" }, svg).textContent = v; }
    rows.forEach((f, i) => {
      const sc = f.scores[o.purpose]; const yy = i * rowH; const c = o.colourOf(f);
      const g = el("g", { class: "row", "data-f": f.family }, svg);
      el("rect", { x: 0, y: yy, width: W, height: rowH, fill: "transparent", class: "bg" }, g);
      el("text", { x: lab - 10, y: yy + rowH / 2 + 4, "text-anchor": "end", fill: "var(--text-2)", "font-size": 12 }, g).textContent = o.labelOf(f, Math.max(8, Math.floor((lab - 12) / 6.1)));
      const bar = el("rect", { x: lab, y: yy + rowH * 0.22, width: Math.max(1, x(sc.v) - lab), height: rowH * 0.56, rx: o.radius, fill: fill(c, 0.75) }, g);
      el("rect", { x: x(sc.v) - 1.5, y: yy + rowH * 0.22, width: 1.5, height: rowH * 0.56, fill: c }, g);
      if (!o.settled) { bar.classList.add("grow"); bar.style.animationDelay = `${i * 40}ms`; }
      for (const [src, v] of Object.entries(sc.src)) { const cxv = x(v), cyv = yy + rowH / 2;
        if (src === "benchlm") el("circle", { cx: cxv, cy: cyv, r: 3.8, fill: "var(--bg)", stroke: "var(--text)", "stroke-width": 1.6 }, g);
        else if (src === "llm-stats") el("rect", { x: cxv - 3.4, y: cyv - 3.4, width: 6.8, height: 6.8, transform: `rotate(45 ${cxv} ${cyv})`, fill: "var(--text)", stroke: "var(--bg)", "stroke-width": 1.2 }, g);
        else el("circle", { cx: cxv, cy: cyv, r: 3.8, fill: "var(--text)", stroke: "var(--bg)", "stroke-width": 1.2 }, g); }
      const t = el("text", { x: x(100) + 8, y: yy + rowH / 2 + 4, "font-family": "var(--font-data)", "font-size": 12, fill: "var(--text)" }, g); t.textContent = sc.v.toFixed(1);
      if (sc.n < 2) el("rect", { x: lab, y: yy + rowH * 0.22, width: Math.max(1, x(sc.v) - lab), height: rowH * 0.56, rx: o.radius, fill: "none", stroke: "var(--st-watch)", "stroke-dasharray": "3 2", opacity: 0.9 }, g);
      g.addEventListener("pointerenter", () => o.onHover && o.onHover(f)); g.addEventListener("pointerleave", () => o.onHover && o.onHover(null));
      g.addEventListener("click", () => o.onClick(f));
    });
    return { rows: rows.length };
  }

  // Sparkline: dithered area under a line, latest point marked; hatched last point when the period is unfinished.
  function spark(svg, values, colour, partialLast) {
    const W = 96, H = 34; svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.innerHTML = "";
    const mx = Math.max(1, ...values); const x = (i) => 2 + i / Math.max(1, values.length - 1) * (W - 6), y = (v) => H - 3 - v / mx * (H - 8);
    const pts = values.map((v, i) => [x(i), y(v)]);
    el("path", { d: `M${pts[0][0]},${H - 2}` + pts.map((p) => `L${p[0]},${p[1]}`).join("") + `L${pts[pts.length - 1][0]},${H - 2}Z`, fill: fill(colour, 0.5) }, svg);
    el("path", { d: pts.map((p, i) => (i ? "L" : "M") + p[0] + "," + p[1]).join(""), fill: "none", stroke: colour, "stroke-width": 1.5 }, svg);
    const last = pts[pts.length - 1]; el("circle", { cx: last[0], cy: last[1], r: 2.6, fill: partialLast ? "var(--surface)" : colour, stroke: colour, "stroke-width": 1.4 }, svg);
  }

  // Horizontal proportion bar (used in glance cards and section mixes)
  function hbar(svg, frac, colour) { svg.setAttribute("viewBox", "0 0 100 10"); svg.setAttribute("preserveAspectRatio", "none"); svg.innerHTML = "";
    el("rect", { x: 0, y: 1, width: 100, height: 8, fill: "var(--line)" }, svg); const b = el("rect", { x: 0, y: 1, width: Math.max(0.5, frac * 100), height: 8, fill: fill(colour, 0.8) }, svg); b.classList.add("grow"); }

  window.Charts = { fill, setStyle, scatter, bars, spark, hbar };
})();
