/* Model Radar prototype chart kit: vanilla JS + SVG, no external assets. Prototype code. */
const NS = "http://www.w3.org/2000/svg";
const STATUS = {
  current: { label: "Running now", color: "#2563eb" }, alert: { label: "Alert", color: "#dc2626" },
  test: { label: "Worth testing", color: "#16a34a" }, watch: { label: "Watching", color: "#d97706" },
  dropped: { label: "Dropped (1 source)", color: "#9333ea" }, ignore: { label: "Ignored", color: "#94a3b8" },
  reference: { label: "Reference (not new)", color: "#cbd5e1" },
};
const SOURCES = { "artificial-analysis": { label: "Artificial Analysis", color: "#7c3aed" },
  benchlm: { label: "BenchLM", color: "#0891b2" }, "llm-stats": { label: "llm-stats", color: "#ea580c" } };
const SHORT = { overall: "Overall", coding: "Coding", agentic: "Agent work", reasoning: "Reasoning", instruction: "Instructions",
  vision: "Images", long_context: "Long docs", video: "Video", stt: "Speech-to-text" };
const BAND_SHORT = { "One RTX 3090": "1× 3090", "One DGX Spark": "1 Spark", "Both Sparks": "2 Sparks" };

function svg(tag, attrs = {}, parent) {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (parent) parent.appendChild(n);
  return n;
}
function h(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v; else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v);
  }
  for (const k of kids.flat()) if (k != null && k !== false) n.appendChild(typeof k === "string" ? document.createTextNode(k) : k);
  return n;
}
const textW = (s, px = 12) => String(s).length * px * 0.56;
function cleanName(label) { return (label || "").replace(/\s*\(.*?\)\s*/g, " ").trim(); }
function score(f, p) { return f && f.scores[p] ? f.scores[p].v : null; }
const fmt = v => (v == null ? "n/a" : Number(v).toFixed(1));
const PURPOSE_ORDER = ["overall", "coding", "agentic", "reasoning", "instruction", "vision", "long_context", "video", "stt"];
const byPurpose = (a, b) => PURPOSE_ORDER.indexOf(a) - PURPOSE_ORDER.indexOf(b);
/* Let long repo names wrap at / - _ . instead of mid-word. */
const breakable = t => String(t || "").replace(/([/\-_.])/g, "$1\u200b");
const clip = (t, n) => (t.length > n ? t.slice(0, n - 1) + "…" : t);
function esc(s) { return String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

const Tip = (() => {
  let node;
  return {
    show(html, x, y) {
      if (!node) { node = h("div", { class: "tip" }); document.body.appendChild(node); }
      node.innerHTML = html; node.style.display = "block";
      const r = node.getBoundingClientRect();
      node.style.left = Math.min(x + 14, window.innerWidth - r.width - 8) + "px";
      node.style.top = (y - r.height - 10 < 8 ? y + 18 : y - r.height - 10) + "px";
    },
    hide() { if (node) node.style.display = "none"; },
  };
})();
function tipFor(f) {
  const rows = Object.entries(f.scores).map(([p, s]) =>
    `<tr><td>${SHORT[p] || p}</td><td><b>${s.v}</b></td><td class="n">${Object.entries(s.src).map(([k, v]) => `${SOURCES[k]?.label || k} ${v}`).join(" · ")}</td></tr>`).join("");
  return `<div class="tt"><b>${esc(cleanName(f.label))}</b><br><span style="color:${STATUS[f.status].color}">● ${STATUS[f.status].label}</span>` +
    (f.params_b ? ` · ${f.params_b}B parameters` : "") + (f.proven ? " · a published recipe runs it on one Spark" : "") +
    `<table>${rows}</table>${f.reasons && f.reasons.length ? `<div class="why">${esc(f.reasons.join("; "))}</div>` : ""}</div>`;
}
function hover(node, f) {
  node.addEventListener("mousemove", e => Tip.show(tipFor(f), e.clientX, e.clientY));
  node.addEventListener("mouseleave", () => Tip.hide());
}

/* Quality against size, with our hardware as shaded bands (Artificial Analysis style scatter). */
function scatter(host, fams, bands, opts = {}) {
  const W = opts.w || 960, H = opts.h || 440, m = { l: 52, r: 18, t: 44, b: 46 };
  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": "Quality against size" }, host);
  const LO = Math.log10(0.8), lx = v => m.l + (Math.log10(Math.max(v, 0.8)) - LO) / (3.1 - LO) * (W - m.l - m.r);
  const ly = v => H - m.b - v / 100 * (H - m.t - m.b);
  const edges = [0.8, ...bands.map(b => b.max_b), 1260];
  const tint = opts.dark ? ["#10233f", "#122a1d", "#2a1f0f", "#2a1216"] : ["#eef4ff", "#effaf2", "#fff7ea", "#fdf0f0"];
  const names = [...bands.map(b => b.label), "Too big"];
  let lastUpper = true;
  edges.slice(0, -1).forEach((a, i) => {
    const x0 = lx(a), bw = lx(edges[i + 1]) - x0;
    svg("rect", { x: x0, y: m.t, width: bw, height: H - m.t - m.b, fill: tint[i] }, s);
    const full = i < bands.length ? `${names[i]} (up to ${bands[i].max_b}B)` : names[i];
    const label = textW(full, 11.5) + 10 < bw ? full : (textW(names[i], 11.5) + 10 < bw ? names[i] : (BAND_SHORT[names[i]] || names[i]));
    const tight = textW(label, 11.5) + 8 > bw, upper = tight && !lastUpper;  // crowded bands alternate rows
    lastUpper = upper;
    const lw = textW(label, 11.5), mid = Math.min(Math.max(x0 + bw / 2, m.l + lw / 2), W - m.r - lw / 2);
    svg("text", { x: mid, y: upper ? m.t - 24 : m.t - 9, class: "band", "text-anchor": "middle" }, s).textContent = label;
  });
  for (const v of [0, 25, 50, 75, 100]) {
    svg("line", { x1: m.l, x2: W - m.r, y1: ly(v), y2: ly(v), class: "grid" }, s);
    svg("text", { x: m.l - 8, y: ly(v) + 4, class: "tick", "text-anchor": "end" }, s).textContent = v;
  }
  for (const v of [1, 3, 10, 30, 100, 300, 1000]) svg("text", { x: lx(v), y: H - m.b + 18, class: "tick", "text-anchor": "middle" }, s).textContent = v + "B";
  svg("text", { x: (W + m.l) / 2, y: H - 8, class: "axis", "text-anchor": "middle" }, s).textContent = "Model size (billions of parameters, log scale)";
  const my = (H - m.b + m.t) / 2;
  svg("text", { x: 14, y: my, class: "axis", "text-anchor": "middle", transform: `rotate(-90 14 ${my})` }, s).textContent = "Overall score (0-100, cross-checked)";
  const order = ["reference", "ignore", "dropped", "watch", "test", "alert", "current"];
  const pts = fams.filter(f => f.params_b && score(f, "overall") != null).sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status));
  const groups = new Map();
  for (const f of pts) {
    const x = lx(f.params_b), y = ly(score(f, "overall")), c = STATUS[f.status].color, big = f.status !== "reference";
    const g = svg("g", { class: "pt" }, s), star = f.proven && bands[1] && f.params_b > bands[1].max_b;
    if (star) svg("path", { d: `M${x},${y - 11} L${x + 3},${y - 3} L${x + 11},${y - 3} L${x + 5},${y + 2} L${x + 7},${y + 10} L${x},${y + 5} L${x - 7},${y + 10} L${x - 5},${y + 2} L${x - 11},${y - 3} L${x - 3},${y - 3} Z`, fill: c, stroke: opts.dark ? "#0b1020" : "#fff", "stroke-width": 1 }, g);
    else svg("circle", { cx: x, cy: y, r: big ? 7 : 4.5, fill: c, stroke: f.status === "current" ? (opts.dark ? "#e2e8f0" : "#0b1f4d") : (opts.dark ? "#0b1020" : "#fff"), "stroke-width": f.status === "current" ? 2.5 : 1, opacity: big ? 1 : 0.85 }, g);
    hover(g, f);
    groups.set(f, { g, x, y, big });
  }
  // Labels: most important first; try right, left, above, below; skip a minor label rather than overlap.
  const placed = [], fits = b => b[0] >= m.l && b[2] <= W - m.r && b[1] >= m.t && b[3] <= H - m.b;
  const clash = b => placed.some(p => b[0] < p[2] && p[0] < b[2] && b[1] < p[3] && p[1] < b[3]);
  for (const f of [...pts].reverse()) {
    const { g, x, y, big } = groups.get(f);
    if (!big && score(f, "overall") <= 60) continue;
    const name = cleanName(f.label), w = textW(name);
    const tries = [[x + 12, y + 4, "start"], [x - 12, y + 4, "end"], [x, y - 13, "middle"], [x, y + 20, "middle"]];
    for (const [tx, ty, anchor] of tries) {
      const x0 = anchor === "start" ? tx : anchor === "end" ? tx - w : tx - w / 2, box = [x0, ty - 11, x0 + w, ty + 3];
      if (fits(box) && !clash(box)) {
        placed.push(box);
        svg("text", { x: tx, y: ty, class: big ? "lbl" : "lbl dim", "text-anchor": anchor }, g).textContent = name;
        break;
      }
    }
  }
  return s;
}

