"""Load the export, clean it, and score topics. All arithmetic lives here; no AI.

The three measures are defined in the assignment's data_dictionary.txt. Scoring only unbranded questions is our choice:
  visibility  Brand visibility: answers mentioning the owned brand / successful answers
  negative    Negative sentiment rate: negative mentions / mentions of the owned brand
  citation    Owned citation coverage: answers citing an owned domain / successful answers
"""
import json
from collections import Counter, defaultdict, namedtuple
from datetime import date, timedelta
from pathlib import Path

# hit: the numerator. base: which answers are in the denominator. worse: the direction that hurts the brand.
Measure = namedtuple("Measure", "hit base worse")
MEASURES = {
    "visibility": Measure(lambda r: r.mentioned, lambda r: True, -1),
    "negative": Measure(lambda r: r.negative, lambda r: r.mentioned, +1),
    "citation": Measure(lambda r: r.cited, lambda r: True, -1),
}
Row = namedtuple("Row", "id day topic prompt branded engine country ok mentioned negative cited rivals rivals_negative position brands domains owned_urls offset")


def slug(text):
    return text.lower().replace(" ", "_")


def load(data_dir, owned):
    """Return de-duplicated rows, the collection plan, and what cleaning found."""
    d = Path(data_dir)
    read = lambda name: json.loads((d / name).read_text())
    prompts = {p["prompt_id"]: p for p in read("prompts.json")}
    engines = {m["model_id"]: m["model"] for m in read("models.json")}
    owned_domains = {x for b in read("brands.json") if b["brand"] == owned for x in b["domains"]}
    if not owned_domains:
        raise SystemExit(f"{owned!r} is not in brands.json")

    rows, seen, duplicates, conflicts, offset = [], {}, 0, 0, 0
    with open(d / "answers.jsonl", "rb") as f:
        for line in f:
            start, offset = offset, offset + len(line)
            if not line.strip():
                continue
            a = json.loads(line)
            if a["answer_id"] in seen:
                duplicates += 1
                conflicts += seen[a["answer_id"]] != hash(line)
                continue
            seen[a["answer_id"]] = hash(line)
            p = prompts[a["prompt_id"]]
            ok = a["status"] == "success"
            mentions = a["mentions"] or []
            mine = next((m for m in mentions if m["brand"] == owned), None)
            urls = {c["url"] for c in a["citations"] or []}
            domains = {u.split("/")[2] for u in urls}
            # Timestamps already carry the New York offset, so the first ten characters are the local date.
            rows.append(Row(a["answer_id"], a["observed_at"][:10], p["topic"], a["prompt_id"],
                            "query_branded" in p["tags"], engines[a["model_id"]], a["country"], ok,
                            mine is not None, bool(mine) and mine["sentiment"] == "negative", bool(domains & owned_domains),
                            len(mentions) - (mine is not None),
                            sum(m["sentiment"] == "negative" for m in mentions if m is not mine),
                            mine and mine["position"], {m["brand"] for m in mentions}, domains,
                            {u for u in urls if u.split("/")[2] in owned_domains}, start))
    plan = Counter()
    for e in read("collection_plan.json"):
        plan[e["date"], engines[e["model_id"]]] += len(e["prompt_ids"])
    return rows, plan, {"duplicates": duplicates, "conflicts": conflicts}


def read_record(data_dir, row):
    with open(Path(data_dir) / "answers.jsonl", "rb") as f:
        f.seek(row.offset)
        return json.loads(f.readline())


def windows(rows, cfg, as_of=None):
    end = date.fromisoformat(as_of or max(r.day for r in rows))
    current = (str(end - timedelta(days=cfg["current_days"] - 1)), str(end))
    baseline = (cfg["baseline"]["start"], cfg["baseline"]["end"])
    if baseline[1] >= current[0]:
        raise SystemExit(f"Baseline {baseline} overlaps the current window {current}")
    return baseline, current


