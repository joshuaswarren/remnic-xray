#!/usr/bin/env python3
"""Prove every recorded run answered exactly the prompt this repo reproduces.

Each results/<arm>.json records the prompt's sha256, the file list it held and the share it covered.
This rebuilds each arm's prompt from the pinned corpus and results/planted.json — the same bytes
scripts/run.py sent — and fails if a recorded field drifts:

  share          == the share the arm's name declares
  paths          == the seeded window for that share
  prompt_sha256  == sha256 of the rebuilt prompt, for the current arms

For every run whose prompt reproduces it also proves the prompt carried no answer key (no defect
id, no "planted") and that the recorded input tokens are a plausible count of this prompt's bytes —
a run file whose usage could not have come from this request fails.

A file not named results/<arm>.json is an archived run (a superseded plan or a failed first call).
Its window is still verified; its prompt sha is historical — it answered the question text of its
day, which is no longer what pack.py builds — so a sha difference is reported, not failed. For the
files of the four current arms a sha difference means the rebuilt prompt is not the one the recorded
response answered, and that fails.

    python3 scripts/verify_runs.py    # needs the corpus: python3 scripts/corpus.py fetch
"""
import glob
import hashlib
import json
import pathlib
import sys

import pack
import score

ROOT = pathlib.Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
AGGREGATES = {"spend.json", "planted.json", "score.json", "review.json"}

failures: list[str] = []


def main() -> None:
    files, planted, _ = pack.planted_corpus()
    spec = json.loads((RESULTS / "planted.json").read_text())
    checked, archived = 0, 0
    for path in sorted(glob.glob(str(RESULTS / "*.json"))):
        name = pathlib.Path(path).name
        if name in AGGREGATES:
            continue
        entry = json.loads(pathlib.Path(path).read_text())
        arm = entry.get("arm", name.removesuffix(".json"))
        want_share = pack.SHARES[arm.split("_", 1)[0]]
        want_paths = pack.window_paths(planted, want_share)
        if entry.get("share") != want_share:
            failures.append(f"{name}: share {entry.get('share')} != {want_share}")
        if entry.get("paths") != want_paths:
            failures.append(f"{name}: recorded file list != the window for share {want_share}")
        if "prompt_sha256" not in entry:
            print(f"{name}: no prompt_sha256 (pre-receipt run)")
            continue
        prompt = pack.build_prompt(planted, want_paths)
        got = hashlib.sha256(prompt.encode()).hexdigest()
        if entry["prompt_sha256"] == got:
            checked += 1
            for edit in spec["edits"]:
                if edit["id"] in prompt:
                    failures.append(f"{name}: answer key leaked — defect id {edit['id']} is in the prompt")
            if "planted" in prompt:
                failures.append(f"{name}: the word 'planted' is in the prompt")
            usage = entry.get("usage") or {}
            if usage.get("input_tokens"):
                ratio = usage["input_tokens"] / len(prompt)
                if not 0.25 <= ratio <= 0.33:
                    failures.append(
                        f"{name}: recorded {usage['input_tokens']:,} input tokens against a "
                        f"{len(prompt):,}-byte prompt is a {ratio:.3f} tokens/byte — implausible")
        elif name == f"{arm}.json" and arm in score.ARMS:
            failures.append(f"{name}: prompt_sha256 {entry['prompt_sha256'][:12]} != rebuilt {got[:12]}")
        else:
            print(f"{name}: archived run, prompt sha {entry['prompt_sha256'][:12]} (rebuilt {got[:12]})")
            archived += 1
    for line in failures:
        print("FAIL", line)
    if failures:
        sys.exit(1)
    print(f"verify_runs: {checked} recorded runs reproduce their prompts exactly"
          + (f", {archived} archived runs verified for window only" if archived else ""))


if __name__ == "__main__":
    main()