/* One purpose, ranked bars; each source plotted as a dot so disagreement is visible. */
function purposeBars(host, fams, purpose, opts = {}) {
  host.innerHTML = "";
  const rows = fams.filter(f => score(f, purpose) != null).sort((a, b) => score(b, purpose) - score(a, purpose)).slice(0, opts.limit || 12);
  if (!rows.length) { host.appendChild(h("p", { class: "empty" }, "No leaderboard covers this purpose for models that fit our hardware yet.")); return; }
  const W = opts.w || 560, rowH = 30, m = { l: 190, r: 76 }, H = rows.length * rowH + 40;
  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart" }, host);
  const x = v => m.l + v / 100 * (W - m.l - m.r);
  for (const v of [0, 25, 50, 75, 100]) {
    svg("line", { x1: x(v), x2: x(v), y1: 8, y2: H - 22, class: "grid" }, s);
    svg("text", { x: x(v), y: H - 6, class: "tick", "text-anchor": "middle" }, s).textContent = v;
  }
  rows.forEach((f, i) => {
    const y = 12 + i * rowH, sc = f.scores[purpose];
    svg("text", { x: m.l - 10, y: y + 13, class: "rowlbl", "text-anchor": "end" }, s).textContent = clip(cleanName(f.label), 28);
    svg("rect", { x: m.l, y: y + 2, width: x(sc.v) - m.l, height: 16, rx: 3, fill: STATUS[f.status].color, opacity: f.status === "reference" ? 0.5 : 0.9 }, s);
    for (const [src, v] of Object.entries(sc.src)) svg("circle", { cx: x(v), cy: y + 10, r: 4.5, fill: SOURCES[src]?.color || "#111", stroke: opts.dark ? "#121a2e" : "#fff", "stroke-width": 1.5 }, s);
    const t = svg("text", { x: x(100) + 8, y: y + 14, class: "val" }, s);
    t.textContent = fmt(sc.v);
    svg("tspan", { class: sc.n >= 2 ? "ok" : "warn", dx: 6 }, t).textContent = sc.n >= 2 ? `${sc.n} src` : "1 src";
    hover(svg("rect", { x: 0, y, width: W, height: rowH, fill: "transparent" }, s), f);
  });
  return s;
}

