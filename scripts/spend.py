#!/usr/bin/env python3
"""One ledger for every live Savant call in this repo, priced at SubQ's published list price.

    python3 scripts/spend.py            # print the ledger
    python3 scripts/spend.py --write    # write results/spend.json

Reads the `usage` block each live run stored in results/<arm>.json. Price source:
https://docs.subq.ai/using-the-api/release-notes (2026-11-11 entry): input $0.10 per 1M tokens, cached
input $0.01, output $0.50. `cached_tokens` is a subset of `input_tokens`; reasoning tokens are part of
`output_tokens`. A call whose response was lost is not in the ledger.
"""
import glob
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"

USD_PER_M_INPUT = 0.10
USD_PER_M_CACHED_INPUT = 0.01
USD_PER_M_OUTPUT = 0.50
# Files in results/ that hold no model usage of their own.
AGGREGATES = {"spend.json", "planted.json", "score.json", "review.json"}


def price(input_tokens: int, cached_tokens: int, output_tokens: int) -> float:
    fresh = input_tokens - cached_tokens
    return (fresh * USD_PER_M_INPUT + cached_tokens * USD_PER_M_CACHED_INPUT
            + output_tokens * USD_PER_M_OUTPUT) / 1_000_000


def ledger() -> dict:
    files = {}
    for path in sorted(glob.glob(str(RESULTS / "*.json"))):
        name = pathlib.Path(path).name
        if name in AGGREGATES:
            continue
        usage = json.loads(pathlib.Path(path).read_text()).get("usage")
        if not usage:
            continue
        inp, out = usage["input_tokens"], usage["output_tokens"]
        cached = (usage.get("input_tokens_details") or {}).get("cached_tokens", 0)
        files[name] = {"input_tokens": inp, "cached_tokens": cached, "output_tokens": out,
                       "usd": round(price(inp, cached, out), 6)}
    inp = sum(f["input_tokens"] for f in files.values())
    cached = sum(f["cached_tokens"] for f in files.values())
    out = sum(f["output_tokens"] for f in files.values())
    return {
        "prices_usd_per_million": {"input": USD_PER_M_INPUT, "cached_input": USD_PER_M_CACHED_INPUT,
                                   "output": USD_PER_M_OUTPUT},
        "price_source": "https://docs.subq.ai/using-the-api/release-notes",
        "files": files,
        "calls": len(files),
        "input_tokens": inp,
        "cached_tokens": cached,
        "output_tokens": out,
        "total_tokens": inp + out,
        "usd_at_list_price": round(price(inp, cached, out), 4),
    }


def main() -> None:
    data = ledger()
    if "--write" in sys.argv:
        (RESULTS / "spend.json").write_text(json.dumps(data, indent=1) + "\n")
        print("wrote results/spend.json")
    print(f"{data['calls']} live calls: {data['input_tokens']:,} input ({data['cached_tokens']:,} cached) + "
          f"{data['output_tokens']:,} output = {data['total_tokens']:,} tokens, "
          f"${data['usd_at_list_price']} at list price")


if __name__ == "__main__":
    main()
