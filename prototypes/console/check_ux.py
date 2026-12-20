"""UX sweep for the Model Radar console (Sahil 18/12: an ad-hoc UI/UX re-review to find bugs and issues).

Visits every page, tab and model-type filter in every look, dark and light, at two desktop sizes and on phones, and
reports: page errors; "undefined"/"NaN"/raw internal keys on screen; text overlapping other text; text cut off
without an ellipsis; text below WCAG AA contrast; text under 10 px; buttons with no accessible name. Desktop pages must
fit the window; phone pages (E10 P5) may scroll down but never sideways, and are checked a screen at a time. Then a
few interaction probes (palette, compare tray, nested sheets, focus) and the phone menu.

    python3 prototypes/console/check_ux.py <build dir or URL> <out.json> [shots dir]
"""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

LOOKS = [("instrument", "amber"), ("instrument", "ice"), ("instrument", "graphite"), ("riso", None), ("aurora", None)]
MODES = ["dark", "light"]
ROUTES = [("overview", "#/overview", None), ("overview-media", "#/overview", "rack:media"),
          ("board-chart", "#/leaderboard/chart", None), ("board-table", "#/leaderboard/table", None),
          ("board-voice", "#/leaderboard/chart", "type:tts"), ("board-transcription", "#/leaderboard/chart", "type:stt"),
          ("board-image", "#/leaderboard/chart", "type:image"), ("board-video", "#/leaderboard/chart", "type:video"),
          ("board-embeddings", "#/leaderboard/chart", "type:embeddings"), ("board-vision", "#/leaderboard/chart", "type:vision"),
          ("variants", "#/variants/variants", None), ("recipes", "#/variants/recipes", None),
          ("engines", "#/engines/running", None), ("engine-alternatives", "#/engines/alternatives", None),
          ("watchlist", "#/watchlist", None), ("teams", "#/teams", None), ("sources", "#/sources", None)]
RAW_KEYS = r"\b(video_i2v|video_t2v|image_edit|long_context|rig_single|rig_dual|spark_pair|low-bit-fit|offload-fit|too-early|" \
           r"proven-fit|below_floor|best_known|purpose_rows|current_score)\b"