function chipColor(v, dark) {
  if (v == null) return "transparent";
  const t = Math.max(0, Math.min(1, (v - 30) / 70));
  return dark ? `rgba(56,189,248,${0.12 + t * 0.6})` : `rgba(37,99,235,${0.08 + t * 0.62})`;
}
function pill(status, dark) {
  const c = STATUS[status].color;
  return h("span", { class: "pill", style: dark ? `background:${c}33;border:1px solid ${c};color:#e2e8f0` : `background:${c}22;color:${c}` }, STATUS[status].label);
}
function showAll(host, total, initial, draw) {
  let open = false;
  const btn = h("button", { class: "more" });
  const sync = () => { btn.textContent = open ? "Show fewer" : `Show all ${total}`; };
  btn.addEventListener("click", () => { open = !open; draw(open ? total : initial); sync(); });
  sync();
  if (total > initial) host.appendChild(btn);
}
/* Sortable score table. */
function scoreTable(host, fams, purposes, opts = {}) {
  let key = "overall", dir = -1, limit = opts.initial || 15;
  const box = h("div", { class: "scroll" }), foot = h("div", { class: "foot" });
  host.innerHTML = ""; host.append(box, foot);
  const rowsAll = () => fams.filter(opts.filter || (() => true));
  const draw = (n = limit) => {
    limit = n; box.innerHTML = "";
    const rows = rowsAll().slice().sort((a, b) => {
      const va = key === "name" ? cleanName(a.label) : key === "size" ? (a.params_b || 0) : (score(a, key) ?? -1);
      const vb = key === "name" ? cleanName(b.label) : key === "size" ? (b.params_b || 0) : (score(b, key) ?? -1);
      return va > vb ? dir : va < vb ? -dir : 0;
    }).slice(0, limit);
    const head = h("tr", {}, ...[["name", "Model"], ["status", "Status"], ["size", "Size"], ...purposes.map(p => [p, SHORT[p]])].map(([k, l]) =>
      h("th", { class: (k === key ? "on " : "") + (["name", "status"].includes(k) ? "" : "num"), onclick: () => { dir = k === key ? -dir : -1; key = k; draw(); } }, l + (k === key ? (dir < 0 ? " ▾" : " ▴") : ""))));
    const body = rows.map(f => h("tr", {},
      h("td", { class: "name" }, cleanName(f.label)),
      h("td", {}, pill(f.status, opts.dark)),
      h("td", { class: "num" }, f.params_b ? f.params_b + "B" : "-"),
      ...purposes.map(p => { const sc = f.scores[p];
        return h("td", { class: "num" }, sc ? h("span", { class: "chip", style: `background:${chipColor(sc.v, opts.dark)}` }, fmt(sc.v), h("sup", { class: sc.n >= 2 ? "ok" : "warn" }, String(sc.n))) : h("span", { class: "chip none" }, "-")); })));
    box.appendChild(h("table", { class: "scores" }, h("thead", {}, head), h("tbody", {}, ...body)));
  };
  draw();
  showAll(foot, rowsAll().length, limit, draw);
}

