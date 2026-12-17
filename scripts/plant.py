#!/usr/bin/env python3
"""Plant known cross-file inconsistencies in the corpus. Deterministic, model-free ground truth.

Three kinds, each an edit to ONE file whose evidence is in OTHER files, so finding it needs both:

  renamed_export   a symbol's export is renamed in its defining file (`foo` -> `fooV2`) while at
                   least three other files still import `foo` from it
  dangling_import  one importing file asks for a name the target file does not export: the import and
                   every use of that name inside the importing file are renamed (`foo` -> `fooX`)
  arity_mismatch   a required parameter is added to a function declaration whose callers in other
                   files do not pass it

`python3 scripts/plant.py` writes results/planted.json (every edit, with the evidence locations).
`apply(files, plan)` returns the planted corpus. Same seed, same corpus, same plan.
"""
import json
import pathlib
import random
import re

import corpus

ROOT = pathlib.Path(__file__).resolve().parent.parent
SEED = 20261217
PER_KIND = 12
KINDS = ("renamed_export", "dangling_import", "arity_mismatch")

IMPORT_RE = re.compile(r"import\s+(?:type\s+)?\{([^}]*)\}\s*from\s*\"(\.{1,2}/[^\"]+)\"", re.S)
EXPORT_RE = re.compile(r"^export\s+(?:async\s+)?(?:function\*?|const|class|interface|type|enum)\s+([A-Za-z_]\w*)", re.M)
FUNC_RE = re.compile(r"^export\s+(?:async\s+)?function\s+([A-Za-z_]\w*)\s*\(([^()\n]*)\)(\s*:\s*[^{\n]+)?\s*\{\s*$", re.M)


def resolve(importer: str, spec: str, files: dict):
    base = pathlib.PurePosixPath(importer).parent / spec
    parts = []
    for p in base.parts:
        if p == "..":
            if parts:
                parts.pop()
        elif p != ".":
            parts.append(p)
    stem = "/".join(parts)
    stem = re.sub(r"\.(js|ts|tsx)$", "", stem)
    for cand in (stem + ".ts", stem + ".tsx", stem + "/index.ts"):
        if cand in files:
            return cand
    return None


def line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def index_imports(files: dict) -> dict:
    """{(exporter, symbol): [(importer, first line, last line)]} for named relative imports that resolve in the corpus.

    A statement can span dozens of lines, so a report may cite any line of it.
    """
    uses = {}
    for importer, text in files.items():
        for m in IMPORT_RE.finditer(text):
            target = resolve(importer, m.group(2), files)
            if not target:
                continue
            for raw in m.group(1).split(","):
                name = raw.strip().replace("type ", "").split(" as ")[0].strip()
                if re.fullmatch(r"[A-Za-z_]\w*", name):
                    uses.setdefault((target, name), []).append((importer, line_of(text, m.start()), line_of(text, m.end())))
    return uses


def exports_of(text: str) -> set:
    return set(EXPORT_RE.findall(text))


CALL_RE = re.compile(r"(?<![\w.])([A-Za-z_]\w*)\(")


def index_calls(files: dict) -> dict:
    """{name: [(file, line)]} for every `name(` in the corpus."""
    calls = {}
    for path, text in files.items():
        for m in CALL_RE.finditer(text):
            calls.setdefault(m.group(1), []).append((path, line_of(text, m.start())))
    return calls