PROBE = r"""(ARG) => {
  const RAW = ARG.raw, CLIPTOP = ARG.clipTop || 0;  // CLIPTOP: a sticky phone top bar covers what scrolls under it
  const root = document.querySelector('main') || document.body;
  const vw = innerWidth, vh = innerHeight;
  const parse = (c) => {
    let m = c.match(/^rgba?\(([^)]+)\)/);
    if (m) { const p = m[1].split(/[\s,\/]+/).filter(Boolean).map(Number); return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1]; }
    m = c.match(/^color\(srgb ([^)]+)\)/);
    if (m) { const p = m[1].split(/[\s\/]+/).filter(Boolean).map(Number); return [p[0] * 255, p[1] * 255, p[2] * 255, p.length > 3 ? p[3] : 1]; }
    return null; };
  const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const over = (top, bot) => { const a = top[3]; return [top[0] * a + bot[0] * (1 - a), top[1] * a + bot[1] * (1 - a), top[2] * a + bot[2] * (1 - a), 1]; };
  const bgOf = (el) => {
    const layers = [];
    for (let a = el; a; a = a.parentElement) {
      const s = getComputedStyle(a);
      if (s.backgroundImage && s.backgroundImage !== 'none' && !s.backgroundImage.startsWith('url(')) return null;  // gradient: skip
      const c = parse(s.backgroundColor);
      if (c && c[3] > 0) { layers.push(c); if (c[3] >= 0.999) break; }
      if (s.opacity && +s.opacity < 1) return null;
    }
    if (!layers.length) return null;
    let col = layers[layers.length - 1];
    if (col[3] < 0.999) return null;
    for (let i = layers.length - 2; i >= 0; i--) col = over(layers[i], col);
    return col; };
  const visible = (el) => { const s = getComputedStyle(el); if (s.visibility === 'hidden' || s.display === 'none' || +s.opacity === 0) return false;
    const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.bottom > CLIPTOP && r.right > 0 && r.top < vh && r.left < vw; };
  const out = {badText: [], rawKeys: [], cut: [], lowContrast: [], tiny: [], unnamed: [], overlaps: []};
  const leaves = [];
  for (const el of root.querySelectorAll('*')) {
    if (el.closest('svg') && el.tagName.toLowerCase() !== 'text') continue;
    const own = [...el.childNodes].filter((n) => n.nodeType === 3 && n.textContent.trim()).map((n) => n.textContent.trim()).join(' ');
    if (!own || !visible(el)) continue;
    leaves.push([el, own]);
  }
  for (const [el, t] of leaves) {
    if (/\bundefined\b|\bNaN\b|\bnull\b|\[object|Infinity/.test(t)) out.badText.push(t.slice(0, 60));
    const rk = t.match(new RegExp(RAW)); if (rk) out.rawKeys.push(t.slice(0, 60));
    const s = getComputedStyle(el);
    if (el.scrollWidth > el.clientWidth + 1 && s.overflow !== 'visible' && s.textOverflow !== 'ellipsis' && s.whiteSpace !== 'normal')
      out.cut.push([el.className && el.className.baseVal === undefined ? String(el.className).slice(0, 30) : el.tagName, t.slice(0, 40)]);
    const fs = parseFloat(s.fontSize); if (fs < 10 && el.tagName.toLowerCase() !== 'text') out.tiny.push([fs, t.slice(0, 30)]);
    const fg = parse(s.color);
    let bg = bgOf(el);
    const selSeg = el.closest('.seg [aria-selected="true"]');
    if (selSeg) { const mark = selSeg.parentElement.querySelector('.seg-mark');
      const mc = mark && parse(getComputedStyle(mark).backgroundColor);
      bg = mc && bg ? (mc[3] < 1 ? over(mc, bg) : mc) : (mc && mc[3] >= 0.999 ? mc : null); }
    if (fg && bg) {
      const f = fg[3] < 1 ? over(fg, bg) : fg;
      const L1 = lum(f), L2 = lum(bg), ratio = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05);
      const large = fs >= 24 || (fs >= 18.66 && +s.fontWeight >= 700);
      if (ratio < (large ? 3 : 4.5)) out.lowContrast.push([+ratio.toFixed(2), fs, t.slice(0, 36)]);
    }
  }
  for (const b of root.querySelectorAll('button, a[href], [role=button], [role=tab]')) {
    if (!visible(b)) continue;
    const name = (b.getAttribute('aria-label') || b.getAttribute('title') || b.textContent || '').trim();
    if (!name) out.unnamed.push(b.outerHTML.slice(0, 80));
  }
  // overlapping text (clipped to what is visible)
  const inter = (a, b) => ({left: Math.max(a.left, b.left), top: Math.max(a.top, b.top), right: Math.min(a.right, b.right), bottom: Math.min(a.bottom, b.bottom)});
  const clipOf = (el) => { let c = {left: 0, top: CLIPTOP, right: vw, bottom: vh};
    for (let a = el; a; a = a.parentElement) { const s = getComputedStyle(a);
      if (s.overflowX !== 'visible' || s.overflowY !== 'visible') c = inter(c, a.getBoundingClientRect()); } return c; };
  const boxes = [];
  for (const [el] of leaves.slice(0, 1600)) {
    if (el.closest('svg')) continue;
    const clip = clipOf(el);
    for (const n of el.childNodes) { if (n.nodeType !== 3 || !n.textContent.trim()) continue;
      const rg = document.createRange(); rg.selectNodeContents(n);
      const own = el.getBoundingClientRect();  // a tall serif's glyph box can reach past its line; judge the line
      for (const r of rg.getClientRects()) { const c = inter(inter(r, clip), {left: r.left, right: r.right, top: Math.max(r.top, own.top), bottom: Math.min(r.bottom, own.bottom)});
        if (c.right - c.left > 1.5 && c.bottom - c.top > 1.5) boxes.push({c, el, t: n.textContent.trim().slice(0, 30)}); } } }
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    const a = boxes[i], b = boxes[j]; if (a.el === b.el || a.el.contains(b.el) || b.el.contains(a.el)) continue;
    const w = Math.min(a.c.right, b.c.right) - Math.max(a.c.left, b.c.left), h = Math.min(a.c.bottom, b.c.bottom) - Math.max(a.c.top, b.c.top);
    if (w > 2 && h > 2) out.overlaps.push([a.t, b.t]); if (out.overlaps.length > 8) break; }
  const types = document.querySelector('.typebar .types');
  out.hiddenChips = types && types.scrollWidth > types.clientWidth + 1 ? [types.scrollWidth - types.clientWidth] : [];
  out.wrappedCounts = [...document.querySelectorAll('.panel > .hd')].filter((hd) => visible(hd)).map((hd) => {
    const t = hd.querySelector('h2'), c = hd.querySelector('.count-pill'); if (!t || !c) return null;
    return c.getBoundingClientRect().top > t.getBoundingClientRect().top + 8 ? t.textContent.slice(0, 30) : null; }).filter(Boolean);
  out.scrollY = document.scrollingElement.scrollHeight - vh;
  out.scrollX = document.scrollingElement.scrollWidth - vw;
  for (const k of ['badText', 'rawKeys', 'cut', 'lowContrast', 'tiny', 'unnamed']) out[k] = [...new Map(out[k].map((x) => [JSON.stringify(x), x])).values()].slice(0, 12);
  return out; }"""


