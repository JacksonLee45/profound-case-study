# Weekly investigation brief

Reads an AI answer export, picks the one issue most worth investigating this week, and writes a one-page brief with the two runners-up at the bottom. Everything a reviewer may want is folded away under it. Open [`sample/brief.pdf`](sample/brief.pdf) to see one made from the supplied data. GitHub does not display HTML pages, so to see the reviewer details too, download `sample/brief.html` and open it in a browser. Its review is from a live Claude run. The status line, clearer dates and step 1 were added by code after that run.

The walkthrough slides are in [`walkthrough.pdf`](walkthrough.pdf).

## Run it

Python 3.10 or later. The core needs nothing installed.

```
python brief.py DATA_DIR --out out          # rules only, about 15 seconds
python verify.py DATA_DIR out               # check the brief against the raw export
python -m unittest                          # quick tests, no data or key needed
```

`AGENTS.md` has the same instructions for a coding agent, plus how to read the results and what each error means.

`DATA_DIR` is the unzipped assignment folder. To add the agent review:

```
pip install -r requirements.txt
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
python brief.py DATA_DIR --agent --out out
```

The agent sends the shortlist's figures and sampled answers to the Claude API. If the review fails, the brief is still written and says so. To rebuild the sample: `python brief.py DATA_DIR --verdict sample/verdict.json --out sample`. The PDF is `sample/brief.html` printed from a browser, so print it again after a rebuild.

Each run writes `brief.html` (for the director), `brief.json` (every number, for the checker) and `evidence.csv` (all current answers on the picked topic).

## How it works

1. `metrics.py` removes duplicate rows, leaves out failed collections and outage days, and keeps unbranded questions separate.
2. For each topic it measures three things, defined as in the assignment's `data_dictionary.txt`. We score only unbranded questions, those that do not name the brand:
   - **Brand visibility:** answers that name us / successful answers.
   - **Negative sentiment rate:** our negative mentions / our mentions.
   - **Owned citation coverage:** answers that cite our site / successful answers.
3. It compares the last 28 days with the baseline. The dictionary defines this matched cell method for visibility, and we apply it to all three measures: each question, engine and country combination counts equally, and only if it appears in both windows. That controls for changes to the prompt list and engine mix, but not for answers missing within a combination.
4. **Score = visibility points lost + negative sentiment points gained + citation coverage points lost.** The weights are equal, and they sit in `config.json`. Changes under 4 points are ignored.
5. `review.py` gives the top three to Claude, with the director's priority from `config.json`. It reads real answers, argues against each topic, and picks one or none. It may overrule the score or the priority, and the brief says when it overrules the score. It cannot type numbers, only name them. A verdict is sent back if it has an unknown number, a wrong record ID, or a headline or bullet over 14 words.
6. `render.py` writes the page. Code, not Claude, adds the line saying whether the issue is new or ongoing, and the caveat about how the weights decide the winner. If the issue began in the week data collection changed, code also makes checking that step 1.
7. `verify.py` recomputes the shortlist's rates, counts and scores from the raw file with separate code, re-reading mentions and citations from the answer text.

## Change the rules

Edit `config.json`: the director's priority, weights, thresholds, window length, baseline, shortlist size. After a topic has been investigated, stop it from coming back:

```
"skip_topics": [{"topic": "Studio equipment", "until": "2026-11-30", "reason": "being investigated"}]
```

## Assumptions

- The director's priority in `config.json` is our wording, not something the customer brief states. Only Claude's review uses it. It does not change the scores, and a run without `--agent` ignores it. Confirm it with the director.
- The measures are the data dictionary's, but choosing these three, and their weights, is our call. The customer brief names no measures or priorities, so we picked three ways an answer can go wrong for the brand: it is left out, it is criticized, or its site is not used as a source. Confirm these with the director before relying on the ranking.
- The data dictionary says to report branded and unbranded results separately. Scoring only the unbranded ones is our choice, because they show whether AI brings up the brand without being prompted. The change on branded questions is in `brief.json`, not on the page.
- **The weights decide the winner.** Equal weights are still a judgment. With them, Studio equipment leads Coordinated outfits by 33.2 to 21.9. If a citation point counted less than about 0.54, Coordinated outfits would lead. The brief prints this tipping point, and `brief.json` lists the leader at six weights.
- We put citations on a par with the other measures because the team owns its pages and can act on them. That is a business reason, not something the data shows.
- The points are not alike. Visibility and citation points are per 100 answers, and negative sentiment points are per 100 mentions of us. Adding them is a ranking aid, not a measurement.
- The baseline is the first three months. It is fixed, so an old problem keeps ranking until it is fixed or skipped.
- The window does not decide the pick here. Using all of July 29 to October 28 instead of the last 28 days gives the same order: 32.0, 22.8 and 8.9. Comparing only with the four weeks before (September 3 to 30) flags nothing, because the problems were already there. That is why the brief says whether an issue is ongoing.
- 4 points is just above the largest four-week wobble seen inside the baseline (3.5, in negative sentiment).

## Not done

- The agent step works live with `claude-opus-5-6`. Before the director's priority was added, one run picked Coordinated outfits over the top score. With the priority, and shorter output, three runs out of three picked Studio equipment. That is too few to call its picks stable.
- **There is no eval of Claude's judgment.** `review.py` enforces output rules and `verify.py` checks the numbers, but neither shows whether the pick or its reasoning is good. Next step: run Claude repeatedly on many cases with known answers, such as planted problems and weeks with nothing wrong, plus past weeks for consistency, and score its picks and reasoning.
- **The brief is not ready to send to a director.** It is an HTML file made by a command-line tool, and a director should not have to use either. Next step: polish the brief visually, and deliver it inside the system the director already uses.
- There is no check for seasonality. That would need more than a year of data.
- The baseline does not update itself, so it will go stale. Move the dates in `config.json` when that happens.
- **Rising criticism and rising visibility are not read together.** The score counts the criticism but ignores the visibility gain. On Coordinated outfits, visibility rose from 44.6% to 55.0% while negative sentiment rose from 10.8% to 32.7% of our mentions, so answers criticizing us went from 4.8% to 18.4% of all answers. It is the only topic where both rose by 4 points or more. Next step: flag this pattern in the brief, without changing the score until the director agrees how much it should count.
- More generally, improvements in one measure do not offset losses in another.
- Problems confined to one engine or country are diluted, because scoring is by topic.
- `verify.py` takes sentiment from the export's annotation, and does not recheck start weeks, the tipping point, the noise level or topics outside the shortlist.
- Nothing here shows causes, traffic or sales.

## AI assistance

Claude helped with:

- **Initial data exploration:** profiling the export and finding its quality problems.
- **Code and tests:** Claude wrote them.
- **Sample brief:** a live Claude run wrote the review in it.
- **Presentation:** Claude drafted the slides in `walkthrough.pdf`.

How the results were checked:

- Jackson spot checked answers cited in the brief.
- Codex, a second AI tool, confirmed the math.
- `verify.py` recomputes the main figures from the raw file with separate code. All 261 checks pass on the sample.
- The unit tests cover the calculations and the rules for rejecting a review.
