/* Model Radar console prototype: state, routes, views and layers. Real data from one radar run (data.js).
   Marks and the compare tray are kept in this browser only (preview). Prototype code. */
(() => {
  const D = window.RADAR;
  const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  // Outside links come from scraped pages: only an http(s) address with a host and no user name or password may become
  // a link ("#" otherwise), so a javascript: or data: link in the data can never run (catalog review, 20/12).
  const webUrl = (u) => { const s = String(u ?? "").trim(); if (!/^https?:\/\/[^\s/?#@]+/i.test(s) || /[\u0000-\u0020\u007f]/.test(s)) return "#";
    try { const p = new URL(s); return (p.protocol === "http:" || p.protocol === "https:") && !p.username && !p.password ? s : "#"; } catch { return "#"; } };
  const h = (html) => { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstElementChild; };
  const store = { get(k, d) { try { return JSON.parse(localStorage.getItem("radar." + k)) ?? d; } catch { return d; } }, set(k, v) { try { localStorage.setItem("radar." + k, JSON.stringify(v)); } catch {} } };
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  // Inside the Hermes plugin the page runs in a sandboxed frame, which cannot open windows: a web link asks the
  // plugin to open it (the plugin opens web addresses only). In a normal browser tab links behave as usual.
  if (window.parent !== window) {
    document.addEventListener("click", (e) => {
      const a = e.target.closest && e.target.closest("a[href]");
      if (!a || !/^https?:/i.test(a.href)) return;
      e.preventDefault();
      parent.postMessage({ type: "model-radar:open", url: a.href }, "*");
    }, true);
  }
  const fmt = (n) => Number(n).toLocaleString("en-GB");
  const fmtK = (n) => (n >= 10000 ? (n / 1000).toFixed(n >= 100000 ? 0 : 1) + "k" : fmt(n));
  const short = (s, n) => (s.length > n ? s.slice(0, n - 1) + "…" : s);
  const clean = (s) => String(s || "").replace(/\s*\(.*?\)\s*/g, " ").trim();
  const say = (r) => String(r || "").replace(/^new quantized of the (.*) model( from trusted quantiser (.*))?$/, (m, a, b, c) => `New compressed build of the ${a} model${c ? ", from trusted quantiser " + c : ""}`).replace(/^new adapter of the (.*) model$/, "New add-on (adapter) for the $1 model").replace(/^new finetune of the (.*) model$/, "New finetune of the $1 model").replace(/low-signal variant of a current model \(stranger, little traction\)/, "Low signal: a stranger's variant of a model we run, little traction").replace(/^low signal: unknown author and little traction$/, "Low signal: unknown author, little traction");

  const LOOKS = {
    instrument: { name: "Instrument", line: "A radar instrument: dithered charts, a sweeping scope, condensed caps. Pick an ink below.", fill: "dither", sw: "" },
    riso: { name: "Riso", line: "A two-ink print. Fluoro pink and riso blue, halftone charts, serif headlines.", fill: "halftone", sw: "radial-gradient(#ff4fa3 1.6px,transparent 2px) 0 0/7px 7px,radial-gradient(#4a90ff 1.6px,transparent 2px) 3px 3px/7px 7px,#121014" },
    aurora: { name: "Aurora", line: "Frosted glass over a slow aurora. Smooth gradients, soft light, geometric type.", fill: "gradient", sw: "radial-gradient(60% 80% at 20% 80%,#7c5cff,transparent),radial-gradient(60% 70% at 80% 20%,#22d3ee,transparent),radial-gradient(50% 60% at 60% 90%,#f472b6,transparent),#06050b" },
  };
  const INKS = {
    amber: { name: "Amber", line: "Warm CRT amber on near-black; cream paper in light mode.", dark: ["#0a0705", "#ffb21e", "#ff6b3d"], light: ["#f2ebe0", "#b25c00", "#c2410c"] },
    ice: { name: "Ice", line: "Cool radar blue on deep navy; pale steel in light mode.", dark: ["#04080e", "#5fd0ff", "#9fb0ff"], light: ["#e8eef4", "#0b67a0", "#4a53c8"] },
    graphite: { name: "Graphite", line: "Near-monochrome with one ultramarine accent and a safety-orange flag.", dark: ["#0a0a0b", "#7088ff", "#ff6a33"], light: ["#f1f1ef", "#2440e0", "#e0541a"] },
  };
  const inkSwatch = (k, mode) => { const [bg, a, b] = INKS[k][mode === "light" ? "light" : "dark"];
    return `radial-gradient(circle at 68% 34%,${a} 0 7%,transparent 8%),repeating-radial-gradient(circle at 68% 34%,transparent 0 8px,${a}55 8px 9px),linear-gradient(135deg,transparent 60%,${b}33),${bg}`; };
  const STATUS = { current: "Running now", test: "Worth testing", watch: "Watching", dropped: "Dropped (1 source)", ignore: "Ignored", reference: "Reference, not new", alert: "Alert", running: "Running now", other: "Other", part: "Part of a model" };
  const stKey = (s) => ({ running: "current", reference: "ignore", other: "ignore", dropped: "drop", part: "ignore" }[s] || s);
  const SRC = { "artificial-analysis": "Artificial Analysis", benchlm: "BenchLM", "llm-stats": "llm-stats" };
  const PL = { overall: "Overall", coding: "Coding", agentic: "Agent work", reasoning: "Reasoning", instruction: "Instructions", vision: "Images", long_context: "Long docs", video: "Video", stt: "Speech-to-text" };
  const REL = { quant: "Quant", finetune: "Finetune", merge: "Merge", adapter: "Adapter", original: "Original", part: "Part of a model" };
  const bandColour = (i) => ["--st-current", "--st-test", "--st-watch"][i % 3];
  const BOX = D.customHardware ? { ...D.boxLabels, ...D.fitLabels } :
    { spark: "Spark", spark_pair: "2 Sparks", rig_single: "3090", rig_dual: "2×3090", decision: "Decision" };
  const SLOTNAME = Object.fromEntries(D.slots.map((s) => [s.id, s.label]));
  const fam = Object.fromEntries(D.families.map((f) => [f.family, f]));
  const groupOf = Object.fromEntries(D.groups.map((g) => [g.key, g]));
  const variantById = Object.fromEntries(D.variants.map((v) => [v.id, v]));
  const models = D.variants.length;
  const ICON = {
    overview: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4.5"/><path d="M12 12 18.5 5.5"/></svg>',
    leaderboard: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/></svg>',
    variants: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="m12 3 9 5-9 5-9-5 9-5Z"/><path d="m3 13 9 5 9-5"/></svg>',
    watchlist: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></svg>',
    teams: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0M16 4.5a3.5 3.5 0 0 1 0 7M21.5 20a6.5 6.5 0 0 0-4-6"/></svg>',
    sources: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 5h16M4 12h16M4 19h10"/><circle cx="19" cy="19" r="2"/></svg>',
    engines: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="6" y="6" width="12" height="12" rx="2"/><rect x="9.5" y="9.5" width="5" height="5"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/></svg>',
    search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
    yes: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><path d="m5 12 5 5 9-10"/></svg>',
    no: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><path d="M6 6l12 12M18 6 6 18"/></svg>',
    out: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg>',
  };
  const ALT = (D.engine_catalogue || []).filter((e) => !(e.in_use || []).length);
  const NAV = [
    { id: "overview", label: "Overview", title: "Overview", sub: `What changed since ${D.since.slice(0, 10)}, and whether anything beats what each machine runs` },
    { id: "leaderboard", label: "Leaderboard", title: "Leaderboard", sub: "Cross-checked scores, every leaderboard lined up on one scale, judged against our hardware", subs: [["chart", "Chart"], ["table", "Table"]] },
    { id: "variants", label: "Variants & recipes", title: "Variants & recipes", sub: "Every model upload this week; recipes and measured speeds from six sources", subs: [["variants", "Variants", D.variants.length], ["recipes", "Recipes", D.recipesAll.length]], count: D.variants.length },
    { id: "engines", label: "Engines", title: "Engines", sub: "What each machine runs, the alternatives, and measured speeds", subs: [["running", "Running now"], ["alternatives", "Alternatives", ALT.length]], count: (D.engine_catalogue || []).length },
    { id: "watchlist", label: "Watchlist", title: "Watchlist", sub: "What the radar wants you to look at, and why the rest was set aside", count: D.tests.length + D.watch.length },
    { id: "teams", label: "Teams", title: "Teams", sub: "The best local option for each lead's work, from the cross-checked scores" },
    { id: "sources", label: "Sources & rules", title: "Sources & rules", sub: "Where the data comes from, and the rules that decide each verdict" },
  ];
  const S = { view: "overview", sub: { leaderboard: "chart", variants: "variants", engines: "running" }, purpose: "overall", colourBy: "status", fitsOnly: true,
    tableFilter: "fits", sort: ["overall", -1], marks: store.get("marks", {}), compare: store.get("compare", []), type: store.get("type", "all"),
    vf: { q: "", base: "", type: "", verdict: "", hideLow: false }, open: {}, more: {}, rf: { q: "", measured: false }, ignoredReason: "", mpurpose: "" };
  let settled = false;
  const TYPE_ORDER = ["llm", "image", "video", "stt", "tts", "embeddings", "classifier", "vision", "audio", "other"];
  const TYPE_SHORT = { llm: "Language", image: "Image", video: "Video", stt: "Transcription", tts: "Voice", embeddings: "Embeddings", classifier: "Classifiers", vision: "Vision", audio: "Audio", other: "Other" };
  const TYPE_SLOTS = { llm: ["swarm", "deep", "pair", "rig-main", "rig-aux", "decision"], stt: ["stt"], tts: ["tts"], image: ["image"], video: ["video"], embeddings: ["embeddings"], classifier: ["decision"] };
  const TICON = {
    all: '<path d="M4 6h16M4 12h16M4 18h16"/>', llm: '<path d="M4 5h16v10H9l-5 4z"/>', image: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 16 5-5 5 5 3-3 5 5"/><circle cx="16" cy="9" r="1.5"/>',
    video: '<rect x="3" y="6" width="13" height="12" rx="2"/><path d="m16 10 5-3v10l-5-3"/>', stt: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
    tts: '<path d="M4 9v6h4l5 4V5L8 9z"/><path d="M16 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11"/>', embeddings: '<circle cx="6" cy="7" r="2"/><circle cx="17" cy="6" r="2"/><circle cx="12" cy="17" r="2"/><path d="M8 8l3 7M15 7l-2 8"/>',
    classifier: '<path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6z"/><path d="m9 12 2 2 4-4"/>', vision: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
    audio: '<path d="M3 12h2l2-6 4 12 3-9 2 3h5"/>', other: '<circle cx="6" cy="12" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="18" cy="12" r="1.5"/>' };
  const ticon = (k) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">${TICON[k] || TICON.other}</svg>`;
  const typeOfTitle = (t) => (variantById[t] && variantById[t].type) || "other";
  const inType = (row) => S.type === "all" || (row.type || typeOfTitle(row.title || row.id)) === S.type;
  const typedVariants = () => D.variants.filter((v) => S.type === "all" || v.type === S.type);

  /* ---------- theme ---------- */
  function themeObj() {
    const H = document.documentElement;
    return { look: H.dataset.look, light: H.dataset.mode === "light", accent: css("--accent"), accent2: css("--accent-2"), line: H.dataset.mode === "light" ? css("--text-2") : "#ffffff",
      text: css("--text"), text2: css("--text-2"), muted: css("--muted"), mutedHex: css("--muted"), surface: css("--bg"), fontUi: css("--font-ui"), fontData: css("--font-data"),
      st: { test: css("--st-test"), watch: css("--st-watch"), ignore: css("--st-ignore"), alert: css("--st-alert"), current: css("--st-current") } };
  }
  function applyTheme(look, mode, motion, ink) {
    const H = document.documentElement;
    if (look) H.dataset.look = look; if (mode) H.dataset.mode = mode; if (motion) H.dataset.motion = motion; if (ink) H.dataset.ink = ink;
    store.set("look", H.dataset.look); store.set("mode", H.dataset.mode); store.set("motion", H.dataset.motion); store.set("ink", H.dataset.ink);
    Charts.setStyle(LOOKS[H.dataset.look].fill, $("#patterns"));
    FX.theme(H.dataset.look, getComputedStyle(H), H.dataset.mode === "light"); FX.motion(H.dataset.motion !== "off");
    $("#modeSwitch").setAttribute("aria-checked", H.dataset.mode === "light" ? "false" : "true");
    $("#motionSwitch") && $("#motionSwitch").setAttribute("aria-checked", H.dataset.motion !== "off" ? "true" : "false");
    $$(".lookcard").forEach((b) => b.setAttribute("aria-pressed", b.dataset.look === H.dataset.look ? "true" : "false"));
    $$(".inkcard").forEach((b) => { b.setAttribute("aria-pressed", H.dataset.look === "instrument" && b.dataset.ink === H.dataset.ink ? "true" : "false"); b.querySelector(".sw").style.background = inkSwatch(b.dataset.ink, H.dataset.mode); });
    const ic = $(".lookcard[data-look='instrument'] .sw"); if (ic) ic.style.background = inkSwatch(H.dataset.ink, H.dataset.mode);
    settled = false; render();
  }
  function grain() {
    const c = document.createElement("canvas"); c.width = c.height = 160; const g = c.getContext("2d"); const im = g.createImageData(160, 160);
    for (let i = 0; i < im.data.length; i += 4) { const v = Math.random() * 255; im.data[i] = im.data[i + 1] = im.data[i + 2] = v; im.data[i + 3] = 255; }
    g.putImageData(im, 0, 0); document.documentElement.style.setProperty("--grain-url", `url(${c.toDataURL()})`);
  }
  function brandMark() {
    const c = $("#brandMark"); const g = c.getContext("2d"); c.width = c.height = 60; let a = 0, raf = 0;
    const loop = () => { const ac = css("--accent"); g.clearRect(0, 0, 60, 60); g.strokeStyle = ac; g.globalAlpha = 0.45; g.lineWidth = 1.5;
      for (const r of [9, 18, 27]) { g.beginPath(); g.arc(30, 30, r, 0, Math.PI * 2); g.stroke(); }
      const grd = g.createConicGradient ? g.createConicGradient(a - 1.2, 30, 30) : null;
      if (grd) { grd.addColorStop(0, "transparent"); grd.addColorStop(0.19, ac); grd.addColorStop(0.2, "transparent"); g.globalAlpha = 0.8; g.fillStyle = grd; g.beginPath(); g.arc(30, 30, 28, 0, Math.PI * 2); g.fill(); }
      g.globalAlpha = 1; g.fillStyle = ac; g.fillRect(29, 29, 2, 2);
      a += 0.03; if (document.documentElement.dataset.motion !== "off" && !matchMedia("(prefers-reduced-motion: reduce)").matches) raf = requestAnimationFrame(loop); };
    loop(); return () => { cancelAnimationFrame(raf); loop(); };
  }

  /* ---------- routing ---------- */
  function go(view, sub) { location.hash = "#/" + view + (sub ? "/" + sub : ""); }
  function parse() { const [, v, s] = location.hash.split("/"); const n = NAV.find((x) => x.id === v) ? v : "overview"; S.view = n; if (s && NAV.find((x) => x.id === n).subs) S.sub[n] = s; }
  function nav() {
    const box = $("#nav"); box.innerHTML = '<div class="marker"></div>';
    for (const n of NAV) {
      const a = h(`<a href="#/${n.id}" data-v="${n.id}">${ICON[n.id]}<span>${n.label}</span>${n.count ? `<span class="count">${fmt(n.count)}</span>` : ""}</a>`); box.append(a);
      if (n.subs) { const sub = h('<div class="sub"></div>'); for (const [id, l, c] of n.subs) sub.append(h(`<a href="#/${n.id}/${id}" data-v="${n.id}" data-s="${id}">${l}${c ? `<span class="count">${c}</span>` : ""}</a>`)); box.append(sub); sub.hidden = true; }
    }
  }
  function placeMarker() {
    const cur = $(`#nav > a[data-v="${S.view}"]`); const m = $("#nav .marker"); if (!cur || !m) return;
    m.style.transform = `translateY(${cur.offsetTop}px)`; m.style.height = cur.offsetHeight + "px";
  }
  function tabs(n) {
    if (!n.subs) return "";
    return `<div class="seg tabs" role="tablist"><span class="seg-mark"></span>${n.subs.map(([id, l, c]) => `<button role="tab" data-sub="${id}" aria-selected="${S.sub[n.id] === id}">${l}${c ? ` <span class="num" style="opacity:.7">${c}</span>` : ""}</button>`).join("")}</div>`;
  }
  function segMark(seg) { const on = seg.querySelector('[aria-selected="true"]'), m = seg.querySelector(".seg-mark"); if (!on || !m) return; m.style.width = on.offsetWidth + "px"; m.style.transform = `translateX(${on.offsetLeft - 3}px)`; }
  function render() {
    parse(); const n = NAV.find((x) => x.id === S.view);
    $$("#nav > a").forEach((a) => a.setAttribute("aria-current", a.dataset.v === S.view ? "page" : "false"));
    $$("#nav .sub").forEach((s) => { s.hidden = !s.querySelector(`[data-v="${S.view}"]`); });
    $$("#nav .sub a").forEach((a) => a.setAttribute("aria-current", a.dataset.v === S.view && a.dataset.s === S.sub[S.view] ? "true" : "false"));
    requestAnimationFrame(placeMarker);
    $("#topTitle").textContent = n.title; $("#topSub").textContent = n.sub;
    const t = $("#topTabs"); t.innerHTML = tabs(n);
    t.querySelectorAll("[data-sub]").forEach((b) => b.addEventListener("click", () => go(n.id, b.dataset.sub)));
    const seg = t.querySelector(".seg"); if (seg) requestAnimationFrame(() => segMark(seg));
    typebar();
    const view = $("#view"); view.innerHTML = ""; document.body.removeAttribute("data-settled");
    const rb = $("#routebar"); rb.classList.remove("run"); void rb.offsetWidth; rb.classList.add("run");
    const page = VIEWS[S.view](view); if (page) page.classList.add("enter");
    clearTimeout(render.t); render.t = setTimeout(() => { settled = true; document.body.dataset.settled = "1"; }, 1300);
  }

  function anchorName(p) {
    const a = (D.anchors || {})[p];
    if (!a) return "its leaderboard";
    const [s, sub] = a;
    return (SRC[s] || s) + (sub && sub !== p && sub !== "overall" ? " " + sub.replace(/-/g, " ").toUpperCase() : "");
  }

  function typebar() {
    const bar = $("#typebar");
    const show = ["overview", "watchlist", "leaderboard"].includes(S.view) || (S.view === "variants" && S.sub.variants !== "recipes");
    bar.hidden = !show;
    if (!show) return;
    const counts = {};
    D.variants.forEach((v) => (counts[v.type] = (counts[v.type] || 0) + 1));
    if (S.type !== "all" && !counts[S.type]) S.type = "all";
    const keys = TYPE_ORDER.filter((k) => counts[k]);
    bar.innerHTML = `<span class="lbl">Model type</span><div class="types" role="tablist" aria-label="Model type">${[["all", "All", D.variants.length], ...keys.map((k) => [k, TYPE_SHORT[k], counts[k]])]
      .map(([k, l, n]) => `<button role="tab" data-t="${k}" aria-selected="${S.type === k}" title="${esc(k === "all" ? "Every type" : (D.typeLabels || {})[k] || l)}">${ticon(k)}<span>${l}</span><b class="num">${n}</b></button>`).join("")}</div>`;
    bar.querySelectorAll("[data-t]").forEach((b) => b.addEventListener("click", () => { S.type = b.dataset.t; store.set("type", S.type); render(); }));
  }

  /* ---------- small builders ---------- */
  const pill = (k, label) => `<span class="pill st-${stKey(k)}"><i></i>${esc(label || STATUS[k] || k)}</span>`;
  const markBtns = (id) => `<button class="iconbtn" data-mark="${esc(id)}" data-val="yes" aria-pressed="${S.marks[id] === "yes"}" title="Worth it">${ICON.yes}</button><button class="iconbtn no" data-mark="${esc(id)}" data-val="no" aria-pressed="${S.marks[id] === "no"}" title="Not worth it">${ICON.no}</button>`;
  function bindMarks(root) {
    root.querySelectorAll("[data-mark]").forEach((b) => b.addEventListener("click", (e) => {
      e.stopPropagation(); const id = b.dataset.mark, val = b.dataset.val, prev = S.marks[id];
      if (prev === val) delete S.marks[id]; else S.marks[id] = val; store.set("marks", S.marks); syncMarks(id);
      toast(S.marks[id] ? `Marked ${short(id.split("/").pop(), 34)} as ${val === "yes" ? "worth it" : "not worth it"}` : "Mark removed", () => { if (prev) S.marks[id] = prev; else delete S.marks[id]; store.set("marks", S.marks); syncMarks(id); });
    }));
  }
  function syncMarks(id) { $$(`[data-mark="${CSS.escape(id)}"]`).forEach((b) => b.setAttribute("aria-pressed", S.marks[id] === b.dataset.val ? "true" : "false")); }
  function colourOf(f) {
    if (S.colourBy === "box") {
      const band = D.bands.findIndex((b) => f.params_b <= b.max_b);
      return css(band < 0 && !f.proven ? "--st-alert" : bandColour(f.proven ? 1 : band));
    }
    return css("--st-" + stKey(f.status === "current" ? "current" : f.status)) || css("--muted");
  }
  const srcColour = (s) => ({ "artificial-analysis": css("--src-aa"), benchlm: css("--src-blm"), "llm-stats": css("--src-lls") }[s] || css("--muted"));
  const SRC_SHAPE = { "artificial-analysis": "dot", benchlm: "ring", "llm-stats": "diamond" };
  const srcKey = (s) => `<span><i class="sw src-${SRC_SHAPE[s]}"></i>${SRC[s]}</span>`;
  const chartTip = (() => { let n; return (html, e) => { if (!n) { n = h('<div class="tip charttip" style="position:fixed;z-index:30;pointer-events:none;min-width:200px;max-width:300px;padding:9px 11px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--bg) 95%,transparent);border:1px solid var(--line-2);font-size:12px;box-shadow:var(--shadow)"></div>'); document.body.append(n); }
    if (!html) { n.style.display = "none"; return; } n.innerHTML = html; n.style.display = "block"; const r = n.getBoundingClientRect();
    n.style.left = Math.min(e.clientX + 14, innerWidth - r.width - 8) + "px"; n.style.top = Math.max(8, e.clientY - r.height - 12) + "px"; }; })();
  const famTip = (f) => `<b style="display:block;font-size:13px;margin-bottom:4px">${esc(clean(f.label))}</b>${pill(f.status)} ${f.params_b ? `<span class="muted num">${f.params_b}B</span>` : ""}
    <table style="margin-top:6px;border-collapse:collapse;width:100%">${Object.entries(f.scores).map(([p, s]) => `<tr><td class="muted" style="padding:1px 8px 1px 0">${PL[p] || p}</td><td class="num">${s.v.toFixed(1)}</td><td class="muted" style="padding-left:8px;font-size:11px">${s.n} src</td></tr>`).join("")}</table>`;

  function countUp(node, to, dur = 900) {
    if (document.documentElement.dataset.motion === "off" || matchMedia("(prefers-reduced-motion: reduce)").matches || settled) { node.textContent = fmt(to); return; }
    const t0 = performance.now(); const step = (t) => { const k = Math.min(1, (t - t0) / dur); node.textContent = fmt(Math.round(to * (1 - Math.pow(1 - k, 3)))); if (k < 1) requestAnimationFrame(step); }; requestAnimationFrame(step);
  }

  /* ---------- views ---------- */
  const VIEWS = {};
  VIEWS.overview = (root) => {
    const V = typedVariants(), typed = S.type !== "all";
    const tl = D.timeline; const perDay = (pred) => tl.map((d) => V.filter((v) => v.created === d.day && pred(v)).length);
    const tests = D.tests.filter(inType), watch = D.watch.filter(inType);
    const ours = V.filter((v) => groupOf[v.group]?.slot); const fitsRecipes = D.recipesAll.filter((r) => r.fits).length;
    const vcount = (k) => V.filter((v) => v.verdict === k).length;
    const page = h('<div class="page p-overview"></div>'); root.append(page);
    const kpis = h('<div class="kpis"></div>'); page.append(kpis);
    const label = typed ? TYPE_SHORT[S.type].toLowerCase() : "";
    const testKinds = (() => { const k = { confirmed: 0, one: 0, claim: 0, soft: 0 }; tests.forEach((t) => { const f = t.flags || []; if (f.includes("confirmed")) k.confirmed++; else if (f.includes("one-source")) k.one++; else if (f.includes("claim-only")) k.claim++; else if (f.includes("reputation") || f.includes("traction")) k.soft++; }); const p = []; if (k.confirmed) p.push(`${k.confirmed} confirmed`); if (k.one) p.push(`${k.one} ahead on one source`); if (k.claim) p.push(`${k.claim} on a published claim`); if (k.soft) p.push(`${k.soft} on reputation or traction`); return p.join(", ") || "nothing yet"; })();
    [[typed ? `New ${label} uploads` : "New models this week", V.length,
      typed ? `of ${D.variants.length} model uploads this week` : `+ ${D.recipesAll.length} recipes, ${D.engines.length} engines`, perDay(() => true), css("--accent"), "variants"],
     ["Worth testing", vcount("test"), testKinds, perDay((v) => v.verdict === "test"), css("--st-test"), "watchlist"],
     ["Watching", vcount("watch"), "waiting on evidence", perDay((v) => v.verdict === "watch"), css("--st-watch"), "watchlist"],
     ["Variants of our models", ours.length, `of ${V.length} uploads shown`, perDay((v) => !!groupOf[v.group]?.slot), css("--st-current"), "variants"],
     ["Recipes that fit", fitsRecipes, `of ${D.recipesAll.length} from six sources`, null, css("--accent-2"), "variants/recipes"]].forEach(([l, v, c, ser, col, to]) => {
      const k = h(`<button class="panel kpi spot"><span class="lab">${l}</span><span class="val num">0</span><svg class="spark"></svg><span class="cap">${esc(c)}</span><span class="go">Open →</span></button>`);
      k.addEventListener("click", () => location.hash = "#/" + to); kpis.append(k); countUp(k.querySelector(".val"), v);
      if (ser) Charts.spark(k.querySelector("svg"), ser, col, tl[tl.length - 1].partial); else { const s = k.querySelector("svg"); s.setAttribute("viewBox", "0 0 96 34"); s.innerHTML = `<rect x="2" y="14" width="92" height="8" fill="var(--line)"/><rect x="2" y="14" width="${92 * v / Math.max(1, D.recipesAll.length)}" height="8" fill="${Charts.fill(col, 0.8)}"/>`; }
    });
    // machines: one row (Sahil: every page fits the window); a switch between language and media machines;
    // quality, speed and context per machine (18/12 (d)); the type bar shows only its machines
    const isMedia = (s) => s.modality && s.modality !== "llm";
    if (!S.rack) S.rack = "llm";
    const shownSlots = D.slots.filter((s) => typed ? (TYPE_SLOTS[S.type] || []).includes(s.id) : S.rack === "media" ? isMedia(s) : !isMedia(s));
    const L = D.live || [], bad = L.filter((l) => l.match === false), quiet = L.filter((l) => l.status !== "ok");
    const liveChip = L.length ? `<button class="pill ${bad.length ? "st-alert" : quiet.length ? "st-watch" : "st-current"} livechip" data-go="sources" title="${esc(L.map((l) => `${l.label}: ${l.status !== "ok" ? liveWhy(l) : l.match ? "agrees" : "serves " + l.serving}`).join("\n"))}"><i></i>Servers: ${L.length - quiet.length} of ${L.length} checked${bad.length ? ` · ${bad.length} serves something else` : ""}</button>` : "";
    const rackSeg = typed ? "" : `<div class="seg" id="rackSeg"><span class="seg-mark"></span><button data-r="llm" aria-selected="${S.rack === "llm"}">Language models</button><button data-r="media" aria-selected="${S.rack === "media"}">Image, voice and more</button></div>`;
    const rack = h(`<section class="panel rack"><div class="hd"><h2>Machines</h2>${rackSeg}${liveChip}<span class="cap">${S.rack === "media" && !typed ? "Each purpose: what runs, its score and rank among open models that fit" : "Quality: lined-up score and rank among options that fit · Speed: tok/s · Context: served"}. Click for the full verdict.</span></div><div class="slots" style="--cols:${Math.max(5, shownSlots.length)}">${shownSlots.map((s) => machineCard(s)).join("")}${shownSlots.length ? "" : `<div class="empty"><b>No machine runs ${esc(label)} models</b>Uploads of this type are tracked under Variants.</div>`}</div></section>`);
    page.append(rack);
    rack.querySelectorAll("[data-slot]").forEach((b) => b.addEventListener("click", () => peekSlot(b.dataset.slot)));
    rack.querySelectorAll("[data-go]").forEach((b) => b.addEventListener("click", () => go(b.dataset.go)));
    const rs = rack.querySelector("#rackSeg");
    if (rs) { requestAnimationFrame(() => segMark(rs)); rs.addEventListener("click", (e) => { const x = e.target.closest("[data-r]"); if (!x || x.dataset.r === S.rack) return; S.rack = x.dataset.r; render(); }); }

    // scope
    const sp = h(`<section class="panel scope-panel spot"><div class="hd"><h2>This week on the radar</h2><span class="cap">One contact per upload${typed ? ` (${esc(label)} only)` : ""}. Centre = worth testing, edge = ignored. One sector per day, clockwise from the top.</span><div class="r"><span class="count-pill">${V.length} models</span></div></div><div class="bd"><div class="scope-wrap"><div class="scope" id="scope"></div><div class="legendcol"></div></div></div></section>`);
    page.append(sp);
    const lg = sp.querySelector(".legendcol");
    lg.innerHTML = [["test", "Worth testing"], ["watch", "Watching"], ["ignore", "Ignored"]].map(([k, l]) => `<div class="lg"><span class="dot" style="background:var(--st-${k})"></span>${l}<b>${vcount(k)}</b></div>`).join("") +
      `<div class="note">The sweep lights each contact as it passes, then it fades, like a real scope. Hover a contact for the reason; click to open it.</div>
       <div class="note"><b class="t2">${fmt(V.filter((v) => v.relation === "quant").length)}</b> quants · <b class="t2">${fmt(V.filter((v) => v.relation === "finetune").length)}</b> finetunes · <b class="t2">${fmt(V.filter((v) => v.relation === "original").length)}</b> new models · <b class="t2">${fmt(V.filter((v) => ["adapter", "part", "merge"].includes(v.relation)).length)}</b> other</div>`;
    const days = D.timeline.map((d) => d.day);
    const scope = Scope($("#scope"), { items: V, days, esc, say, partial: !!D.timeline.at(-1)?.partial, cls: (k) => "st-" + stKey(k), label: (k) => STATUS[k], open: (id) => peekVariant(id) });
    scope.setTheme(themeObj());
    // needs your eyes
    const eyes = h(`<section class="panel eyes-panel"><div class="hd"><h2>Needs your eyes</h2><span class="cap">Worth testing first, then the strongest on watch${typed ? ` · ${esc(label)}` : ""}</span><div class="r"><a class="btn sm ghost" href="#/watchlist" title="Open the watchlist">All ${tests.length + watch.length} →</a></div></div><div class="bd scroll"><div class="list"></div></div></section>`);
    page.append(eyes); const list = eyes.querySelector(".list");
    const rows = [...tests.map((t) => ["test", t]), ...watch.slice(0, 5).map((t) => ["watch", t])];
    list.innerHTML = rows.length ? rows.map(([k, t], i) => `${i === 0 && tests.length ? '<div class="subhead">Worth testing <b>' + tests.length + "</b></div>" : ""}${i === tests.length ? '<div class="subhead">Watching <b>' + watch.length + "</b></div>" : ""}
      <div class="lrow" data-id="${esc(t.title)}" style="--c:var(--st-${k})"><span class="edge"></span><div style="min-width:0"><div class="t">${esc(t.title.split("/").pop())} <small>${esc(t.title.split("/")[0])}</small></div><div class="m" title="${esc(say((t.why || (t.reasons || []).slice(-1)[0])))}">${esc((t.slots || []).map((s) => (SLOTNAME[s] || s).split("(")[0].trim()).join(", "))}${t.slots?.length ? " · " : ""}${esc(say((t.why || (t.reasons || []).slice(-1)[0])))}</div></div><div class="acts">${markBtns(t.title)}</div></div>`).join("")
      : `<div class="empty"><b>Nothing to look at for ${esc(label)}</b>No ${esc(label)} upload is worth testing or on watch this week.</div>`;
    list.querySelectorAll(".lrow").forEach((r) => r.addEventListener("click", () => peekVariant(r.dataset.id)));
    bindMarks(list);
    page.querySelectorAll(".spot").forEach(spot);
    return page;
  };

  VIEWS.leaderboard = (root) => (S.type !== "all" && S.type !== "llm" ? boardMedia(root) : S.sub.leaderboard === "table" ? boardTable(root) : boardChart(root));
  function boardToolbar() {
    return `<div class="toolbar"><span class="lbl">Purpose</span><div class="seg" id="purposeSeg"><span class="seg-mark"></span>${D.purposes.map((p) => `<button data-p="${p}" aria-selected="${S.purpose === p}">${PL[p]}</button>`).join("")}</div>
      <span class="lbl" style="margin-left:6px">Colour by</span><div class="seg" id="colourSeg"><span class="seg-mark"></span>${[["status", "Status"], ["box", "Where it fits"]].map(([k, l]) => `<button data-c="${k}" aria-selected="${S.colourBy === k}">${l}</button>`).join("")}</div>
      <label class="toggle" style="margin-left:auto"><button class="tgl" role="switch" id="fitsSwitch" aria-checked="${S.fitsOnly}" aria-label="Fits our hardware only"></button>Fits our hardware only</label></div>`;
  }
  function boardChart(root) {
    const page = h(`<div class="page p-board">${boardToolbar()}
      <section class="panel spot"><div class="hd"><h2>Quality against size</h2><span class="cap" id="scCap"></span><div class="r"><span class="count-pill" id="scCount"></span></div></div><div class="bd"><div class="chart" id="scatter"></div><div class="thin" id="scThin" hidden></div><div class="legend" id="scLegend"></div></div></section>
      <section class="panel spot"><div class="hd"><h2 id="barTitle"></h2><div class="r"><select class="dd" id="measure" aria-label="Measure"></select></div></div><div class="bd"><p class="cap muted" id="barCap" style="font-size:11px;margin:-4px 0 6px;flex:none"></p><div class="chart" id="bars" style="min-height:240px"></div><div class="legend" id="barLegend"></div></div></section></div>`);
    root.append(page);
    let measure = "lined";
    const draw = () => {
      const pool = D.families.filter((f) => (S.fitsOnly ? f.fits : true));
      const tests = (D.other_tests || {})[S.purpose] || [];
      if (measure !== "lined" && !tests[+measure]) measure = "lined";
      const sc = Charts.scatter($("#scatter"), pool, { purpose: S.purpose, bands: D.bands, settled, colourOf, labelOf: (f) => short(clean(f.label), 26),
        bandFill: (i) => `color-mix(in srgb, ${css(i === D.bands.length ? "--st-alert" : bandColour(i))} 9%, transparent)`,
        onHover: (f, e) => { $$("#bars .row").forEach((r) => r.classList.toggle("hl", !!f && r.dataset.f === f.family)); chartTip(f ? famTip(f) : null, e); },
        onClick: (f) => peekFamily(f.family) });
      $("#scCount").textContent = `${sc.count} of ${D.families.length} on this scale`;
      $("#scCap").textContent = `${PL[S.purpose]} on ${anchorName(S.purpose)}'s 0-100 scale; other leaderboards are lined up through the models they share. Bands = what fits each box at 97% of full quality.`;
      const thin = $("#scThin");
      thin.hidden = sc.count >= 6;
      const pname = PL[S.purpose].toLowerCase();
      thin.innerHTML = sc.count >= 6 ? "" : `<b>Only ${sc.count} model${sc.count === 1 ? " has" : "s have"} a comparable ${esc(pname)} score.</b> ${tests.length ? `The other ${esc(pname)} tests share too few models with ${esc(anchorName(S.purpose))} to be lined up. Pick one on the right to see its raw results.` : "No other test for this purpose covers enough models yet."}`;
      const sel = $("#measure");
      sel.innerHTML = `<option value="lined">Lined-up score (${sc.count})</option>` + tests.map((t, i) => `<option value="${i}">${esc((SRC[t.source] || t.source) + " · " + t.sub.replace(/-/g, " "))} (${t.n}, raw)</option>`).join("");
      sel.value = measure;
      sel.disabled = !tests.length;
      if (measure === "lined") {
        $("#barTitle").textContent = `Best for ${pname}`;
        $("#barCap").textContent = "Bar = average of the lined-up sources · marks = each source · dashed outline = one source only";
        Charts.bars($("#bars"), pool, { purpose: S.purpose, settled, colourOf, labelOf: (f, n) => short(clean(f.label), n), radius: css("--radius-sm") === "0px" ? 0 : 2, sourceColour: srcColour, limit: 13,
          onHover: (f) => $$("#scatter .pt").forEach((p) => p.classList.toggle("hl", !!f && p.dataset.f === f.family)), onClick: (f) => peekFamily(f.family) });
        $("#barLegend").innerHTML = Object.keys(SRC).map(srcKey).join("");
      } else {
        const t = tests[+measure];
        $("#barTitle").textContent = `${SRC[t.source] || t.source} · ${t.sub.replace(/-/g, " ")}`;
        $("#barCap").textContent = `Raw results on this one test (${t.n} models listed), not on the lined-up scale: compare models that both took it.`;
        const rows = t.rows.map(([k, label, v]) => ({ family: k, label, status: fam[k] ? fam[k].status : "reference", scores: { [S.purpose]: { v, n: 2, src: {} } } }));
        Charts.bars($("#bars"), rows, { purpose: S.purpose, settled, colourOf, labelOf: (f, n) => short(clean(f.label), n), radius: css("--radius-sm") === "0px" ? 0 : 2, sourceColour: srcColour, limit: 14,
          onHover: () => {}, onClick: (f) => fam[f.family] && peekFamily(f.family) });
        $("#barLegend").innerHTML = '<span class="muted">Coloured bars are models the radar tracks; the rest of that leaderboard is grey.</span>';
      }
      const present = [...new Set(pool.filter((f) => f.scores[S.purpose] && f.params_b).map((f) => f.status))];
      $("#scLegend").innerHTML = (S.colourBy === "status" ? present.map((s) => `<span><i class="sw" style="background:var(--st-${stKey(s)})"></i>${STATUS[s]}</span>`).join("")
        : D.bands.map((b, i) => `<span><i class="sw" style="background:${css(bandColour(i))}"></i>${esc(b.label)}</span>`).join("") + `<span><i class="sw" style="background:${css("--st-alert")}"></i>Too big</span>`) +
        `<span><i class="sw dash"></i>one source only</span><span>★ too big by size maths, but a published recipe runs it on one Spark</span>`;
    };
    requestAnimationFrame(() => { draw(); ["#purposeSeg", "#colourSeg"].forEach((s) => segMark($(s))); });
    $("#measure").addEventListener("change", (e) => { measure = e.target.value; draw(); });
    $("#purposeSeg").addEventListener("click", (e) => { const b = e.target.closest("[data-p]"); if (!b) return; S.purpose = b.dataset.p; measure = "lined"; $$("#purposeSeg button").forEach((x) => x.setAttribute("aria-selected", x === b)); segMark($("#purposeSeg")); draw(); });
    $("#colourSeg").addEventListener("click", (e) => { const b = e.target.closest("[data-c]"); if (!b) return; S.colourBy = b.dataset.c; $$("#colourSeg button").forEach((x) => x.setAttribute("aria-selected", x === b)); segMark($("#colourSeg")); draw(); });
    $("#fitsSwitch").addEventListener("click", (e) => { S.fitsOnly = !S.fitsOnly; e.currentTarget.setAttribute("aria-checked", S.fitsOnly); draw(); });
    page.querySelectorAll(".spot").forEach(spot);
    new ResizeObserver(() => { if (page.isConnected) draw(); }).observe($("#scatter"));
    return page;
  }

  function heatBg(v) { if (v == null) return "transparent"; const t = Math.max(0, Math.min(1, (v - 30) / 70)); return `color-mix(in srgb, var(--accent) ${Math.round(6 + t * 40)}%, transparent)`; }
  function boardTable(root) {
    const page = h(`<div class="page" style="grid-template-rows:auto minmax(0,1fr)"><div class="toolbar"><div class="seg" id="tf"><span class="seg-mark"></span>${[["fits", "Fits our hardware"], ["all", "All scored"], ["current", "Running now"], ["new", "New this week"]].map(([k, l]) => `<button data-k="${k}" aria-selected="${S.tableFilter === k}">${l}</button>`).join("")}</div>
      <span class="cap muted" style="font-size:12px">Darker = stronger · dashed = one source · * size from the name only · tok/s = fastest comparable one-request speed measured on that box. Click a column to sort.</span><span class="count-pill" id="tcount" style="margin-left:auto"></span></div>
      <section class="panel"><div class="tablewrap"><table class="grid"><thead></thead><tbody></tbody></table></div></section></div>`);
    root.append(page);
    const speeds = D.customHardware ? Object.entries(D.boxLabels).map(([b, label]) => [b, `tok/s ${label}`, `speed:${b}`]) :
      [["spark", "tok/s 1 Spark", "sp_spark"], ["rig_single", "tok/s 1× 3090", "sp_3090"]];
    const speedOf = Object.fromEntries(speeds.map(([b, , key]) => [key, b]));
    const cols = [["name", "Model"], ["status", "Status"], ["size", "Size"], ["ctx", "Context"],
      ...speeds.map(([, label, key]) => [key, label]), ...D.purposes.map((p) => [p, PL[p]])];
    const spd = (f, b) => (f.speeds && f.speeds[b] && f.speeds[b].one ? f.speeds[b].one.tok_s : null);
    const filt = { fits: (f) => f.fits, all: () => true, current: (f) => f.status === "current", new: (f) => !["reference", "current"].includes(f.status) };
    const draw = () => {
      const [k, dir] = S.sort; const val = (f) => (k === "name" ? clean(f.label).toLowerCase() : k === "size" ? f.params_b || 0 : k === "status" ? f.status : k === "ctx" ? f.max_context || 0 : speedOf[k] ? spd(f, speedOf[k]) || 0 : f.scores[k] ? f.scores[k].v : -1);
      const rows = D.families.filter(filt[S.tableFilter]).sort((a, b) => (val(a) > val(b) ? dir : val(a) < val(b) ? -dir : 0));
      $("thead", page).innerHTML = `<tr>${cols.map(([c, l]) => `<th data-c="${c}" class="${["name", "status"].includes(c) ? "" : "num"}" ${c === k ? `aria-sort="${dir < 0 ? "descending" : "ascending"}"` : ""}>${esc(l)}${c === k ? (dir < 0 ? " ↓" : " ↑") : ""}</th>`).join("")}</tr>`;
      $("tbody", page).innerHTML = rows.map((f) => `<tr data-f="${f.family}"><td><b style="font-weight:600">${esc(clean(f.label))}</b></td><td>${pill(f.status)}</td><td class="num mono" title="${f.params_from === "name" ? "size from its name only" : "size from its files"}">${f.params_b ? f.params_b + "B" : "-"}${f.params_from === "name" ? "*" : ""}</td><td class="num mono">${fmtCtx(f.max_context) || "-"}</td>${speeds.map(([box]) => `<td class="num mono">${spd(f, box) ? spd(f, box).toFixed(0) : "-"}</td>`).join("")}${D.purposes.map((p) => { const s = f.scores[p]; return `<td class="num">${s ? `<span class="cell ${s.n < 2 ? "one" : ""}" style="background:${heatBg(s.v)}">${s.v.toFixed(1)}</span>` : '<span class="cell none">-</span>'}</td>`; }).join("")}</tr>`).join("");
      $("#tcount").textContent = `${rows.length} of ${D.families.length} models`;
      $$("thead th", page).forEach((th) => th.addEventListener("click", () => { S.sort = [th.dataset.c, S.sort[0] === th.dataset.c ? -S.sort[1] : -1]; draw(); }));
      $$("tbody tr", page).forEach((tr) => tr.addEventListener("click", () => peekFamily(tr.dataset.f)));
    };
    draw(); requestAnimationFrame(() => segMark($("#tf")));
    $("#tf").addEventListener("click", (e) => { const b = e.target.closest("[data-k]"); if (!b) return; S.tableFilter = b.dataset.k; $$("#tf button").forEach((x) => x.setAttribute("aria-selected", x === b)); segMark($("#tf")); draw(); });
    return page;
  }

  VIEWS.variants = (root) => ({ variants: variantsView, recipes: recipesView }[S.sub.variants] || variantsView)(root);
  const vcol = (v) => `var(--st-${stKey(v.verdict)})`;
  function glanceCol(title, entries, total, key, colour) {
    return `<div><h3><span>${title}</span><span class="num">${fmt(total)}</span></h3>${entries.map(([k, l, n, c]) => `<div class="hbar" role="button" tabindex="0" data-f="${key}" data-v="${esc(k)}" aria-pressed="${S.vf[key] === k}"><span class="nm" title="${esc(l)}">${esc(l)}</span><svg data-frac="${n / Math.max(1, total)}" data-col="${c || colour}"></svg><span class="n">${fmt(n)}</span></div>`).join("")}</div>`;
  }
  function variantsView(root) {
    const V = typedVariants();
    // faceted: the rows that pass every filter except `skip`, so each panel still lets you switch within it
    const passes = (v, skip) => (!S.vf.q || v.id.toLowerCase().includes(S.vf.q.toLowerCase())) && (skip === "base" || !S.vf.base || v.group === S.vf.base)
      && (skip === "type" || !S.vf.type || v.relation === S.vf.type) && (skip === "verdict" || !S.vf.verdict || v.verdict === S.vf.verdict)
      && (skip === "format" || !S.vf.format || v.formats.includes(S.vf.format)) && (!S.vf.hideLow || v.verdict !== "ignore");
    const facet = (skip) => V.filter((v) => passes(v, skip));
    const by = (list, fn) => { const m = {}; list.forEach((v) => { const k = fn(v); m[k] = (m[k] || 0) + 1; }); return m; };
    const glance = () => {
      const GB = facet("base"), GT = facet("type"), GV = facet("verdict"), GF = facet("format");
      const gcount = by(GB, (v) => v.group), rel = by(GT, (v) => v.relation), verd = by(GV, (v) => v.verdict), fm = {};
      GF.forEach((v) => v.formats.forEach((f) => fm[f] = (fm[f] || 0) + 1));
      const topGroups = D.groups.filter((g) => gcount[g.key]).sort((a, b) => gcount[b.key] - gcount[a.key]).slice(0, 6)
        .map((g) => [g.key, g.label + (g.slot ? ` · ${SLOTNAME[g.slot].split("(")[0].trim()}` : ""), gcount[g.key], g.slot ? css("--st-current") : css("--accent-2")]);
      return { gcount, rel, verd, html: `${glanceCol(`Top base models (${Math.min(6, Object.keys(gcount).length)} of ${Object.keys(gcount).length})`, topGroups, GB.length, "base")}
      ${glanceCol("Kind of upload", Object.entries(rel).sort((a, b) => b[1] - a[1]).map(([k, n]) => [k, REL[k] || k, n, css("--accent")]), GT.length, "type")}
      ${glanceCol("By verdict", [["test", "Worth testing", verd.test || 0, css("--st-test")], ["watch", "Watching", verd.watch || 0, css("--st-watch")], ["ignore", "Ignored", verd.ignore || 0, css("--st-ignore")]], GV.length, "verdict")}
      ${glanceCol("Top formats", Object.entries(fm).sort((a, b) => b[1] - a[1]).slice(0, 6).map(([k, n]) => [k, k.toUpperCase(), n, css("--accent-2")]), GF.length, "format")}` };
    };
    const first = glance(), gcount = first.gcount, rel = first.rel, verd = first.verd;
    const page = h(`<div class="page p-variants"><section class="panel glance" id="vglance">
      ${first.html}
      </section><section class="panel listcard"><div class="toolbar"><label class="search">${ICON.search}<input id="vq" placeholder="Search name or author" spellcheck="false" autocomplete="off" value="${esc(S.vf.q)}"></label>
      <select class="dd" id="vbase" aria-label="Base model"><option value="">Every base model (${Object.keys(gcount).length})</option>${D.groups.filter((g) => gcount[g.key]).map((g) => `<option value="${g.key}" ${S.vf.base === g.key ? "selected" : ""}>${esc(g.label)} (${gcount[g.key]})</option>`).join("")}</select>
      <select class="dd" id="vtype" aria-label="Type"><option value="">Every type</option>${Object.keys(rel).map((k) => `<option value="${k}" ${S.vf.type === k ? "selected" : ""}>${REL[k]} (${rel[k]})</option>`).join("")}</select>
      <select class="dd" id="vverd" aria-label="Verdict"><option value="">Every verdict</option>${[["test", "Worth testing"], ["watch", "Watching"], ["ignore", "Ignored"]].map(([k, l]) => `<option value="${k}" ${S.vf.verdict === k ? "selected" : ""}>${l} (${verd[k] || 0})</option>`).join("")}</select>
      <label class="toggle"><button class="tgl" role="switch" id="lowSwitch" aria-checked="${S.vf.hideLow}" aria-label="Hide low-signal"></button>Hide low-signal</label>
      <div class="fchips" id="fchips"></div><span class="count-pill" id="vcount" style="margin-left:auto"></span></div>
      <div class="vhead"><span>Model</span><span>Type</span><span>Format</span><span>Fits</span><span style="text-align:right">Likes · DLs</span><span>Verdict and reason</span><span></span></div>
      <div class="scroll" id="vlist" style="flex:1"></div></section></div>`);
    root.append(page);
    const bindBars = () => $$(".hbar", page).forEach((b) => { const act = () => { S.vf[b.dataset.f] = S.vf[b.dataset.f] === b.dataset.v ? "" : b.dataset.v; syncInputs(); draw(); }; b.addEventListener("click", act); b.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); act(); } }); });
    const paintGlance = () => {
      const g = glance();
      $("#vglance").innerHTML = g.html;
      $$("#vglance svg").forEach((s) => Charts.hbar(s, +s.dataset.frac, s.dataset.col));
      bindBars();
      const opt = (sel, n) => { const o = $(sel); if (o) { o.textContent = o.textContent.replace(/\(\d+\)$/, `(${n || 0})`); o.disabled = !n && !o.selected; } };
      D.groups.forEach((x) => opt(`#vbase option[value="${x.key}"]`, g.gcount[x.key]));
      const vb = $('#vbase option[value=""]'); if (vb) vb.textContent = `Every base model (${Object.keys(g.gcount).length})`;
      Object.keys(rel).forEach((k) => opt(`#vtype option[value="${k}"]`, g.rel[k]));
      ["test", "watch", "ignore"].forEach((k) => opt(`#vverd option[value="${k}"]`, g.verd[k]));
    };
    const draw = () => {
      paintGlance();
      const rows = V.filter((v) => passes(v, null));
      const gmap = {}; rows.forEach((v) => (gmap[v.group] = gmap[v.group] || []).push(v));
      const order = D.groups.filter((g) => gmap[g.key]).sort((a, b) => (b.slot ? 1 : 0) - (a.slot ? 1 : 0) || (b.status === "watch") - (a.status === "watch") || gmap[b.key].length - gmap[a.key].length);
      const sig = (v) => (v.verdict === "test" ? 3e9 : v.verdict === "watch" ? 2e9 : 0) + v.likes * 1000 + v.downloads;
      $("#vlist").innerHTML = order.length ? order.map((g, gi) => {
        const items = gmap[g.key].sort((a, b) => sig(b) - sig(a)); const open = S.open[g.key] ?? gi < 3; const lim = S.more[g.key] ? items.length : 8;
        const mix = ["test", "watch", "ignore"].map((k) => { const n = items.filter((v) => v.verdict === k).length; return n ? `<i style="width:${n / items.length * 100}%;background:var(--st-${k})"></i>` : ""; }).join("");
        return `<details class="sect" data-g="${g.key}" ${open ? "open" : ""} style="--c:${g.slot ? "var(--st-current)" : g.status === "watch" ? "var(--st-watch)" : "var(--line-2)"}"><summary><span class="chev"></span><span class="bar"></span><h4>${esc(g.label)}${g.slot ? `<small>runs on ${esc(SLOTNAME[g.slot])}</small>` : g.status === "watch" ? "<small>candidate on watch</small>" : ""}</h4><span class="mix">${mix}</span><span class="count-pill">${items.length}</span></summary>
          ${items.slice(0, lim).map((v) => vrow(v)).join("")}${items.length > lim ? `<button class="more" data-more="${g.key}">Show ${items.length - lim} more</button>` : ""}</details>`;
      }).join("") + (rows.length < V.length ? `<div class="listend">${rows.length === 1 ? "1 upload matches" : `${rows.length} uploads match`}${S.vf.q ? ` “${esc(S.vf.q)}”` : ""}<button class="btn ghost sm" data-clearall>Clear search and filters</button></div>` : "")
        : '<div class="empty"><b>Nothing matches these filters</b>Clear a filter chip above to see more.</div>';
      $("#vcount").textContent = `${rows.length} of ${V.length} uploads`;
      $$("#vlist [data-clearall]").forEach((b) => b.addEventListener("click", () => { Object.assign(S.vf, { q: "", base: "", type: "", verdict: "", format: "", hideLow: false }); $("#vq").value = ""; $("#lowSwitch").setAttribute("aria-checked", "false"); syncInputs(); draw(); }));
      const chips = []; for (const [k, l] of [["base", "Base"], ["type", "Type"], ["verdict", "Verdict"], ["format", "Format"]]) if (S.vf[k]) chips.push(`<span class="fchip">${l}: ${esc(k === "base" ? groupOf[S.vf[k]]?.label : k === "type" ? REL[S.vf[k]] : k === "verdict" ? STATUS[S.vf[k]] : S.vf[k].toUpperCase())}<button data-clear="${k}" aria-label="Clear">×</button></span>`);
      $("#fchips").innerHTML = chips.join("");
      $$(".hbar", page).forEach((b) => b.setAttribute("aria-pressed", S.vf[b.dataset.f] === b.dataset.v ? "true" : "false"));
      $$("#vlist .sect").forEach((d) => d.addEventListener("toggle", () => { S.open[d.dataset.g] = d.open; }));
      $$("#vlist [data-more]").forEach((b) => b.addEventListener("click", () => { S.more[b.dataset.more] = true; draw(); }));
      $$("#vlist .vrow").forEach((r) => r.addEventListener("click", (e) => { if (e.target.closest("a,button")) return; peekVariant(r.dataset.id); }));
      $$("#fchips [data-clear]").forEach((b) => b.addEventListener("click", () => { S.vf[b.dataset.clear] = ""; syncInputs(); draw(); }));
    };
    const syncInputs = () => { $("#vbase").value = S.vf.base; $("#vtype").value = S.vf.type; $("#vverd").value = S.vf.verdict; };
    $("#vq").addEventListener("input", (e) => { S.vf.q = e.target.value; draw(); });
    for (const [id, k] of [["#vbase", "base"], ["#vtype", "type"], ["#vverd", "verdict"]]) $(id).addEventListener("change", (e) => { S.vf[k] = e.target.value; draw(); });
    $("#lowSwitch").addEventListener("click", (e) => { S.vf.hideLow = !S.vf.hideLow; e.currentTarget.setAttribute("aria-checked", S.vf.hideLow); draw(); });
    draw();
    return page;
  }
  function fitText(v) {
    const entries = Object.entries(v.fit || {});
    return entries.length ? entries.map(([k, text]) => esc((BOX[k] || k) +
      (text.endsWith("fits, speed unknown") ? " (fits, speed unknown)" : ""))).join(" · ") : '<span class="muted">no box</span>';
  }
  function vrow(v) {
    return `<div class="vrow ${v.verdict === "ignore" ? "low" : ""}" data-id="${esc(v.id)}"><div class="nm"><b title="${esc(v.id)}">${S.type === "all" ? `<span class="tchip" title="${esc(TYPE_SHORT[v.type] || v.type)}">${ticon(v.type)}</span>` : ""}${esc(v.name)}</b><span>${esc(TYPE_SHORT[v.type] || v.type)}${(v.sees || []).length ? " (sees " + v.sees.join(", ") + ")" : ""} · ${esc(v.author)} · ${esc(v.created.slice(8))}/${esc(v.created.slice(5, 7))}${v.trusted ? " · trusted quantiser" : v.lab ? " · watched lab" : ""}</span></div>
      <span><span class="chip">${REL[v.relation] || v.relation}</span></span><span class="fmts">${v.formats.slice(0, 2).map((f) => `<span class="chip">${esc(f.toUpperCase())}</span>`).join("")}</span>
      <span class="t2" style="font-size:12px">${fitText(v)}</span><span class="sig">♥ ${fmtK(v.likes)} · ↓ ${fmtK(v.downloads)}</span>
      <span class="why"><b class="st-${stKey(v.verdict)}" style="font-weight:600">${STATUS[v.verdict]}.</b> ${esc(say((v.why || (v.reasons || []).slice(-1)[0])))}</span>
      <span style="display:flex;gap:4px;justify-content:flex-end"><a class="iconbtn" href="${esc(webUrl(v.url))}" target="_blank" rel="noopener" title="Open on Hugging Face">${ICON.out}</a></span></div>`;
  }
  const otherBoxes = { "other-hw": "Other hardware", none: "Hardware not stated" };
  const BOXN = D.customHardware ? { ...otherBoxes, ...D.boxLabels } :
    { ...otherBoxes, spark: "One Spark", spark_pair: "Both Sparks", rig_single: "One 3090", rig_dual: "Both 3090s", "more-sparks": "Three or more Sparks" };
  const BOXS = D.customHardware ? BOXN :
    { spark: "1 Spark", spark_pair: "2 Sparks", rig_single: "1× 3090", rig_dual: "2× 3090", "more-sparks": "3+ Sparks", "other-hw": "Other", none: "Not stated" };
  const firstBox = (r) => D.customHardware ? (r.boxes.find((b) => Object.hasOwn(D.boxLabels, b)) ||
    (r.boxes.length ? "other-hw" : "none")) : (r.boxes[0] || "none");
  const ago = (iso) => { if (!iso) return ""; const d = (Date.parse(D.generated_at) - Date.parse(iso)) / 864e5;
    const n = (v, unit) => `${v} ${unit}${v === 1 ? "" : "s"} ago`;
    return d < 1 ? "today" : d < 2 ? "yesterday" : d < 30 ? n(Math.round(d), "day") : d < 365 ? n(Math.max(1, Math.round(d / 30)), "month") : n(Math.max(1, Math.round(d / 365)), "year"); };
  const speedBar = (v, max, claim) => v == null ? '<span class="muted">not measured</span>' : `<span class="spd ${claim ? "claim" : ""}" title="${claim ? "Claimed in free text, not a measured benchmark" : "Measured by the source"}"><svg viewBox="0 0 100 8" preserveAspectRatio="none"><rect x="0" y="1" width="100" height="6" fill="var(--line)"/><rect x="0" y="1" width="${Math.max(1, Math.min(100, 100 * v / Math.max(max, 1)))}" height="6" fill="${claim ? "transparent" : Charts.fill(css("--accent"), 0.8)}" ${claim ? `stroke="${css("--accent")}" stroke-dasharray="2 2"` : ""}/></svg><b class="num">${v.toFixed(1)}</b><small>${claim ? "tok/s claimed" : "tok/s"}</small></span>`;
  function recipesView(root) {
    const R = D.recipesAll, F = S.rf;
    const count = (fn, rows = R) => { const m = {}; rows.forEach((r) => { for (const k of [].concat(fn(r))) m[k] = (m[k] || 0) + 1; }); return m; };
    const bySite = count((r) => r.site || "Other"), byBox = count(firstBox), byEng = count((r) => r.engine || "Not stated");
    const topEngines = new Set(Object.entries(byEng).sort((a, b) => b[1] - a[1]).slice(0, 5).map(([k]) => k));
    const st = count((r) => r.status);
    const page = h(`<div class="page p-variants"><section class="panel glance">
      ${glanceCol(`Sources (${Object.keys(bySite).length})`, Object.entries(bySite).sort((a, b) => b[1] - a[1]).map(([k, n]) => [k, k, n, css("--accent")]), R.length, "rsite")}
      ${glanceCol("Where it runs", Object.entries(byBox).sort((a, b) => b[1] - a[1]).map(([k, n]) => [k, BOXS[k] || k, n, ["spark", "spark_pair", "rig_single", "rig_dual"].includes(k) ? css("--st-test") : css("--st-ignore")]), R.length, "rbox")}
      ${(() => { const e = Object.entries(byEng).sort((a, b) => b[1] - a[1]); const top = e.slice(0, 5).map(([k, n]) => [k, k, n, css("--accent-2")]);
        const rest = e.slice(5); if (rest.length) top.push(["__other", `${rest.length} other engines`, rest.reduce((a, [, n]) => a + n, 0), css("--st-ignore")]);
        return glanceCol(`Engines (${e.filter(([k]) => k !== "Not stated").length})`, top, R.length, "reng"); })()}
      ${glanceCol("Model", [["running", "We run it", st.running || 0, css("--st-current")], ["watch", "On watch", st.watch || 0, css("--st-watch")], ["other", "Other", R.length - (st.running || 0) - (st.watch || 0), css("--st-ignore")]], R.length, "rst")}
      </section><section class="panel listcard"><div class="toolbar"><label class="search">${ICON.search}<input id="rq" spellcheck="false" autocomplete="off" placeholder="Search model, engine or source" value="${esc(F.q)}"></label>
      <label class="toggle"><button class="tgl" role="switch" id="rmeas" aria-checked="${F.measured}" aria-label="With a measured speed"></button>With a measured speed</label>
      <div class="fchips" id="rchips"></div><span class="count-pill" id="rcount" style="margin-left:auto"></span></div>
      <div class="rhead"><span>Recipe or result</span><span>Engine</span><span>Setup</span><span>Speed</span><span>Model</span><span></span></div>
      <div class="scroll" id="rlist" style="flex:1"></div>
      <div class="credit">Speeds are as reported by each source, on that source's own settings; a dashed bar is a claim from free text (a forum title or repo description), not a measured benchmark. Includes RigBase data from getrigbase.com/data under CC BY 4.0.</div></section></div>`);
    root.append(page); $$(".glance svg", page).forEach((s) => Charts.hbar(s, +s.dataset.frac, s.dataset.col));
    const draw = () => {
      const q = F.q.toLowerCase();
      const rows = R.filter((r) => (!q || `${r.title} ${r.familyLabel} ${r.engine || ""} ${r.site} ${r.model || ""}`.toLowerCase().includes(q))
        && (!S.vf.rsite || r.site === S.vf.rsite) && (!S.vf.rbox || firstBox(r) === S.vf.rbox)
        && (!S.vf.reng || (S.vf.reng === "__other" ? !topEngines.has(r.engine || "Not stated") : (r.engine || "Not stated") === S.vf.reng))
        && (!S.vf.rst || r.status === S.vf.rst || (S.vf.rst === "other" && !["running", "watch"].includes(r.status))) && (!F.measured || r.tok_s != null));
      const max = Math.max(1, ...rows.filter((r) => r.measured).map((r) => r.tok_s || 0));
      const order = D.customHardware ? [...new Set([...Object.keys(D.boxLabels), "other-hw", "none"])] :
        ["spark", "spark_pair", "rig_single", "rig_dual", "more-sparks", "other-hw", "none"];
      $("#rlist").innerHTML = order.map((k) => {
        const items = rows.filter((r) => firstBox(r) === k).sort((a, b) => (b.measured && b.tok_s != null) - (a.measured && a.tok_s != null) || (b.tok_s || 0) - (a.tok_s || 0) || String(a.title).localeCompare(String(b.title)));
        if (!items.length) return "";
        const open = S.open["r:" + k] ?? (D.customHardware ? Object.hasOwn(D.boxLabels, k) :
          ["spark", "spark_pair", "rig_single", "rig_dual"].includes(k));
        const lim = S.more["r:" + k] ? items.length : 25;
        return `<details class="sect" data-k="r:${k}" ${open ? "open" : ""} style="--c:${["spark", "rig_single"].includes(k) ? "var(--st-test)" : ["spark_pair", "rig_dual"].includes(k) ? "var(--st-current)" : "var(--line-2)"}"><summary><span class="chev"></span><span class="bar"></span><h4>${esc(BOXN[k] || k)}<small>${items.filter((r) => r.tok_s != null).length} with a measured speed</small></h4><span></span><span class="count-pill">${items.length}</span></summary>
          ${items.slice(0, lim).map((r, i) => `<div class="rrow" data-i="${R.indexOf(r)}"><div class="nm"><b title="${esc(r.title)}">${esc(r.title)}</b><span>${esc(r.site)}${r.created ? " · " + esc(r.created) : ""}${r.stars ? " · ★ " + fmt(r.stars) : ""}${r.unverified ? " · unverified" : ""}</span></div>
            <span>${r.engine ? `<span class="chip">${esc(r.engine)}</span>` : '<span class="muted">not stated</span>'}</span>
            <span class="setup">${esc([r.quant, r.spec].filter(Boolean).join(" · ") || "-")}</span>
            <span>${speedBar(r.tok_s, max, !r.measured)}</span>
            <span class="mdl"><b title="${esc(r.familyLabel || "")}">${esc(r.familyLabel || "-")}</b>${r.status === "running" ? '<i class="st-current">we run it</i>' : r.status === "watch" ? '<i class="st-watch">on watch</i>' : ""}</span>
            <span style="display:flex;justify-content:flex-end"><a class="iconbtn" href="${esc(webUrl(r.url))}" target="_blank" rel="noopener" title="Open the source">${ICON.out}</a></span></div>`).join("")}
          ${items.length > lim ? `<button class="more" data-more="r:${k}">Show ${items.length - lim} more</button>` : ""}</details>`;
      }).join("") || '<div class="empty"><b>No recipes match</b>Clear a filter to see more.</div>';
      $("#rcount").textContent = `${rows.length} of ${R.length} recipes and results`;
      const chips = []; for (const [k, l] of [["rsite", "Source"], ["rbox", "Hardware"], ["reng", "Engine"], ["rst", "Model"]]) if (S.vf[k]) chips.push(`<span class="fchip">${l}: ${esc(k === "rbox" ? BOXN[S.vf[k]] : S.vf[k] === "__other" ? "other engines" : S.vf[k])}<button data-clear="${k}" aria-label="Clear">×</button></span>`);
      $("#rchips").innerHTML = chips.join("");
      $$(".hbar", page).forEach((b) => b.setAttribute("aria-pressed", S.vf[b.dataset.f] === b.dataset.v ? "true" : "false"));
      $$("#rlist .sect").forEach((d) => d.addEventListener("toggle", () => { S.open[d.dataset.k] = d.open; }));
      $$("#rlist [data-more]").forEach((b) => b.addEventListener("click", () => { S.more[b.dataset.more] = true; draw(); }));
      $$("#rlist .rrow").forEach((row) => row.addEventListener("click", (e) => { if (e.target.closest("a,button")) return; peekRecipe(R[+row.dataset.i]); }));
      $$("#rchips [data-clear]").forEach((b) => b.addEventListener("click", () => { S.vf[b.dataset.clear] = ""; draw(); }));
    };
    $("#rq").addEventListener("input", (e) => { F.q = e.target.value; draw(); });
    $("#rmeas").addEventListener("click", (e) => { F.measured = !F.measured; e.currentTarget.setAttribute("aria-checked", F.measured); draw(); });
    $$(".hbar", page).forEach((b) => { const act = () => { S.vf[b.dataset.f] = S.vf[b.dataset.f] === b.dataset.v ? "" : b.dataset.v; draw(); }; b.addEventListener("click", act); b.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); act(); } }); });
    draw(); return page;
  }
  function peekRecipe(r) {
    const f = fam[r.family];
    const body = `<div>${r.status === "running" ? pill("current", "We run this model") : r.status === "watch" ? pill("watch", "Model on watch") : ""} ${r.boxes.map((b) => `<span class="chip">${esc(BOXN[b] || b)}</span>`).join(" ")}</div>
      <dl class="kv"><dt>Source</dt><dd>${esc(r.site)}${r.unverified ? " (marked unverified by the source)" : ""}</dd><dt>Model</dt><dd>${esc(r.model || r.familyLabel || "-")}</dd><dt>Engine</dt><dd>${esc(r.engine || "not stated")}</dd>
      <dt>Setup</dt><dd>${esc([r.quant, r.spec].filter(Boolean).join(" · ") || "not stated")}${r.bits ? ` <span class="muted">(about ${r.bits} bits per weight)</span>` : ""}</dd><dt>Measured speed</dt><dd class="num">${r.tok_s != null ? r.tok_s.toFixed(1) + " tok/s" + (r.measured ? "" : " (claimed in free text, not measured)") : "not measured"}</dd>
      ${r.created ? `<dt>Date</dt><dd>${esc(r.created)}</dd>` : ""}${r.stars ? `<dt>Stars / likes</dt><dd class="num">${fmt(r.stars)}</dd>` : ""}${r.note ? `<dt>Notes</dt><dd>${esc(r.note)}</dd>` : ""}
      ${r.source_url ? `<dt>Original source</dt><dd><a href="${esc(webUrl(r.source_url))}" target="_blank" rel="noopener" style="text-decoration:underline">${esc(r.source_url.slice(0, 80))}</a></dd>` : ""}</dl>
      <p class="muted" style="font-size:12px">A speed holds for that source's quant, decoding and context settings. Compare like with like before switching anything.</p>`;
    const d = sheet(r.title, esc(r.site), [{ id: "recipe", label: "Recipe", html: body }], `<a class="btn primary" href="${esc(webUrl(r.url))}" target="_blank" rel="noopener">Open the recipe ${ICON.out}</a>${f ? `<button class="btn" data-fam="${f.family}">Open ${esc(short(clean(f.label), 20))}</button>` : ""}`);
    const fb = d.querySelector("[data-fam]"); if (fb) fb.addEventListener("click", () => { closeTop(); setTimeout(() => peekFamily(fb.dataset.fam), 380); });
    openLayer(d);
  }

  VIEWS.engines = (root) => (S.sub.engines === "alternatives" ? enginesAlternatives(root) : enginesRunning(root));
  const relBadge = (g) => !g || g.status !== "ok" ? '<span class="muted">status unknown</span>' : g.latest ? `<span class="num">${esc(g.latest)}</span> <span class="muted">${esc(ago(g.latest_date))}</span>${g.released_this_week ? ' <span class="pill st-test"><i></i>new this week</span>' : ""}` : `<span class="muted">no releases · active ${esc(ago(g.pushed_at))}</span>`;
  function untried(s, rows) {
    const kind = s.box === "spark" || s.box === "spark_pair" ? "spark" : "3090";
    const seen = new Set(rows.map((r) => r.engine));
    const left = (D.engine_catalogue || []).filter((e) => e.type === "llm" && (e.runs_on || []).includes(kind) && !seen.has(e.name));
    if (!left.length) return "";
    const shown = left.slice(0, 5), more = left.length - shown.length;
    return `<div class="untried"><span class="muted">Not measured on this model yet:</span>${shown.map((e) => `<a class="chip" href="#/engines/alternatives" title="${esc(e.why || "")}">${esc(e.name)}</a>`).join("")}${more > 0 ? `<a class="chip" href="#/engines/alternatives" title="${esc(left.slice(5).map((e) => e.name).join(", "))}">+${more} more</a>` : ""}</div>`;
  }
  function engineCardBody(s) {
    const w = s.engines || {}, rows = w.rows || [], many = w.load === "many";
    const faster = w.faster_than_ours || [];
    const max = Math.max(1, ...rows.map((r) => (r.best ? r.best.tok_s : 0)), w.baseline ? w.baseline.tok_s : 0);
    const byName = Object.fromEntries(rows.map((r) => [r.engine, r]));
    const verdict = faster.length
      ? `<div class="verdict go"><b>Worth weighing: ${esc(faster.join(", "))}</b><span>${faster.map((e) => { const r = byName[e]; return r.pair ? `${esc(e)}: ${r.pair.ratio.toFixed(2)}× in a same-rig test${r.estimate ? `, about ${r.estimate} tok/s on our setup` : r.pair.caveats && r.pair.caveats.length ? ` (${esc(r.pair.caveats[0])})` : ""}` : `${esc(e)}: faster on a different rig`; }).join(" · ")}</span></div>`
      : w.baseline || w.ours_measured ? `<div class="verdict"><b>Nothing clearly faster</b><span>no comparable result 15%+ ahead at a quant that keeps quality</span></div>`
        : `<div class="verdict"><b>No comparable speed for our engine</b><span>nothing to weigh against yet</span></div>`;
    const base = w.baseline ? `<div class="wrow ours base"><div class="l1"><span class="en">Our measurement</span><span class="pill st-current"><i></i>baseline</span>${speedBar(w.baseline.tok_s, max)}<span></span></div><div class="l2"><span class="setup" title="${esc(w.baseline.setup)}">${esc(w.baseline.setup)}</span><span class="muted">${esc(w.baseline.date || "")}</span></div></div>`
      : `<div class="nobase">${many ? "Judged on total speed with many requests at once (the swarm's job)" : "No measurement of our own setup on this machine yet"}${w.streams ? `, compared at ${w.streams} at once` : ""}.</div>`;
    const firstAlt = rows.findIndex((r) => !r.engine_ours);
    const body = rows.map((r, i) => {
      const b = r.best, pair = r.pair;
      const label = r.engine_ours ? '<span class="pill st-current"><i></i>our engine</span>' : faster.includes(r.engine) ? `<span class="pill st-watch"><i></i>${r.confidence === "head-to-head" ? "faster, same rig" : "faster, other rig"}</span>` : r.below_floor ? '<span class="pill st-ignore"><i></i>only low-bit</span>' : "<span></span>";
      const setup = b ? [b.quant, b.spec, b.streams ? `${b.streams} at once` : null].concat(b.caveats || []).filter(Boolean).join(" · ") : (r.other[0] ? r.other[0].why : "");
      const pairTxt = pair ? `Same rig: ${pair.alt_tok_s} vs ${esc(pair.ours_engine)} ${pair.ours_tok_s} tok/s, ${pair.ratio.toFixed(2)}× (${esc(pair.conditions)})${r.estimate ? ` → about ${r.estimate} tok/s on our setup` : ""}` : "";
      const groups = {}; r.other.forEach((o) => (groups[o.why] = groups[o.why] || []).push(o.tok_s));
      const apart = r.other.length ? `Set apart: ${Object.entries(groups).map(([why, v]) => `${v.length} result${v.length > 1 ? "s" : ""} (${v.map((x) => (+x).toFixed(1)).join(", ")} tok/s): ${esc(why)}`).join("; ")}` : "";
      return `${i === firstAlt && i > 0 ? '<div class="altlbl">Alternatives, fastest first</div>' : ""}<div class="wrow ${r.engine_ours ? "ours" : ""} ${r.below_floor ? "low" : ""}" title="${esc(setup)}">
        <div class="l1"><span class="en">${esc(r.engine)}</span>${label}${b ? speedBar(b.tok_s, max) : '<span class="muted small">no comparable result</span>'}${b && b.url ? `<a class="iconbtn" href="${esc(webUrl(b.url))}" target="_blank" rel="noopener" title="Open the result">${ICON.out}</a>` : "<span></span>"}</div>
        <div class="l2"><span class="setup">${esc(setup) || "setup not stated"}</span><span class="muted">${r.results} result${r.results > 1 ? "s" : ""}</span></div>
        ${pairTxt ? `<div class="l3 pairl">${pairTxt}</div>` : ""}${apart ? `<div class="l3 muted">${apart}</div>` : ""}</div>`;
    }).join("");
    return `${verdict}${base}<div class="wtable">${body}</div>`;
  }
  function enginesRunning(root) {
    const machines = D.slots.filter((s) => s.engines && (s.engines.rows || []).length);
    const others = D.slots.filter((s) => (!s.engines || !(s.engines.rows || []).length) && (D.engine_catalogue || []).some((e) => (e.in_use || []).includes(s.id)));
    const unrecorded = D.slots.filter((s) => !machines.includes(s) && !others.includes(s) && ["stt", "embeddings", "decision", "tts"].includes(s.id));
    const page = h(`<div class="page p-engines"><div class="engtop" id="engtop" style="--cols:${Math.max(1, machines.length)}"></div>
      <section class="panel engothers"><div class="hd"><h2>Other machines</h2><span class="cap">No measured speeds for these models on our hardware yet. A machine with no recorded engine cannot be compared until one is recorded in the machine list.</span></div><div class="bd"><div class="olist" id="olist"></div></div></section></div>`);
    root.append(page);
    for (const s of machines) {
      const ours = (D.engine_catalogue || []).filter((e) => (e.in_use || []).includes(s.id));
      const w = s.engines; const famLabel = famName(w.family);
      const card = h(`<section class="panel engcard"><div class="hd" style="flex-wrap:wrap"><h2>${esc(s.label)}</h2><span class="cap" style="flex-basis:100%">Runs ${esc(incName(s))} · measured on ${esc(BOXN[s.box] || s.box)} with ${esc(famLabel)}${w.load === "many" ? " · many at once" : ""}</span></div><div class="bd">
        <div class="ours">${ours.map((e) => `<div class="engline"><b>${esc(e.name)}</b><span>${relBadge(e.github)}</span><a class="iconbtn" href="${esc(webUrl((e.github || {}).url || "https://github.com/" + e.repo))}" target="_blank" rel="noopener" title="Open on GitHub">${ICON.out}</a></div>`).join("")}</div>
        ${engineCardBody(s)}${untried(s, w.rows)}<p class="note">Quants, speculative decoding and prompts differ between results: open the source before switching anything.</p></div></section>`);
      $("#engtop", page).append(card);
    }
    const fit = () => $$(".engcard", page).forEach((card) => {
      const bd = card.querySelector(".bd");
      card.classList.remove("tight", "tighter", "tightest");
      for (const c of ["tight", "tighter", "tightest"]) if (bd.scrollHeight > bd.clientHeight + 1) card.classList.add(c);
    });
    requestAnimationFrame(fit);
    new ResizeObserver(() => { if (page.isConnected) fit(); }).observe(page);
    const orow = (s, engines) => `<div class="orow" title="${esc((s.incumbent || "") + (engines.length ? " · " + engines.map((e) => e.name + " " + ((e.github || {}).latest || "")).join(", ") : ""))}"><div class="nm"><b>${esc(s.label)}</b><span>${esc(incName(s) || "-")}</span></div>
      <div class="oeng">${engines.length ? engines.map((e) => `<span><b>${esc(e.name)}</b> <span class="rel">${relBadge(e.github)}</span></span>`).join("") : '<span class="muted">engine not recorded</span>'}</div></div>`;
    $("#olist", page).innerHTML = others.map((s) => orow(s, (D.engine_catalogue || []).filter((e) => (e.in_use || []).includes(s.id)))).join("") + unrecorded.map((s) => orow(s, [])).join("");
    return page;
  }

  /* ---------- leaderboard for image, video, voice, transcription, embeddings ---------- */
  const TYPE_PURPOSES = { image: ["image", "image_edit"], video: ["video_i2v", "video_t2v"], tts: ["tts"], stt: ["stt"], embeddings: ["embeddings"] };
  const liveWhy = (l) => l.status + (l.detail ? `: ${l.detail}` : "");  // a server asking for a key did answer: say why

  function boardMedia(root) {
    const ps = TYPE_PURPOSES[S.type] || [];
    if (!ps.length) {
      root.append(h(`<div class="page"><section class="panel"><div class="empty" style="margin:auto"><b>No leaderboard for ${esc((TYPE_SHORT[S.type] || S.type).toLowerCase())} models yet</b>The radar tracks their uploads (see Variants), but no public leaderboard covers them.</div></section></div>`)); return;
    }
    if (!ps.includes(S.mpurpose)) S.mpurpose = ps[0];
    const asTable = S.sub.leaderboard === "table";
    const slot = D.slots.find((s) => (s.purposes || {})[S.mpurpose] != null);
    const prow = slot && (slot.purpose_rows || []).find((r) => r.purpose === S.mpurpose);
    const page = h(`<div class="page p-board"><div class="toolbar">${ps.length > 1 ? `<div class="seg" id="mpSeg"><span class="seg-mark"></span>${ps.map((p) => `<button data-p="${p}" aria-selected="${S.mpurpose === p}">${esc(PLm[p])}</button>`).join("")}</div>` : `<h3 class="tb-title">${esc(PLm[S.mpurpose])}</h3>`}
      <span class="cap muted" style="font-size:12px">${esc(uname(S.mpurpose))}, ${S.mpurpose === "embeddings" ? "MTEB core English tasks, lined up across tasks" : S.mpurpose === "stt" ? "Artificial Analysis word error rate, shown as word accuracy" : "Artificial Analysis blind-vote arena"}. Gaps under ${D.margins[S.mpurpose]} points are a tie.</span><span class="count-pill" id="mcount" style="margin-left:auto"></span></div>
      <section class="panel spot"><div class="hd"><h2>Ranking</h2><span class="cap">${asTable ? "Click a column to sort · open = weights you can download · API = hosted only" : "Coloured = open weights · grey = API only · outlined = what our machine runs"}</span></div>${asTable ? '<div id="mpinT"></div><div class="tablewrap"><table class="grid" id="mtable"><thead></thead><tbody></tbody></table></div>' : '<div class="bd scroll"><div class="mbars" id="mbars"></div></div>'}</section>
      <section class="panel spot"><div class="hd"><h2>${slot ? esc(slot.label) : "Our machine"}</h2><span class="cap">${slot ? `${esc(incName(slot) || "nothing")} · ${slot.budget_gb} GB budget` : ""}</span></div><div class="bd scroll" id="mside"></div></section></div>`);
    root.append(page);
    const rows = D.families.filter((f) => f.scores[S.mpurpose]).sort((a, b) => b.scores[S.mpurpose].v - a.scores[S.mpurpose].v);
    const lo = Math.min(...rows.map((f) => f.scores[S.mpurpose].v)), hi = Math.max(...rows.map((f) => f.scores[S.mpurpose].v));
    $("#mcount").textContent = `${rows.length} rated · ${rows.filter((f) => f.open).length} with open weights`;
    const oursF = prow && prow.current && rows.find((f) => f.family === prow.current);
    const pin = oursF ? `<div class="mpin" role="button" tabindex="0" title="Show our model in the list">Ours: <b>${esc(clean(oursF.label))}</b> ${uval(S.mpurpose, oursF.scores[S.mpurpose].v)} · #${rows.indexOf(oursF) + 1} of ${rows.length} rated</div>` : "";
    if (asTable) { mediaTable(rows, prow, slot); $("#mpinT").innerHTML = pin; }
    else $("#mbars").innerHTML = pin + rows.slice(0, 60).concat(oursF && rows.indexOf(oursF) >= 60 ? [oursF] : []).map((f) => { const v = f.scores[S.mpurpose].v; const pct = hi > lo ? 6 + 94 * (v - lo) / (hi - lo) : 100; const ours = prow && prow.current === f.family;
      return `<div class="mbar ${f.open ? "open" : "api"} ${ours ? "ours" : ""}" data-f="${f.family}" title="${esc(clean(f.label))}${f.repo ? " · " + esc(f.repo) : ""}"><span class="nm">${esc(short(clean(f.label), 34))}</span><span class="track"><i style="width:${pct}%"></i></span><span class="num">${uval(S.mpurpose, v)}</span><span class="tag">${ours ? "ours" : f.open ? "open" : "API"}</span></div>`; }).join("");
    $("#mside").innerHTML = prow ? `<div class="tiles">${tile("Ours", prow.current ? uval(S.mpurpose, prow.current_score) : "not ranked", prow.current ? `${esc(famName(prow.current))}${prow.rank ? ` · #${prow.rank} of ${prow.of} open that fit` : ""}` : `${esc(prow.current_name || "not named")} is on no leaderboard we read`)}${tile("API-only above ours", prow.api_only_above ?? "n/a", "score higher, cannot run here")}</div>
      <h4>Open models that fit ${slot.budget_gb} GB</h4><ul class="facts">${(prow.options || []).map((o) => `<li><b>${esc(famName(o.family))}</b> ${uval(S.mpurpose, o.score)} · ${esc(o.fit)}</li>`).join("") || "<li>None with a known size yet</li>"}</ul>
      ${(prow.near || []).length ? `<h4>Better, but does not fit</h4><ul class="facts">${prow.near.map((n) => `<li><b>${esc(famName(n.family))}</b> ${uval(S.mpurpose, n.score)} · ${esc(n.why)}</li>`).join("")}</ul>` : ""}` : `<p class="muted small">${esc((slot && slot.note) || "No machine serves this purpose yet.")}</p>`;
    $$("#mbars .mbar", page).forEach((b) => b.addEventListener("click", () => peekFamily(b.dataset.f)));
    $$("#mtable tbody tr", page).forEach((r) => r.addEventListener("click", () => peekFamily(r.dataset.f)));
    const jump = () => { const el = $("#mtable tr.ours, #mbars .mbar.ours", page); if (!el) return;
      el.scrollIntoView({ block: "center" }); el.classList.add("flash"); setTimeout(() => el.classList.remove("flash"), 1200); };
    $$(".mpin", page).forEach((p) => { p.addEventListener("click", jump); p.addEventListener("keydown", (e) => e.key === "Enter" && jump()); });
    const seg = $("#mpSeg"); if (seg) { requestAnimationFrame(() => segMark(seg)); seg.addEventListener("click", (e) => { const b = e.target.closest("[data-p]"); if (!b) return; S.mpurpose = b.dataset.p; render(); }); }
    page.querySelectorAll(".spot").forEach(spot);
    return page;
  }

  function mediaTable(rows, prow, slot) {
    // UX review 18/12: the Table tab showed the chart again for image, voice and other media types
    const fitOf = {};
    (prow && prow.options || []).forEach((o) => (fitOf[o.family] = o.fit));
    (prow && prow.near || []).forEach((n) => (fitOf[n.family] = n.why));
    const [k, dir] = S.msort || ["score", -1];
    const val = (f) => (k === "name" ? clean(f.label).toLowerCase() : k === "size" ? f.params_b || 0 : f.scores[S.mpurpose].v);
    const sorted = rows.slice().sort((a, b) => { const x = val(a), y = val(b); return (x < y ? -1 : x > y ? 1 : 0) * dir; });
    const rank = new Map(rows.map((f, i) => [f.family, i + 1]));
    const th = (key, label, cls = "") => `<th data-k="${key}" class="${cls}" ${k === key ? `aria-sort="${dir > 0 ? "ascending" : "descending"}"` : ""}>${label}${k === key ? (dir > 0 ? " ↑" : " ↓") : ""}</th>`;
    $("#mtable thead").innerHTML = `<tr><th class="num">#</th>${th("name", "Model")}${th("score", esc(uname(S.mpurpose)), "num")}<th>Weights</th>${th("size", "Size", "num")}<th>${slot && slot.budget_gb ? `Fits our ${slot.budget_gb} GB` : "Fit"}</th></tr>`;
    $("#mtable tbody").innerHTML = sorted.map((f) => { const v = f.scores[S.mpurpose].v; const ours = prow && prow.current === f.family;
      return `<tr data-f="${f.family}" data-v="${v}" class="${ours ? "ours" : ""}"><td class="num muted">${rank.get(f.family)}</td><td><b>${esc(clean(f.label))}</b>${ours ? ' <span class="pill st-current"><i></i>ours</span>' : ""}</td>
        <td class="num">${uval(S.mpurpose, v)}</td><td>${f.open ? (f.repo ? `<span title="${esc(f.repo)}">open</span>` : "open") : '<span class="muted">API only</span>'}</td>
        <td class="num">${f.params_b ? f.params_b + "B" : "-"}</td><td class="${fitOf[f.family] && /too big|add-on|unknown/.test(fitOf[f.family]) ? "muted" : ""}">${esc(ours ? "runs here now" : fitOf[f.family] || (f.open ? "size not checked" : "-"))}</td></tr>`; }).join("");
    $$("#mtable thead [data-k]").forEach((h2) => h2.addEventListener("click", () => {
      const key = h2.dataset.k; S.msort = [key, k === key ? -dir : key === "name" ? 1 : -1]; render(); }));
  }

  function enginesAlternatives(root) {
    const groups = [["llm", "Language models"], ["stt", "Speech to text"], ["tts", "Text to speech"], ["image-video", "Image and video"], ["embeddings", "Embeddings"]];
    const alt = (D.engine_catalogue || []).filter((e) => !(e.in_use || []).length);
    const page = h(`<div class="page p-alt"><section class="panel"><div class="hd"><h2>Alternatives worth knowing</h2><span class="cap">Engines we do not run. Activity from GitHub; speeds from recipes on our hardware.</span><div class="r"><span class="count-pill">${alt.length} engines</span></div></div>
      <div class="ahead"><span>Engine</span><span>Why it matters</span><span>Runs on</span><span>Latest release</span><span>On our hardware</span><span></span></div><div class="bd scroll" id="altlist"></div></section>
      <section class="panel"><div class="hd"><h2>Seen in recipes, not tracked</h2><span class="cap">Engines named in recipes for our hardware that the radar does not follow yet</span></div><div class="bd scroll" id="untracked"></div></section></div>`);
    root.append(page);
    $("#altlist", page).innerHTML = groups.map(([k, l]) => { const items = alt.filter((e) => e.type === k).sort((a, b) => ((b.evidence || {}).recipes || 0) - ((a.evidence || {}).recipes || 0) || ((b.github || {}).stars || 0) - ((a.github || {}).stars || 0));
      if (!items.length) return "";
      return `<div class="subhead">${l} <b>${items.length}</b></div>` + items.map((e) => { const g = e.github || {}, ev = e.evidence;
        const best = ev ? Object.entries(ev.best || {}).sort((a, b) => b[1].tok_s - a[1].tok_s).slice(0, 2)
          .map(([b, x]) => `${esc(BOXS[b] || b)}: ${x.tok_s.toFixed(0)} tok/s${x.family ? " (" + esc(short(String(x.family).replace(/-/g, " "), 18)) + ")" : ""}`).join("<br>") : "";
        return `<div class="arow"><div class="nm"><b>${esc(e.name)}</b><span>${esc(e.repo)}${g.stars ? " · ★ " + fmt(g.stars) : ""}</span></div><span class="why" title="${esc(e.why || "")}">${esc(e.why || "")}</span>
          <span class="fmts">${(e.runs_on || []).map((x) => `<span class="chip">${x === "spark" ? "Spark" : x === "3090" ? "3090" : esc(x)}</span>`).join("") || '<span class="muted">not stated</span>'}</span>
          <span>${relBadge(g)}</span><span class="t2">${ev ? `${ev.recipes} recipe${ev.recipes > 1 ? "s" : ""}${best ? "<br><span class='muted'>" + best + "</span>" : ""}` : '<span class="muted">none yet</span>'}</span>
          <a class="iconbtn" href="${esc(webUrl(g.url || "https://github.com/" + e.repo))}" target="_blank" rel="noopener" title="Open on GitHub">${ICON.out}</a></div>`; }).join(""); }).join("");
    const un = D.engines_untracked || [];
    $("#untracked", page).innerHTML = un.length ? un.map((u) => `<div class="lrow" style="--c:var(--accent-2)"><span class="edge"></span><div style="min-width:0"><div class="t">${esc(u.name)}</div><div class="m">${u.recipes} recipe${u.recipes > 1 ? "s" : ""} on ${esc(u.boxes.map((b) => BOXN[b] || b).join(", "))}</div></div><div class="acts"><a class="iconbtn" href="${esc(webUrl(u.example))}" target="_blank" rel="noopener" title="Open an example">${ICON.out}</a></div></div>`).join("")
      : '<div class="empty"><b>Nothing new</b>Every engine named in recipes is already tracked.</div>';
    return page;
  }

  VIEWS.watchlist = (root) => {
    const ign = typedVariants().filter((v) => v.verdict === "ignore");
    const tests = D.tests.filter(inType), watch = D.watch.filter(inType), dropped = (D.dropped || []).filter(inType);
    const reasonOf = (v) => { const r = (v.why || (v.reasons || []).slice(-1)[0]) || "other"; if ((v.flags || []).includes("too-early")) return "Too early to tell: under 2 days old, re-checked daily for a week"; if (/low signal|low-signal|little traction/i.test(r)) return "Low signal: unknown author, little traction (re-checked daily for a week)"; if (/format/i.test(r)) return "A format our engines do not serve"; if (/does not fit|too big/i.test(r)) return "Does not fit any of our machines"; if (/size unknown/i.test(r)) return "Size unknown and low signal"; if (/base pretraining/i.test(r)) return "Base checkpoint, not a serving model"; if (/no slot for task/i.test(r)) return "A task we do not run"; if (/licence/i.test(r)) return "Licence blocks the slot"; if (/part of a model/i.test(r)) return "Part of a model, not a whole one"; return "Other"; };
    const groups = {}; ign.forEach((v) => (groups[reasonOf(v)] = groups[reasonOf(v)] || []).push(v));
    const card = (t, k) => `<div class="card" data-id="${esc(t.title || t.id)}" style="--c:var(--st-${k})"><b>${esc((t.title || t.id).split("/").pop())}</b><span class="muted" style="font-size:11.5px">${esc((t.title || t.id).split("/")[0])}</span><p>${esc(say((t.why || (t.reasons || []).slice(-1)[0])))}</p><div class="foot">${(t.slots || []).slice(0, 3).map((s) => `<span class="chip">${esc((SLOTNAME[s] || s).split("(")[0])}</span>`).join("")}${(t.flags || []).filter((f) => ["promoted", "licence-check", "no-benchmark", "proven-fit", "gated"].includes(f)).map((f) => `<span class="chip">${esc(f.replace("-", " "))}</span>`).join("")}<span class="acts">${markBtns(t.title || t.id)}</span></div></div>`;
    const col = (title, cap, k, items, empty, extra = "") => `<section class="panel col"><div class="hd" style="flex-wrap:wrap"><span class="dot" style="background:var(--st-${k})"></span><h2>${title}</h2><span class="count-pill" style="margin-left:auto">${items.length}</span><span class="cap">${cap}</span></div><div class="bd scroll">${items.length ? items.map((t) => card(t, k)).join("") : `<div class="empty"><b>${empty[0]}</b>${empty[1]}</div>`}${extra}</div></section>`;
    const nu = D.nextUp || [], nb = D.budget || {};
    const nextBlock = (nu.length || nb.over_ceiling) ? `<div class="subhead">Next up <b>${nu.length}</b></div>${nb.over_ceiling ? `<p class="muted" style="font-size:11.5px">Weekly limit of ${nb.cap} exceeded by ${nb.over_ceiling}: proven upgrades are never held back by the weekly limit.</p>` : ""}${nu.map((r) => `<div class="item" style="padding:4px 0"><b style="font-size:12px">${esc((r.build || r.opportunity || "").split("/").pop())}</b> <span class="muted" style="font-size:11px">${esc(r.category || "")}</span><div class="muted" style="font-size:11.5px">${esc(r.why || "")}</div></div>`).join("")}` : "";
    const page = h(`<div class="page p-watch">${col("Worth testing", "Confirmed leads, one-source leads, published claims, strong lab releases and popular uploads. Testing is off, so nothing runs yet.", "test", tests, ["Nothing this week", S.type === "all" ? "" : "No upload of this type is worth testing."], nextBlock)}
      ${col("Watching", "Promising, but one source so far, no benchmark yet, or too big without a recipe.", "watch", watch, ["Nothing on watch", S.type === "all" ? "" : "No upload of this type is on watch."])}
      ${col("Dropped on one source", `One leaderboard puts it ${D.rules.one_source_gap}+ points behind and none disagrees.`, "drop", dropped, ["None this week", "No new model sat clearly behind on any leaderboard."])}

      <section class="panel col"><div class="hd" style="flex-wrap:wrap"><span class="dot" style="background:var(--st-ignore)"></span><h2>Set aside</h2><span class="count-pill" style="margin-left:auto">${ign.length}</span><span class="cap" style="width:100%">Ignored, grouped by reason. Click a reason to list them.</span></div><div class="bd scroll reasons">
      ${Object.entries(groups).sort((a, b) => b[1].length - a[1].length).map(([r, items]) => `<div class="hbar" role="button" tabindex="0" data-r="${esc(r)}" aria-pressed="${S.ignoredReason === r}" style="height:auto;min-height:24px;padding:4px"><span class="nm" style="white-space:normal">${esc(r)}</span><svg data-frac="${items.length / ign.length}"></svg><span class="n">${items.length}</span></div>`).join("")}
      <div id="ignList" style="display:flex;flex-direction:column;gap:8px;margin-top:10px"></div></div></section></div>`);
    root.append(page);
    $$("svg[data-frac]", page).forEach((s) => Charts.hbar(s, +s.dataset.frac, css("--st-ignore")));
    const showIgn = () => { $("#ignList").innerHTML = S.ignoredReason ? (groups[S.ignoredReason] || []).slice(0, 40).map((v) => card({ title: v.id, reasons: v.reasons, slots: v.slots, flags: v.flags }, "ignore")).join("") : ""; bindCards($("#ignList")); $$(".reasons .hbar", page).forEach((b) => b.setAttribute("aria-pressed", b.dataset.r === S.ignoredReason)); };
    $$(".reasons .hbar", page).forEach((b) => b.addEventListener("click", () => { S.ignoredReason = S.ignoredReason === b.dataset.r ? "" : b.dataset.r; showIgn(); }));
    const bindCards = (r) => { r.querySelectorAll(".card").forEach((c) => c.addEventListener("click", (e) => { if (e.target.closest("button,a")) return; peekVariant(c.dataset.id); })); bindMarks(r); };
    bindCards(page); showIgn();
    return page;
  };

  VIEWS.teams = (root) => {
    const ROLE = {"coding": "Coding", "qa": "QA", "research": "Research", "content": "Content", "design": "Design", "ops": "Ops and security", "admin": "Admin and inbox", "knowledge": "Knowledge", "teaching": "Teaching", "voice": "Voice", "governance": "Governance", "orchestrator": "Orchestration"};
    const P = D.profiles || {}; const cands = D.families.filter((f) => f.fits && (f.status !== "reference" || (f.scores.overall && f.scores.overall.v >= 45))).sort((a, b) => (b.scores.overall?.v || 0) - (a.scores.overall?.v || 0)).slice(0, 9);
    const page = h(`<div class="page p-teams"><section class="panel"><div class="hd"><h2>Best local option per team</h2><span class="cap">Averages the purposes each lead's work needs, across models that fit our hardware</span></div><div class="bd scroll">
      ${Object.entries(P).map(([k, v]) => { const f = fam[v.best]; return `<div class="team"><div class="who"><b>${esc(k[0].toUpperCase() + k.slice(1))}</b><span>${esc(ROLE[k] || "")}</span></div><div class="best"><b>${f ? esc(clean(f.label)) : '<span class="muted">No scored option</span>'}</b><div class="needs">${(v.needs || []).map((p) => `<span class="chip" ${(v.no_source_yet || []).includes(p) ? 'style="border-style:dashed;opacity:.7" title="No benchmark source yet"' : ""}>${PL[p] || p}</span>`).join("")}</div></div>
        <div class="gauge"><svg viewBox="0 0 100 10" preserveAspectRatio="none"><rect x="0" y="1" width="100" height="8" fill="var(--line)"/><rect x="0" y="1" width="${v.score || 0}" height="8" fill="${Charts.fill(css("--accent"), 0.75)}" class="grow"/></svg><span>${v.score != null ? v.score.toFixed(1) : "n/a"}</span></div></div>`; }).join("")}
      </div></section><section class="panel"><div class="hd"><h2>Purposes against candidates</h2><span class="cap">Top local options that fit. Dashed = one source.</span></div><div class="bd scroll"><div class="heat" style="grid-template-columns:150px repeat(${D.purposes.length},minmax(0,1fr))"><span></span>${D.purposes.map((p) => `<span class="hh" title="${esc(PL[p])}">${PL[p]}</span>`).join("")}
      ${cands.map((f) => `<span class="hl" title="${esc(clean(f.label))}"><span class="dot" style="background:var(--st-${stKey(f.status)});margin-right:6px"></span>${esc(short(clean(f.label), 20))}</span>${D.purposes.map((p) => { const s = f.scores[p]; return `<span class="hc" style="background:${heatBg(s?.v)};${s && s.n < 2 ? "outline:1.5px dashed color-mix(in srgb,var(--st-watch) 75%,transparent);outline-offset:-2px" : ""}">${s ? s.v.toFixed(0) : '<span class="muted">·</span>'}</span>`; }).join("")}`).join("")}
      </div><p class="muted" style="font-size:12px;margin-top:12px">Writing has no benchmark source yet, so content and knowledge teams are judged on instructions and overall.</p></div></section></div>`);
    root.append(page); return page;
  };

  VIEWS.sources = (root) => {
    const R = D.rules; const okCol = (s) => (s === "ok" ? "var(--st-test)" : s === "partial" ? "var(--st-watch)" : s === "not connected" || s === "not built" ? "var(--st-ignore)" : "var(--st-alert)");
    const cover = D.purposes.map((p) => { const fs = D.families.filter((f) => f.fits && f.scores[p]); return [p, fs.length, fs.filter((f) => f.scores[p].n >= 2).length]; });
    const page = h(`<div class="page p-sources"><section class="panel"><div class="hd"><h2>Source health</h2><span class="cap">Last run ${esc(D.snapshot)}</span></div><div class="bd scroll">
      ${D.health.map((s) => `<div class="src"><span class="dot" style="background:${okCol(s.status)}"></span><div style="min-width:0"><b>${esc(s.source)}</b><span title="${esc(s.detail || "")}">${esc(s.status)} · ${esc(s.detail || "")}</span></div><span class="n">${fmt(s.count || 0)}</span></div>`).join("")}
      </div></section><section class="panel"><div class="hd"><h2>How the radar decides</h2><span class="cap">Numbers read from the radar's config</span></div><div class="bd scroll">
      <div class="rule"><span class="big">1</span><b>One scale for every leaderboard</b><p>Each purpose is scored on one anchor leaderboard's 0-100 scale. Other leaderboards are lined up through the models they share (at least 6, agreeing closely), then averaged. A list that cannot be lined up is still used to compare two models on the same test, never in the averaged score.</p></div>
      <div class="rule"><span class="big">=</span><b>Like-for-like comparisons</b><p>Gaps between two models use only the tests both took. A "non-reasoning" result is never set against a reasoning result, and a short list can never make a model a perfect 100.</p></div>
      <div class="rule"><span class="big">⇄</span><b>Speeds compared like for like</b><p>A machine's baseline is our own measurement where one is recorded. One-request machines compare one-request speeds; a code prompt or several requests at once is set apart. The swarm is judged on total speed with many requests at once. A same-rig head-to-head outranks numbers from different rigs and gives an estimate for our setup.</p></div>
      <div class="rule"><span class="big">${Math.round((R.quality_floor || 0.97) * 100)}%</span><b>Low-bit fits are shown, never counted as full fits</b><p>A recipe that runs a model below the quality floor (for example a 763B model at 1.55 bits on one Spark) proves it runs, not that it keeps its scores. It is listed as "only at low bits", never as the best option.</p></div>
      <div class="rule"><span class="big">±</span><b>Each purpose in its own units</b><p>Language scores are out of 100; image, video and voice use arena Elo (a gap under 25 is a tie); transcription uses word accuracy (a gap under 0.5 points is a tie); embeddings use the MTEB average.</p></div>
      <div class="rule"><span class="big">7d</span><b>Uploads are re-checked for a week</b><p>An upload set aside for low signal is re-judged daily with fresh likes and downloads and promoted with a reason when it earns traction. Uploads under two days old are marked too early to tell.</p></div>
      <div class="rule"><span class="big">${R.min_sources}</span><b>Sources needed to call a winner</b><p>A model is only "worth testing" when at least ${R.min_sources} independent leaderboards agree it beats what runs, by ${R.margin}+ points.</p></div>
      <div class="rule"><span class="big">50%</span><b>Evidence needed to be "best known"</b><p>An option must be scored on at least as much of a machine's job as what runs there (and at least half of it) before it can be called the best known option.</p></div>
      <div class="rule"><span class="big">${R.one_source_gap}</span><b>Points behind to drop on one source</b><p>One leaderboard may drop a model if it is ${R.one_source_gap}+ points behind and no leaderboard disagrees. These are listed so you can check them.</p></div>
      <div class="rule"><span class="big">${R.dispute_points}</span><b>Points apart = disputed</b><p>When sources point opposite ways by more than ${R.dispute_points} points, the model stays on watch.</p></div>
      <div class="rule"><span class="big">${Math.round(R.quality_floor * 100)}%</span><b>Quality floor for a compressed build</b><p>A quant only counts as fitting if it keeps about ${Math.round(R.quality_floor * 100)}% of the full model's quality. Big models tolerate lower bit widths.</p></div>
      <div class="rule"><span class="big">${R.traction.min_likes}</span><b>Likes for a stranger's upload to count</b><p>Or ${fmt(R.traction.min_downloads)} downloads with at least ${R.traction.min_likes_with_downloads} likes. Mirrors and bots inflate downloads.</p></div>
      <div class="rule"><span class="big">${Object.values(R.boxes).map((b) => b.gb).join("/")}</span><b>GB of room for weights</b><p>${Object.values(R.boxes).map((b) => `${esc(b.label)} ${b.gb} GB`).join(" · ")}. A published recipe overrides the size maths.</p></div>
      <div class="rule"><span class="big" style="color:var(--st-watch)">Off</span><b>Testing and downloads</b><p>Phase 1 is reporting only. Nothing is downloaded, tested or switched; every swap needs your yes.</p></div>
      </div></section><section class="panel"><div class="hd"><h2>Coverage</h2><span class="cap">Models that fit, scored per purpose</span></div><div class="bd scroll">
      ${cover.map(([p, n, two]) => `<div class="hbar" style="grid-template-columns:96px minmax(0,1fr) 52px;cursor:default"><span class="nm">${PL[p]}</span><svg data-frac="${n / Math.max(...cover.map((c) => c[1]), 1)}" data-two="${two / Math.max(n, 1)}"></svg><span class="n">${two}/${n}</span></div>`).join("")}
      <p class="muted" style="font-size:12px;margin:10px 0 14px">Second number = scored by one source or more; first = by two or more.</p><div class="subhead">Credit</div><p class="t2" style="font-size:12px;line-height:1.6">${esc(D.credit)}</p></div></section></div>`);
    root.append(page); $$("svg[data-frac]", page).forEach((s) => Charts.hbar(s, +s.dataset.frac, +s.dataset.two >= 0.5 ? css("--st-test") : css("--st-watch")));
        const gaps = [];
    (D.live || []).filter((l) => l.status !== "ok" || l.match === false).forEach((l) => gaps.push(l.match === false ? `${l.label}: the server reports ${l.serving}, but the machine list says ${l.listed}. Update the list or check the server.` : `${l.label}: its server (${l.url}) ${liveWhy(l)}, so what it runs cannot be checked.`));
    D.slots.filter((s) => s.note).forEach((s) => gaps.push(`${s.label}: ${s.note}`));
    D.slots.filter((s) => s.engines && s.engines.rows && !s.measured && s.modality === "llm").forEach((s) => gaps.push(`${s.label}: no measurement of our own setup's speed, so engines are compared on published results only.`));
    D.slots.filter((s) => (s.purpose_rows || []).some((r) => !r.current)).forEach((s) => gaps.push(`${s.label}: ${(s.purpose_rows || []).filter((r) => !r.current).map((r) => r.current_name).join(", ")} is on no leaderboard the radar reads; the open models that fit are still ranked.`));
    gaps.push("Transcription has one source: the Open ASR leaderboard's results need a Hugging Face login, so they are not read yet.");
    page.append(h(`<section class="panel gaps"><div class="hd"><h2>Known gaps</h2><span class="cap">What the radar cannot see yet, and what would close it</span></div><div class="bd scroll"><ul class="facts">${gaps.map((g) => `<li>${esc(g)}</li>`).join("")}</ul></div></section>`));
    return page;
  };

  /* ---------- layers ---------- */
  function spot(el) { el.addEventListener("pointermove", (e) => { const r = el.getBoundingClientRect(); el.style.setProperty("--mx", e.clientX - r.left + "px"); el.style.setProperty("--my", e.clientY - r.top + "px"); }); }
  const stack = [];
  function openLayer(node, scrim = true) {
    let s = null; if (scrim) { s = h('<div class="scrim"></div>'); document.body.append(s); s.addEventListener("click", closeTop); requestAnimationFrame(() => s.classList.add("open")); }
    document.body.append(node); requestAnimationFrame(() => node.classList.add("open")); const ret = document.activeElement; stack.push({ node, s, ret });
    (node.querySelector("input") || node.querySelector("button,[tabindex]") || node).focus({ preventScroll: true });
  }
  function closeTop() { const t = stack.pop(); if (!t) return; t.node.classList.remove("open"); t.s && t.s.classList.remove("open"); setTimeout(() => { t.node.remove(); t.s && t.s.remove(); }, 380); t.ret && t.ret.focus && t.ret.focus(); }
  /* ---------- judged numbers: quality, speed, context (Sahil 18/12 (d)) ---------- */
  const PLm = Object.assign({}, PL, D.purpose_labels || {});
  const UNIT = D.units || {};
  const fmtCtx = (n) => !n ? null : n >= 1048576 ? `${+(n / 1048576).toFixed(n % 1048576 ? 1 : 0)}M` : n >= 1024 ? `${Math.round(n / 1024)}K` : String(n);
  const uval = (p, v) => v == null ? "n/a" : p === "stt" ? `${v.toFixed(1)}%` : UNIT[p] === "Elo" ? `${Math.round(v)}` : v.toFixed(1);
  const uname = (p) => p === "stt" ? "word accuracy" : UNIT[p] === "Elo" ? "arena Elo" : UNIT[p] === "MTEB average" ? "MTEB average" : "score /100";
  const famName = (k) => fam[k] ? clean(fam[k].label).split("/").pop() : String(k || "").replace(/-/g, " ");
  const incName = (s) => (s.incumbent || "").replace(/^localgen:\s*/i, "").split("(")[0].trim();
  function slotWeighted(f, s) {
    const w = s.purposes || {}; let tot = 0, got = 0, sum = 0;
    for (const [p, x] of Object.entries(w)) { tot += x; const sc = f.scores[p]; if (sc) { got += x; sum += x * sc.v; } }
    return got ? { v: sum / got, cov: got / tot } : null;
  }
  function speedOn(f, box, many) {
    const sp = (f && f.speeds && f.speeds[box]) || null; if (!sp) return null;
    return many ? sp.many || null : sp.one || null;
  }
  function ourSpeed(s) {
    const e = s.engines || {};
    if (s.measured) return { tok: s.measured.tok_s, kind: "ours", note: `our measurement, ${esc(s.measured.date || "")}` };
    const ours = (e.rows || []).find((r) => r.engine_ours && r.best);
    if (ours) return { tok: ours.best.tok_s, kind: "published", streams: ours.best.streams, note: `published result for ${esc(ours.engine)}, not our setup` };
    return null;
  }

  function machineCard(s) {
    const media = s.modality && s.modality !== "llm";
    if (media) {
      const rows = s.purpose_rows || [];
      const lines = rows.map((r) => {
        const top = r.options && r.options[0];
        const cur = r.current ? `<b class="num">${uval(r.purpose, r.current_score)}</b> ${esc(famName(r.current))}`
          : `${esc(r.current_name || "not named")} <span class="muted">· not ranked</span>`;
        const best = top && top.family !== r.current ? `<span class="muted">best open:</span> ${uval(r.purpose, top.score)} ${esc(famName(top.family))}` : top ? '<span class="muted">best open that fits</span>' : '<span class="muted">no open model fits</span>';
        const nm = (r.near || []).length ? `<span class="l muted">${r.near.length} better, but too big</span>` : "";
        return `<span class="pl" title="${esc((r.near || []).map((n) => famName(n.family) + ": " + n.why).join("\n"))}"><i>${esc(PLm[r.purpose] || r.purpose)}${r.rank ? ` · #${r.rank} of ${r.of} open` : ""}</i><span class="l">${cur}</span><span class="l">${best}</span>${nm}</span>`;
      }).join("");
      return `<button class="slot mslot" data-slot="${s.id}"><span class="row1"><span class="box">${esc(s.label)}</span><span class="budget">${s.budget_gb ? s.budget_gb + " GB" : ""}</span></span>
        <span class="model" title="${esc(s.incumbent || "")}">${esc(incName(s) || "Nothing running")}</span>
        <span class="plist">${lines || `<span class="muted">${esc(s.note || "No leaderboard for this machine yet")}</span>`}</span></button>`;
    }
    const cur = fam[s.current], sp = ourSpeed(s), e = s.engines || {};
    const ctx = s.served_context ? `${fmtCtx(s.served_context)}${cur && cur.max_context ? ` / ${fmtCtx(cur.max_context)}` : ""}` : cur && cur.max_context ? `max ${fmtCtx(cur.max_context)}` : "n/a";
    const q = s.current_score != null ? `${s.current_score.toFixed(1)}` : "n/a";
    const best = fam[s.best], other = best && s.best !== s.current;
    let line, lineTitle = "";
    if (other && s.delta && s.delta.diff != null) {
      const one = s.delta.sources < 2, d = s.delta.diff;
      line = `<span class="${one ? "st-watch" : d > 0 ? "st-test" : "muted"}">${d > 0 ? "▲ +" : "▼ "}${Math.abs(d).toFixed(1)}${one ? "?" : ""}</span> ${esc(clean(best.label))}`;
      lineTitle = `${clean(best.label)} is ${d > 0 ? "ahead by " : "behind by "}${Math.abs(d).toFixed(1)} on the tests both took (${s.delta.sources} source${s.delta.sources > 1 ? "s" : ""}${one ? ": not enough to call it" : ""})`;
    } else if (other) { line = `<span class="muted">Best scored:</span> ${esc(clean(best.label))}`; lineTitle = `${clean(best.label)} scores ${s.best_score}; ${s.current_score != null ? "the two share no tests" : "what runs here has no score to compare"}`; }
    else if (cur) line = '<span class="muted">Best option already</span>';
    else line = '<span class="muted">No scored option yet</span>';
    const low = (s.low_bit_options || [])[0];
    const flag = (e.faster_than_ours || []).length ? `<span class="pill st-watch"><i></i>${e.faster_than_ours.length} faster engine${e.faster_than_ours.length > 1 ? "s" : ""}</span>` : "";
    return `<button class="slot ${cur || s.incumbent ? "" : "empty"}" data-slot="${s.id}">
      <span class="row1"><span class="box" title="${esc(s.label)}">${esc(s.label)}</span>${D.customHardware ? `<span class="budget">${esc(D.boxLabels[s.box] || s.box)}</span>` : ""}${s.live && s.live.match === false ? '<span class="pill st-alert" title="The server reports a different model"><i></i>check</span>' : ""}</span>
      <span class="model" title="${esc(s.incumbent || "")}${cur ? " · scored as " + esc(clean(cur.label)) : ""}">${esc(incName(s) || "Nothing running")}</span>
      <span class="tri"><span title="${s.current_coverage != null ? Math.round(s.current_coverage * 100) + "% of the job is scored" : "no lined-up score"}"><i>Quality</i><b class="num">${q === "n/a" ? "–" : q}</b><small>${s.current_rank ? `#${s.current_rank} of ${s.rank_of}` : q === "n/a" ? "no score" : ""}</small></span>
        <span title="${sp ? esc(sp.note.replace(/<[^>]+>/g, "")) + (sp.streams ? `, total with ${sp.streams} at once` : "") : "no speed measured for this setup"}"><i>tok/s</i><b class="num">${sp ? sp.tok.toFixed(0) : "–"}</b><small>${sp ? (sp.streams ? `${sp.streams} users` : sp.kind === "ours" ? "ours" : "others'") : "none yet"}</small></span>
        <span title="${ctx === "n/a" ? "context not recorded" : "served context" + (ctx.includes(" / ") ? ", of the model's " + ctx.split(" / ")[1] : "")}"><i>Context</i><b class="num">${ctx === "n/a" ? "–" : ctx.split(" / ")[0].replace("max ", "")}</b><small>${ctx.includes(" / ") ? "of " + ctx.split(" / ")[1] : ctx === "n/a" ? "unknown" : ctx.startsWith("max") ? "max" : "served"}</small></span></span>
      <span class="delta" title="${esc(lineTitle)}">${line}</span>${low || flag ? `<span class="flags">${low ? `<span class="pill st-ignore" title="${esc(s.low_bit_options.map((o) => famName(o.family) + " " + o.score).join(", "))}: higher scores, but they run here only below the quality floor"><i></i>${s.low_bit_options.length} only at low bits</span>` : ""}${flag}</span>` : ""}</button>`;
  }

  /* ---------- wide sheet with tabs (Sahil 18/12 (e): the slide-out overlapped; more room, tabs) ---------- */
  function sheet(title, sub, tabs, foot) {
    const d = h(`<aside class="drawer wide" role="dialog" aria-modal="true" aria-label="${esc(title)}"><div class="dh"><div style="flex:1;min-width:0"><h3>${esc(title)}</h3><p>${sub}</p></div><button class="iconbtn" data-close aria-label="Close">${ICON.no}</button></div>
      ${tabs.length > 1 ? `<div class="stabs" role="tablist">${tabs.map((t, i) => `<button role="tab" data-tab="${t.id}" aria-selected="${i === 0}">${esc(t.label)}${t.count != null ? ` <b class="num">${t.count}</b>` : ""}</button>`).join("")}</div>` : ""}
      <div class="db">${tabs.map((t, i) => `<section class="pane" data-pane="${t.id}" ${i ? "hidden" : ""}>${t.html}</section>`).join("")}</div>${foot ? `<div class="df">${foot}</div>` : ""}</aside>`);
    d.querySelector("[data-close]").addEventListener("click", closeTop);
    d.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => {
      d.querySelectorAll("[data-tab]").forEach((x) => x.setAttribute("aria-selected", x === b));
      d.querySelectorAll("[data-pane]").forEach((p) => (p.hidden = p.dataset.pane !== b.dataset.tab));
      d.querySelector(".db").scrollTop = 0;
    }));
    bindMarks(d); return d;
  }
  const tile = (label, value, sub, cls = "") => `<div class="tile ${cls}"><i>${label}</i><b class="num">${value}</b><span>${sub}</span></div>`;
  function speedTable(rows, box) {
    if (!rows.length) return `<p class="muted small">No measured result for this model on ${esc(BOXN[box] || "our hardware")} yet.</p>`;
    const max = Math.max(1, ...rows.map((r) => r.tok_s || 0));
    return `<div class="stable"><div class="shead"><span>Where</span><span>Engine</span><span>Setup</span><span>Speed</span><span>Conditions</span><span></span></div>${rows.map((r) => `<div class="srow"><span>${esc(BOXS[firstBox(r)] || "")}</span><span>${esc(r.engine || "not stated")}</span><span class="setup" title="${esc([r.quant, r.spec].filter(Boolean).join(" · "))}">${esc([r.quant, r.spec].filter(Boolean).join(" · ") || "-")}</span>
      <span>${speedBar(r.tok_s, max, !r.measured)}</span><span class="cond">${esc(conditionText(r))}</span><a class="iconbtn" href="${esc(webUrl(r.url))}" target="_blank" rel="noopener" title="Open the source">${ICON.out}</a></div>`).join("")}</div>`;
  }
  function conditionText(r) {
    const c = [];
    c.push(r.concurrency === "1" ? "one request" : r.concurrency ? `${r.concurrency} at once` : "requests at once not stated");
    if (r.prompt) c.push(`${r.prompt} prompt`);
    if (r.served_context) c.push(`${fmtCtx(r.served_context)} served`);
    if ((r.agg || []).length) c.push(r.agg.map((a) => `${a.tok_s} tok/s ×${a.streams}`).join(", "));
    if (!r.measured) c.push("claim in free text");
    return c.join(" · ");
  }
  function familyVerdict(f) {
    const boxes = ["spark", "rig_single", "spark_pair", "rig_dual"].filter((b) => f.speeds && f.speeds[b]);
    const sp = boxes.map((b) => { const x = f.speeds[b]; const one = x.one ? `${x.one.tok_s.toFixed(0)} tok/s one request (${esc(x.one.engine || "")}, ${esc(x.one.quant || "quant not stated")})` : "no comparable one-request speed";
      const many = x.many ? ` · ${x.many.tok_s.toFixed(0)} tok/s with ${x.many.streams} at once` : ""; return `<li><b>${esc(BOXN[b])}:</b> ${one}${many}</li>`; }).join("");
    const fit = Object.entries(f.fit_text || {}).map(([b, t]) => `<li><b>${esc(BOXN[b] || b)}:</b> ${esc(t)}</li>`).join("");
    return `<div class="tiles">${tile("Size", f.params_b ? `${f.params_b}B` : "n/a", f.params_from === "hf" ? "parameters, from the model's files" : f.params_from === "name" ? "parameters, from its name only" : "not known")}
        ${tile("Context", fmtCtx(f.max_context) || "n/a", f.max_context ? "longest its config allows" : "not in its config")}
        ${tile("Status", STATUS[f.status] || f.status, say(f.why || (f.reasons || []).slice(-1)[0] || ""))}</div>
      <div class="cols"><div><h4>Speed on our hardware</h4>${sp ? `<ul class="facts">${sp}</ul>` : '<p class="muted small">No measured speed on our hardware yet.</p>'}</div>
      <div><h4>How it fits</h4>${fit ? `<ul class="facts">${fit}</ul>` : `<p class="muted small">${f.fits ? "Fits by size at a quant that keeps quality." : "Too big for our boxes at a quant that keeps quality."}</p>`}
      ${(f.low_bit || []).length ? `<p class="warn small">Runs on ${esc(f.low_bit.map((b) => BOXN[b] || b).join(", "))} only below the quality floor: its scores are for the full model.</p>` : ""}</div></div>`;
  }
  function scoresPane(f) {
    if (!f) return '<p class="muted">No public leaderboard scores this model yet.</p>';
    const rows = Object.entries(f.scores).map(([p, s]) => { const pct = barPct(p, s.v);
      return `<div class="sbar"><span class="t2">${esc(PLm[p] || p)}</span><svg viewBox="0 0 100 10" preserveAspectRatio="none"><rect x="0" y="1" width="100" height="8" fill="var(--line)"/><rect x="0" y="1" width="${pct}" height="8" fill="${Charts.fill(css("--accent"), 0.75)}"/></svg><span class="num">${uval(p, s.v)}</span><span class="muted">${uname(p)} · ${s.n} source${s.n > 1 ? "s" : ""}</span></div>`; }).join("");
    const ev = f.evidence || [];
    const val = (e) => e.v <= 1 && e.p !== "stt" ? `${(e.v * 100).toFixed(1)}%` : e.p === "stt" && e.v <= 1 ? `${(e.v * 100).toFixed(2)}% WER` : e.v.toFixed(1);
    const state = (e) => e.note === "non-reasoning" ? '<span class="pill st-watch"><i></i>non-reasoning, kept apart</span>' : e.a ? '<span class="pill st-current"><i></i>anchor scale</span>' : e.on ? '<span class="pill st-test"><i></i>lined up</span>' : '<span class="pill st-ignore"><i></i>like-for-like only</span>';
    return `<div class="sbars">${rows}</div>${ev.length ? `<h4>Every result behind the scores <span class="num">${ev.length}</span></h4><div class="etable"><div class="ehead"><span>Purpose</span><span>Source</span><span>Test</span><span>Value</span><span>Used as</span></div>${ev.map((e) => `<div class="erow"><span class="t2">${esc(PLm[e.p] || e.p)}</span><span>${esc(SRC[e.s] || e.s)}</span><span class="muted">${esc(e.t && e.t !== e.p ? e.t : "-")}</span><span class="num">${val(e)}</span><span>${state(e)}</span></div>`).join("")}</div>` : ""}`;
  }
  function variantsPane(vs) {
    return vs.length ? `<div class="vgrid">${vs.map((v) => `<div class="lrow" data-v="${esc(v.id)}" style="--c:${vcol(v)}"><span class="edge"></span><div style="min-width:0"><div class="t">${esc(v.name)} <small>${esc(v.author)}</small></div><div class="m">${REL[v.relation]} · ${esc(say((v.why || (v.reasons || []).slice(-1)[0])))}</div></div><span class="chip">${STATUS[v.verdict]}</span></div>`).join("")}</div>` : '<p class="muted small">None this week.</p>';
  }
  function peekFamily(key, slot) {
    const f = fam[key]; if (!f) return; const vs = D.variants.filter((v) => v.group === key); const rs = D.recipesAll.filter((r) => r.family === key);
    const measured = rs.filter((r) => r.measured && r.tok_s != null).sort((a, b) => b.tok_s - a.tok_s);
    const tabs = [{ id: "verdict", label: "Verdict", html: familyVerdict(f) }, { id: "scores", label: "Scores", count: Object.keys(f.scores).length, html: scoresPane(f) },
      { id: "speed", label: "Speed", count: measured.length, html: speedTable(measured, null) }, { id: "variants", label: "Variants", count: vs.length, html: variantsPane(vs) },
      { id: "recipes", label: "Recipes", count: rs.length, html: rs.length ? `<ul class="facts">${rs.map((r) => `<li><b>${esc(r.boxes.map((b) => BOXS[b] || b).join(", ") || "-")}</b> <a href="${esc(webUrl(r.url))}" target="_blank" rel="noopener">${esc(r.title)}</a> <span class="muted">${esc(r.site)}</span></li>`).join("")}</ul>` : '<p class="muted small">No published recipe yet.</p>' }];
    const d = sheet(clean(f.label), `${STATUS[f.status] || f.status}${f.repo ? " · " + esc(f.repo) : f.example ? " · e.g. " + esc(f.example) : ""}`, tabs, `<button class="btn" data-cmp="${key}">${S.compare.includes(key) ? "In compare" : "Add to compare"}</button><a class="btn ghost" href="#/leaderboard/table" data-close2>Open in table</a>`);
    d.querySelectorAll("[data-v]").forEach((r) => r.addEventListener("click", () => { closeTop(); setTimeout(() => peekVariant(r.dataset.v), 380); }));
    d.querySelector("[data-cmp]").addEventListener("click", (e) => { addCompare(key); e.currentTarget.textContent = "In compare"; });
    d.querySelector("[data-close2]").addEventListener("click", closeTop);
    openLayer(d);
  }
  function peekVariant(id) {
    const v = variantById[id]; if (!v) return; const part = v.relation === "part", f = part ? null : fam[v.group] || (v.base && fam[v.base]); const g = groupOf[v.group];
    const facts = `<div class="cols"><div><h4>Why this verdict</h4><ul class="facts">${(v.reasons || []).map((r) => `<li>${esc(say(r))}</li>`).join("") || "<li>No reason recorded</li>"}</ul></div>
      <div><h4>Facts</h4><dl class="kv"><dt>Base model</dt><dd>${esc(g ? g.label : v.base || "itself")}${g?.slot ? ` · runs on ${esc(SLOTNAME[g.slot])}` : ""}</dd><dt>Author</dt><dd>${esc(v.author)}${v.trusted ? " · trusted quantiser" : v.lab ? " · watched lab" : ""}</dd><dt>Published</dt><dd>${esc(v.created)}</dd>
      <dt>Fits</dt><dd>${Object.entries(v.fit || {}).map(([k, t]) => `${esc(BOX[k] || k)}: ${esc(t)}`).join("<br>") || "No box"}</dd><dt>Traction</dt><dd class="num">♥ ${fmt(v.likes)} · ↓ ${fmt(v.downloads)}</dd><dt>Licence</dt><dd>${esc(v.licence || "unknown")}</dd>
      ${v.flags.length ? `<dt>Flags</dt><dd>${v.flags.map((x) => `<span class="chip">${esc(x)}</span>`).join(" ")}</dd>` : ""}</dl></div></div>`;
    const tabs = [{ id: "verdict", label: "Verdict", html: `<div>${pill(v.verdict)} <span class="chip">${REL[v.relation]}</span> ${v.formats.map((x) => `<span class="chip">${esc(x.toUpperCase())}</span>`).join(" ")}</div>${facts}` },
      { id: "scores", label: f ? "Scores (as " + short(clean(f.label), 18) + ")" : "Scores", html: part ? '<p class="muted small">Part of a model, so it never borrows the whole model\'s scores.</p>' : scoresPane(f) }];
    if (f) tabs.push({ id: "model", label: "Model facts", html: familyVerdict(f) });
    openLayer(sheet(v.name, `${esc(v.author)} · ${esc(v.task || "")}`, tabs, `${markBtns(v.id)}<a class="btn primary" href="${esc(webUrl(v.url))}" target="_blank" rel="noopener">Open on Hugging Face ${ICON.out}</a>${f ? `<button class="btn" data-cmpv="${f.family}">Add ${esc(short(clean(f.label), 16))} to compare</button>` : ""}`));
    const b = $(".drawer:last-of-type [data-cmpv]"); b && b.addEventListener("click", () => { addCompare(b.dataset.cmpv); b.textContent = "In compare"; });
  }
  function slotOptions(s) {
    const box = s.box, many = (s.engines || {}).load === "many";
    const rows = D.families.filter((f) => f.family === s.current || (f.slots || []).includes(s.id)).map((f) => ({ f, q: slotWeighted(f, s) })).filter((x) => x.q)
      .sort((a, b) => b.q.v - a.q.v);
    if (!rows.length) return '<p class="muted small">No scored option for this machine yet.</p>';
    return `<div class="otable"><div class="ohead"><span>Model</span><span>Quality</span><span>Speed here</span><span>Context</span><span>Size</span><span>Fit</span></div>${rows.map(({ f, q }) => {
      const sp = speedOn(f, box, many); const low = (f.low_bit || []).includes(box);
      return `<div class="orow2 ${f.family === s.current ? "cur" : ""}" data-fam="${f.family}"><span class="nm"><b>${esc(short(clean(f.label), 30))}</b>${f.family === s.current ? ' <span class="pill st-current"><i></i>runs now</span>' : ""}</span>
        <span class="num">${q.v.toFixed(1)}${q.cov < 0.999 ? ` <small class="muted">${Math.round(q.cov * 100)}%</small>` : ""}</span>
        <span class="num">${sp ? `${sp.tok_s.toFixed(0)}${many ? ` ×${sp.streams}` : ""}` : '<span class="muted">n/a</span>'}</span>
        <span class="num">${fmtCtx(f.max_context) || '<span class="muted">n/a</span>'}</span><span class="num">${f.params_b ? f.params_b + "B" : "n/a"}${f.params_from === "name" ? '<small class="muted"> name</small>' : ""}</span>
        <span class="${low ? "warn" : "muted"}">${low ? "only below the quality floor" : f.proven ? "published recipe" : "by size"}</span></div>`; }).join("")}</div>
      <p class="muted small">Quality: the machine's purposes averaged on one lined-up scale (a % shows how much of the job is scored). Speed: fastest comparable ${many ? "throughput with many requests at once" : "one-request speed"} measured on ${esc(BOXN[box] || box)} at a quant that keeps quality.</p>`;
  }
  function peekSlot(id) {
    const s = D.slots.find((x) => x.id === id); if (!s) return;
    if (s.modality && s.modality !== "llm") return peekMediaSlot(s);
    const cur = fam[s.current], sp = ourSpeed(s), e = s.engines || {}, best = fam[s.best];
    const bestSp = best ? speedOn(best, s.box, e.load === "many") : null;
    const verdict = `<div class="tiles">${tile("Quality", s.current_score != null ? s.current_score.toFixed(1) : "n/a", s.current_rank ? `#${s.current_rank} of ${s.rank_of} options that fit · ${Math.round((s.current_coverage || 0) * 100)}% of the job scored` : "no lined-up score")}
        ${tile("Speed", sp ? `${sp.tok.toFixed(1)}` : "n/a", sp ? `tok/s${sp.streams ? " with " + sp.streams + " at once" : ""} · ${sp.note}` : "no measurement of our own setup yet")}
        ${tile("Context", fmtCtx(s.served_context) || (cur && fmtCtx(cur.max_context)) || "n/a", s.served_context ? `served now${cur && cur.max_context ? " · model allows " + fmtCtx(cur.max_context) : ""}` : cur && cur.max_context ? "the model allows (what we serve is not recorded)" : "not recorded")}</div>
      <div class="cols"><div><h4>Running now</h4><dl class="kv"><dt>Model</dt><dd>${esc(s.incumbent || "nothing")}${cur && incName(s) && !clean(cur.label).toLowerCase().includes(incName(s).toLowerCase().split(/[ -]/)[0]) ? `<br><span class="muted">scored as its base, ${esc(clean(cur.label))}: it publishes no benchmarks of its own</span>` : ""}</dd>
        <dt>Engine</dt><dd>${esc(s.engine || "not recorded")}</dd><dt>Server</dt><dd>${s.live ? (s.live.match === false ? `<span class="warn">reports ${esc(s.live.serving)}, not the model above</span>` : s.live.match ? `agrees: ${esc(s.live.serving)}` : esc(liveWhy(s.live))) : "no server address recorded"}</dd>
        ${s.measured ? `<dt>Our measurement</dt><dd>${esc(s.measured.setup)}<br><span class="muted">${esc(s.measured.source)}</span></dd>` : ""}</dl></div>
      <div><h4>Best comparable option</h4>${best && s.best !== s.current ? `<dl class="kv"><dt>Model</dt><dd><a href="#" data-fam="${best.family}">${esc(clean(best.label))}</a></dd><dt>Quality</dt><dd>${s.delta && s.delta.diff != null ? `${s.delta.diff > 0 ? "+" : ""}${s.delta.diff} on the tests both took (${s.delta.sources} source${s.delta.sources > 1 ? "s" : ""}): ${esc(s.delta.verdict)}` : "no shared tests"}</dd>
        <dt>Speed here</dt><dd>${bestSp ? `${bestSp.tok_s.toFixed(0)} tok/s${bestSp.streams ? " with " + bestSp.streams + " at once" : ""} (${esc(bestSp.engine || "")}, ${esc(bestSp.quant || "")})` : "not measured on this box"}</dd>
        <dt>Context</dt><dd>${fmtCtx(best.max_context) || "not in its config"}${best.max_context && s.served_context && best.max_context < s.served_context ? ' <span class="warn">less than we serve</span>' : ""}</dd><dt>Size</dt><dd>${best.params_b ? best.params_b + "B" : "n/a"} ${best.params_from === "name" ? "(from its name)" : ""}</dd>
        <dt>Fit</dt><dd>${esc((best.fit_text || {})[s.box] || (best.fits ? "fits by size at a quant that keeps quality" : "not shown to fit"))}</dd></dl>` : '<p class="muted small">What runs is the best comparable option found.</p>'}
      ${(s.low_bit_options || []).length ? `<h4>Higher scores, but only at low bits here</h4><ul class="facts">${s.low_bit_options.map((o) => `<li><a href="#" data-fam="${o.family}">${esc(famName(o.family))}</a> ${o.score} · ${esc(o.fit || "")}${o.tok_s ? ` · ${o.tok_s} tok/s` : ""}: its scores are for the full model</li>`).join("")}</ul>` : ""}</div></div>`;
    const tabs = [{ id: "verdict", label: "Verdict", html: verdict }, { id: "options", label: "Options that fit", html: slotOptions(s) }];
    if (e.rows) tabs.push({ id: "engines", label: "Engines", count: e.rows.length, html: engineCardBody(s) });
    const d = sheet(s.label, esc(s.serves || ""), tabs, `<a class="btn ghost" href="#/engines/running" data-close2>Open engines</a>`);
    d.querySelectorAll("[data-fam]").forEach((a) => a.addEventListener("click", (ev) => { ev.preventDefault(); closeTop(); setTimeout(() => peekFamily(a.dataset.fam, s), 380); }));
    d.querySelector("[data-close2]").addEventListener("click", closeTop);
    openLayer(d);
  }
  function peekMediaSlot(s) {
    const tabs = (s.purpose_rows || []).map((r) => ({ id: r.purpose, label: PLm[r.purpose] || r.purpose, html: `<div class="tiles">${tile("Running now", r.current ? uval(r.purpose, r.current_score) : "not ranked", r.current ? `${esc(famName(r.current))} · ${uname(r.purpose)}${r.rank ? ` · #${r.rank} of ${r.of} open models that fit ${s.budget_gb} GB` : ""}` : `${esc(r.current_name || "not named")} is on no leaderboard we read`)}
        ${tile("Best open that fits", r.options[0] ? uval(r.purpose, r.options[0].score) : "n/a", r.options[0] ? esc(famName(r.options[0].family)) + " · " + esc(r.options[0].fit) : "none found")}
        ${tile("API-only above ours", r.api_only_above != null ? r.api_only_above : "n/a", "models that score higher but cannot run here")}</div>
      <h4>Open models that fit ${s.budget_gb} GB, best first</h4><div class="otable mtab"><div class="ohead"><span>Model</span><span>${esc(uname(r.purpose))}</span><span>Gap</span><span>Size</span><span>Fit</span><span>Weights</span></div>${(r.options || []).map((o) => `<div class="orow2 ${o.family === r.current ? "cur" : ""}"><span class="nm"><b>${esc(famName(o.family))}</b>${o.family === r.current ? ' <span class="pill st-current"><i></i>runs now</span>' : ""}</span><span class="num">${uval(r.purpose, o.score)}</span>
        <span class="num">${r.current_score != null && o.family !== r.current ? `${o.score - r.current_score > 0 ? "+" : ""}${uval(r.purpose, o.score - r.current_score)}` : "-"}</span><span class="num">${o.params_b ? o.params_b + "B" : ((o.fit || "").match(/\(([\d.]+ GB)\)/) || [])[1] || "n/a"}</span><span class="fit" title="${esc(o.fit)}">${esc(o.fit)}</span><span>${o.repo ? `<a href="https://huggingface.co/${esc(o.repo)}" target="_blank" rel="noopener" title="${esc(o.repo)}">${esc(short(o.repo, 28))}</a>` : '<span class="muted">ours</span>'}</span></div>`).join("") || '<p class="muted small">No open model with known size fits yet.</p>'}</div>
      ${(r.near || []).length ? `<h4>Better, but does not fit ${s.budget_gb} GB</h4><div class="otable mtab"><div class="ohead"><span>Model</span><span>${esc(uname(r.purpose))}</span><span>Gap</span><span></span><span></span><span>Why not</span></div>${r.near.map((n) => `<div class="orow2 near"><span class="nm"><b>${esc(famName(n.family))}</b></span><span class="num">${uval(r.purpose, n.score)}</span><span class="num">${r.current_score != null ? `+${uval(r.purpose, n.score - r.current_score)}` : "-"}</span><span></span><span></span><span class="why" title="${esc(n.why)}">${esc(n.why)}</span></div>`).join("")}</div>` : ""}
      <p class="muted small">A gap counts as real at ${r.margin} ${esc(uname(r.purpose))} points or more. ${UNIT[r.purpose] === "Elo" ? "Arena Elo comes from blind votes (Artificial Analysis). " : ""}${["image", "image_edit", "video_i2v", "video_t2v"].includes(r.purpose) ? "Sizes are the main model only: the text encoder and VAE are extra (ComfyUI can keep them in system RAM). " : ""}Open weights are matched to the maker's own Hugging Face repo, or a known repackager's copy.</p>` }));
    if (!tabs.length) tabs.push({ id: "none", label: "Status", html: `<p class="t2">${esc(s.note || "No leaderboard is wired for this machine yet.")}</p>` });
    openLayer(sheet(s.label, esc(`${s.incumbent || "nothing"} · ${s.budget_gb || "?"} GB budget`), tabs));
  }

  function addCompare(key) { if (!S.compare.includes(key)) { S.compare = [...S.compare, key].slice(-4); store.set("compare", S.compare); } tray(); toast(`${clean(fam[key].label)} added to compare`); }
  function tray() {
    let t = $("#tray"); if (!t) { t = h('<div class="tray" id="tray"></div>'); document.body.append(t); }
    t.innerHTML = `<span class="muted">Compare</span>${S.compare.map((k) => `<span class="chip">${esc(short(clean(fam[k]?.label || k), 18))}<button data-rm="${k}" style="margin-left:6px">×</button></span>`).join("")}<button class="btn sm primary" ${S.compare.length < 2 ? "disabled" : ""} id="cmpGo">Compare ${S.compare.length}</button>`;
    t.classList.toggle("open", S.compare.length > 0);
    t.querySelectorAll("[data-rm]").forEach((b) => b.addEventListener("click", () => { S.compare = S.compare.filter((k) => k !== b.dataset.rm); store.set("compare", S.compare); tray(); }));
    $("#cmpGo").addEventListener("click", compareSheet);
  }
  // UX review 18/12: compare knew only the language purposes, so a voice or image model came out blank
  const cmpPurposes = (fs) => [...D.purposes, ...(D.media_purposes || [])].filter((p) => fs.some((f) => f.scores[p]));
  const barPct = (p, v) => Math.max(0, Math.min(100, UNIT[p] === "Elo" ? (v - 800) / 6 : v));
  function compareSheet() {
    const fs = S.compare.map((k) => fam[k]).filter(Boolean); const cols = [css("--accent"), css("--accent-2"), css("--st-watch"), css("--st-current")];
    const sh = h(`<div class="sheet" role="dialog" aria-modal="true" aria-label="Compare"><div class="dh" style="display:flex;padding:16px 18px;border-bottom:1px solid var(--line);gap:10px;align-items:center"><h3 style="font-family:var(--font-display);font-size:calc(22px*var(--display-scale));text-transform:var(--display-case);letter-spacing:var(--display-track);font-weight:var(--display-weight)">Compare</h3><div class="legend" style="padding:0;margin-left:12px">${fs.map((f, i) => `<span><i class="sw" style="background:${cols[i]}"></i>${esc(clean(f.label))}</span>`).join("")}</div><button class="iconbtn" data-close style="margin-left:auto">${ICON.no}</button></div>
      <div style="padding:16px 18px;overflow:auto;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px">${cmpPurposes(fs).map((p) => `<div><div class="subhead" style="margin-top:0">${esc(PLm[p] || p)}${UNIT[p] ? ` <span class="muted" style="text-transform:none;letter-spacing:0">· ${esc(uname(p))}</span>` : ""}</div>${fs.map((f, i) => { const s = f.scores[p]; return `<div style="display:grid;grid-template-columns:minmax(0,1fr) 48px;gap:8px;align-items:center;height:20px"><svg viewBox="0 0 100 10" preserveAspectRatio="none" style="height:10px;width:100%"><rect x="0" y="1" width="100" height="8" fill="var(--line)"/>${s ? `<rect x="0" y="1" width="${barPct(p, s.v)}" height="8" fill="${cols[i]}"/>` : ""}</svg><span class="num" style="font-size:12px;text-align:right">${s ? uval(p, s.v) : "-"}</span></div>`; }).join("")}</div>`).join("")}</div></div>`);
    sh.querySelector("[data-close]").addEventListener("click", closeTop); openLayer(sh);
  }
  function toast(msg, undo) {
    const t = h(`<div class="toast" style="position:relative"><span style="flex:1">${esc(msg)}</span>${undo ? '<button class="btn sm ghost">Undo</button>' : ""}<span class="tbar"></span></div>`);
    $("#toasts").append(t); const kill = () => { t.style.opacity = 0; setTimeout(() => t.remove(), 250); };
    if (undo) t.querySelector("button").addEventListener("click", () => { undo(); kill(); });
    setTimeout(kill, 5000);
  }
  function palette() {
    const items = [...NAV.flatMap((n) => [{ k: "Page", t: n.label, go: () => go(n.id) }, ...(n.subs || []).map(([id, l]) => ({ k: "Page", t: `${n.label} · ${l}`, go: () => go(n.id, id) }))]),
      ...D.families.map((f) => ({ k: STATUS[f.status], t: clean(f.label), go: () => peekFamily(f.family) })), ...D.variants.map((v) => ({ k: REL[v.relation], t: v.id, go: () => peekVariant(v.id) })),
      ...D.recipesAll.map((r) => ({ k: "Recipe", t: r.title, go: () => { if (webUrl(r.url) !== "#") window.open(webUrl(r.url), "_blank", "noopener"); } }))];
    const p = h(`<div class="palette" role="dialog" aria-modal="true" aria-label="Search"><div class="pin">${ICON.search}<input spellcheck="false" autocomplete="off" placeholder="Search pages, models, variants and recipes" aria-label="Search"><kbd>Esc</kbd></div><ul role="listbox"></ul></div>`);
    let sel = 0, res = [];
    const draw = (q) => { q = q.toLowerCase(); res = (q ? items.filter((i) => i.t.toLowerCase().includes(q)) : items.filter((i) => i.k === "Page")).slice(0, 40); sel = 0;
      p.querySelector("ul").innerHTML = res.map((i, n) => `<li role="option" aria-selected="${n === 0}" data-n="${n}"><span class="dot" style="background:var(--accent)"></span><span style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(i.t)}</span><small>${esc(i.k)}</small></li>`).join("") || '<li class="muted">No matches</li>';
      p.querySelectorAll("li[data-n]").forEach((li) => li.addEventListener("click", () => run(+li.dataset.n))); };
    const run = (n) => { const i = res[n]; if (!i) return; closeTop(); setTimeout(i.go, 200); };
    const inp = p.querySelector("input"); inp.addEventListener("input", () => draw(inp.value));
    inp.addEventListener("keydown", (e) => { if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); sel = Math.max(0, Math.min(res.length - 1, sel + (e.key === "ArrowDown" ? 1 : -1))); p.querySelectorAll("li[data-n]").forEach((li) => li.setAttribute("aria-selected", +li.dataset.n === sel)); p.querySelector(`li[data-n="${sel}"]`)?.scrollIntoView({ block: "nearest" }); } if (e.key === "Enter") { e.preventDefault(); run(sel); } });
    draw(""); openLayer(p);
  }
  function settings() {
    const H = document.documentElement;
    const d = h(`<aside class="drawer" role="dialog" aria-modal="true" aria-label="Settings"><div class="dh"><div style="flex:1"><h3>Settings</h3><p>Saved in this browser</p></div><button class="iconbtn" data-close aria-label="Close">${ICON.no}</button></div><div class="db">
      <div><h4>Look</h4><div class="looks">${Object.entries(LOOKS).map(([k, l]) => `<button class="lookcard" data-look="${k}" aria-pressed="${H.dataset.look === k}"><span class="sw" style="background:${k === "instrument" ? inkSwatch(H.dataset.ink, H.dataset.mode) : l.sw}"></span><span><b>${l.name}</b><span>${l.line}</span></span></button>`).join("")}</div></div>
      <div><h4>Ink for the Instrument look</h4><div class="inks">${Object.entries(INKS).map(([k, l]) => `<button class="inkcard" data-ink="${k}" aria-pressed="${H.dataset.look === "instrument" && H.dataset.ink === k}"><span class="sw" style="background:${inkSwatch(k, H.dataset.mode)}"></span><b>${l.name}</b><span>${l.line}</span></button>`).join("")}</div></div>
      <div><h4>Display</h4><div class="setrow">Dark mode<button class="tgl" role="switch" aria-checked="${H.dataset.mode !== "light"}" id="sMode" aria-label="Dark mode"></button></div><div class="setrow">Motion and background animation<button class="tgl" role="switch" id="motionSwitch" aria-checked="${H.dataset.motion !== "off"}" aria-label="Motion"></button></div></div>
      <div><h4>Your marks</h4><div class="setrow"><span>${Object.keys(S.marks).length} marked (kept in this browser; the real build writes them to the radar)</span><button class="btn sm" id="sClear">Clear</button></div></div>
      <div><h4>Data</h4><dl class="kv"><dt>Snapshot</dt><dd>${esc(D.snapshot)}</dd><dt>Window</dt><dd>${esc(D.window)}</dd><dt>Mode</dt><dd>Reporting only. Testing and downloads are off.</dd></dl></div></div></aside>`);
    d.querySelector("[data-close]").addEventListener("click", closeTop);
    d.querySelectorAll(".lookcard").forEach((b) => b.addEventListener("click", () => applyTheme(b.dataset.look, null, null)));
    d.querySelectorAll(".inkcard").forEach((b) => b.addEventListener("click", () => applyTheme("instrument", null, null, b.dataset.ink)));
    d.querySelector("#sMode").addEventListener("click", (e) => { const dark = e.currentTarget.getAttribute("aria-checked") !== "true"; e.currentTarget.setAttribute("aria-checked", dark); applyTheme(null, dark ? "dark" : "light", null); });
    d.querySelector("#motionSwitch").addEventListener("click", (e) => { const on = e.currentTarget.getAttribute("aria-checked") !== "true"; applyTheme(null, null, on ? "on" : "off"); });
    d.querySelector("#sClear").addEventListener("click", () => { const prev = S.marks; S.marks = {}; store.set("marks", {}); render(); toast("Marks cleared", () => { S.marks = prev; store.set("marks", prev); render(); }); });
    openLayer(d);
  }

  /* ---------- boot ---------- */
  // Phone (E10 P5): the side rail is a top bar there, and the sections open from its menu button.
  function setNav(open) {
    document.documentElement.classList.toggle("navopen", open);
    $("#menuBtn").setAttribute("aria-expanded", String(open));
    if (open) { const a = $("#nav a[aria-current='page']") || $("#nav a"); if (a) a.focus(); }
  }
  function boot() {
    nav(); grain(); FX.start($("#bg"));
    $("#menuBtn").addEventListener("click", () => setNav(!document.documentElement.classList.contains("navopen")));
    $("#navScrim").addEventListener("click", () => { setNav(false); $("#menuBtn").focus(); });
    $("#searchBtn").addEventListener("click", palette); $("#setBtn").addEventListener("click", settings);
    $("#modeSwitch").addEventListener("click", () => applyTheme(null, document.documentElement.dataset.mode === "light" ? "dark" : "light", null));
    addEventListener("hashchange", () => { setNav(false); render(); });
    addEventListener("keydown", (e) => {
      const typing = /input|select|textarea/i.test(document.activeElement?.tagName || "");
      if (e.key === "Escape" && document.documentElement.classList.contains("navopen")) { e.preventDefault(); setNav(false); $("#menuBtn").focus(); return; }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); if (!$(".palette")) palette(); return; }
      if (e.key === "Escape" && stack.length) { e.preventDefault(); closeTop(); return; }
      if (!typing && !stack.length && /^[1-6]$/.test(e.key)) go(NAV[+e.key - 1].id);
      if (!typing && e.key === "/") { const s = $("#view input"); if (s) { e.preventDefault(); s.focus(); } }
    });
    addEventListener("resize", () => { placeMarker(); $$(".seg").forEach(segMark); });
    document.fonts && document.fonts.ready.then(() => { placeMarker(); $$(".seg").forEach(segMark); });
    new ResizeObserver(placeMarker).observe($("#nav"));
    applyTheme(null, null, null); tray(); brandMark();
    // Daily run (18/12): nothing is posted anywhere, so the page itself says when its data has gone stale
    const snap = $("#snap"), ageH = (Date.now() - Date.parse(D.generated_at)) / 36e5, stale = ageH > 30;
    snap.classList.toggle("stale", stale);
    if (stale) snap.title = "The radar runs every morning at 06:00. Data this old means the daily run has stopped: see the Model Radar job in the Hermes cron list.";
    snap.innerHTML = `<b>${esc(D.snapshot)}</b>${stale ? `${ageH >= 48 ? Math.floor(ageH / 24) + " days" : Math.round(ageH) + " hours"} old · daily run may have failed` : "last radar run"}`;
    // Shipped example machines still in use: say so on every page until the user sets their own (settings or CLI)
    const note = $("#setupNote");
    if (note && D.examples && D.examples.message) {
      note.hidden = false;
      note.innerHTML = `<i></i><span>Example machines</span>`;
      note.title = D.examples.message;
      note.setAttribute("aria-label", D.examples.message);
      note.addEventListener("click", () => {
        $$(".setuptoast").forEach((x) => x.remove());
        const t = h(`<div class="toast setuptoast" role="status"><span style="flex:1">${esc(D.examples.message)}</span><button class="btn sm ghost">Close</button></div>`);
        $("#toasts").append(t); t.querySelector("button").addEventListener("click", () => t.remove());
      });
    }
    window.__radar = { ready: true, views: NAV.map((n) => n.id), peekSlot, peekFamily, peekVariant, peekRecipe };  // hook for the checks
  }
  boot();
})();
