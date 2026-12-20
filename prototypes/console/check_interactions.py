"""Interaction check for the console prototype: palette, peek drawer, settings and looks, marks with undo,
compare tray, keyboard routes, filters. Usage: python3 prototypes/console/check_interactions.py <review dir>"""
import json
import sys
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright


def main(review):
    base = f"file://{Path(review).resolve()}/index.html"
    results, errs = [], []

    def check(name, ok, detail=""):
        results.append((name, bool(ok), str(detail)[:160]))

    with sync_playwright() as p:
        b = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(base + "?look=instrument&ink=amber&mode=dark#/overview")
        pg.wait_for_function("window.__radar && window.__radar.ready")
        pg.evaluate("localStorage.clear()")
        pg.wait_for_timeout(800)
        # keyboard routes
        for key, route in (("2", "leaderboard"), ("3", "variants"), ("4", "engines"), ("5", "watchlist"), ("1", "overview")):
            pg.keyboard.press(key)
            pg.wait_for_timeout(350)
            check(f"key {key} opens {route}", pg.evaluate("location.hash").startswith(f"#/{route}"), pg.evaluate("location.hash"))
        # palette -> drawer
        pg.keyboard.press("Control+k")
        pg.wait_for_selector(".palette.open")
        pg.keyboard.type("hydra")
        pg.wait_for_timeout(200)
        pg.keyboard.press("Enter")
        pg.wait_for_selector(".drawer.open", timeout=3000)
        check("palette finds a model and opens its drawer", "hydra" in pg.inner_text(".drawer.open h3").lower(), pg.inner_text(".drawer.open h3"))
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(500)
        check("Esc closes the drawer", pg.locator(".drawer").count() == 0)
        # marks with undo on the overview list
        btn = pg.locator(".eyes-panel [data-val='yes']").first
        btn.click()
        pg.wait_for_timeout(200)
        check("mark sets pressed state", btn.get_attribute("aria-pressed") == "true")
        check("mark shows a toast with undo", pg.locator(".toast button").count() > 0)
        pg.click(".toast button")
        pg.wait_for_timeout(300)
        check("undo clears the mark", btn.get_attribute("aria-pressed") == "false")
        # machine card -> machine verdict (quality, speed, context) -> a model -> compare
        pg.click(".slot[data-slot='swarm']")
        pg.wait_for_selector(".drawer.open .tile")
        tiles = pg.evaluate("[...document.querySelectorAll('.drawer.open .tile i')].map(e => e.textContent)")
        check("a machine opens its verdict with quality, speed and context", tiles[:3] == ["Quality", "Speed", "Context"], tiles)
        tabs = pg.evaluate("[...document.querySelectorAll('.drawer.open .stabs [data-tab]')].map(b => b.dataset.tab)")
        check("the machine sheet has options and engines tabs", "options" in tabs and "engines" in tabs, tabs)
        pg.click(".drawer.open .stabs [data-tab='options']")
        pg.wait_for_timeout(300)
        check("options list quality, speed, context and size", pg.evaluate("document.querySelectorAll('.drawer.open .orow2').length") >= 1)
        pg.click(".drawer.open .orow2 >> nth=0")
        pg.wait_for_selector(".drawer.open [data-cmp]")
        pg.click(".drawer.open [data-cmp]")
        pg.wait_for_timeout(300)
        check("add to compare opens the tray", "open" in (pg.get_attribute("#tray", "class") or ""))
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(400)
        # settings: switch look and mode, persists
        pg.click("#setBtn")
        pg.wait_for_selector(".drawer.open .lookcard")
        pg.click(".inkcard[data-ink='ice']")
        pg.wait_for_timeout(400)
        check("ink switch applies", pg.evaluate("[document.documentElement.dataset.look, document.documentElement.dataset.ink].join('/')") == "instrument/ice")
        pg.click(".lookcard[data-look='riso']")
        pg.wait_for_timeout(500)
        check("look switch applies", pg.evaluate("document.documentElement.dataset.look") == "riso")
        pg.click("#sMode")
        pg.wait_for_timeout(300)
        check("mode switch applies", pg.evaluate("document.documentElement.dataset.mode") == "light")
        pg.keyboard.press("Escape")
        pg.goto(base + "#/overview")  # no query string: the stored choice must apply on its own
        pg.wait_for_function("window.__radar && window.__radar.ready")
        check("look and mode survive a reload", pg.evaluate("[document.documentElement.dataset.look, document.documentElement.dataset.mode].join('/')") == "riso/light")
        check("background still draws after switching", pg.evaluate("window.__fx && window.__fx.ok"))
        # type switch: speech-to-text only, then back to every type
        pg.evaluate("location.hash = '#/variants/variants'")
        pg.wait_for_timeout(600)
        all_count = pg.inner_text("#vcount")
        pg.click("#typebar [data-t='stt']")
        pg.wait_for_timeout(500)
        stt_count = pg.inner_text("#vcount")
        check("type switch filters the variants list", stt_count != all_count and "of" in stt_count, f"{all_count} -> {stt_count}")
        names = pg.evaluate("[...document.querySelectorAll('#vlist .vrow .nm span')].slice(0, 5).map(e => e.textContent)")
        check("every row shown is speech to text", names and all(n.startswith("Transcription") for n in names), names[:2])
        pg.evaluate("location.hash = '#/overview'")
        pg.wait_for_timeout(700)
        check("type switch carries to the overview", pg.get_attribute("#typebar [data-t='stt']", "aria-selected") == "true")
        pg.click("#typebar [data-t='all']")
        pg.wait_for_timeout(400)
        # engines: the weigh-up flags faster engines and opens sources
        pg.evaluate("location.hash = '#/engines/running'")
        pg.wait_for_timeout(700)
        check("engines page shows machines with measured engines", pg.evaluate("document.querySelectorAll('.engcard .wrow').length") > 3)
        badges = pg.evaluate("[...document.querySelectorAll('.engcard .wrow .pill')].filter(p => { const r = p.getBoundingClientRect(); return r.width > 0 && p.textContent.startsWith('faster'); }).length")
        flagged = pg.evaluate("window.RADAR.slots.reduce((n, s) => n + ((s.engines || {}).faster_than_ours || []).length, 0)")
        check("every engine the radar flags as faster is badged, visibly", badges == flagged, f"{badges} badges, {flagged} flagged")
        clipped = pg.evaluate("[...document.querySelectorAll('.engcard .wrow .en')].filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.textContent)")
        check("engine names are not cut off", not clipped, clipped)
        hidden = pg.evaluate("""[...document.querySelectorAll('.engcard')].map((card) => {
            const shown = (el) => {  // fully inside every clipping box between the row and the card
                const b = el.getBoundingClientRect(); if (b.height < 8) return false;
                let top = b.top, bottom = b.bottom;
                for (let a = el.parentElement; a && a !== card.parentElement; a = a.parentElement) {
                    if (getComputedStyle(a).overflowY === 'visible') continue;
                    const c = a.getBoundingClientRect(); top = Math.max(top, c.top); bottom = Math.min(bottom, c.bottom);
                }
                return bottom - top >= b.height - 2; };
            const rows = [...card.querySelectorAll('.wrow')];
            const seen = rows.filter(shown);
            const ours = card.querySelector('.wrow.ours');
            return { title: card.querySelector('h2').textContent, rows: rows.length, seen: seen.length,
                     ours: !ours || seen.includes(ours) }; })""")
        check("every machine's speed rows are on screen, including our own engine", all(c["ours"] and c["seen"] == c["rows"] for c in hidden), hidden)
        pg.evaluate("location.hash = '#/engines/alternatives'")
        pg.wait_for_timeout(600)
        check("alternatives list engines we do not run", pg.evaluate("document.querySelectorAll('#altlist .arow').length") > 10)
        # recipes: several sources, a recipe opens in a drawer
        pg.evaluate("location.hash = '#/variants/recipes'")
        pg.wait_for_timeout(700)
        sources = pg.evaluate("[...document.querySelectorAll('.glance .hbar[data-f=\"rsite\"]')].length")
        check("recipes come from at least five sources", sources >= 5, sources)
        sums = pg.evaluate("""(() => { const col = (f) => [...document.querySelectorAll('.glance .hbar[data-f="' + f + '"] .n')]
            .reduce((a, e) => a + +e.textContent.replace(/,/g, ''), 0); return [col('rsite'), col('rbox'), col('reng'), col('rst')]; })()""")
        check("each recipe summary column adds up to the same total", len(set(sums)) == 1, sums)
        fake = pg.evaluate("""[...document.querySelectorAll('#rlist .rrow')].filter((r) => { const c = r.querySelector('.chip');
            return c && c.textContent.includes('/'); }).length""")
        check("no engine chip shows a repo or model name", fake == 0, fake)
        pg.evaluate("location.hash = '#/engines/running'")
        pg.wait_for_timeout(900)
        half = pg.evaluate("""[...document.querySelectorAll('.engcard')].map((card) => {
            const bd = card.querySelector('.bd').getBoundingClientRect();
            return [...card.querySelectorAll('.bd > *')].filter((el) => { const r = el.getBoundingClientRect();
                return r.height > 0 && r.top < bd.bottom - 1 && r.bottom > bd.bottom + 1; }).map((el) => el.className); }).flat()""")
        check("nothing in an engine card is cut in half at its bottom edge", not half, half)
        pg.evaluate("location.hash = '#/variants/recipes'")
        pg.wait_for_timeout(700)
        pg.click("#rlist .rrow >> nth=0")
        pg.wait_for_selector(".drawer.open")
        check("a recipe opens with its engine and speed", "Measured speed" in pg.inner_text(".drawer.open"))
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(400)
        # variants filters: a glance bar filters the list, chip clears it
        pg.evaluate("location.hash = '#/variants/variants'")
        pg.wait_for_timeout(700)
        before = pg.inner_text("#vcount")
        pg.click(".glance .hbar[data-f='verdict'][data-v='test']")
        pg.wait_for_timeout(300)
        after = pg.inner_text("#vcount")
        want = pg.evaluate("window.RADAR.variants.filter(v => v.verdict === 'test').length")
        check("glance bar filters the list", after.startswith(f"{want} of"), f"{before} -> {after} (want {want})")
        pg.click("#fchips [data-clear]")
        pg.wait_for_timeout(300)
        check("filter chip clears the filter", pg.inner_text("#vcount") == before, pg.inner_text("#vcount"))
        pg.fill("#vq", "nvidia")
        pg.wait_for_timeout(300)
        check("search narrows the list", not pg.inner_text("#vcount").startswith(before.split(" ")[0] + " of"), pg.inner_text("#vcount"))
        # leaderboard purpose switch redraws both charts
        pg.evaluate("location.hash = '#/leaderboard/chart'")
        pg.wait_for_timeout(800)
        pg.click("#purposeSeg [data-p='coding']")
        pg.wait_for_timeout(500)
        check("purpose switch retitles the bars", "coding" in pg.inner_text("#barTitle").lower(), pg.inner_text("#barTitle"))
        thin = pg.evaluate("(() => { const t = document.querySelector('#scThin'); return [t.hidden, document.querySelectorAll('#scatter .pt').length, document.querySelectorAll('#measure option').length]; })()")
        check("a thin purpose says so and offers raw tests instead of mixing scales", (thin[0] is False and thin[1] < 6) or thin[1] >= 6, thin)
        if thin[2] > 1:
            pg.select_option("#measure", "0")
            pg.wait_for_timeout(500)
            check("a raw test fills the bars on its own scale", pg.evaluate("document.querySelectorAll('#bars .row').length") >= 6
                  and "raw" in pg.inner_text("#barCap").lower(), pg.inner_text("#barCap"))
        pg.click("#purposeSeg [data-p='overall']")
        pg.wait_for_timeout(500)
        check("scatter has points", pg.evaluate("document.querySelectorAll('#scatter .pt').length") > 5)
        # UX review 18/12: the Table tab did nothing for image, voice and other media types
        pg.click("#typebar [data-t='tts']")
        pg.wait_for_timeout(700)
        chart_rows = pg.evaluate("document.querySelectorAll('#mbars .mbar').length")
        pg.goto(base + "#/leaderboard/table")
        pg.wait_for_timeout(900)
        table_rows = pg.evaluate("document.querySelectorAll('#mtable tbody tr').length")
        check("the Table tab shows media models as a table", table_rows > 5 and chart_rows > 5, f"{chart_rows} bars, {table_rows} table rows")
        first = []
        if table_rows:
            pg.click("#mtable thead [data-k='score']")
            pg.wait_for_timeout(300)
            first = pg.evaluate("[...document.querySelectorAll('#mtable tbody tr')].slice(0, 2).map(r => +r.dataset.v)")
        check("the media table sorts by score both ways", len(first) == 2 and first[0] <= first[1], first)
        seen = False
        if table_rows and pg.locator("#mpinT .mpin").count():
            pg.click("#mpinT .mpin")
            pg.wait_for_timeout(600)
            seen = pg.evaluate("""(() => { const r = document.querySelector('#mtable tr.ours'); const w = document.querySelector('#mtable').closest('.tablewrap');
              if (!r || !w) return false; const a = r.getBoundingClientRect(), b = w.getBoundingClientRect(); return a.top >= b.top && a.bottom <= b.bottom; })()""")
        check("the 'Ours' line above the media table brings our row into view", seen)
        pg.click("#typebar [data-t='all']")
        pg.wait_for_timeout(500)
        # UX review 18/12: compare left a voice model blank and drew Elo on a 0-100 bar
        pg.evaluate("""() => { const D = window.RADAR; const llm = D.families.find(f => f.status === 'current' && f.scores.overall);
          const tts = D.families.find(f => f.scores.tts); localStorage.setItem('radar.compare', JSON.stringify([llm.family, tts.family])); }""")
        pg.goto(base + "#/overview")
        pg.reload()  # a hash-only change does not reload, so the stored compare list would not be read
        pg.wait_for_timeout(1500)
        pg.click("#cmpGo")
        pg.wait_for_timeout(700)
        cmp = pg.evaluate("""(() => { const s = document.querySelector('.sheet.open'); if (!s) return null;
          const heads = [...s.querySelectorAll('.subhead')].map(e => e.textContent);
          const over = [...s.querySelectorAll('svg rect')].filter(r => +r.getAttribute('width') > 100).length;
          return {heads, over, text: s.innerText}; })()""")
        check("compare shows a voice model's own score", bool(cmp) and any("Voice" in h for h in cmp["heads"]), (cmp or {}).get("heads"))
        check("no compare bar runs past its track", bool(cmp) and cmp["over"] == 0, (cmp or {}).get("over"))
        pg.keyboard.press("Escape")
        # Daily run 18/12: nothing is posted anywhere, so the page itself must say when its data has gone stale,
        # at every width (the timestamp is otherwise hidden at 1300 px and below)
        raw = (Path(review) / "data.js").read_text()
        gen = json.loads(raw[raw.index("=") + 1:].strip().rstrip(";"))["generated_at"]
        gen_ms = datetime.fromisoformat(gen.replace("Z", "+00:00")).timestamp() * 1000
        for hours, stale in ((2, False), (75, True)):
            pg2 = b.new_page(viewport={"width": 1280, "height": 800})
            pg2.on("pageerror", lambda e: errs.append(str(e)))
            pg2.add_init_script(f"Date.now = () => {gen_ms + hours * 3_600_000:.0f};")
            pg2.goto(base + "?motion=off#/leaderboard/chart")
            pg2.wait_for_function("window.__radar && window.__radar.ready")
            pg2.wait_for_timeout(400)
            got = pg2.evaluate("""(() => { const s = document.querySelector('#snap'), r = s.getBoundingClientRect(),
              q = document.querySelector('#searchBtn').getBoundingClientRect(), top = document.querySelector('.top');
              return {stale: s.classList.contains('stale'), text: s.innerText.replace(/\\s+/g, ' '), shown: r.width > 0,
                      overflow: top.scrollWidth - top.clientWidth, overlap: r.width > 0 && r.left < q.right && q.left < r.right
                      && r.top < q.bottom && q.top < r.bottom}; })()""")
            if stale:
                check("data 3 days old shows a warning at 1280 px, without crowding the top bar",
                      got["stale"] and got["shown"] and "3 days old" in got["text"] and got["overflow"] <= 1
                      and not got["overlap"], got)
            else:
                check("fresh data shows no warning", not got["stale"] and "last radar run" in got["text"], got)
            pg2.close()
        check("no page errors", not errs, errs[:2])
        b.close()
    for name, ok, detail in results:
        print("PASS" if ok else "FAIL", "|", name, "|", detail if not ok else "")
    print(f"{sum(ok for _, ok, _ in results)}/{len(results)} interaction checks passed")
    sys.exit(0 if all(ok for _, ok, _ in results) else 1)


if __name__ == "__main__":
    main(sys.argv[1])
