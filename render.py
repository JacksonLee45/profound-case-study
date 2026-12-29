"""Turn the analysis and the verdict into one self-contained HTML page. No calculations here."""
from datetime import date
from html import escape

import metrics
from review import TOKEN

LABEL = {"visibility": "Brand visibility", "negative": "Negative sentiment rate", "citation": "Owned citation coverage"}
MEANS = {"visibility": "answers that name us", "negative": "our mentions that are negative", "citation": "answers that cite our site"}

CSS = """
:root{color-scheme:light dark;--bg:#fff;--ink:#1b1f24;--soft:#59616b;--line:#dfe3e8;--tint:#f4f6f8;--series:#2a78d6}
@media(prefers-color-scheme:dark){:root{--bg:#15181c;--ink:#eceff2;--soft:#a4adb7;--line:#343a42;--tint:#1e2227;--series:#5598e7}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
main{max-width:760px;margin:0 auto;padding:32px 20px}h1{font-size:27px;line-height:1.2;margin:6px 0 12px;text-wrap:balance}
h2{font-size:16px;margin:26px 0 8px}p{margin:0 0 10px}.soft,small{color:var(--soft)}small{font-size:13px}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{text-align:left;padding:7px 12px 7px 0;border-bottom:1px solid var(--line);vertical-align:top}
th{font-weight:600;font-size:13px;color:var(--soft)}.wrap{overflow-x:auto}li{margin-bottom:5px}ol,ul{margin:0;padding-left:20px}
.top{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:24px;align-items:center;margin:18px 0}
.stat{margin:0 0 14px;color:var(--soft)}.stat b{display:block;font-size:26px;line-height:1.2;color:var(--ink)}.status{font-weight:600;color:var(--soft)}.priority{margin-top:26px;padding-top:12px;border-top:1px solid var(--line)}
.more{margin-top:20px;border-top:1px solid var(--line)}.more>summary{font-weight:600}figure{margin:0}figcaption{font-size:13px;font-weight:600}
svg{width:100%;max-width:400px;height:auto;display:block}svg text{fill:var(--soft);font-size:11px}details{border-bottom:1px solid var(--line);padding:7px 0}
summary{cursor:pointer}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--tint);padding:10px;font:13px/1.45 ui-monospace,monospace}
@page{size:Letter;margin:14mm 16mm}
@media print{main{padding:0;max-width:none}body{font-size:13px;line-height:1.4}h1{font-size:23px}h2{margin:16px 0 5px}li{margin-bottom:2px}.top{margin:8px 0}.priority{margin-top:14px}.top{grid-template-columns:1fr 1fr}details{display:none}}
"""


def fact(facts, key):
    return f'<data value="{key}">{escape(str(facts[key]["show"]))}</data>'


def fill(facts, text):
    """Escape the reviewer's prose, then swap {fact.name} for the number."""
    return TOKEN.sub(lambda m: fact(facts, m[1]), escape(text))


def chart(series, label, a):
    """Weekly rate as one line, 0 to 100%, with the two compared windows shaded."""
    w, h, left, top, bottom = 380, 150, 34, 8, 128
    x = lambda i: left + i * (w - left - 8) / (len(series) - 1)
    y = lambda v: bottom - v * (bottom - top) / 100
    s = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{escape(label)}, weekly, from {series[0][1]:.0f}% to {series[-1][1]:.0f}%">']
    for lo, hi in (a["baseline"], a["current"]):
        inside = [i for i, (d, _) in enumerate(series) if lo <= d <= hi]
        s.append(f'<rect x="{x(inside[0]):.1f}" y="{top}" width="{x(inside[-1]) - x(inside[0]):.1f}" height="{bottom - top}" fill="var(--tint)"/>')
    for v in (0, 50, 100):
        s.append(f'<line x1="{left}" x2="{w - 8}" y1="{y(v)}" y2="{y(v)}" stroke="var(--line)"/><text x="{left - 5}" y="{y(v) + 4}" text-anchor="end">{v}%</text>')
    s.append('<polyline fill="none" stroke="var(--series)" stroke-width="2" stroke-linejoin="round" points="'
             + " ".join(f"{x(i):.1f},{y(v):.1f}" for i, (_, v) in enumerate(series)) + '"/>')
    for i, (d, v) in enumerate(series):
        s.append(f'<circle cx="{x(i):.1f}" cy="{y(v):.1f}" r="7" fill="transparent"><title>Week of {d}: {v:.1f}%</title></circle>')
    s.append(f'<text x="{left}" y="{h - 5}">{series[0][0]}</text><text x="{w - 8}" y="{h - 5}" text-anchor="end">{series[-1][0]}</text></svg>')
    return f"<figure><figcaption>{escape(label)}</figcaption>{''.join(s)}</figure>"