def outages(rows, limit):
    """Engine-days where most collections failed. Their few successes are not representative."""
    n, err = Counter(), Counter()
    for r in rows:
        n[r.day, r.engine] += 1
        err[r.day, r.engine] += not r.ok
    return {k for k in n if err[k] / n[k] > limit}


def within(rows, w):
    return [r for r in rows if w[0] <= r.day <= w[1]]


def pct(num, den):
    return 100 * num / den if den else None


def count(rows, name):
    """Numerator and denominator of a measure."""
    m = MEASURES[name]
    base = [r for r in rows if m.base(r)]
    return sum(m.hit(r) for r in base), len(base)


def rate(rows, name):
    return pct(*count(rows, name))


def matched(before, after, name):
    """The dictionary's "matched cell" method, which it defines for visibility and we use for all measures: mean rate over prompt x engine x country cells present in both windows, equally weighted.

    This stops a change in the prompt list or the engine mix from looking like a change in answers.
    """
    m, cells = MEASURES[name], []
    for rows in (before, after):
        c = defaultdict(lambda: [0, 0])
        for r in filter(m.base, rows):
            k = c[r.prompt, r.engine, r.country]
            k[0] += m.hit(r)
            k[1] += 1
        cells.append(c)
    shared = sorted(cells[0].keys() & cells[1].keys())
    if not shared:
        return None
    b, a = (100 * sum(c[k][0] / c[k][1] for k in shared) / len(shared) for c in cells)
    return {"before": b, "after": a, "change": a - b, "loss": m.worse * (a - b), "cells": len(shared),
            "cells_excluded": len(cells[0].keys() ^ cells[1].keys())}


def score(before, after, cfg):
    """Weighted sum of the measures that got worse by at least min_signal_points."""
    signals = {s: matched(before, after, s) for s in MEASURES}
    total = 0.0
    for s, m in signals.items():
        if m:
            m["counts"] = m["loss"] >= cfg["min_signal_points"]
            m["points"] = cfg["weights"][s] * m["loss"] if m["counts"] else 0.0
            total += m["points"]
    return total, signals


def by_topic(rows):
    out = defaultdict(list)
    for r in rows:
        out[r.topic].append(r)
    return out


def noise_floor(baseline_rows, baseline, cfg):
    """Highest topic score when nothing should have moved: each 28-day block of the baseline vs the rest."""
    start, end, step = date.fromisoformat(baseline[0]), date.fromisoformat(baseline[1]), cfg["current_days"]
    worst, biggest = 0.0, dict.fromkeys(MEASURES, 0.0)
    while start + timedelta(days=step - 1) <= end:
        block = (str(start), str(start + timedelta(days=step - 1)))
        for rows in by_topic(baseline_rows).values():
            inside = within(rows, block)
            rest = [r for r in rows if not block[0] <= r.day <= block[1]]
            total, signals = score(rest, inside, cfg)
            worst = max(worst, total)
            for s, m in signals.items():
                biggest[s] = max(biggest[s], m["loss"] if m else 0.0)
        start += timedelta(days=step)
    return {"score": worst, "signal": max(biggest.values()), "by_measure": biggest}


