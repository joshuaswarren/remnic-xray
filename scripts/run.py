#!/usr/bin/env python3
"""Run the window ladder against subq-savant-1.4. This spends money.

    python3 scripts/run.py --dry-run                         # sizes and worst-case cost, no call
    python3 scripts/run.py --confirm-spend --arm=w25         # one live call
    python3 scripts/run.py --confirm-spend --max-usd=0.60    # every arm without a result yet
    python3 scripts/run.py --confirm-spend --arm=w100 --tag=r2   # a repeat of one arm: results/w100_r2.json

A live call needs --confirm-spend. Before each call the worst case (input at the measured tokens per
byte, output at max_output_tokens) plus everything already spent must stay under --max-usd, default 1.00;
otherwise the run stops before the call. The key is read from ~/.config/subq/env (mode 600), never printed.
Output: results/<arm>.json with the verbatim response, usage and the prompt's sha256.
"""
import hashlib
import json
import os
import pathlib
import sys
import time
import urllib.request

import pack
import spend

ROOT = pathlib.Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
ENV_PATH = pathlib.Path.home() / ".config" / "subq" / "env"
API_URL = "https://api.subq.ai/v1/responses"
MODEL = "subq-savant-1.4"
MAX_OUTPUT_TOKENS = int(os.environ.get("MAX_OUTPUT_TOKENS", "60000"))
# Reasoning effort: the first live call (default "high") spent all 80,000 output tokens on reasoning and
# returned no answer (results/failed_w25_effort_high.json). Every arm now runs at "low".
EFFORT = "low"
# Tokens per prompt byte, measured on the first live call: 413,889 input tokens for 1,426,891 bytes
# (0.2901). The estimate is set above the measured value so the worst case stays a worst case.
TOKENS_PER_BYTE = float(os.environ.get("TOKENS_PER_BYTE", "0.31"))


def load_key():
    st = os.stat(ENV_PATH)
    if st.st_mode & 0o077:
        sys.exit(f"REFUSING: {ENV_PATH} is group/world-readable (must be 600)")
    for line in ENV_PATH.read_text().splitlines():
        if line.strip().startswith("SUBQ_API_KEY="):
            return line.split("=", 1)[1].strip().strip("'\"")
    sys.exit("no SUBQ_API_KEY in " + str(ENV_PATH))


def call(key: str, prompt: str) -> dict:
    body = {"model": MODEL, "input": prompt, "max_output_tokens": MAX_OUTPUT_TOKENS, "reasoning": {"effort": EFFORT}}
    req = urllib.request.Request(API_URL, data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=3500) as resp:
        return json.loads(resp.read().decode())


def text_of(resp: dict) -> str:
    parts = []
    for item in resp.get("output", []):
        if item.get("type") == "message":
            for c in item.get("content", []):
                if c.get("type") in ("output_text", "text"):
                    parts.append(c.get("text", ""))
    return "\n".join(parts)


def stem(arm: str, tag: str) -> str:
    return f"{arm}_{tag}" if tag else arm


def worst_case_usd(prompt_bytes: int) -> float:
    return spend.price(int(prompt_bytes * TOKENS_PER_BYTE), 0, MAX_OUTPUT_TOKENS)


def main() -> None:
    dry = "--dry-run" in sys.argv
    confirmed = "--confirm-spend" in sys.argv
    wanted = [a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--arm=")]
    tag = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--tag=")), "")
    cap = next((float(a.split("=", 1)[1]) for a in sys.argv[1:] if a.startswith("--max-usd=")), 1.00)
    _, planted, _ = pack.planted_corpus()
    arms = wanted or list(pack.SHARES)
    todo = [a for a in arms if wanted or not (RESULTS / f"{a}.json").exists()]
    prompts = {a: pack.build_prompt(planted, pack.window_paths(planted, pack.SHARES[a])) for a in todo}
    spent = spend.ledger()["usd_at_list_price"]
    for arm, prompt in prompts.items():
        n = len(prompt.encode())
        print(f"{arm}: {len(pack.window_paths(planted, pack.SHARES[arm]))} files, {n:,} bytes, "
              f"~{int(n * TOKENS_PER_BYTE):,} input tokens, worst case ${worst_case_usd(n):.2f}")
    print(f"already spent ${spent:.2f}; cap ${cap:.2f}")
    if dry or not todo:
        return
    if not confirmed:
        sys.exit("refusing to spend: pass --confirm-spend")
    key = load_key()
    for arm, prompt in prompts.items():
        worst = worst_case_usd(len(prompt.encode()))
        if spent + worst > cap:
            sys.exit(f"stopping before {arm}: spent ${spent:.2f} + worst case ${worst:.2f} is over the ${cap:.2f} cap")
        started = time.time()
        resp = call(key, prompt)
        entry = {"arm": stem(arm, tag), "model": MODEL, "share": pack.SHARES[arm],
                 "paths": pack.window_paths(planted, pack.SHARES[arm]),
                 "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                 "max_output_tokens": MAX_OUTPUT_TOKENS, "reasoning_effort": EFFORT, "status": resp.get("status"),
                 "incomplete_details": resp.get("incomplete_details"), "seconds": round(time.time() - started),
                 "response": text_of(resp), "usage": resp.get("usage")}
        (RESULTS / f"{stem(arm, tag)}.json").write_text(json.dumps(entry, indent=1))
        spent = spend.ledger()["usd_at_list_price"]
        print(f"{entry['arm']}: status={entry['status']} usage={json.dumps(entry['usage'])} in {entry['seconds']} s; "
              f"spent now ${spent:.2f}", flush=True)


if __name__ == "__main__":
    main()