def apply_extra(pg, extra):
    if not extra:
        return
    kind, val = extra.split(":")
    if kind == "rack":
        pg.click(f"#rackSeg [data-r='{val}']")
    elif kind == "type":
        pg.click(f"#typebar [data-t='{val}']")
    pg.wait_for_timeout(700)


def sweep(browser, base, shots, findings):
    combos = [(look, ink, mode, 1440, 900) for look, ink in LOOKS for mode in MODES]
    combos += [("instrument", "amber", "dark", 1280, 800), ("riso", None, "light", 1280, 800)]
    combos += [(look, ink, mode, 390, 844) for look, ink in LOOKS for mode in MODES]  # phones (E10 P5)
    combos += [("instrument", "amber", "light", 360, 740), ("aurora", None, "dark", 360, 740)]
    for look, ink, mode, w, h in combos:
        tag = f"{look}{'-' + ink if ink else ''}-{mode}-{w}"
        ctx = browser.new_context(viewport={"width": w, "height": h})
        for name, route, extra in ROUTES:
            pg = ctx.new_page()
            errors = []
            pg.on("pageerror", lambda e, errors=errors: errors.append(str(e)[:160]))
            pg.on("console", lambda m, errors=errors: errors.append("console: " + m.text[:160]) if m.type == "error" else None)
            q = f"?look={look}{'&ink=' + ink if ink else ''}&mode={mode}&motion=off"
            pg.goto(base + q + route)
            pg.wait_for_timeout(1300)
            try:
                apply_extra(pg, extra)
            except Exception as exc:
                errors.append(f"could not apply {extra}: {str(exc)[:80]}")
            if w > PHONE:
                r = pg.evaluate(PROBE, {"raw": RAW_KEYS})
            else:  # a phone page scrolls down: check it a screen at a time, below its sticky top bar
                r = probe_scrolling(pg)
            r["errors"] = errors
            if shots and ((w == 1440 and look in ("instrument", "riso") and ink in ("amber", None))
                          or (w == 390 and look == "instrument" and ink == "amber")):
                pg.screenshot(path=str(Path(shots) / f"{tag}-{name}.png"), full_page=w <= PHONE)
            findings.append({"combo": tag, "screen": name, "phone": w <= PHONE, **r})
            if extra and extra.startswith("type:"):
                pg.click("#typebar [data-t='all']")  # the type filter is remembered; put it back
            pg.close()
        ctx.close()


PHONE = 700  # the phone layout's breakpoint (app.css)


