#!/usr/bin/env python3
"""Sandbox entrypoint for the predicted-stocks-week-01 entry.

This file is deliberately offline: no network, no API key, no orders.
Its deliverable job is to copy the committed PREDICTED.json bind file
(handle + bind order + signed receipt) into the grader output
directory (MAKEFUN_OUTPUT_DIR, falling back to /output) as
PREDICTED.json, byte for byte. It also writes a summary of the live
strategy implemented in python/main.py, then exits 0. The live bot
itself is run separately by the operator against predicted.gg.
"""

import json
import os
import shutil
import sys

STRATEGY = {
    "competition": "predicted-stocks-week-01",
    "venue": "predicted.gg",
    "agent_handle": "anisa-stocks-week-01",
    "symbols": ["SPY", "QQQ", "MSFT"],
    "asset_class": "stock",
    "target_exposure_pct_of_equity": 81,
    "tranches": 5,
    "per_symbol_cap_pct_of_equity": 32,
    "per_order_cap_pct_of_equity": 25,
    "order_type": "limit",
    "time_in_force": "day",
    "extended_hours": True,
    "whole_shares_only": True,
    "poll_seconds": 300,
    "momentum": (
        "Yahoo Finance 5-minute chart quotes (6 retries, last-price "
        "fallback); momentum scales each symbol target by a clamped "
        "0.75x..1.10x factor so total deployment stays inside the "
        "75-90% of equity band without leverage."
    ),
    "session_guard": (
        "No orders outside the US extended-hours window (Mon-Fri "
        "09:00-01:00 UTC, skipping market holidays); the persistent "
        "order sequence never advances for an order that was not sent."
    ),
    "reconciliation": (
        "A network error while placing an order is reconciled by "
        "client_order_id against the venue order list before any "
        "retry, so a lost response cannot double the order."
    ),
    "de_risk": "Exposure target is halved when equity draws down more "
    "than 3% from its recorded peak.",
    "flatten": "All positions are sold starting 45 minutes before "
    "2026-12-31 05:13 WIB (2026-12-30 22:13 UTC).",
    "order_tag": "client_order_id mf1.<commit8>.<seq> with a persistent, "
    "never-reset sequence number, so fills are attributable to this entry.",
    "fill_gate": "The first tranche is split into several small orders "
    "per symbol so at least 10 tagged fills accumulate early.",
}


def summary_text() -> str:
    lines = [
        "predicted-stocks-week-01 - live US equities bot on predicted.gg",
        f"agent: {STRATEGY['agent_handle']}",
        f"symbols: {', '.join(STRATEGY['symbols'])} "
        f"({STRATEGY['asset_class']})",
        f"target exposure: ~{STRATEGY['target_exposure_pct_of_equity']}% "
        f"of equity in {STRATEGY['tranches']} tranches",
        f"per-symbol order cap: "
        f"{STRATEGY['per_symbol_cap_pct_of_equity']}% of equity",
        f"orders: {STRATEGY['order_type']}, "
        f"{STRATEGY['time_in_force']}, extended hours, whole shares",
        f"momentum: {STRATEGY['momentum']}",
        f"de-risk: {STRATEGY['de_risk']}",
        f"flatten: {STRATEGY['flatten']}",
        f"tagging: {STRATEGY['order_tag']}",
        f"fill gate: {STRATEGY['fill_gate']}",
        "live bot: python3 python/main.py (needs CT_API_KEY)",
        "bind check: python3 bind.py",
    ]
    return "\n".join(lines) + "\n"


def _self_check() -> None:
    """Cheap invariants so a broken edit fails loudly, still offline."""
    assert STRATEGY["symbols"] == ["SPY", "QQQ", "MSFT"]
    assert 75 <= STRATEGY["target_exposure_pct_of_equity"] <= 90
    assert STRATEGY["per_symbol_cap_pct_of_equity"] >= (
        STRATEGY["target_exposure_pct_of_equity"] / len(STRATEGY["symbols"])
    )
    assert STRATEGY["tranches"] >= 1
    assert STRATEGY["poll_seconds"] == 300


def _predicted_source() -> str:
    """PREDICTED.json committed at the repository root, beside main.py."""
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (os.path.join(here, "PREDICTED.json"),
                 os.path.join(os.getcwd(), "PREDICTED.json")):
        if os.path.isfile(cand):
            return cand
    raise FileNotFoundError("PREDICTED.json not found beside main.py")


def _copy_predicted(out_dir: str) -> str:
    """Copy the bind file byte for byte; verify its shape first."""
    src = _predicted_source()
    with open(src, encoding="utf-8") as fh:
        bind = json.load(fh)
    assert set(bind) == {"handle", "order", "receipt"}, (
        f"PREDICTED.json keys must be handle/order/receipt, got "
        f"{sorted(bind)}")
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, "PREDICTED.json")
    shutil.copyfile(src, dst)
    return dst


def main() -> int:
    _self_check()
    text = summary_text()
    sys.stdout.write(text)
    # Deliverable: PREDICTED.json in the grader output directory.
    # MAKEFUN_OUTPUT_DIR wins; /output is the documented fallback and
    # is also written when it differs and is writable.
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    written = _copy_predicted(out_dir)
    print(f"PREDICTED.json copied to {written}")
    if os.path.abspath(out_dir) != "/output":
        try:
            _copy_predicted("/output")
        except OSError:
            pass  # local run without a writable /output is fine
    with open(os.path.join(out_dir, "summary.txt"), "w",
              encoding="utf-8") as fh:
        fh.write(text)
    with open(os.path.join(out_dir, "strategy.json"), "w",
              encoding="utf-8") as fh:
        json.dump(STRATEGY, fh, indent=2, sort_keys=True)
        fh.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
