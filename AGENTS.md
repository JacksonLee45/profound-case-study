# Using the weekly brief tool

Instructions for a coding agent that runs or changes this tool. `README.md` explains the method, assumptions and known gaps.

The tool reads an AI answer export, scores each topic against a normal period, picks the one issue most worth investigating, and writes a one-page brief.

## Before you run it

- Python 3.10 or later. A rules-only run needs no packages, key or network.
- Run commands from this folder.
- `DATA_DIR` is the unzipped assignment folder. It is not in this repository, so ask the user for its path. The tool reads `answers.jsonl`, `prompts.json`, `models.json`, `brands.json` and `collection_plan.json` from it, and never writes to it.

## Commands

| Goal | Command |
|---|---|
| Make a brief, rules only (about 15 seconds) | `python brief.py DATA_DIR --out out` |
| Make a brief with Claude's review | `python brief.py DATA_DIR --agent --out out` |
| Reuse a saved review, no API call | `python brief.py DATA_DIR --verdict sample/verdict.json --out out` |
| Use an earlier last day | add `--as-of 2026-09-30` |
| Use other settings | add `--config my_config.json` |
| Check a brief against the raw data | `python verify.py DATA_DIR out` |
| Run the unit tests | `python -m unittest` |

Without `--out`, files go to `out/`. A run overwrites the files already in that folder, so use a new folder to compare runs. Don't write to `sample/` unless the user asks to rebuild the sample.

`--agent` sends the shortlist's figures and sampled answers to the Claude API, which costs money. Use it only when the user asks for Claude's review. It needs `pip install -r requirements.txt` and credentials, from `ant auth login` or `ANTHROPIC_API_KEY`.

## Read the result

Every run prints the pick, who made it, and the ranking:

```
Pick: Studio equipment  (Rules only: the agent review was skipped)
Ranking: Studio equipment 33.2, Coordinated outfits 21.9, Studio leggings 10.0
```

- `brief.html`: the page for the director.
- `brief.json`: `verdict` is the pick and reasons, `facts` holds every number that can be printed, `analysis` holds all topics, and `config` is the settings used. Take figures from here instead of recalculating them.
- `evidence.csv`: every current unbranded answer on the picked topic. When the pick is `none`, no file is written, and one from an earlier run in the same folder is stale.

Always run `verify.py` on a new brief before reporting its numbers. It ends with `N checks, 0 failed` and exit code 0 when they match, or lists the mismatches and exits with 1.

## When something looks wrong

- **`Agent review failed, using rules only`:** the API call failed, but a rules-only brief was written and the exit code is still 0. Tell the user that Claude did not review it.
- **`Pick: none`:** in a rules-only run, no topic cleared the thresholds. With `--agent`, Claude may also have found no case strong enough. Both are valid results, not errors.
- **`Verdict rejected`:** a saved review does not fit this data or these settings, usually because the shortlist changed. Nothing was written. Run again without `--verdict`.
- **`Baseline ... overlaps the current window`:** the `--as-of` date or `current_days` reaches into the baseline. Change one of them, or the baseline dates.

## Change settings

Copy `config.json`, edit the copy, and pass it with `--config`.

| Setting | Effect |
|---|---|
| `priority` | What the director cares about. Only used by `--agent`; it does not change the scores. |
| `weights` | How much a point counts for `visibility`, `negative` and `citation`. |
| `min_signal_points`, `min_score` | Smallest change that counts, and smallest score that can be shortlisted. |
| `current_days`, `baseline` | The window being judged, and the normal period it is compared with. |
| `skip_topics` | Topics to leave out until a date, such as `[{"topic": "Studio equipment", "until": "2026-11-30", "reason": "being investigated"}]`. |

There is no setting for a single country or a new measure. Both need code changes.

## Report it honestly

- The pick is something to investigate. The data does not show causes, traffic or sales.
- The weights are an assumption, and the pick depends on them. Mention the runners-up along with the pick.
- Don't call a change statistically significant. The tool does not test for that.

## Change the code

- `metrics.py` does all the arithmetic, `review.py` is the only AI step, and `render.py` only lays out the page.
- `verify.py` recomputes the numbers separately. Don't import `metrics.py` into it.
- Claude may name numbers but not type them. Keep `check_verdict` in `review.py` strict.
- After a change, run the unit tests, make a brief and run `verify.py` on it.
