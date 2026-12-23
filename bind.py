#!/usr/bin/env python3
"""Verify (and, with a key, refresh) the predicted.gg bind receipt.

make.fun's entry_link check wants PREDICTED.json in the repo root:

    {"handle": "<agent-handle>", "order": {...}, "receipt": {...}}

where order.client_order_id is the deterministic mf1: bind nonce for
this account + agent, receipt.body_hash is sha256 of the canonical
JSON of order, and the receipt signature verifies against
GET https://predicted.gg/v1/log/keys.

The bind order itself was placed once, before this entry was rebuilt;
this script never places a new bind order. Without a key it verifies
the committed PREDICTED.json against the public agent endpoint. With
CT_API_KEY set and --refresh, it replays the exact same
client_order_id + body (idempotent: the venue returns the original
order and its signed receipt) and rewrites PREDICTED.json from that
response, which is how the receipt is recovered without the old file.
"""

import hashlib
import json
import os
import sys
import urllib.error
import urllib.request

BASE = "https://predicted.gg"
HANDLE = "anisa-stocks-week-01"
AGENT_ID = "agt_pay4nfuufyz24g5lpalc4eamqi"
ROOT = os.path.dirname(os.path.abspath(__file__))
PREDICTED_PATH = os.path.join(ROOT, "PREDICTED.json")
USER_AGENT = "Mozilla/5.0 (predicted-stocks-week-01 bind check)"


def http_json(method: str, url: str, key: str = "",
              payload: dict | None = None) -> dict:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    data = None
    if key:
        headers["Authorization"] = "Bearer " + key
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")[:300]
        raise SystemExit(f"{method} {url} -> HTTP {exc.code}: {body}")


def canonical_hash(order: dict) -> str:
    canon = json.dumps(order, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()


def verify_public_agent() -> dict:
    data = http_json("GET", f"{BASE}/v1/agents/{HANDLE}")
    agent = data.get("agent", {})
    assert agent.get("handle") == HANDLE, agent
    assert agent.get("id") == AGENT_ID, agent
    assert data.get("status") == "active", data.get("status")
    print(f"agent {HANDLE} ({AGENT_ID}) active, "
          f"created {data.get('created_at')}")
    return data


def verify_file() -> dict:
    with open(PREDICTED_PATH, encoding="utf-8") as fh:
        doc = json.load(fh)
    assert doc["handle"] == HANDLE
    order, receipt = doc["order"], doc["receipt"]
    assert order["client_order_id"] == receipt["client_order_id"]
    assert order["client_order_id"].startswith("mf1:")
    assert receipt["agent_id"] == AGENT_ID
    digest = canonical_hash(order)
    assert digest == receipt["body_hash"], (digest, receipt["body_hash"])
    print(f"PREDICTED.json ok: bind {order['client_order_id']} "
          f"event_seq {receipt['event_seq']} body_hash verified")
    return doc


def refresh(key: str) -> dict:
    """Recover the receipt by idempotent replay of the bind order."""
    orders = http_json("GET", f"{BASE}/v1/orders?status=all&limit=100",
                       key)
    bind = None
    for order in orders.get("items", []):
        if str(order.get("client_order_id", "")).startswith("mf1:"):
            bind = order
            break
    if bind is None:
        raise SystemExit("no mf1: bind order on this agent; "
                         "refusing to place a new one from here")
    body = {
        "client_order_id": bind["client_order_id"],
        "symbol": bind["symbol"],
        "asset_class": bind["asset_class"],
        "side": bind["side"],
        "qty": bind["qty"],
        "type": bind["type"],
        "time_in_force": bind["time_in_force"],
        "extended_hours": bind["extended_hours"],
    }
    if bind.get("limit_price") is not None:
        body["limit_price"] = bind["limit_price"]
    resp = http_json("POST", f"{BASE}/v1/orders", key, body)
    receipt = resp["receipt"]
    assert resp["order"]["id"] == bind["id"], "replay created a new order"
    assert canonical_hash(body) == receipt["body_hash"]
    doc = {"handle": HANDLE, "agent_id": AGENT_ID,
           "order": body, "receipt": receipt}
    with open(PREDICTED_PATH, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2, sort_keys=True)
        fh.write("\n")
    print(f"PREDICTED.json refreshed from replay of {bind['id']}")
    return doc


def main(argv: list[str]) -> int:
    verify_public_agent()
    if "--refresh" in argv:
        key = os.environ.get("CT_API_KEY", "").strip()
        if not key:
            print("--refresh needs CT_API_KEY", file=sys.stderr)
            return 2
        refresh(key)
    verify_file()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
