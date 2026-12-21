"""Report rendering: a short summary for chat plus a self-contained HTML page. Everything external is escaped."""
from html import escape

SECTIONS = [("alerts", "Alerts — major new releases"), ("tests", "Worth testing (when testing is switched on)"),
            ("watch", "Watching"), ("engines", "Engine and runtime releases"), ("recipes", "New recipes"),
            ("people", "People you follow"), ("x", "From X"), ("forwards", "Links you sent"),
            ("dropped", "Dropped on one source (check these)")]


def _safe_url(url):
    return url if isinstance(url, str) and url.startswith(("https://", "http://")) else None


def _line(entry):
    slots = ", ".join(entry.get("slots") or entry.get("boxes") or [])
    why = entry.get("why") or "; ".join(entry.get("reasons") or [])
    bits = [entry.get("title") or entry.get("key") or "?"]
    if slots:
        bits.append(f"-> {slots}")
    if why:
        bits.append(f"({why})")
    return " ".join(bits)


def render_summary(run, report_path=None):
    c = run.get("counts", {})
    lines = [f"Model Radar - {run.get('generated_at', '')[:16].replace('T', ' ')} UTC, items since "
             f"{run.get('since', '')[:10]}. Reporting only: Testing is OFF.",
             f"New: {c.get('new', 0)} | Alerts: {c.get('alert', 0)} | Worth testing: {c.get('test', 0)} | "
             f"Watching: {c.get('watch', 0)} | Ignored: {c.get('ignore', 0)}"]
    for key, title in (("alerts", "Alerts"), ("tests", "Worth testing")):
        rows = run.get(key) or []
        if rows:
            lines.append(title + ":")
            lines.extend("- " + _line(r) for r in rows[:8])
            if len(rows) > 8:
                lines.append(f"- ... and {len(rows) - 8} more in the full report")
    if c.get("outclassed"):
        lines.append(f"Dropped as outclassed by better models that fit the same box: {c['outclassed']}")
    if c.get("one_source_drops"):
        lines.append(f"Dropped on one source (listed in the report so you can check): {c['one_source_drops']}")
    lines.append(f"Engines: {c.get('engines', 0)} | Recipes: {c.get('recipes', 0)} | People: {c.get('people', 0)} | "
                 f"X: {c.get('x', 0)}")
    b = run.get("budget") or {}
    if b:
        lines.append(f"Recommendations this week: {b.get('issued_this_run', 0)} issued now, "
                     f"{b.get('queued_this_run', 0)} queued, {b.get('other_builds_this_run', 0)} other builds "
                     f"(rolling 7 days: {b.get('suggestions_7d', 0)} of {b.get('cap')}, soft {b.get('soft_cap')}, "
                     f"daily {b.get('daily_cap', 2)})")
    if b.get("over_ceiling"):
        lines.append(f"Weekly limit of {b.get('cap')} exceeded by {b['over_ceiling']} "
                     f"(proven {b.get('proven_7d', 0)}, legacy {b.get('legacy_7d', 0)} in the week): proven "
                     f"upgrades are never held back by the weekly limit.")
    nu = run.get("next_up") or []
    if nu:
        lines.append("Next up (not suggestions):")
        lines.extend(f"- [{r.get('category')}] {r.get('build') or r.get('opportunity')} - {r.get('why')}"
                     for r in nu[:10])
    bad = [h for h in run.get("health", []) if h.get("status") != "ok"]
    lines.append("Sources: all ok" if not bad else
                 "Sources needing attention: " + "; ".join(f"{h['source']} {h['status']}" for h in bad))
    if report_path:
        lines.append(f"Full report: {report_path}")
    return "\n".join(lines)


def _entry_html(e):
    title = escape(str(e.get("title") or e.get("key") or "?"))
    url = _safe_url(e.get("url"))
    head = f'<a href="{escape(url, quote=True)}">{title}</a>' if url else title
    parts = [f"<div class=\"item\"><div class=\"t\">{head}</div>"]
    slots = e.get("slots") or e.get("boxes") or []
    if slots:
        parts.append("<div class=\"m\">Slots: " + escape(", ".join(slots)) + "</div>")
    fit = e.get("fit") or {}
    if fit:
        parts.append("<div class=\"m\">Fits: " + escape("; ".join(f"{k}: {v}" for k, v in fit.items())) + "</div>")
    if e.get("reasons"):
        parts.append("<div class=\"m\">Why: " + escape("; ".join(e["reasons"])) + "</div>")
    if e.get("flags"):
        parts.append("<div class=\"f\">" + " ".join(f"<span>{escape(f)}</span>" for f in e["flags"]) + "</div>")
    if e.get("note"):
        parts.append("<div class=\"m\">" + escape(str(e["note"])) + "</div>")
    parts.append("</div>")
    return "".join(parts)