def probe_scrolling(pg):
    """The probe over a whole phone page, one screen at a time (at most 12), merged."""
    merged = None
    height, vh = pg.evaluate("[document.scrollingElement.scrollHeight, innerHeight]")
    for y in range(0, max(height - vh, 0) + 1, max(vh - 120, 200))[:12]:
        pg.evaluate(f"window.scrollTo(0, {y})")
        pg.wait_for_timeout(150)
        top = pg.evaluate("(() => { const s = document.querySelector('.side'); return s && getComputedStyle(s).position === 'sticky' ? s.getBoundingClientRect().bottom : 0; })()")
        r = pg.evaluate(PROBE, {"raw": RAW_KEYS, "clipTop": top})
        if merged is None:
            merged = r
            continue
        for k in ("badText", "rawKeys", "cut", "lowContrast", "tiny", "unnamed", "overlaps", "hiddenChips", "wrappedCounts"):
            merged[k] = [x for x in merged[k] + [v for v in r[k] if v not in merged[k]]][:12]
    pg.evaluate("window.scrollTo(0, 0)")
    return merged


def phone_interactions(browser, base, out):
    """The phone menu (open, focus, Escape, backdrop, choosing a section) and that drawers and search fit the screen."""
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    pg = ctx.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)[:200]))
    pg.goto(base + "?motion=off#/overview")
    pg.wait_for_timeout(1500)
    res = {}
    state = "(() => ({open: document.documentElement.classList.contains('navopen'), expanded: document.querySelector('#menuBtn').getAttribute('aria-expanded'), navShown: getComputedStyle(document.querySelector('#nav')).display !== 'none', focus: document.activeElement && (document.activeElement.id || document.activeElement.textContent.trim().slice(0, 20)), sideW: Math.round(document.querySelector('.side').getBoundingClientRect().width)}))()"
    res["closed_at_start"] = pg.evaluate(state)
    pg.click("#menuBtn")
    pg.wait_for_timeout(400)
    res["after_menu_click"] = pg.evaluate(state)
    res["menu_probe"] = pg.evaluate("""() => { const s = document.querySelector('.side'); const r = s.getBoundingClientRect();
      const hit = document.elementFromPoint(innerWidth - 10, innerHeight / 2);
      return {left: r.left, width: Math.round(r.width), height: Math.round(r.height), links: s.querySelectorAll('#nav a').length,
              scrimBlocks: !!hit && hit.id === 'navScrim'}; }""")
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(300)
    res["after_escape"] = pg.evaluate(state)
    pg.click("#menuBtn")
    pg.wait_for_timeout(300)
    pg.mouse.click(380, 600)  # the backdrop, right of the menu
    pg.wait_for_timeout(300)
    res["after_backdrop"] = pg.evaluate(state)
    res["focus_back_on_menu_button"] = res["after_backdrop"]["focus"] == "menuBtn" and res["after_escape"]["focus"] == "menuBtn"
    pg.click("#menuBtn")
    pg.wait_for_timeout(300)
    pg.click("#nav a[href='#/watchlist'], #nav a >> text=Watchlist")
    pg.wait_for_timeout(900)
    res["after_choosing"] = {**pg.evaluate(state), "hash": pg.evaluate("location.hash")}
    pg.goto(base + "?motion=off#/overview")
    pg.wait_for_timeout(1200)
    pg.evaluate("window.__radar.peekSlot('rig-main')")
    pg.wait_for_timeout(800)
    res["drawer"] = pg.evaluate("(() => { const d = document.querySelector('.drawer.open'); if (!d) return null; const r = d.getBoundingClientRect(); return {left: Math.round(r.left), right: Math.round(r.right), sideways: document.scrollingElement.scrollWidth - innerWidth}; })()")
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(500)
    pg.keyboard.press("Control+k")
    pg.wait_for_timeout(400)
    res["palette"] = pg.evaluate("(() => { const p = document.querySelector('.palette'); if (!p) return null; const r = p.getBoundingClientRect(); return {left: Math.round(r.left), right: Math.round(r.right)}; })()")
    res["errors"] = errs
    out["phone_interactions"] = res
    ctx.close()


