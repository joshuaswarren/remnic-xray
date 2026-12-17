#!/usr/bin/env python3
"""Render the planted corpus as one Savant prompt, whole or as a window of files.

Each file is shown as a header and numbered lines, so a model can cite `path:line`:

    === FILE packages/bench/src/x.ts (123 lines) ===
      1| import ...

A window is a seeded random sample of whole files, in path order, sized by bytes. The question is the
same for every window; only the first paragraph says how much of the corpus it holds.
"""
import json
import pathlib
import random

import corpus
import plant

ROOT = pathlib.Path(__file__).resolve().parent.parent
WINDOW_SEED = 7
SHARES = {"w25": 0.25, "w50": 0.5, "w100": 1.0}

QUESTION = """TASK - CROSS-FILE INCONSISTENCIES.
The context above {scope}. Someone has edited some of these files so that they no longer agree with
the other files. Find every place where one file disagrees with another, of these three kinds:

  renamed_export   a symbol is exported under a different name than the one other files import from it
  dangling_import  a file imports a name that the file it imports from does not export
  arity_mismatch   a function declaration takes a required parameter that its callers in other files do not pass

Use ONLY what is in the context. There may be dozens. For each one output exactly one line:

DEFECT <kind> <path>:<line> :: <what disagrees> :: also <other path>:<line>

where <path>:<line> is the line you believe was edited, and the last part names one file that shows
the disagreement. Do not report style, naming taste, or anything you cannot point to in two files.
Finish with one line: TOTAL_DEFECTS: <n>."""


def render_file(path: str, text: str) -> str:
    lines = text.split("\n")
    width = len(str(len(lines)))
    body = "\n".join(f"{i:>{width}}| {ln}" for i, ln in enumerate(lines, 1))
    return f"=== FILE {path} ({len(lines)} lines) ===\n{body}\n"


def window_paths(files: dict, share: float, seed: int = WINDOW_SEED) -> list:
    """Paths of a seeded random sample of whole files holding about `share` of the bytes."""
    if share >= 1.0:
        return sorted(files)
    order = sorted(files)
    random.Random(seed).shuffle(order)
    budget = share * sum(len(t.encode()) for t in files.values())
    chosen, total = [], 0
    for p in order:
        if total >= budget:
            break
        chosen.append(p)
        total += len(files[p].encode())
    return sorted(chosen)


def build_prompt(files: dict, paths: list) -> str:
    whole = len(paths) == len(files)
    scope = (f"is the full TypeScript source of two packages ({len(paths)} files)" if whole else
             f"is {len(paths)} of the {len(files)} TypeScript files of two packages; the other files are not shown")
    return "".join(render_file(p, files[p]) for p in paths) + "\n" + QUESTION.format(scope=scope)


def planted_corpus() -> tuple:
    files = corpus.load()
    spec = json.loads((ROOT / "results" / "planted.json").read_text())
    return files, plant.apply(files, spec["edits"]), spec["edits"]


def main() -> None:
    files, planted, edits = planted_corpus()
    for name, share in SHARES.items():
        paths = window_paths(planted, share)
        prompt = build_prompt(planted, paths)
        print(f"{name}: {len(paths)} files, {len(prompt.encode()):,} bytes")


if __name__ == "__main__":
    main()
