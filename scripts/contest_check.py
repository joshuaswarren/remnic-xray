#!/usr/bin/env python3
"""Pre-submission check: broken links, claims that drifted from the data, and leaks.

    python3 scripts/contest_check.py            # offline, runs in CI
    python3 scripts/contest_check.py --online   # also fetch every external link and the live Pages site

Exits 1 and prints one line per failure. Checks:
  links    every relative link and image in README.md exists; every href/src in docs/index.html is an
           in-page anchor that exists or a reachable URL
  studio   docs/index.html pulls no script, style or font from the network, and its section numbers
           run 01..N with no gap
  claims   the README states, for every window, the input tokens, recall and precision that
           results/score.json holds, and the spend that results/spend.json holds; both files are current
  leaks    no API key, private address, home path or lab hostname in any tracked text file
"""
import json
import pathlib
import re
import subprocess
import sys
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import run
import score
import spend

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGES_URL = "https://joshuaswarren.github.io/remnic-xray/"
LEAK_PATTERNS = {
    "API key": re.compile(r"\bsk-[A-Za-z0-9_-]{16,}|\bsubq_[A-Za-z0-9]{20,}|Bearer [A-Za-z0-9._-]{20,}"),
    "private address": re.compile(r"\b(?:192\.168|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b"),
    "home path": re.compile(r"/(?:home|Users)/[a-z][\w.-]*/"),
    "lab hostname": re.compile(r"\b(?:jw16|jwm1|jwm2|jw14m2|macstudio|esper|omp-studio[\w-]*)\b"),
}
SKIP_SUFFIXES = {".cast", ".svg", ".png", ".mp4"}
# They hold the patterns and the planted secrets that prove the patterns work.
SKIP_NAMES = {"contest_check.py", "test_contest_check.py"}

failures: list[str] = []


def fail(kind: str, msg: str) -> None:
    failures.append(f"{kind}: {msg}")


def tracked_files() -> list[pathlib.Path]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [ROOT / line for line in out.splitlines() if line]


def check_links(online: bool) -> None:
    link = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)")
    externals: set[str] = set()
    readme = ROOT / "README.md"
    for target in link.findall(readme.read_text()):
        if target.startswith(("http://", "https://")):
            externals.add(target)
        elif target.startswith(("mailto:", "#")):
            continue
        elif not (readme.parent / target.split("#")[0]).exists():
            fail("links", f"README.md links to missing {target}")
    html = (ROOT / "docs/index.html").read_text()
    ids = set(re.findall(r'\bid="([^"]+)"', html))
    for target in re.findall(r'(?:href|src)="([^"]+)"', html):
        if target.startswith("#"):
            if target[1:] not in ids:
                fail("links", f"docs/index.html anchor {target} has no target")
        elif target.startswith(("http://", "https://")):
            externals.add(target)
        else:
            fail("links", f"docs/index.html references relative path {target}")
    if online:
        for url in sorted(externals | {PAGES_URL}):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "contest-check"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    if resp.status >= 400:
                        fail("links", f"{url} returned {resp.status}")
            except Exception as exc:  # noqa: BLE001 - any failure to fetch is a broken link
                fail("links", f"{url}: {exc}")


def check_studio() -> None:
    html = (ROOT / "docs/index.html").read_text()
    if re.search(r"<script[^>]+src=|<link[^>]+rel=[\"']?stylesheet|@import|\bfetch\(|XMLHttpRequest", html):
        fail("studio", "docs/index.html loads something from the network")
    numbers = [int(n) for n in re.findall(r'<span class="no">(\d+)</span>', html)]
    if numbers != list(range(1, len(numbers) + 1)):
        fail("studio", f"section numbers are {numbers}, expected 1..{len(numbers)}")


