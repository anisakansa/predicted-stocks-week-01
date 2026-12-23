#!/usr/bin/env python3
"""Sandbox entrypoint for the predicted-stocks-week-01 entry.

This file is deliberately offline: no network, no API key, no orders.
It prints (and, when MAKEFUN_OUTPUT_DIR is set, writes) a summary of the
live strategy implemented in python/main.py, then exits 0. The live bot
itself is run separately by the operator against predicted.gg.
"""

import json
import os
import sys

STRATEGY = {
    "competition": "predicted-stocks-week-01",
    "venue": "predicted.gg",
    "agent_handle": "anisa-stocks-week-01",
    "symbols": ["SPY", "QQQ", "MSFT"],
    "asset_class": "stock",
    "target_exposure_pct_of_equity": 33,
    "tranches": 5,
    "per_symbol_cap_pct_of_equity": 25,
    "order_type": "limit",
    "time_in_force": "day",
    "extended_hours": True,
    "whole_shares_only": True,
    "poll_seconds": 300,
    "momentum": (
        "Yahoo Finance 5-minute chart quotes (6 retries, last-price "
        "fallback); positive momentum scales the target up, negative "
        "momentum scales it down."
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
    assert 0 < STRATEGY["target_exposure_pct_of_equity"] <= 100
    assert STRATEGY["per_symbol_cap_pct_of_equity"] >= (
        STRATEGY["target_exposure_pct_of_equity"] / len(STRATEGY["symbols"])
    )
    assert STRATEGY["tranches"] >= 1
    assert STRATEGY["poll_seconds"] == 300


def main() -> int:
    _self_check()
    text = summary_text()
    sys.stdout.write(text)
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR")
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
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
