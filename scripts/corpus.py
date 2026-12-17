#!/usr/bin/env python3
"""The corpus: the non-test TypeScript source of two Remnic packages at a pinned commit.

Remnic (https://github.com/joshuaswarren/remnic, MIT) is cloned sparsely into REMNIC_SRC (default
../remnic-src, relative to this repo's parent) at the commit in PINNED_SHA. The corpus is every
.ts or .tsx file under packages/remnic-cli/src and packages/bench/src that is not a test, a
declaration file or generated. Each file is read as UTF-8 and kept in path order.

    python3 scripts/corpus.py fetch   # sparse clone at the pinned commit
    python3 scripts/corpus.py stats   # files, bytes, lines
"""
import os
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PINNED_SHA = "f7cbd4a2fa1c43a082ce4e1e295a92e5dfeee015"
REPO_URL = "https://github.com/joshuaswarren/remnic"
PACKAGES = ("packages/remnic-cli/src", "packages/bench/src")
REMNIC_SRC = pathlib.Path(os.environ.get("REMNIC_SRC", ROOT.parent / "remnic-src"))
EXCLUDE = re.compile(r"\.test\.|\.spec\.|\.d\.ts$|/tests?/|/testing/|/__tests__/|/fixtures/|/dist/|/generated/")


def fetch() -> None:
    if not REMNIC_SRC.exists():
        subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--sparse", REPO_URL, str(REMNIC_SRC)], check=True)
    pkgs = [p.rsplit("/src", 1)[0] for p in PACKAGES]
    subprocess.run(["git", "-C", str(REMNIC_SRC), "sparse-checkout", "set", *pkgs], check=True)
    subprocess.run(["git", "-C", str(REMNIC_SRC), "fetch", "-q", "--depth", "1", "origin", PINNED_SHA], check=True)
    subprocess.run(["git", "-C", str(REMNIC_SRC), "checkout", "-q", PINNED_SHA], check=True)


def head() -> str:
    return subprocess.run(["git", "-C", str(REMNIC_SRC), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()


def load() -> dict:
    """{relative path: text} in sorted path order. Refuses a checkout that is not the pinned commit."""
    if head() != PINNED_SHA:
        raise SystemExit(f"{REMNIC_SRC} is at {head()}, not the pinned {PINNED_SHA}; run: corpus.py fetch")
    files = {}
    for pkg in PACKAGES:
        base = REMNIC_SRC / pkg
        for path in sorted(base.rglob("*")):
            rel = path.relative_to(REMNIC_SRC).as_posix()
            if path.suffix in (".ts", ".tsx") and path.is_file() and not EXCLUDE.search("/" + rel):
                files[rel] = path.read_text(encoding="utf-8")
    return files


def main() -> None:
    if sys.argv[1:] == ["fetch"]:
        fetch()
    files = load()
    total = sum(len(t.encode()) for t in files.values())
    lines = sum(t.count("\n") + 1 for t in files.values())
    print(f"{len(files)} files, {total:,} bytes, {lines:,} lines at {head()[:12]}")


if __name__ == "__main__":
    main()