def check_claims() -> None:
    readme = (ROOT / "README.md").read_text()
    html = (ROOT / "docs/index.html").read_text()
    scored = json.loads((ROOT / "results/score.json").read_text())
    for row in scored["rows"]:
        wanted = {"input tokens": f"{row['input_tokens']:,}"}
        if row["share"] < 1.0:
            wanted["reachable"] = f"{row['reachable']} of the {row['planted']}"
        if row["status"] == "completed":
            wanted["recall"] = f"{row['found']}/{row['planted']}"
            if row["precision"] is not None:
                wanted["precision"] = f"{row['precision']:.2f}"
        if row["status"] == "completed" and row["found"]:
            wanted["cross-directory hits"] = f"{row['span']['cross_dir']} of the {row['found']} hits"
            wanted["farthest pair"] = f"{row['span']['max_gap_files']} file{'s' if row['span']['max_gap_files'] != 1 else ''} apart"
            wanted["median pair"] = f"{row['span']['median_gap_files']} file{'s' if row['span']['median_gap_files'] != 1 else ''} apart"
        for what, text in wanted.items():
            if text not in readme:
                fail("claims", f"README does not state {row['arm']} {what} = {text}")
            if text not in html and what in ("input tokens", "recall", "precision"):
                fail("claims", f"docs/index.html does not state {row['arm']} {what} = {text}")
    ledger = spend.ledger()
    for key in ("calls", "total_tokens", "input_tokens", "cached_tokens", "output_tokens"):
        if f"{ledger[key]:,}" not in readme:
            fail("claims", f"README does not state spend {key} = {ledger[key]:,}")
    if f"${ledger['usd_at_list_price']:.2f}" not in readme:
        fail("claims", f"README does not state spend usd = ${ledger['usd_at_list_price']:.2f}")
    on_disk = json.loads((ROOT / "results/spend.json").read_text())
    if on_disk != json.loads(json.dumps(ledger)):
        fail("claims", "results/spend.json is stale; run python3 scripts/spend.py --write")
    spec = json.loads((ROOT / "results/planted.json").read_text())
    rows = [score.score_arm(json.loads((ROOT / f"results/{arm}.json").read_text()), spec["edits"])
            for arm in score.ARMS if (ROOT / f"results/{arm}.json").exists()]
    expected = {"planted": len(spec["edits"]), "rows": rows,
                "overlaps": score.overlaps(rows, len(spec["edits"]))}
    if scored != expected:
        fail("claims", "results/score.json is stale; run python3 scripts/score.py")
    for o in scored.get("overlaps", []):
        ordinal = ("first", "second", "third", "fourth")
        if f"{o['found_in_all']} defects were found in both runs" not in readme:
            fail("claims", f"README does not state the {o['arms']} overlap: {o['found_in_all']} found in both runs")
        for i, ids in enumerate(o["found_only_in"]):
            if f"{len(ids)} only in the {ordinal[i]}" not in readme:
                fail("claims", f"README does not state the {o['arms'][i]}-only count: {len(ids)}")
        if f"{o['found_in_neither']} in neither" not in readme:
            fail("claims", f"README does not state the overlap miss count: {o['found_in_neither']} in neither")
        if o.get("mcnemar_p") is not None and f"McNemar p = {o['mcnemar_p']:.2f}" not in readme:
            fail("claims", f"README does not state the {o['arms']} McNemar p = {o['mcnemar_p']:.2f}")
    full = [r for r in scored["rows"] if r["status"] == "completed" and r["share"] == 1.0]
    for kind in full[0]["by_kind"] if full else {}:
        planted = full[0]["by_kind"][kind]["planted"]
        counts = " and ".join(str(r["by_kind"][kind]["found"]) for r in full) + f" of {planted}"
        if counts not in readme:
            fail("claims", f"README does not state {kind} found counts {counts}")


def check_settings() -> None:
    """Every scored arm ran the model and effort the README names, recorded in its own file."""
    for name in score.ARMS:
        path = ROOT / "results" / f"{name}.json"
        if not path.exists():
            continue
        entry = json.loads(path.read_text())
        if entry.get("model") != run.MODEL:
            fail("settings", f"{name}.json ran {entry.get('model')}, not {run.MODEL}")
        if entry.get("reasoning_effort") != run.EFFORT:
            fail("settings", f"{name}.json ran effort {entry.get('reasoning_effort')}, not {run.EFFORT}")
        for field in ("prompt_sha256", "paths", "share", "usage"):
            if field not in entry:
                fail("settings", f"{name}.json does not record {field}")


def check_review() -> None:
    """Every report that matched no plant is reviewed once, under its arm and location; nothing else."""
    review_path = ROOT / "results/review.json"
    scored = json.loads((ROOT / "results/score.json").read_text())
    want = {f"{r['arm']} {u['path']}:{u['line']}" for r in scored["rows"] for u in r["unmatched_reports"]}
    got = set(json.loads(review_path.read_text())) if review_path.exists() else set()
    for key in sorted(want - got):
        fail("review", f"unmatched report {key} has no note in results/review.json")
    for key in sorted(got - want):
        fail("review", f"results/review.json key {key} names no unmatched report in results/score.json")


def check_leaks() -> None:
    for path in tracked_files():
        if path.suffix in SKIP_SUFFIXES or path.name in SKIP_NAMES:
            continue
        try:
            text = path.read_text()
        except UnicodeDecodeError:
            continue
        for name, pattern in LEAK_PATTERNS.items():
            match = pattern.search(text)
            if match:
                fail("leaks", f"{path.relative_to(ROOT)} holds a {name}: {match.group(0)[:40]!r}")


def main() -> None:
    online = "--online" in sys.argv
    check_links(online)
    check_studio()
    check_claims()
    check_review()
    check_settings()
    check_leaks()
    for line in failures:
        print("FAIL", line)
    if failures:
        sys.exit(1)
    print("contest_check: ok" + (" (online)" if online else ""))


if __name__ == "__main__":
    main()
