"""Check a finished brief against the raw export. Shares no code with metrics.py on purpose.

  python verify.py DATA_DIR out/

Mentions and citations are re-read from the answer text itself, not from the export's annotations.
"""
import json
import re
import sys
from collections import defaultdict
from html import unescape
from pathlib import Path


def main(data, out):
    data, out = Path(data), Path(out)
    b = json.loads((out / "brief.json").read_text())
    html = (out / "brief.html").read_text(encoding="utf-8")
    a, facts, failures, checked = b["analysis"], b["facts"], [], 0

    def expect(name, got, want):
        nonlocal checked
        checked += 1
        same = abs(got - want) < 1e-6 if isinstance(got, float) or isinstance(want, float) else got == want
        if not same:
            failures.append(f"{name}: brief has {want}, raw data gives {got}")

    prompts = {p["prompt_id"]: p for p in json.loads((data / "prompts.json").read_text())}
    names = {m["model"]: m["model_id"] for m in json.loads((data / "models.json").read_text())}
    owned = next(x for x in json.loads((data / "brands.json").read_text()) if x["brand"] == b["config"]["owned_brand"])
    down = {(names[x[:-11]], x[-10:]) for x in a["quality"]["outages"]}
    topics = {t["topic"]: t for t in a["shortlist"]}
    records, seen, repeats = {}, set(), 0
    tally = defaultdict(lambda: [0, 0])     # (topic, signal, window, cell) -> [hits, base]
    extra = defaultdict(lambda: [0, 0])
    pages = defaultdict(int)
    with open(data / "answers.jsonl", encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if r["answer_id"] in seen:
                repeats += 1
                continue
            seen.add(r["answer_id"])
            p, d = prompts[r["prompt_id"]], r["observed_at"][:10]
            window = next((w for w in ("baseline", "current") if a[w][0] <= d <= a[w][1]), None)
            prior = a["prior"][0] <= d <= a["prior"][1]
            if (r["status"] != "success" or not (window or prior) or "query_branded" in p["tags"]
                    or p["topic"] not in {*topics, a["contrast"]["topic"]} or (r["model_id"], d) in down):
                continue
            if window:
                records[r["answer_id"]] = (p["topic"], r["response_text"])
            body, _, sources = r["response_text"].partition("\nSources:")
            named = re.search(rf"^\d+\. {re.escape(owned['brand'])}\b", body, re.M) is not None
            urls = {u for u in re.findall(r"https://\S+", sources) if u.split("/")[2] in owned["domains"]}
            negative = any(m["brand"] == owned["brand"] and m["sentiment"] == "negative" for m in r["mentions"])
            for u in urls:
                pages[p["topic"], u, window] += 1
            if p["topic"] in topics:  # the comparison topic needs no criticism figures, and may not be on the shortlist
                others = [m["sentiment"] == "negative" for m in r["mentions"] if m["brand"] != owned["brand"]]
                cites = topics[p["topic"]]["source"]["name"] in {u.split("/")[2] for u in re.findall(r"https://\S+", sources)}
                for key, hits, n in (("rivals", sum(others), len(others)), (f"source {cites}", negative, named)):
                    x = extra[p["topic"], window, key]
                    x[0] += hits
                    x[1] += n
            for signal, hit in (("visibility", named), ("negative", negative), ("citation", bool(urls))):
                if signal == "negative" and not named:
                    continue  # the dictionary divides negative mentions by mentions
                for cell in ("all", (r["prompt_id"], r["model_id"], r["country"])):
                    for w in [window] * bool(window) + ["prior"] * prior:
                        t = tally[p["topic"], signal, w, cell]
                        t[0] += hit
                        t[1] += 1

    expect("duplicate rows", repeats, facts["data.duplicates"]["value"])
    overlap = {}

    def matched(topic, s, windows=("baseline", "current")):
        cells = {w: {c[3]: v[0] / v[1] for c, v in tally.items() if c[:3] == (topic, s, w) and c[3] != "all"} for w in windows}
        first, last = (cells[w] for w in windows)
        shared = first.keys() & last.keys()
        overlap[topic, s] = len(shared), len(first.keys() ^ last.keys())
        return [100 * sum(x[c] for c in shared) / len(shared) for x in (first, last)]

    for x, got in zip(("before", "after"), matched(a["contrast"]["topic"], "citation")):
        expect(f"data.best_citations.{x}", got, facts[f"data.best_citations.{x}"]["value"])
    for topic, t in topics.items():
        k, score = topic.lower().replace(" ", "_"), 0.0
        for name, *key in (("rivals_negative.before", "baseline", "rivals"), ("rivals_negative.after", "current", "rivals"),
                           ("negative_with_source", "current", "source True"), ("negative_without_source", "current", "source False")):
            x = extra[(topic, *key)]
            expect(f"{k}.{name}", 100 * x[0] / x[1], facts[f"{k}.{name}"]["value"])
        for s in ("visibility", "negative", "citation"):
            before, after = matched(topic, s)
            expect(f"{k}.{s} cells", overlap[topic, s], (facts[f"{k}.{s}.cells"]["value"], facts[f"{k}.{s}.cells_excluded"]["value"]))
            for name, got in (("before", before), ("after", after), ("change", after - before),
                              ("raw_before", tally[topic, s, "baseline", "all"]), ("raw_after", tally[topic, s, "current", "all"])):
                expect(f"{k}.{s}.{name}", got, facts[f"{k}.{s}.{name}"]["value"])
            loss = after - before if s == "negative" else before - after
            month = matched(topic, s, ("prior", "current"))
            expect(f"{k}.{s} month before", (month[1] - month[0]) * (1 if s == "negative" else -1), t["signals"][s]["month_loss"])
            if loss >= b["config"]["min_signal_points"]:
                score += b["config"]["weights"][s] * loss
        expect(f"{k}.score", score, facts[f"{k}.score"]["value"])
        for p in t["pages"]:
            for w, name in (("baseline", "before"), ("current", "after")):
                expect(p["url"], 100 * pages[topic, p["url"], w] / tally[topic, "visibility", w, "all"][1], p[name])

    for key, shown in re.findall(r'<data value="([^"]+)">(.*?)</data>', html):
        expect(f"printed {key}", unescape(shown), str(facts[key]["show"]))
        value, digits = facts[key]["value"], re.findall(r"[\d,.]*\d", unescape(shown))
        if isinstance(value, float):
            expect(f"rounding of {key}", digits[0], f"{abs(value):.{len(digits[0].partition('.')[2])}f}")
    for r in b["verdict"]["reviews"]:
        for i in r["evidence_ids"]:
            expect(f"topic of {i}", records.get(i, (None,))[0], r["topic"])
            quoted = re.search(rf"<summary>{i} .*?<pre>(.*?)</pre>", html, re.S)
            expect(f"text of {i}", unescape(quoted[1]) if quoted else None, records.get(i, (None, None))[1])
    print(f"{checked} checks, {len(failures)} failed")
    print("\n".join(failures))
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