/* Purpose x model heat map (table-style). */
function heatmap(host, fams, purposes, opts = {}) {
  host.innerHTML = "";
  const all = fams.slice().sort((a, b) => (score(b, "overall") ?? 0) - (score(a, "overall") ?? 0));
  const box = h("div", { class: "scroll" }), foot = h("div", { class: "foot" });
  host.append(box, foot);
  const draw = (n) => {
    box.innerHTML = "";
    const t = h("table", { class: "heat" }, h("thead", {}, h("tr", {}, h("th", {}, "Model"), h("th", {}, "Size"), ...purposes.map(p => h("th", {}, SHORT[p])))));
    const tb = h("tbody");
    all.slice(0, n).forEach(f => {
      tb.appendChild(h("tr", {}, h("td", { class: "name" }, h("span", { class: "dot", style: `background:${STATUS[f.status].color}` }), cleanName(f.label)),
        h("td", { class: "size" }, f.params_b ? f.params_b + "B" : "-"),
        ...purposes.map(p => { const sc = f.scores[p];
          const td = h("td", { style: `background:${chipColor(sc ? sc.v : null, opts.dark)}` }, sc ? fmt(sc.v) : "·");
          if (sc && sc.n < 2) td.classList.add("single");
          hover(td, f);
          return td; })));
    });
    t.appendChild(tb); box.appendChild(t);
  };
  const initial = opts.initial || 16;
  draw(initial);
  showAll(foot, all.length, initial, draw);
}

/* Grouped bars per purpose: what runs now against the best option that fits. Missing scores say n/a. */
function slotBars(host, axes, series, opts = {}) {
  const W = opts.w || 400, lab = 104, rowH = 15, gap = 10, H = axes.length * (series.length * rowH + gap) + 4;
  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart" }, host);
  const x = v => lab + v / 100 * (W - lab - 46);
  let y = 4;
  for (const a of axes) {
    svg("text", { x: lab - 8, y: y + (series.length * rowH) / 2 + 4, class: "rowlbl", "text-anchor": "end" }, s).textContent = SHORT[a] || a;
    for (const se of series) {
      const v = se.values[a];
      if (v != null) {
        svg("rect", { x: lab, y, width: x(100) - lab, height: rowH - 4, rx: 3, class: "track" }, s);
        svg("rect", { x: lab, y, width: x(v) - lab, height: rowH - 4, rx: 3, fill: se.color }, s);
        svg("text", { x: x(100) + 6, y: y + 10, class: "tick" }, s).textContent = fmt(v);
      } else svg("text", { x: lab + 2, y: y + 10, class: "tick" }, s).textContent = "no score yet";
      y += rowH;
    }
    y += gap;
  }
  return s;
}

