"""Weekly investigation brief: read an answer export, pick one issue, write one page.

  python brief.py DATA_DIR                          rules only, no AI
  python brief.py DATA_DIR --agent                  add the Claude review (needs `pip install anthropic` and credentials)
  python brief.py DATA_DIR --verdict verdict.json   reuse a saved review
"""
import argparse
import csv
import json
import sys
from datetime import date
from pathlib import Path

import metrics
import render
import review

HERE = Path(__file__).parent


def day(d):
    d = date.fromisoformat(d)
    return f"{d:%b} {d.day}, {d.year}"


def build_facts(a, cleaning):
    """Every number the brief may show, by name: raw value plus the exact text to print."""
    f = {}

    def add(key, value, show):
        f[key] = {"value": value, "show": show}
    share = lambda x: f"{x:.1f}%"
    points = lambda x: "0.0 points" if abs(x) < 0.05 else f"{x:+.1f} points".replace("-", "\u2212")
    for t in a["shortlist"]:
        k = metrics.slug(t["topic"])
        add(f"{k}.score", t["score"], f"{t['score']:.1f}")
        for s, m in t["signals"].items():
            for x in ("before", "after"):
                add(f"{k}.{s}.{x}", m[x], share(m[x]))
                add(f"{k}.{s}.raw_{x}", m[f"raw_{x}"], "{:,} of {:,}".format(*m[f"raw_{x}"]))
            add(f"{k}.{s}.cells", m["cells"], str(m["cells"]))
            add(f"{k}.{s}.cells_excluded", m["cells_excluded"], str(m["cells_excluded"]))
            add(f"{k}.{s}.change", m["change"], points(m["change"]))
            add(f"{k}.{s}.recent", m["recent"], points(m["recent"]))
            add(f"{k}.{s}.start", m["onset"], day(m["onset"]))
            add(f"{k}.{s}.engines", [m["engines_worse"], m["engines"]], f"{m['engines_worse']} of {m['engines']}")
            add(f"{k}.{s}.prompts", [m["prompts_worse"], m["prompts"]], f"{m['prompts_worse']} of {m['prompts']}")
            if m["branded_change"] is not None:
                add(f"{k}.{s}.branded_change", m["branded_change"], points(m["branded_change"]))
        for name, v in (("rivals_negative.before", "rivals_before"), ("rivals_negative.after", "rivals_after"),
                        ("negative_with_source", "with_source"), ("negative_without_source", "without_source")):
            add(f"{k}.{name}", t["criticism"][v], share(t["criticism"][v]))
        for x in ("before", "after"):
            add(f"{k}.position.{x}", t["position"][x], f"{t['position'][x]:.1f}")
        down = sum(p["after"] < p["before"] for p in t["pages"])
        add(f"{k}.pages_down", [down, len(t["pages"])], f"{down} of {len(t['pages'])}")
        for name in ("competitor", "source"):
            g = t[name]
            add(f"{k}.{name}.name", g["name"], g["name"])
            add(f"{k}.{name}.before", g["before"], share(g["before"]))
            add(f"{k}.{name}.after", g["after"], share(g["after"]))
    q = a["quality"]
    for i, w in (("baseline", a["baseline"]), ("current", a["current"])):
        add(f"data.{i}", w, f"{day(w[0])} to {day(w[1])}")
    add("data.duplicates", cleaning["duplicates"], f"{cleaning['duplicates']:,}")
    add("data.answers", q["answers_used"], f"{q['answers_used']:,}")
    add("data.errors", q["errors"], f"{100 * q['errors'] / q['attempts']:.1f}%")
    add("data.missing", q["missing"], f"{100 * q['missing'] / q['planned']:.1f}%")
    add("data.outages", q["outages"], str(len(q["outages"])))
    add("data.noise", a["noise"]["signal"], f"{a['noise']['signal']:.1f} points")
    add("data.citation_weight", a["weights"]["citation"], f"{a['weights']['citation']:g}")
    for x, v in a["contrast"].items():
        add(f"data.best_citations.{x}", v, v if x == "topic" else share(v))
    if a["flip_weight"] is not None:
        add("data.flip_weight", a["flip_weight"], f"{a['flip_weight']:.2f}")
    if a["schedule_shift"]:
        add("data.schedule_shift", a["schedule_shift"]["week"], day(a["schedule_shift"]["week"]))
        add("data.schedule_shift_size", a["schedule_shift"]["points"], f"{a['schedule_shift']['points']:.0f} points")
    return f


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("data_dir")
    p.add_argument("--config", default=HERE / "config.json")
    p.add_argument("--as-of", help="last day of the current window; default is the last day in the export")
    p.add_argument("--out", default="out")
    how = p.add_mutually_exclusive_group()
    how.add_argument("--agent", action="store_true")
    how.add_argument("--verdict", help="JSON file with a saved review")
    args = p.parse_args()

    cfg = json.loads(Path(args.config).read_text())
    rows, plan, cleaning = metrics.load(args.data_dir, cfg["owned_brand"])
    a, usable = metrics.analyse(rows, plan, cfg, args.as_of)
    facts = build_facts(a, cleaning)
    topics = [t["topic"] for t in a["shortlist"]]
    in_windows = {r.id: r for w in (a["baseline"], a["current"]) for r in metrics.within(usable, w)}
    reader = review.make_reader(args.data_dir, usable, a["baseline"], a["current"], topics)

    if args.agent and topics:
        try:
            verdict, source = review.run_agent(cfg, a, facts, reader, in_windows), f"Reviewed by {cfg['model']}"
        except Exception as e:  # no package, no credentials, network, refusal: still deliver a brief, and say so on it
            print(f"Agent review failed, using rules only: {type(e).__name__}: {e}", file=sys.stderr)
            verdict, source = review.rules_only(cfg, a, reader), "Rules only: the agent review was attempted and failed"
    elif args.verdict:
        verdict = json.loads(Path(args.verdict).read_text())
        source = verdict.pop("reviewer", "Saved review")
    else:
        verdict, source = review.rules_only(cfg, a, reader), "Rules only: the agent review was skipped"
    problems = review.check_verdict(verdict, facts, topics, in_windows)
    if problems:
        raise SystemExit("Verdict rejected:\n- " + "\n- ".join(problems))

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cited = {i: metrics.read_record(args.data_dir, in_windows[i]) for r in verdict["reviews"] for i in r["evidence_ids"]}
    page = render.page(cfg, a, facts, verdict, source, cited, in_windows)
    (out / "brief.html").write_text(page, encoding="utf-8")
    (out / "brief.json").write_text(json.dumps(
        {"config": cfg, "analysis": a, "facts": facts, "verdict": verdict, "source": source}, indent=1, default=list))
    if verdict["pick"] != "none":
        with open(out / "evidence.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["answer_id", "date", "engine", "country", "prompt_id", "mentioned", "negative", "owned_site_cited"])
            for r in sorted(metrics.within(usable, a["current"]), key=lambda r: (r.day, r.id)):
                if r.topic == verdict["pick"]:
                    w.writerow([r.id, r.day, r.engine, r.country, r.prompt, int(r.mentioned), int(r.negative), int(r.cited)])
    print(f"Pick: {verdict['pick']}  ({source})\nRanking: " + ", ".join(f"{t['topic']} {t['score']:.1f}" for t in a["shortlist"]))
    print(f"Wrote {out / 'brief.html'}")


if __name__ == "__main__":
    main()
