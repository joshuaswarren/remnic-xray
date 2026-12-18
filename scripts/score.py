#!/usr/bin/env python3
"""Score each window's response against the planted defects. Model-free ground truth.

A report `DEFECT <kind> <path>:<line> :: ... :: also <path>:<line>` hits a planted defect only when it
points at BOTH sides: one of its two locations is within TOLERANCE lines of an edited line and the other is
within TOLERANCE lines of an evidence line in another file. A report with one location, or two locations in
the edited file, is not a hit. The kind is not compared: a renamed export seen from an importer is a dangling import.
A planted defect is found at most once and a report counts for at most one planted defect.

For each window: recall over all planted defects, recall over the defects the window can show (the edited
file and at least one file that shows the disagreement are both in the window), precision as hits over
reports (every unmatched report counts against it), and the unmatched reports, which are listed for review.

    python3 scripts/score.py        # writes results/score.json
"""
import json
import math
import os
import pathlib
import re
import statistics

ROOT = pathlib.Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
TOLERANCE = 5
ARMS = ("w25", "w50", "w50_r3", "w100", "w100_r2")
REPORT_RE = re.compile(r"^\s*DEFECT\s+(\w+)\s+(\S+?):(\d+)\s*::\s*(.*?)(?:\s*::\s*also\s+(\S+?):(\d+))?\s*$")


def parse_reports(text: str) -> list:
    out = []
    for line in text.splitlines():
        m = REPORT_RE.match(line)
        if m:
            out.append({"kind": m.group(1), "path": m.group(2), "line": int(m.group(3)), "what": m.group(4),
                        "also": [m.group(5), int(m.group(6))] if m.group(5) else None})
    return out


def edited(edit: dict) -> list:
    return [(edit["file"], ln) for ln in edit.get("edited_lines", [edit["line"]])]


def evidence(edit: dict) -> list:
    return [(e["file"], e["line"], e.get("end_line", e["line"])) for e in edit.get("evidence", [])]


def near(a: tuple, b: tuple) -> int:
    """Distance in lines from point a to location b, which is a line or a (file, first, last) range."""
    if a[0] != b[0]:
        return 10 ** 9
    last = b[2] if len(b) > 2 else b[1]
    return max(b[1] - a[1], a[1] - last, 0)


def match(reports: list, edits: list) -> tuple:
    """Greedy nearest match. Returns ({edit id: report index}, [unmatched report indexes])."""
    pairs = []
    for ri, r in enumerate(reports):
        if not r["also"]:
            continue
        a, b = (r["path"], r["line"]), tuple(r["also"])
        for e in edits:
            best = min(max(min((near(x, loc) for loc in edited(e)), default=10 ** 9),
                           min((near(y, loc) for loc in evidence(e)), default=10 ** 9))
                       for x, y in ((a, b), (b, a)))
            if best <= TOLERANCE:
                pairs.append((best, ri, e["id"]))
    pairs.sort()
    found, used = {}, set()
    for _, ri, eid in pairs:
        if eid not in found and ri not in used:
            found[eid] = ri
            used.add(ri)
    return found, [i for i in range(len(reports)) if i not in used]


def reachable(edit: dict, paths: set) -> bool:
    if edit["file"] not in paths:
        return False
    return any(e["file"] in paths for e in edit.get("evidence", []))


def spans(arm: dict, reports: list, found: dict) -> dict:
    """How far apart, in the window's file order, the two files of each hit are."""
    order = {p: i for i, p in enumerate(arm["paths"])}
    pairs = [(reports[ri]["path"], reports[ri]["also"][0]) for ri in found.values()]
    gaps = sorted(abs(order[a] - order[b]) for a, b in pairs if a in order and b in order)
    return {"cross_dir": sum(os.path.dirname(a) != os.path.dirname(b) for a, b in pairs),
            "gap_files": gaps, "median_gap_files": statistics.median(gaps) if gaps else None,
            "max_gap_files": gaps[-1] if gaps else None}


def score_arm(arm: dict, edits: list) -> dict:
    reports = parse_reports(arm["response"])
    found, unmatched = match(reports, edits)
    paths = set(arm["paths"])
    can = [e for e in edits if reachable(e, paths)]
    by_kind = {}
    for e in edits:
        k = by_kind.setdefault(e["kind"], {"planted": 0, "found": 0})
        k["planted"] += 1
        k["found"] += e["id"] in found
    return {
        "arm": arm["arm"], "share": arm["share"], "files": len(paths), "status": arm.get("status", "completed"),
        "input_tokens": (arm.get("usage") or {}).get("input_tokens"),
        "reports": len(reports), "found": len(found), "planted": len(edits),
        "recall": len(found) / len(edits),
        "reachable": len(can), "found_reachable": sum(1 for e in can if e["id"] in found),
        "recall_reachable": (sum(1 for e in can if e["id"] in found) / len(can)) if can else None,
        "precision": len(found) / len(reports) if reports else None,
        "by_kind": by_kind, "span": spans(arm, reports, found),
        "found_ids": sorted(found),
        "missed": [e["id"] for e in edits if e["id"] not in found],
        "unmatched_reports": [reports[i] for i in unmatched],
    }


def mcnemar_p(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value on the discordant pairs b and c (binomial n=b+c, p=0.5)."""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(min(b, c) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def overlaps(rows: list, planted: int) -> list:
    """For each share with two or more completed arms, which planted defects all, one or neither run found.

    For exactly two arms, mcnemar_p is the exact two-sided p-value that the two runs find the same
    share of planted defects — it makes "run-to-run variance" a computed statement.
    """
    out = []
    shares = {}
    for r in rows:
        if r["status"] == "completed":
            shares.setdefault(r["share"], []).append(r)
    for share, group in shares.items():
        if len(group) < 2:
            continue
        found_sets = [set(r["found_ids"]) for r in group]
        common = set.intersection(*found_sets)
        union = set.union(*found_sets)
        row = {"share": share, "arms": [r["arm"] for r in group],
               "found_in_all": len(common),
               "found_only_in": [sorted(s - common) for s in found_sets],
               "found_in_neither": planted - len(union)}
        if len(group) == 2:
            row["mcnemar_p"] = mcnemar_p(len(row["found_only_in"][0]), len(row["found_only_in"][1]))
        out.append(row)
    return out


def main() -> None:
    spec = json.loads((RESULTS / "planted.json").read_text())
    rows = []
    for arm in ARMS:
        path = RESULTS / f"{arm}.json"
        if path.exists():
            rows.append(score_arm(json.loads(path.read_text()), spec["edits"]))
    if not rows:
        print("score: no results/w*.json yet; nothing written")
        return
    (RESULTS / "score.json").write_text(json.dumps(
        {"planted": len(spec["edits"]), "rows": rows, "overlaps": overlaps(rows, len(spec["edits"]))},
        indent=1) + "\n")
    for r in rows:
        if r["status"] != "completed":
            print(f"{r['arm']}: {r['files']} files, {r['input_tokens']:,} tokens, status {r['status']}: no answer, not scored")
            continue
        rr = "n/a" if r["recall_reachable"] is None else f"{r['recall_reachable']:.2f}"
        pr = "n/a" if r["precision"] is None else f"{r['precision']:.2f}"
        print(f"{r['arm']}: {r['files']} files, {r['input_tokens']:,} tokens, reported {r['reports']}, found "
              f"{r['found']}/{r['planted']} (recall {r['recall']:.2f}, reachable {r['found_reachable']}/{r['reachable']} = {rr}, "
              f"precision {pr})")


if __name__ == "__main__":
    main()
