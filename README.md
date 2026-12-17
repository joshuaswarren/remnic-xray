# Remnic X-ray

A planted-defect benchmark for long context, run on SubQ Savant over a real codebase.

I took two packages of [Remnic](https://github.com/joshuaswarren/remnic) (MIT): `remnic-cli` and `bench`. That is
363 TypeScript files, 137,591 lines, 5.6 MB. A script planted 36 defects in 36 different files. Each defect is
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
| `w100` (the whole codebase) | 363 | 1,604,140 | 18/36 | 18/36 | 18 | 1.00 |

- **The full 1.6M-token request found 18 of 36.** All 18 reports matched a planted defect. No false report.
- By kind: renamed export 2 of 12, dangling import 8 of 12, arity mismatch 8 of 12.
- "Reachable" means the edited file and at least one file that shows the disagreement are both in the window.
  The 25% window could show none of the 36, so its 0 says nothing about the model. The full window could show all 36.
- The 50% window returned **no answer, twice**. Both calls spent their whole output budget on reasoning:
  60,000 tokens, then 150,000. They are in the ledger. I did not try a third time.
- 6 of the 18 hits pair two files in different directories. The median pair is 5.5 files apart in the prompt.
  The farthest pair is 247 files apart. Most hits are close pairs. A retrieval system would find many of these.
  I did not run one, so I make no claim against it.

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
  within 5 lines of an edited line and the other is within 5 lines of an evidence line in another file. A
  report with one location, or two in the same file, is not a hit. The kind is not compared.
- **A failure is reported as a failure.** The score covers every planted defect, not only the ones the model
  found. Reports that match no plant are listed on the page and count against precision. There were none.
- **Every call is in the ledger.** `results/spend.json` prices each file in `results/` that holds usage.

## Spend

6 live calls, 4,501,124 input tokens (852,224 cached), 390,456 output tokens, 4,891,580 tokens in total,
**$0.57** at SubQ's list price ($0.10 per million input tokens, $0.01 cached, $0.50 output).
The budget I set for this entry was $1.00. `scripts/run.py` refuses to start a call unless you pass
`--confirm-spend`, and it stops before a call if the spend plus the worst case of that call would pass the cap.

Four of the six calls did not produce a usable full-size result. They are kept in `results/`:

| File | What happened |
|---|---|
| `failed_w25_effort_high.json` | First call, at the default reasoning effort. It spent all 80,000 output tokens on reasoning and returned no answer. Effort is `low` since. |
| `superseded_w25_plan1.json` | A run on my first plan. The scorer then showed that an arity defect with a call in its own file could be found from one file. I changed the plan to exclude those, and the scorer to require two files. I reran `w25` and ran the other windows on the new plan. |
| `incomplete_w50_cap60k.json` | 50% window, 60,000 output tokens, all reasoning, no answer. |
| `w50.json` | 50% window, 150,000 output tokens, all reasoning, no answer. |

## Limits

- The edits are mechanical. Finding one takes comparison, not understanding.
- One corpus, one seed, one call per window. I did not measure run-to-run variance.
- The windows are random samples of whole files. They are not a tuned retrieval system.
- Recall at full size is 50%. Half of the planted defects were not reported. Exported types that are renamed
  were the hardest: 2 of 12.
- Reasoning effort was `low`, and the 50% window did not finish. I do not know whether a higher effort or a
  different prompt would fix that.

## Reproduce

Python 3.11, standard library only.

```sh
python3 scripts/corpus.py fetch      # sparse clone of Remnic at the pinned commit
python3 scripts/plant.py             # writes results/planted.json; identical to the committed file
python3 scripts/run.py --dry-run     # sizes and worst-case cost, no call
python3 scripts/score.py             # scores the committed responses
python3 scripts/build_studio.py      # rebuilds docs/index.html
python3 tests/test_xray.py
python3 scripts/contest_check.py
```

A live call needs a SubQ key in `~/.config/subq/env` (mode 600) and `--confirm-spend`:
`python3 scripts/run.py --confirm-spend --arm=w100`.

## Layout

- `scripts/corpus.py`, `plant.py`, `pack.py`: the corpus, the planted defects, the prompt and the windows
- `scripts/run.py`, `score.py`, `spend.py`: the guarded runner, the scorer and the ledger
- `scripts/build_studio.py`, `contest_check.py`: the page and the pre-submission check
- `results/`: planted defects, verbatim responses with usage, score, ledger
- `docs/index.html`: the live page