def weekly(rows, signal, start):
    """Pooled rate per full week from the baseline start: list of (week start, rate)."""
    s, weeks = date.fromisoformat(start), defaultdict(list)
    for r in rows:
        weeks[(date.fromisoformat(r.day) - s).days // 7].append(r)
    last = date.fromisoformat(max(r.day for r in rows))
    return [(str(s + timedelta(days=7 * w)), rate(weeks[w], signal)) for w in sorted(weeks)
            if s + timedelta(days=7 * w + 6) <= last]


def onset(series):
    """Week that best splits the series into a before and an after level."""
    v = [x for _, x in series]
    mean = lambda x: sum(x) / len(x)
    split = max(range(3, len(v) - 2), key=lambda i: abs(mean(v[i:]) - mean(v[:i])))
    return series[split][0]


def status(start_week, current_start, month_loss, threshold):
    """Is the issue new, or an old one that is getting worse, easing or steady against the four weeks before?"""
    if date.fromisoformat(start_week) + timedelta(days=6) >= date.fromisoformat(current_start):
        return "new"
    return "worse" if month_loss >= threshold else "easing" if month_loss <= -threshold else "steady"


def schedule_shift(plan):
    """Week in which the planned engine mix moved most, if it moved by more than 5 points."""
    first, weeks = date.fromisoformat(min(d for d, _ in plan)), defaultdict(Counter)
    for (d, engine), n in plan.items():
        weeks[(date.fromisoformat(d) - first).days // 7][engine] += n
    share = {w: {e: n / sum(c.values()) for e, n in c.items()} for w, c in weeks.items()}
    moves = {w: 50 * sum(abs(share[w].get(e, 0) - share[w - 1].get(e, 0)) for e in {*share[w], *share[w - 1]})
             for w in share if w - 1 in share}
    w = max(moves, key=moves.get)
    return {"week": str(first + timedelta(days=7 * w)), "points": moves[w]} if moves[w] > 5 else None


def biggest_gain(before, after, field, skip):
    """Which competitor (or cited source) appears in more answers than before."""
    share = lambda rows: {k: 100 * n / len(rows) for k, n in Counter(x for r in rows for x in getattr(r, field)).items()}
    b, a = share(before), share(after)
    name = max((k for k in a if k not in skip), key=lambda k: a[k] - b.get(k, 0))
    return {"name": name, "before": b.get(name, 0.0), "after": a[name], "change": a[name] - b.get(name, 0.0)}


def owned_pages(before, after):
    """Share of answers citing each of our pages, before and after."""
    b, a = (Counter(u for r in rows for u in r.owned_urls) for rows in (before, after))
    return [{"url": u, "before": pct(b[u], len(before)), "after": pct(a[u], len(after))} for u in sorted(b.keys() | a.keys())]


def criticism_context(before, after, source):
    """Two checks on criticism: did rivals get it too, and is it tied to the source that gained most?"""
    rivals = lambda rows: pct(sum(r.rivals_negative for r in rows), sum(r.rivals for r in rows))
    return {"rivals_before": rivals(before), "rivals_after": rivals(after),
            "with_source": rate([r for r in after if source in r.domains], "negative"),
            "without_source": rate([r for r in after if source not in r.domains], "negative")}


def flip_weight(topics):
    """The citation weight at which the top two topics would tie, or None if no weight does it."""
    if len(topics) < 2:
        return None
    lost = [(t["signals"]["citation"] or {}).get("loss", 0) if (t["signals"]["citation"] or {}).get("counts") else 0 for t in topics[:2]]
    other = [sum(m["points"] for s, m in t["signals"].items() if m and s != "citation") for t in topics[:2]]
    w = (other[0] - other[1]) / (lost[1] - lost[0]) if lost[0] != lost[1] else -1
    return w if w >= 0 else None


def analyse(rows, plan, cfg, as_of=None):
    baseline, current = windows(rows, cfg, as_of)
    rows = [r for r in rows if r.day <= current[1]]
    out = outages(rows, cfg["outage_error_rate"])
    good = [r for r in rows if r.ok and (r.day, r.engine) not in out]
    unbranded = [r for r in good if not r.branded]
    base_rows, now_rows = within(unbranded, baseline), within(unbranded, current)
    prior = (str(date.fromisoformat(current[0]) - timedelta(days=cfg["current_days"])),
             str(date.fromisoformat(current[0]) - timedelta(days=1)))
    skipped = {s["topic"] for s in cfg["skip_topics"] if s["until"] >= current[1]}

    base_t, now_t, all_t = by_topic(base_rows), by_topic(now_rows), by_topic(unbranded)
    brand_b, brand_n = (by_topic([r for r in within(good, w) if r.branded]) for w in (baseline, current))
    topics = []
    for t in sorted(all_t):
        b, n = base_t[t], now_t[t]
        if min(len(b), len(n)) < cfg["min_answers"]:
            continue
        total, signals = score(b, n, cfg)
        for s, m in signals.items():
            if not m:
                continue
            m["raw_before"], m["raw_after"] = count(b, s), count(n, s)

            def worse(key):
                """How many engines, countries or prompts moved in the harmful direction."""
                total = 0
                for v in {getattr(r, key) for r in b} & {getattr(r, key) for r in n}:
                    x, y = (rate([r for r in rs if getattr(r, key) == v], s) for rs in (b, n))
                    total += None not in (x, y) and MEASURES[s].worse * (y - x) > 0
                return total
            m["engines_worse"], m["engines"] = worse("engine"), len({r.engine for r in b} & {r.engine for r in n})
            m["countries_worse"] = worse("country")
            m["prompts_worse"] = worse("prompt")
            m["prompts"] = len({r.prompt for r in b} & {r.prompt for r in n})
            m["weekly"] = weekly(all_t[t], s, baseline[0])
            m["onset"] = onset(m["weekly"])
            m["recent"] = rate(n, s) - rate(within(all_t[t], prior), s)
            month = matched(within(all_t[t], prior), n, s)
            m["month_loss"] = month["loss"] if month else 0.0
            m["status"] = status(m["onset"], current[0], m["month_loss"], cfg["min_signal_points"])
            bm = matched(brand_b[t], brand_n[t], s)
            m["branded_change"] = bm and bm["change"]
        pos = lambda x: (lambda p: sum(p) / len(p) if p else None)([r.position for r in x if r.position])
        source = biggest_gain(b, n, "domains", set())
        topics.append({"topic": t, "score": total, "signals": signals, "skipped": t in skipped,
                       "position": {"before": pos(b), "after": pos(n)},
                       "competitor": biggest_gain(b, n, "brands", {cfg["owned_brand"]}),
                       "source": source, "criticism": criticism_context(b, n, source["name"]), "pages": owned_pages(b, n)})
    topics.sort(key=lambda x: -x["score"])
    eligible = [t for t in topics if t["score"] >= cfg["min_score"] and not t["skipped"]]

    def leader(citation):
        """Which topic would lead at another citation weight. The losses themselves do not change."""
        w = {**cfg["weights"], "citation": citation}
        s = {t["topic"]: sum(w[k] * m["loss"] for k, m in t["signals"].items() if m and m["counts"]) for t in topics if not t["skipped"]}
        return max(s, key=s.get)
    # The topic where our site gained the most citations: something to compare a loss with.
    best = max((t for t in topics if t["signals"]["citation"]), key=lambda t: t["signals"]["citation"]["change"])
    span = within(rows, current)
    planned = sum(n for (d, _), n in plan.items() if current[0] <= d <= current[1])
    return {
        "baseline": baseline, "prior": prior, "current": current, "weights": cfg["weights"], "topics": topics,
        "shortlist": eligible[: cfg["shortlist_size"]],
        "sensitivity": {str(w): leader(w) for w in (0, 0.25, 0.5, 0.6, 0.75, 1.0)},
        "contrast": {"topic": best["topic"], **{k: best["signals"]["citation"][k] for k in ("before", "after")}},
        "flip_weight": flip_weight([t for t in topics if not t["skipped"]]),
        "noise": noise_floor(base_rows, baseline, cfg),
        "schedule_shift": schedule_shift({k: v for k, v in plan.items() if k[0] <= current[1]}),
        "quality": {"answers_used": len(base_rows) + len(now_rows), "planned": planned, "attempts": len(span),
                    "errors": sum(not r.ok for r in span), "missing": planned - len(span),
                    "outages": sorted(f"{e} {d}" for d, e in out),
                    "outages_in_windows": sum(baseline[0] <= d <= baseline[1] or current[0] <= d <= current[1] for d, _ in out)},
    }, unbranded