def render_html(run):
    c = run.get("counts", {})
    out = ["<!doctype html><html lang=\"en-GB\"><head><meta charset=\"utf-8\">",
           "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">",
           "<title>Model Radar</title><style>",
           "body{font:15px/1.45 system-ui,sans-serif;margin:0;background:#0f1115;color:#e6e6e6}",
           "main{max-width:1000px;margin:0 auto;padding:24px}h1{font-size:22px;margin:0 0 4px}",
           "h2{font-size:16px;margin:28px 0 8px;border-bottom:1px solid #2a2f3a;padding-bottom:4px}",
           ".banner{background:#2b2111;border:1px solid #6b5420;color:#f3d48b;padding:10px 12px;border-radius:6px;"
           "margin:12px 0}",
           ".counts span{display:inline-block;margin-right:14px}.item{padding:8px 0;border-bottom:1px solid #1d212a}",
           ".t a{color:#8ab4ff;text-decoration:none}.m{color:#b9bec9;font-size:13px}",
           ".f span{display:inline-block;font-size:11px;background:#2a2f3a;border-radius:4px;padding:1px 6px;"
           "margin:3px 4px 0 0}",
           "table{border-collapse:collapse;width:100%;font-size:13px}td,th{text-align:left;padding:4px 6px;"
           "border-bottom:1px solid #1d212a}.ok{color:#7bd88f}.bad{color:#ff8b8b}",
           "</style></head><body><main>",
           "<h1>Model Radar</h1>",
           f"<div class=\"m\">Generated {escape(str(run.get('generated_at', '')))} - items since "
           f"{escape(str(run.get('since', '')))}</div>",
           "<div class=\"banner\">Reporting only. Testing is OFF: nothing is downloaded, tested or switched.</div>",
           "<div class=\"counts\">" + "".join(
               f"<span>{escape(label)}: <b>{int(c.get(k, 0))}</b></span>" for k, label in
               (("new", "New"), ("alert", "Alerts"), ("test", "Worth testing"), ("watch", "Watching"),
                ("ignore", "Ignored"))) + "</div>"]
    _b = run.get("budget") or {}
    if _b.get("over_ceiling"):
        out.append(f"<p class=\"banner\">Weekly limit of {_b.get('cap')} exceeded by {_b['over_ceiling']} "
                   f"(proven {_b.get('proven_7d', 0)}, legacy {_b.get('legacy_7d', 0)} in the week): proven "
                   f"upgrades are never held back by the weekly limit.</p>")
    _nu = run.get("next_up") or []
    if _nu:
        out.append("<h2>Next up (not suggestions)</h2><ol>" + "".join(
            f"<li>[{escape(str(r.get('category')))}] {escape(str(r.get('build') or r.get('opportunity') or ''))}"
            f" - {escape(str(r.get('why') or ''))}</li>" for r in _nu) + "</ol>")
    slots = run.get("slots") or []
    if slots:
        out.append("<h2>What runs now</h2><table><tr><th>Slot</th><th>Current model</th><th>Best new candidate</th></tr>")
        for s in slots:
            out.append(f"<tr><td>{escape(str(s.get('label', '')))}</td><td>{escape(str(s.get('incumbent') or 'none'))}"
                       f"</td><td>{escape(str(s.get('best') or '-'))}</td></tr>")
        out.append("</table>")
    purposes = run.get("purposes") or {}
    if purposes:
        out.append("<h2>Best local option per purpose (cross-checked scores, 0-100)</h2><table><tr><th>Purpose</th>"
                   "<th>Top options that fit our boxes</th></tr>")
        for p, ranked in purposes.items():
            cell = ", ".join(f"{r['family']} {r['score']}" + ("" if r["sources"] >= 2 else " (1 source)")
                             for r in ranked) or "no benchmark source yet"
            out.append(f"<tr><td>{escape(p)}</td><td>{escape(cell)}</td></tr>")
        out.append("</table>")
    profiles = run.get("profiles") or {}
    if profiles:
        out.append("<h2>Best local option per profile</h2><table><tr><th>Profile</th><th>Needs</th><th>Best local option"
                   "</th></tr>")
        for prof, v in profiles.items():
            best = f"{v['best']} ({v['score']})" if v.get("best") else "no scored option"
            gaps = f" - no source yet for {', '.join(v['no_source_yet'])}" if v.get("no_source_yet") else ""
            out.append(f"<tr><td>{escape(prof)}</td><td>{escape(', '.join(v.get('needs', [])))}</td>"
                       f"<td>{escape(best + gaps)}</td></tr>")
        out.append("</table>")
    for key, title in SECTIONS:
        rows = run.get(key) or []
        out.append(f"<h2>{escape(title)} ({len(rows)})</h2>")
        out.append("".join(_entry_html(r) for r in rows) if rows else "<div class=\"m\">Nothing new.</div>")
    out.append("<h2>Source health</h2><table><tr><th>Source</th><th>Status</th><th>Items</th><th>Detail</th></tr>")
    for h in run.get("health", []):
        cls = "ok" if h.get("status") == "ok" else "bad"
        out.append(f"<tr><td>{escape(str(h.get('source')))}</td><td class=\"{cls}\">{escape(str(h.get('status')))}</td>"
                   f"<td>{int(h.get('count') or 0)}</td><td>{escape(str(h.get('detail') or ''))}</td></tr>")
    out.append("</table>")
    m = run.get("metrics") or {}
    out.append("<h2>Two-week trial</h2><div class=\"m\">"
               f"Links you sent: {int(m.get('forwards_total', 0))}, already found by the radar: "
               f"{int(m.get('forwards_caught', 0))}. Test suggestions in the last 7 days: {int(m.get('recs_7d', 0))}. "
               f"Your marks: {int(m.get('marks_yes', 0))} worth it, {int(m.get('marks_no', 0))} not.</div>")
    if run.get("credit"):
        out.append(f"<p class=\"m\">{escape(run['credit'])}</p>")
    out.append("</main></body></html>")
    return "".join(out)