/* Linear, left-aligned flow from everything new down to decisions. Zero draws no bar. */
function funnel(host, steps, opts = {}) {
  const W = opts.w || 520, rowH = 34, lab = opts.labelW || 130, H = steps.length * rowH + 4, max = Math.max(...steps.map(s => s.n), 1);
  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart" }, host);
  steps.forEach((st, i) => {
    const y = 4 + i * rowH, w = st.n ? Math.max(3, (W - lab - 90) * st.n / max) : 0;
    svg("text", { x: lab - 10, y: y + 18, class: "rowlbl", "text-anchor": "end" }, s).textContent = st.label;
    if (w) svg("rect", { x: lab, y: y + 2, width: w, height: rowH - 12, rx: 4, fill: st.color }, s);
    const t = svg("text", { x: lab + w + 8, y: y + 18, class: "val" }, s);
    t.textContent = st.n;
    if (i && steps[0].n) svg("tspan", { class: "tick", dx: 6 }, t).textContent = `${(100 * st.n / steps[0].n).toFixed(st.n / steps[0].n < 0.1 ? 1 : 0)}%`;
  });
}

function dayStack(host, timeline, opts = {}) {
  const W = opts.w || 520, H = opts.h || 190, m = { l: 34, b: 26, t: 16 }, keys = ["ignore", "watch", "test", "alert"];
  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart" }, host);
  const tot = timeline.map(d => keys.reduce((a, k) => a + (d[k] || 0), 0));
  const top = Math.max(10, Math.ceil(Math.max(...tot, 1) / 10) * 10);
  const yv = v => H - m.b - v / top * (H - m.b - m.t);
  for (const v of [0, top / 2, top]) {
    svg("line", { x1: m.l, x2: W, y1: yv(v), y2: yv(v), class: "grid" }, s);
    svg("text", { x: m.l - 6, y: yv(v) + 4, class: "tick", "text-anchor": "end" }, s).textContent = v;
  }
  const bw = (W - m.l - 6) / timeline.length;
  timeline.forEach((d, i) => {
    let y = H - m.b;
    for (const k of keys) {
      const v = d[k] || 0, hh = v / top * (H - m.b - m.t);
      if (v) svg("rect", { x: m.l + i * bw + 5, y: y - hh, width: bw - 10, height: hh, fill: STATUS[k].color }, s);
      y -= hh;
    }
    svg("text", { x: m.l + i * bw + bw / 2, y: y - 4, class: "tick", "text-anchor": "middle" }, s).textContent = tot[i];
    svg("text", { x: m.l + i * bw + bw / 2, y: H - 8, class: "tick", "text-anchor": "middle" }, s).textContent = d.day.slice(8) + "/" + d.day.slice(5, 7);
  });
}

function legend(keys, cls = "legend") {
  return h("div", { class: cls }, ...keys.map(k => k === "proven"
    ? h("span", {}, h("b", { class: "star" }, "★"), "too big by our maths, but a published recipe runs it on one Spark (heavily compressed)")
    : h("span", {}, h("i", { style: `background:${(STATUS[k] || SOURCES[k]).color}` }), (STATUS[k] || SOURCES[k]).label)));
}
function scatterLegend(fams, bands) {
  const shown = fams.filter(f => f.params_b && score(f, "overall") != null), present = new Set(shown.map(f => f.status));
  const keys = Object.keys(STATUS).filter(k => present.has(k));
  if (shown.some(f => f.proven && bands[1] && f.params_b > bands[1].max_b)) keys.push("proven");
  return legend(keys);
}
function modelsCount(c) { return c.new - (c.recipes || 0) - (c.engines || 0) - (c.people || 0) - (c.x || 0); }
function headline(DATA) {
  const pool = DATA.families.filter(f => !["reference", "current"].includes(f.status) && score(f, "overall") != null)
    .sort((a, b) => score(b, "overall") - score(a, "overall"));
  return pool[0] || null;
}
