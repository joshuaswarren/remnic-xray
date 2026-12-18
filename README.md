# Remnic X-ray

A planted-defect benchmark for long context, run on SubQ Savant over a real codebase.

I took two packages of [Remnic](https://github.com/joshuaswarren/remnic) (MIT): `remnic-cli` and `bench`. That is
363 TypeScript files, 137,591 lines, 4.8 MB. A script planted 36 defects in 36 different files. Each defect is
only visible when you read two files together. I gave Savant the whole codebase in one request and asked it
to find them. Then I gave it smaller random shares of the same codebase.

**Live page:** https://joshuaswarren.github.io/remnic-xray/ (every defect, found or missed, per window)

![The result](docs/media/result.png)

Demo video: [docs/media/demo.mp4](docs/media/demo.mp4). Screenshots: [recall](docs/media/recall.png),
[every planted defect](docs/media/defects.png), [spend](docs/media/spend.png).

## Result

| Window | Files | Input tokens | Found | Found of reachable | Reports | Precision |
|---|---:|---:|---:|---:|---:|---:|
| `w25` (25% of the bytes) | 67 | 413,882 | 0/36 | 0/0 | 0 | n/a |
| `w50` (50% of the bytes) | 163 | 827,662 | no answer | no answer | no answer | no answer |
| `w50_r3` (50% again, 200K output cap) | 163 | 827,662 | 7/36 | 7/8 | 8 | 0.88 |
| `w100` (the whole codebase) | 363 | 1,604,140 | 18/36 | 18/36 | 18 | 1.00 |
| `w100_r2` (the same call, again) | 363 | 1,604,140 | 26/36 | 26/36 | 28 | 0.93 |

- **The full 1.6M-token request found 18 of 36 on the first run and 26 of 36 on the second.** The prompt and
  the settings were identical. The spread is the model's own run-to-run variance. One run is not a score.
  (Exact McNemar p = 0.06 on the 14 defects only one run found — consistent with chance.)
- 15 defects were found in both runs, 3 only in the first, 11 only in the second, 7 in neither.
- Precision is 1.00 and 0.93. Of the 28 reports in the second run, 26 matched a planted defect and 2 did not.
  I read both against the source. Each one names a real planted defect but cites the wrong path, so each is
  counted as a miss. Details are in `results/review.json` and on the page.
- By kind, first run then second: renamed export 2 and 10 of 12, dangling import 8 and 5 of 12,
  arity mismatch 8 and 11 of 12.
- "Reachable" means the edited file and at least one file that shows the disagreement are both in the window.
  The 25% window could show 0 of the 36, so its 0 says nothing about the model. The full window could show all 36.
- The 50% window could have shown 8 of the 36. It returned **no answer, twice** — 60,000 and then 150,000
  output tokens, all reasoning. A third call with a 200,000-token output cap completed in 10 minutes:
  8 reports, 7 matched, precision 0.88, and **7 of the 8 defects the window could actually show**.
  All four calls are in the ledger.
- Like for like on the same 8 defects the 50% window could show: `w50_r3` found 7, `w100` found 3,
  `w100_r2` found 7 — it ties the better full run, and the two full runs differ as much as the window
  does. More context did not find more here.
- In the first run, 6 of the 18 hits pair two files in different directories. The median pair is 5.5 files apart in the prompt
  and the farthest is 247 files apart. In the second run, 10 of the 26 hits cross directories. The median pair is 7.5 files apart
  and the farthest is 247 files apart. Most hits are close pairs. A retrieval system would find many of these.
  I did not run one, so I make no claim against it.
- In `w50_r3`, 1 of the 7 hits crosses directories; the median pair is 1 files apart and the farthest is 80 files apart.

## How Savant is used

One request. The prompt is the codebase: every file as `=== FILE path (N lines) ===` followed by numbered
lines, then one question. There is no retrieval, no chunking, no tool call and no second pass. The model is
`subq-savant-1.4` through the Responses API at reasoning effort `low`.

The question asks for every place where one file disagrees with another, as one line per defect:
`DEFECT <kind> <path>:<line> :: <what> :: also <other path>:<line>`. The text is in `scripts/pack.py`.

The three kinds of planted defect:

| Kind | What the script does | What you must read to see it |
|---|---|---|
| `renamed_export` | renames one exported symbol in its file | the export, and any file that imports the old name |
| `dangling_import` | renames an imported symbol inside one importing file | the import, and the file it imports from |
| `arity_mismatch` | adds one required parameter to a declaration | the declaration, and a caller in another file |

## Why it is a fair test

- **The answer key exists before the model reads anything.** `scripts/plant.py` makes the 36 edits from a fixed
  seed, at a pinned Remnic commit (`f7cbd4a2fa1c43a082ce4e1e295a92e5dfeee015`). It writes every edit and the
  lines that show it to `results/planted.json`. CI rebuilds that file and fails on any difference.
- **Scoring is mechanical.** `scripts/score.py` counts a report as a hit only when one of its two locations is
  within 5 lines of an edited line and the other is within 5 lines of an evidence location in another file.
  An import statement that spans many lines counts on every line it spans. A report with one location, or two
  in the same file, is not a hit. The kind is not compared.
- **A failure is reported as a failure.** The score covers every planted defect, not only the ones the model
  found. Reports that match no plant are listed on the page and count against precision.
- **Every call is in the ledger.** `results/spend.json` prices each file in `results/` that holds usage.

## Spend

8 live calls, 6,932,926 input tokens (852,224 cached), 515,840 output tokens, 7,448,766 tokens in total,
**$0.87** at SubQ's list price ($0.10 per million input tokens, $0.01 cached, $0.50 output).
The budget I set for this entry was $1.00. `scripts/run.py` refuses to start a call unless you pass
`--confirm-spend`, and it stops before a call if the spend plus the worst case of that call would pass the cap.

Four of the eight calls did not produce a usable result. They are kept in `results/`:

| File | What happened |
|---|---|
| `failed_w25_effort_high.json` | First call, at the default reasoning effort. It spent all 80,000 output tokens on reasoning and returned no answer. Effort is `low` since. |
| `superseded_w25_plan1.json` | A run on my first plan. The scorer then showed that an arity defect with a call in its own file could be found from one file. I changed the plan to exclude those, and the scorer to require two files. I reran `w25` and ran the other windows on the new plan. |
| `incomplete_w50_cap60k.json` | 50% window, 60,000 output tokens, all reasoning, no answer. |
| `w50.json` | 50% window, 150,000 output tokens, all reasoning, no answer. |
| `w50_r3.json` | 50% window, third attempt, 200,000 output cap — completed; this is the scored `w50_r3` row. |

I changed the scorer once more after the second full run. A correct report cited the last line of a 35-line
import statement, 44 lines from the line I had stored for it. I now store the whole span of the statement.
Rescoring both runs changed the second from 25 to 26 and left the first at 18.

## Limits

- The edits are mechanical. Finding one takes comparison, not understanding.
- The edits also carry a signature a lexical reader can exploit: a `V2` or `X` suffix, or a `strict: boolean`
  parameter nobody passes. A hit still has to cite a line in a second file that shows the disagreement, so
  pattern-matching the signature alone cannot score, but subtler edits would make the test harder.
- One corpus and one seed. Two calls of the whole codebase, which already differ by 8 defects. I did not
  measure the other windows more than once.
- The windows are random samples of whole files. They are not a tuned retrieval system.
- Recall at full size is 50% and 72%. Many planted defects were not reported in at least one run.
- Reasoning effort was `low`. The 50% window needed a 200,000-token output cap to finish; at 60,000 and
  150,000 it burned the whole budget on reasoning and returned nothing. I do not know whether a different
  prompt would need less.

## Reproduce

Python 3.11, standard library only.

```sh
python3 scripts/corpus.py fetch      # sparse clone of Remnic at the pinned commit
python3 scripts/plant.py             # writes results/planted.json; identical to the committed file
python3 scripts/verify_runs.py       # every recorded run answered the prompt this repo rebuilds
python3 scripts/run.py --dry-run     # sizes and worst-case cost, no call
python3 scripts/score.py             # scores the committed responses
python3 scripts/build_studio.py      # rebuilds docs/index.html
python3 tests/test_xray.py
python3 scripts/contest_check.py
```

A live call needs a SubQ key in `~/.config/subq/env` (mode 600) and `--confirm-spend`:
`python3 scripts/run.py --confirm-spend --arm=w100`. Add `--tag=r2` to keep a repeat in its own file.

## Layout

- `scripts/corpus.py`, `plant.py`, `pack.py`: the corpus, the planted defects, the prompt and the windows
- `scripts/run.py`, `score.py`, `spend.py`: the guarded runner, the scorer and the ledger
- `scripts/build_studio.py`, `contest_check.py`, `verify_runs.py`: the page, the pre-submission check and
  the receipt that each recorded run answered the rebuilt prompt
- `results/`: planted defects, verbatim responses with usage, score, ledger, review notes
- `docs/index.html`: the live page