def evidence_table(facts, t):
    k, rows = metrics.slug(t["topic"]), []
    for s, m in t["signals"].items():
        g = lambda name: fact(facts, f"{k}.{s}.{name}")
        rows.append(f"<tr><td>{LABEL[s]}<br><small>{MEANS[s]}</small></td><td>{g('before')}<br><small>{g('raw_before')}</small></td>"
                    f"<td>{g('after')}<br><small>{g('raw_after')}</small></td><td>{g('change')}</td>"
                    f"<td>{g('engines')}</td><td>{g('prompts')}</td></tr>")
    return ('<div class="wrap"><table><tr><th>Unbranded questions only</th><th>Baseline</th><th>Last four weeks</th><th>Change</th>'
            "<th>Engines worse</th><th>Questions worse</th></tr>" + "".join(rows) + "</table></div>")


def short(d, year=False):
    d = date.fromisoformat(d)
    return f"{d:%b} {d.day}" + (f", {d.year}" if year else "")


def span(window):
    """Oct 1\u201328, or Apr 29\u2013Jul 28 when it crosses a month."""
    lo, hi = window
    return f"{short(lo)}\u2013{short(hi)[4:] if lo[:7] == hi[:7] else short(hi)}"


STATUS = {"new": "New: began the week of {}.",
          "worse": "Ongoing since the week of {}. Got worse in the last {} weeks.",
          "easing": "Ongoing since the week of {}. Eased in the last {} weeks.",
          "steady": "Ongoing since the week of {}. Little change in the last {} weeks."}


def collection_step(a, pick):
    """The first thing to do when the issue began in the week the collected engine mix changed."""
    s = main_signal(pick)
    if not a["schedule_shift"] or a["schedule_shift"]["week"] != pick["signals"][s]["onset"]:
        return []
    what = "rise in criticism" if s == "negative" else "drop"
    return [f"Confirm the {what} isn't caused by the {short(a['schedule_shift']['week'])} collection change."]


def watch_outs(a, facts, pick, objection):
    """The caveats a director must see, in a few words each. The first is the reviewer's; the rest are rules."""
    F, k = (lambda key: fact(facts, key)), metrics.slug(pick["topic"])
    top = a["shortlist"][0]
    out = [fill(facts, objection)]
    if pick is not top:
        out.append(f"The score ranks {escape(top['topic'])} first, {F(metrics.slug(top['topic']) + '.score')} to {F(k + '.score')}. The reviewer disagreed.")
    elif "data.flip_weight" in facts:
        side = "under" if a["weights"]["citation"] > a["flip_weight"] else "over"
        out.append(f"Judgment call: {escape(a['shortlist'][1]['topic'])} wins if a lost citation counts {side} "
                   f"{F('data.flip_weight')} (now {F('data.citation_weight')}).")
    out.append("The data shows what changed, not why, or whether sales moved.")
    return out


def main_signal(t):
    return max(t["signals"], key=lambda s: t["signals"][s]["points"])


def bullets(items, tag="ul"):
    return f"<{tag}>" + "".join(f"<li>{x}</li>" for x in items) + f"</{tag}>"