def candidates(files: dict) -> dict:
    uses = index_imports(files)
    calls = index_calls(files)
    out = {k: [] for k in KINDS}
    for (exporter, symbol), importers in sorted(uses.items()):
        decl = re.search(r"^export\s+(?:async\s+)?(?:function\*?|const|class|interface|type|enum)\s+" + re.escape(symbol) + r"\b",
                         files[exporter], re.M)
        if not decl:
            continue
        sites = sorted(set(i for i, *_ in importers if i != exporter))
        if len(sites) >= 3:
            out["renamed_export"].append({"file": exporter, "symbol": symbol, "line": line_of(files[exporter], decl.start()),
                                          "evidence": [{"file": i, "line": ln, "end_line": end} for i, ln, end in importers if i != exporter]})
        decl_line = line_of(files[exporter], decl.start())
        for imp, ln, _ in importers:
            if imp != exporter:
                uses_in = [line_of(files[imp], m.start()) for m in re.finditer(r"(?<![\w.])" + re.escape(symbol) + r"\b", files[imp])]
                out["dangling_import"].append({"file": imp, "symbol": symbol, "line": ln, "edited_lines": uses_in,
                                               "evidence": [{"file": exporter, "line": decl_line}]})
    for exporter, text in sorted(files.items()):
        for m in FUNC_RE.finditer(text):
            name = m.group(1)
            if not (uses.get((exporter, name))):
                continue
            decl_line = line_of(text, m.start())
            callers = [(f, ln) for f, ln in calls.get(name, []) if f != exporter]
            local = [ln for f, ln in calls.get(name, []) if f == exporter and ln != decl_line]
            # A call in the same file would show the mismatch without a second file.
            # The pool is chosen by name so the seed picks the same edits as the first live run. The evidence is
            # narrower: only calls in files that import the name from this exporter, because another file's own
            # function of the same name (for example sha256) takes no part in the disagreement.
            if len(callers) >= 2 and not local:
                importers = {i for i, *_ in uses[(exporter, name)] if i != exporter}
                out["arity_mismatch"].append({"file": exporter, "symbol": name, "line": decl_line,
                                              "evidence": [{"file": f, "line": ln} for f, ln in callers if f in importers]})
    return out


def plan(files: dict, seed: int = SEED, per_kind: int = PER_KIND) -> list:
    rng = random.Random(seed)
    cands = candidates(files)
    chosen, used_files = [], set()
    for kind in KINDS:
        pool = cands[kind][:]
        rng.shuffle(pool)
        taken = 0
        for c in pool:
            if c["file"] in used_files or taken >= per_kind:
                continue
            used_files.add(c["file"])
            chosen.append({"id": f"{kind}-{taken + 1:02d}", "kind": kind, **c})
            taken += 1
    return chosen


def apply(files: dict, edits: list) -> dict:
    """The planted corpus. Raises if an edit does not apply to exactly the text it was planned on."""
    out = dict(files)
    for e in edits:
        text = out[e["file"]]
        if e["kind"] == "renamed_export":
            pat = re.compile(r"^(export\s+(?:async\s+)?(?:function\*?|const|class|interface|type|enum)\s+)" + re.escape(e["symbol"]) + r"\b", re.M)
            new, n = pat.subn(lambda m: m.group(1) + e["symbol"] + "V2", text, count=1)
        elif e["kind"] == "dangling_import":
            new, n = re.subn(r"(?<![\w.])" + re.escape(e["symbol"]) + r"\b", e["symbol"] + "X", text)
        else:
            pat = re.compile(r"^(export\s+(?:async\s+)?function\s+" + re.escape(e["symbol"]) + r"\s*\()([^()\n]*)(\))", re.M)
            new, n = pat.subn(lambda m: m.group(1) + (m.group(2) + ", " if m.group(2).strip() else "") + "strict: boolean" + m.group(3), text, count=1)
        if n < 1 or new == text:
            raise ValueError(f"edit {e['id']} did not apply to {e['file']}")
        out[e["file"]] = new
    return out


def main() -> None:
    files = corpus.load()
    cands = candidates(files)
    print({k: len(v) for k, v in cands.items()})
    edits = plan(files)
    apply(files, edits)
    out = ROOT / "results" / "planted.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"seed": SEED, "pinned_sha": corpus.PINNED_SHA, "edits": edits}, indent=1) + "\n")
    print(f"planted {len(edits)} edits -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
