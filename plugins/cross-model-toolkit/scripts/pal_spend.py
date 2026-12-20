#!/usr/bin/env python3
"""What the second model has really cost, from the guard's response log.

Adds up what OpenRouter charged for each answer (``usage.cost_usd`` in
``pal_guard_responses.jsonl``), not the estimate made before sending. Sends whose
cost never came back are counted apart instead of passing for free.

Usage:
  pal_spend.py [--state DIR ...] [--days N]

--state is repeatable; the default is PAL_STATE_DIR or <plugin>/state.
"""

import argparse
import datetime
import json
import os
import sys

LOG = "pal_guard_responses.jsonl"


def read_sends(states, since=None):
    """Records of sends that reached a model (rejected ones cost nothing)."""
    sends = []
    for folder in {os.path.realpath(s) for s in states}:
        try:
            with open(os.path.join(folder, LOG), encoding="utf-8") as fh:
                lines = fh.readlines()
        except FileNotFoundError:
            continue
        for line in lines:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if since and rec.get("ts", "") < since:
                continue
            if "usage" in rec or rec.get("phase") in ("response_ok", "post_send_failed"):
                sends.append(rec)
    return sends


def summarize(sends):
    """``{model: {"sends", "cost_usd", "seconds", "input", "output", "unknown"}}``"""
    rows = {}
    for rec in sends:
        usage = rec.get("usage") or {}
        row = rows.setdefault(rec.get("model") or "?", {
            "sends": 0, "cost_usd": 0.0, "seconds": 0.0, "input": 0, "output": 0,
            "unknown": 0})
        row["sends"] += 1
        row["seconds"] += rec.get("duration_s") or 0
        row["input"] += usage.get("input_tokens") or 0
        row["output"] += usage.get("output_tokens") or 0
        if usage.get("cost_usd") is None:
            row["unknown"] += 1
        else:
            row["cost_usd"] += usage["cost_usd"]
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--state", action="append",
                    help="guard state dir (repeatable; default: PAL_STATE_DIR or "
                         "<plugin>/state)")
    ap.add_argument("--days", type=int, help="only the last N days")
    args = ap.parse_args(argv)
    states = args.state or [os.environ.get("PAL_STATE_DIR") or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "state")]
    since = None
    if args.days:
        since = (datetime.datetime.now()
                 - datetime.timedelta(days=args.days)).isoformat(timespec="seconds")
    sends = read_sends(states, since)
    if not sends:
        print("No sends recorded" + (f" in the last {args.days} days." if args.days else "."))
        return 0

    rows = summarize(sends)
    print(f"{'model':<42}{'sends':>6}{'no cost':>9}{'USD':>11}{'tokens in':>12}{'tokens out':>12}{'minutes':>9}")
    for model, r in sorted(rows.items(), key=lambda kv: -kv[1]["cost_usd"]):
        # a model none of whose costs is known must not look free
        cost = "unknown" if r["unknown"] == r["sends"] else f"{r['cost_usd']:.4f}"
        print(f"{model:<42}{r['sends']:>6}{r['unknown']:>9}{cost:>11}{r['input']:>12,}"
              f"{r['output']:>12,}{r['seconds'] / 60:>9.1f}")
    unknown = sum(r["unknown"] for r in rows.values())
    known = len(sends) - unknown
    if known:
        print(f"\nTotal charged by OpenRouter: ${sum(r['cost_usd'] for r in rows.values()):.4f} "
              f"in {known} send(s)")
    else:
        print("\nNo send with a known cost yet.")
    if unknown:
        print(f"Not included: {unknown} send(s) whose cost was not recorded (made before "
              "costs were kept, or failed without an answer). See openrouter.ai/activity.")
    if any((rec.get("usage") or {}).get("byok") for rec in sends):
        print("Some sends used your own provider key: the provider bills those separately.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
