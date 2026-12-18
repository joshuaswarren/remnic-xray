#!/usr/bin/env python3
"""Build docs/index.html: one self-contained page (no script src, no font, no fetch) for GitHub Pages.

The data is embedded as one JSON blob made from results/planted.json and the verbatim responses in
results/w*.json, scored with scripts/score.py, so CI can check `git diff --exit-code docs/`.
Sections: 01 headline, 02 recall by window, 03 every planted defect, 04 reports that match no plant,
05 spend, 06 limits. Section numbers must run 01..N (scripts/contest_check.py checks).
"""
import json
import pathlib

import score
import spend

ROOT = pathlib.Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
DOCS = ROOT / "docs"


def esc(s) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def pct(v) -> str:
    return "n/a" if v is None else f"{v:.2f}"


def load():
    spec = json.loads((RESULTS / "planted.json").read_text())
    arms = {a: json.loads((RESULTS / f"{a}.json").read_text()) for a in score.ARMS if (RESULTS / f"{a}.json").exists()}
    review = json.loads((RESULTS / "review.json").read_text()) if (RESULTS / "review.json").exists() else {}
    return spec, arms, review


def curve_svg(rows) -> str:
    w, h, left, bottom = 620, 250, 56, 34
    xs = [r["input_tokens"] for r in rows]
    xmax = max(xs) * 1.08
    px = lambda t: left + (w - left - 20) * t / xmax
    py = lambda v: (h - bottom) - (h - bottom - 16) * v
    out = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Recall against input tokens for each window">']
    for v in (0, 0.25, 0.5, 0.75, 1.0):
        out.append(f'<line x1="{left}" x2="{w - 20}" y1="{py(v):.1f}" y2="{py(v):.1f}" class="grid"/>'
                   f'<text x="{left - 8}" y="{py(v) + 4:.1f}" class="ax" text-anchor="end">{v:.2f}</text>')
    for name, key, cls in (("recall of all 36", "recall", "a"), ("recall of reachable", "recall_reachable", "b")):
        pts = [(px(r["input_tokens"]), py(r[key])) for r in rows if r[key] is not None]
        if pts:
            out.append(f'<polyline points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in pts)}" class="line {cls}"/>')
            out += [f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" class="dot {cls}"/>' for x, y in pts]
    for r in rows:
        out.append(f'<text x="{px(r["input_tokens"]):.1f}" y="{h - 12}" class="ax" text-anchor="middle">{r["arm"]} '
                   f'{r["input_tokens"] / 1000:,.0f}K</text>')
    out.append("</svg>")
    return "".join(out)


def main() -> None:
    spec, arms, review = load()
    edits = spec["edits"]
    rows = [score.score_arm(arms[a], edits) for a in score.ARMS if a in arms]
    done = [r for r in rows if r["status"] == "completed"]
    per = {}
    for a in rows:
        found, _ = score.match(score.parse_reports(arms[a["arm"]]["response"]), edits)
        paths = set(arms[a["arm"]]["paths"])
        per[a["arm"]] = {e["id"]: ("none" if a["status"] != "completed" else "found" if e["id"] in found
                                   else "missed" if score.reachable(e, paths) else "out") for e in edits}
    ledger = spend.ledger()
    full = [r for r in done if r["share"] == 1.0]
    two = score.overlaps(rows, len(edits))
    mcnemar = next((o["mcnemar_p"] for o in two if o.get("mcnemar_p") is not None), None)
    mcnemar_note = f" (exact McNemar p = {mcnemar:.2f})" if mcnemar is not None else ""
    both = " and ".join(str(r["found"]) for r in full)
    precisions = " and ".join(pct(r["precision"]) for r in full)
    first = done[0]
    legend = {"found": "found", "missed": "missed", "out": "not in window", "none": "no answer"}
    trs = []
    for e in edits:
        cells = "".join(f'<td class="c {per[a["arm"]][e["id"]]}">{legend[per[a["arm"]][e["id"]]]}</td>' for a in rows)
        loc = e["file"].removeprefix("packages/").replace("/src/", "/")
        ev = ", ".join(x["file"].removeprefix("packages/").replace("/src/", "/") + ":" + str(x["line"])
                       for x in e.get("evidence", []))
        trs.append(f'<tr data-kind="{e["kind"]}"><td>{esc(e["id"])}</td>'
                   f'<td title="shows the disagreement: {esc(ev)}">{esc(loc)}:{e["line"]}</td>'
                   f'<td>{esc(e["symbol"])}</td>{cells}</tr>')
    head = "".join(f'<th>{a["arm"]}</th>' for a in rows)
    summary = "".join(
        f'<tr><td>{a["arm"]}</td><td>{a["files"]}</td><td>{a["input_tokens"]:,}</td><td>{a["found"]}/{a["planted"]}</td>'
        f'<td>{a["found_reachable"]}/{a["reachable"]}</td><td>{a["reports"]}</td>'
        f'<td>{pct(a["precision"])}</td></tr>' if a["status"] == "completed" else
        f'<tr><td>{a["arm"]}</td><td>{a["files"]}</td><td>{a["input_tokens"]:,}</td>'
        f'<td colspan="4">no answer: the call spent its whole output cap on reasoning ({a["status"]}); '
        f'the window could have shown {a["reachable"]} of {a["planted"]}</td></tr>' for a in rows)
    unmatched = []
    for a in done:
        for u in a["unmatched_reports"]:
            note = review.get(a["arm"] + " " + u["path"] + ":" + str(u["line"]), "not checked")
            loc = u["path"].removeprefix("packages/").replace("/src/", "/")
            unmatched.append(f'<tr><td>{a["arm"]}</td><td>{esc(loc)}:{u["line"]}</td>'
                             f'<td>{esc(u["what"])}</td><td>{esc(note)}</td></tr>')
    if not unmatched:
        unmatched.append('<tr><td colspan="4">None. Every report matched a planted defect.</td></tr>')
    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Remnic X-ray: what a million-token context sees that a window cannot</title>
<style>
:root{{--ink:#1b1b1b;--paper:#f7f4ec;--rule:#cfc8b6;--accent:#a3331f;--ok:#2d6a3e;--mute:#6b665a}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--paper);color:var(--ink);font:16px/1.55 Georgia,'Times New Roman',serif}}
main{{max-width:880px;margin:0 auto;padding:40px 22px 80px}}
h1{{font-size:2.3rem;line-height:1.1;margin:0 0 8px}}h2{{border-top:2px solid var(--ink);padding-top:12px;margin-top:46px;font-size:1.3rem}}
.no{{color:var(--accent);font-family:ui-monospace,Menlo,monospace;margin-right:10px}}
.lede{{color:var(--mute);font-size:1.05rem}}table{{border-collapse:collapse;width:100%;font:13px/1.4 ui-monospace,Menlo,monospace;margin:14px 0}}
th,td{{border-bottom:1px solid var(--rule);padding:5px 8px;text-align:left;vertical-align:top;overflow-wrap:anywhere}}th{{border-bottom:2px solid var(--ink)}}
.big{{display:flex;gap:28px;flex-wrap:wrap;margin:22px 0}}.big div{{min-width:120px}}.big b{{display:block;font-size:2rem;color:var(--accent)}}
.c.found{{color:var(--ok);font-weight:bold}}.c.missed{{color:var(--accent)}}.c.out,.c.none{{color:var(--mute)}}
svg{{width:100%;height:auto}}.grid{{stroke:var(--rule)}}.ax{{font:11px ui-monospace,monospace;fill:var(--mute)}}
.line{{fill:none;stroke-width:2.5}}.line.a{{stroke:var(--accent)}}.line.b{{stroke:var(--ok);stroke-dasharray:6 4}}.dot.a{{fill:var(--accent)}}.dot.b{{fill:var(--ok)}}
.filters button{{font:12px ui-monospace,monospace;margin-right:6px;padding:3px 9px;border:1px solid var(--ink);background:none;cursor:pointer}}
.filters button.on{{background:var(--ink);color:var(--paper)}}
</style></head><body><main>
<h1>Remnic X-ray</h1>
<p class="lede">36 defects planted across two packages of a real TypeScript codebase. Each one is visible only by reading two files together. Savant reads the codebase in one request; the same model reads a smaller share in the narrower windows.</p>
<h2><span class="no">1</span>The result</h2>
<div class="big"><div><b>{both} of 36</b>planted defects found in {len(full)} runs of the whole codebase, {full[0]["input_tokens"]:,} tokens each</div>
<div><b>{precisions}</b>precision of those runs</div>
<div><b>{first["found"]}/{first["planted"]}</b>found in the {first["input_tokens"]:,}-token window, which could show {first["reachable"]} of them</div>
<div><b>${ledger["usd_at_list_price"]:.2f}</b>total spend, {ledger["calls"]} calls</div></div>
<p><img src="https://joshuaswarren.github.io/remnic-xray/media/result.png" alt="Recall against input tokens for each window" style="max-width:100%;border:1px solid var(--rule)"></p>
<p>Same prompt and settings, so the gap between the runs is the model's own variance{mcnemar_note}. Counts are mechanical. A report hits a defect only when it names both an edited line and a line in another file that shows the disagreement. The edits are made by a script from a fixed seed, so the answer key exists before the model reads anything.</p>
<h2><span class="no">2</span>Recall by window</h2>
{curve_svg(done)}
<table><tr><th>window</th><th>files</th><th>input tokens</th><th>found</th><th>found / reachable</th><th>reports</th><th>precision</th></tr>{summary}</table>
<p>"Reachable" means the edited file and at least one file that shows the disagreement are both inside that window. It separates what the window could not show from what the model missed.</p>
<h2><span class="no">3</span>Every planted defect</h2>
<div class="filters" id="f"><button data-k="" class="on">all</button><button data-k="renamed_export">renamed_export</button><button data-k="dangling_import">dangling_import</button><button data-k="arity_mismatch">arity_mismatch</button></div>
<table id="t"><tr><th>id</th><th>edited location</th><th>symbol</th>{head}</tr>{"".join(trs)}</table>
<h2><span class="no">4</span>Reports that match no plant</h2>
<p>Each of these is a report that the answer key does not match. They count against precision. The check column is what I found when I read the cited lines in the planted source.</p>
<table><tr><th>window</th><th>location</th><th>claim</th><th>check</th></tr>{"".join(unmatched)}</table>
<h2><span class="no">5</span>Spend</h2>
<p>{ledger["calls"]} calls, {ledger["input_tokens"]:,} input tokens, {ledger["output_tokens"]:,} output tokens, ${ledger["usd_at_list_price"]:.2f} at the published list price. The ledger is <code>results/spend.json</code>. It includes the calls that failed or were replaced.</p>
<h2><span class="no">6</span>Limits</h2>
<p>The planted defects are mechanical edits, so finding one takes comparison, not understanding. They also carry a signature a lexical reader can exploit: a <code>V2</code> or <code>X</code> suffix, or a <code>strict: boolean</code> parameter nobody passes. A hit still has to cite a line in a second file that shows the disagreement, so pattern-matching the signature alone cannot score, but subtler edits would make the test harder. One corpus, one seed, one call per window, reasoning effort set to low. The 50% window returned no answer twice: both calls spent their whole output cap on reasoning (60,000 tokens, then 150,000). Windows are random whole-file samples, not a retrieval system, so a window that holds the edited file and none of its other-file evidence cannot find the defect; the table counts those as "not in window". A rename-aware retriever would do better than a random sample on these three kinds, and this run does not test one.</p>
<h2><span class="no">7</span>Source, media and reproduce</h2>
<p>Model: <code>subq-savant-1.4</code> through the Responses API at reasoning effort <code>low</code>. Source, the planted-defect answer key, every verbatim response and the scorer: <a href="https://github.com/joshuaswarren/remnic-xray">github.com/joshuaswarren/remnic-xray</a>. Demo video: <a href="https://joshuaswarren.github.io/remnic-xray/media/demo.mp4">demo.mp4</a>. Screenshots: <a href="https://joshuaswarren.github.io/remnic-xray/media/result.png">result</a>, <a href="https://joshuaswarren.github.io/remnic-xray/media/recall.png">recall</a>, <a href="https://joshuaswarren.github.io/remnic-xray/media/defects.png">every planted defect</a>, <a href="https://joshuaswarren.github.io/remnic-xray/media/spend.png">spend</a>.</p>
<p>Reproduce without a key: <code>python3 scripts/contest_check.py</code>. A live call needs a SubQ key in <code>~/.config/subq/env</code> and <code>--confirm-spend</code> under the $1.00 budget (${ledger["usd_at_list_price"]:.2f} spent).</p>
</main>
<script>
document.querySelectorAll('#f button').forEach(function(b){{b.onclick=function(){{
document.querySelectorAll('#f button').forEach(function(x){{x.classList.remove('on')}});b.classList.add('on');
document.querySelectorAll('#t tr[data-kind]').forEach(function(r){{r.style.display=(!b.dataset.k||r.dataset.kind===b.dataset.k)?'':'none'}});}}}});
</script></body></html>
"""
    DOCS.mkdir(exist_ok=True)
    (DOCS / "index.html").write_text(doc)
    print(f"docs/index.html: {len(doc):,} bytes, {len(rows)} windows")


if __name__ == "__main__":
    main()