def page(cfg, a, facts, v, source, cited, rows_by_id):
    """The director's view first, then everything a reviewer may want, folded away and left out of print."""
    F, T = (lambda key: fact(facts, key)), (lambda text: fill(facts, text))
    reviews = {r["topic"]: r for r in v["reviews"]}
    pick = next((t for t in a["shortlist"] if t["topic"] == v["pick"]), None)
    weeks = f"{cfg['current_days'] / 7:g}"
    h = [f"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'>"
         f"<title>Weekly investigation brief</title><style>{CSS}</style><main>",
         f'<small>{escape(cfg["owned_brand"])} weekly brief. Last {weeks} weeks ({span(a["current"])}) vs. a normal period ({span(a["baseline"])})</small>', f"<h1>{T(v['headline'])}</h1>"]
    if pick:
        k, main = metrics.slug(pick["topic"]), main_signal(pick)
        counted = sorted((s for s, m in pick["signals"].items() if m["counts"]), key=lambda s: s != main)
        h.append(f"<p class=status>{STATUS[pick['signals'][main]['status']].format(short(pick['signals'][main]['onset']), weeks)}</p>")
        h.append('<div class="top"><div>' + "".join(
            f'<p class="stat"><b>{F(f"{k}.{s}.before")} to {F(f"{k}.{s}.after")}</b>{MEANS[s]}, on {F(f"{k}.{s}.engines")} engines</p>' for s in counted)
            + "</div>" + chart(pick["signals"][main]["weekly"], f"Weekly: {MEANS[main]}", a) + "</div>")
    h.append(f"<h2>{'Why this one' if pick else 'Why none'}</h2>" + bullets(map(T, v["why"])))
    h.append("<h2>Do this week</h2>" + bullets((collection_step(a, pick) if pick else []) + [T(x) for x in v["next_steps"]], "ol"))
    if pick:
        h.append("<h2>Watch out</h2>" + bullets(watch_outs(a, facts, pick, reviews[pick["topic"]]["objection"])))
    others = [t for t in a["shortlist"] if t is not pick]
    if others:
        h.append(f"<h2>{'Runners-up' if pick else 'Considered and set aside'}</h2>")
        lines = []
        for t in others:
            o, s = metrics.slug(t["topic"]), main_signal(t)
            lines.append(f"<b>{escape(t['topic'])}:</b> {MEANS[s]}, {F(f'{o}.{s}.before')} to {F(f'{o}.{s}.after')}. {T(reviews[t['topic']]['objection'])}")
        h.append(bullets(lines))
    if cfg.get("priority"):
        h.append(f"<p class=priority><small><b>Your priority:</b> {escape(cfg['priority'])}<br><b>Effect on the pick:</b> {T(v['priority_effect'])}</small></p>")
    h.append(f"<p><small>{escape(source)}.</small></p>")

    h.append("<details class=more><summary>Details for reviewers</summary>")
    if pick:
        h.append("<h2>All three measures</h2>" + evidence_table(facts, pick))
        h.append(f"<p><small>{F('data.current')}, compared with {F('data.baseline')}. Rates match the same question, engine and country in both windows, equally weighted. "
                 "The smaller counts are simple totals, so their rates differ. Measures use the data dictionary's definitions. "
                 f"Visibility compares {F(k + '.visibility.cells')} combinations and leaves out {F(k + '.visibility.cells_excluded')} seen in only one window.</small></p>")
        h.extend(chart(pick["signals"][s]["weekly"], f"Weekly: {MEANS[s]}", a) for s in counted[1:])
        if pick["signals"]["citation"]["counts"]:
            h.append("<h2>Share of answers citing each of our pages</h2><table><tr><th>Page</th><th>Baseline</th><th>Last four weeks</th></tr>"
                     + "".join(f'<tr class="page"><td>{escape(p["url"])}</td><td>{p["before"]:.1f}%</td><td>{p["after"]:.1f}%</td></tr>' for p in pick["pages"])
                     + "</table>")
    if a["shortlist"]:
        h.append("<h2>Scores and challenges</h2><div class=wrap><table><tr><th>Topic</th><th>Score</th><th>What counted</th><th>Objection</th><th>Does it survive?</th></tr>")
        for t in a["shortlist"]:
            o, r = metrics.slug(t["topic"]), reviews[t["topic"]]
            moved = "<br>".join(f"{LABEL[s]}: {F(f'{o}.{s}.before')} to {F(f'{o}.{s}.after')}" for s, m in t["signals"].items() if m["counts"])
            h.append(f"<tr><td>{escape(t['topic'])}</td><td>{F(f'{o}.score')}</td><td>{moved}</td><td>{T(r['objection'])}</td><td>{T(r['answer'])}</td></tr>")
        h.append(f"</table></div><p><small>The score adds the points each measure got worse. Changes under {cfg['min_signal_points']:g} points are ignored. A point of citation coverage counts {F('data.citation_weight')}"
                 + (f"; at {F('data.flip_weight')} the top two would tie" if "data.flip_weight" in facts else "") + ".</small></p>")
    notes = [f"{F('data.answers')} unbranded answers compared, after removing {F('data.duplicates')} duplicate rows from the export.",
             f"In the last four weeks {F('data.missing')} of planned collections are missing and {F('data.errors')} of attempts failed. Failures are left out, not counted as absence.",
             f"The largest four-week wobble inside the baseline was {F('data.noise')}, so smaller changes are not treated as signals."]
    if "data.schedule_shift" in facts:
        notes.append(f"The mix of engines collected changed in the week of {F('data.schedule_shift')} ({F('data.schedule_shift_size')} of volume moved). The matched comparison corrects for the mix.")
    if a["quality"]["outages"]:
        notes.append(f"{F('data.outages')} engine-days with mostly failed collection were excluded.")
    h.append("<h2>Data notes</h2><ul>" + "".join(f"<li><small>{n}</small></li>" for n in notes) + "</ul>")
    h.append("<h2>Records cited</h2>")
    for t in ([pick] if pick else []) + others:
        h.append(f"<p><b>{escape(t['topic'])}</b></p>")
        for i in reviews[t["topic"]]["evidence_ids"]:
            r = rows_by_id[i]
            tags = [w for bad, w in ((not r.mentioned, "not mentioned"), (r.negative, "negative"), (not r.cited, "site not cited")) if bad]
            h.append(f"<details><summary>{i} <small>{r.day}, {escape(r.engine)}, {r.country}, {r.prompt}: {', '.join(tags) or 'mentioned and cited'}</small></summary>"
                     f"<pre>{escape(cited[i]['response_text'])}</pre></details>")
    return "\n".join(h) + "</details></main></html>"