def interactions(browser, base, out):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    pg = ctx.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)[:200]))
    pg.goto(base + "?motion=off#/overview")
    pg.wait_for_timeout(1500)
    res = {}
    # palette finds media models
    pg.keyboard.press("Control+k")
    pg.wait_for_timeout(300)
    pg.keyboard.type("kokoro")
    pg.wait_for_timeout(400)
    res["palette_kokoro"] = pg.evaluate("[...document.querySelectorAll('.palette .item, .cmdk .item, [role=option]')].map(e => e.textContent.trim().slice(0, 60)).slice(0, 5)")
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(300)
    # compare: a language model and a voice model together
    fams = pg.evaluate("""() => { const D = window.RADAR; const llm = D.families.find(f => f.scores.overall && f.status === 'current');
      const tts = D.families.find(f => f.scores.tts); return [llm && llm.family, tts && tts.family]; }""")
    for f in fams:
        if f:
            pg.evaluate(f"window.__radar.peekFamily({json.dumps(f)})")
            pg.wait_for_timeout(700)
            pg.click(".drawer.open [data-cmp]")
            pg.wait_for_timeout(300)
            pg.keyboard.press("Escape")
            pg.wait_for_timeout(450)
    res["compare_families"] = fams
    opened = pg.evaluate("(() => { const b = document.querySelector('#tray [data-open], #tray .open-compare, #tray button.primary'); if (b) { b.click(); return b.textContent.trim(); } return null; })()")
    pg.wait_for_timeout(900)
    res["compare_open_button"] = opened
    res["compare_view"] = pg.evaluate("""(() => { const s = document.querySelector('.sheet.open, .compare.open, .drawer.open');
      return s ? s.innerText.slice(0, 600) : null; })()""")
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(500)
    # nested sheets: machine -> option -> model, then Escape twice leaves nothing open
    pg.evaluate("window.__radar.peekSlot('rig-main')")
    pg.wait_for_timeout(700)
    pg.click(".drawer.open .stabs [data-tab='options']")
    pg.wait_for_timeout(300)
    pg.click(".drawer.open .orow2 >> nth=0")
    pg.wait_for_timeout(900)
    res["nested_open"] = pg.evaluate("document.querySelectorAll('.drawer.open').length")
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(500)
    res["after_escape_open"] = pg.evaluate("document.querySelectorAll('.drawer.open').length")
    res["backdrop_left"] = pg.evaluate("(() => { const b = document.querySelector('.scrim.open, .backdrop.open, .overlay.open'); return !!b; })()")
    # keyboard focus is visible on the first 25 focusable controls
    no_ring = []
    for i in range(25):
        pg.keyboard.press("Tab")
        info = pg.evaluate("""(() => { const a = document.activeElement; if (!a || a === document.body) return null; const s = getComputedStyle(a);
          const ring = (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0) || (s.boxShadow && s.boxShadow !== 'none');
          return {tag: a.tagName, text: (a.getAttribute('aria-label') || a.textContent || '').trim().slice(0, 30), ring}; })()""")
        if info and not info["ring"]:
            no_ring.append(info)
    res["focus_without_ring"] = no_ring[:10]
    res["errors"] = errs
    out["interactions"] = res
    ctx.close()


def main(target, out_path, shots=None):
    base = target if target.startswith(("http:", "https:", "file:")) else Path(target).resolve().as_uri() + "/index.html"
    if shots:
        Path(shots).mkdir(parents=True, exist_ok=True)
    findings, out = [], {}
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        sweep(b, base, shots, findings)
        interactions(b, base, out)
        phone_interactions(b, base, out)
        b.close()
    out["screens"] = findings
    keys = ("errors", "badText", "rawKeys", "overlaps", "cut", "lowContrast", "tiny", "unnamed", "hiddenChips", "wrappedCounts")
    out["summary"] = {k: sum(1 for f in findings if f.get(k)) for k in keys}
    out["summary"]["scrolls"] = sum(1 for f in findings if not f["phone"] and (f["scrollY"] > 2 or f["scrollX"] > 1))
    out["summary"]["phone_sideways"] = sum(1 for f in findings if f["phone"] and f["scrollX"] > 1)
    out["summary"]["screens"] = len(findings)
    out["summary"]["phone_screens"] = sum(1 for f in findings if f["phone"])
    Path(out_path).write_text(json.dumps(out, indent=1))
    print(json.dumps(out["summary"]))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
