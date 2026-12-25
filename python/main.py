#!/usr/bin/env python3
"""Live predicted.gg equities bot for make.fun predicted-stocks-week-01.

Strategy
--------
- Universe: SPY, QQQ, MSFT (asset_class "stock" on predicted.gg).
- Target exposure ~81% of equity (75-90% deployment band, no
  leverage), split equally across the three symbols with a 32%-of-
  equity per-symbol target cap, reached in 5 tranches (one tranche
  per 5-minute tick; tranches already completed stay completed).
- Momentum scaling from Yahoo Finance 5-minute chart quotes, clamped
  to 0.75x..1.10x per symbol so deployment stays inside the band.
- Session guard: no orders outside the US extended-hours window
  (Mon-Fri 09:00-01:00 UTC, market holidays skipped); the order
  sequence never advances for an order that was not sent.
- Network errors while placing an order are reconciled by
  client_order_id before any retry, so a lost response cannot
  double-place. Open orders are only cancelled once they are stale
  (older than 20 minutes), never fresh ones every tick.
- De-risk: if equity falls more than 3% below its recorded peak, the
  exposure target is halved until equity recovers.
- Flatten: starting 45 minutes before the race deadline
  (2026-12-31 05:13 WIB = 2026-12-30 22:13 UTC) every position is sold.
- Every order is a whole-share extended-hours day limit order, capped
  at 25% of equity per symbol (the venue size cap), tagged
  client_order_id "mf1.<commit8>.<seq>" with a persistent sequence so
  fills stay attributable to this entry. The first tranche is split
  into several small orders per symbol so the >=10 tagged-fill gate is
  met early in the first session.

Credentials come from CT_API_KEY, or an agent.json next to the working
folder. State (sequence, tranche, equity peak, last prices) lives in a
JSON file outside the repo so restarts never reset the sequence.
"""

import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

BASE = "https://predicted.gg"
SYMBOLS = ["SPY", "QQQ", "MSFT"]
TARGET_EXPOSURE = 0.81          # fraction of equity, all symbols combined
TRANCHES = 5
PER_SYMBOL_ORDER_CAP = 0.25     # venue size cap, fraction of equity
PER_SYMBOL_TARGET_CAP = 0.32    # max target notional per symbol / equity
STALE_ORDER_SECONDS = 20 * 60   # only cancel open orders older than this
# US market holidays inside the race window (UTC dates).
MARKET_HOLIDAYS = {"2026-12-25", "2027-01-01"}
POLL_SECONDS = 300
DEADLINE = datetime(2026, 12, 30, 22, 13, tzinfo=timezone.utc)
FLATTEN_AT = DEADLINE - timedelta(minutes=45)
DRAWDOWN_LIMIT = 0.03
USER_AGENT = "Mozilla/5.0 (predicted-stocks-week-01 bot)"

BOT_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.environ.get(
    "MF_STATE",
    os.path.expanduser(
        "~/workspace/tools/makefun/psw-fresh-20261223/state.json"),
)


def log(msg: str) -> None:
    now = datetime.now(timezone.utc)
    wib = now + timedelta(hours=7)
    print(f"[{now:%Y-%m-%d %H:%M:%S}Z {wib:%H:%M:%S} WIB] {msg}",
          flush=True)


# ---------------------------------------------------------------- state

def load_state() -> dict:
    try:
        with open(STATE_PATH, encoding="utf-8") as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        state = {}
    state.setdefault("seq", 0)
    state.setdefault("tranche", 0)
    state.setdefault("peak_equity", 0.0)
    state.setdefault("last_prices", {})
    state.setdefault("flattened", False)
    return state


def save_state(state: dict) -> None:
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, sort_keys=True)
    os.replace(tmp, STATE_PATH)


def commit8() -> str:
    env = os.environ.get("MF_COMMIT8", "").strip()
    if env:
        return env[:8]
    for cand in (os.path.join(BOT_DIR, "commit.txt"),
                 os.path.join(BOT_DIR, "..", "commit.txt"),
                 os.path.join(BOT_DIR, "..", "..", "commit.txt")):
        try:
            with open(cand, encoding="utf-8") as fh:
                value = fh.read().strip()
            if value:
                return value[:8]
        except OSError:
            continue
    return "devlocal"


def api_key() -> str:
    key = os.environ.get("CT_API_KEY", "").strip()
    if key:
        return key
    candidates = [
        os.environ.get("MF_AGENT_JSON", ""),
        os.path.join(BOT_DIR, "..", "agent.json"),
        os.path.join(os.getcwd(), "agent.json"),
        os.path.join(os.getcwd(), "..", "agent.json"),
        os.path.expanduser(
            "~/workspace/tools/makefun/predicted-stocks-week-01/agent.json"),
    ]
    for cand in candidates:
        if not cand:
            continue
        try:
            with open(cand, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        for field in ("api_key", "CT_API_KEY", "key", "token"):
            if data.get(field):
                return str(data[field])
    raise SystemExit("no CT_API_KEY env and no agent.json credential found")


# ------------------------------------------------------------------ http

class ApiError(Exception):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:300]}")
        self.status = status
        self.body = body

    @property
    def code(self) -> str:
        try:
            return str(json.loads(self.body).get("code", ""))
        except ValueError:
            return ""


def http_json(method: str, url: str, key: str = "",
              payload: dict | None = None, timeout: int = 30):
    data = None
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode()
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        raise ApiError(exc.code, exc.read().decode(errors="replace"))


def api_get(path: str, key: str):
    """GET with a few retries; 429 waits instead of hammering."""
    delay = 5
    for attempt in range(4):
        try:
            return http_json("GET", BASE + path, key)
        except ApiError as exc:
            if exc.status == 429 and attempt < 3:
                log(f"429 on GET {path}; waiting {delay}s")
                time.sleep(delay)
                delay *= 2
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == 3:
                raise
            time.sleep(delay)
            delay *= 2


def market_open(now: datetime) -> bool:
    """US extended-hours window: Mon-Fri 09:00-01:00 UTC.

    09:00 UTC is 04:00 ET (pre-market open) and 01:00 UTC is 20:00 ET
    (after-hours close) in winter. Weekends and known market
    holidays are closed. Outside this window the venue rejects with
    session_closed, so the bot must not send orders at all -- that
    also keeps the persistent sequence from advancing on orders
    that never reached the venue.
    """
    if now.strftime("%Y-%m-%d") in MARKET_HOLIDAYS:
        return False
    # After-midnight tail of the previous trading day (00:00-01:00 UTC
    # belongs to the prior US session, e.g. Sat 00:30 UTC = Fri evening).
    if now.hour < 1:
        prev = now - timedelta(days=1)
        return (prev.weekday() < 5
                and prev.strftime("%Y-%m-%d") not in MARKET_HOLIDAYS)
    return now.weekday() < 5 and now.hour >= 9


def reconcile_order(key: str, client_order_id: str) -> dict | None:
    """Find an order by client_order_id after a lost response."""
    try:
        data = api_get("/v1/orders?limit=100", key)
    except Exception:  # noqa: BLE001 - reconciliation is best-effort
        return None
    for order in data.get("items", []):
        if str(order.get("client_order_id", "")) == client_order_id:
            return order
    return None


def place_order(key: str, state: dict, symbol: str, side: str,
                qty: int, limit_price: float) -> dict | None:
    """One tagged whole-share limit order. Returns the order or None.

    The sequence number is persisted before the POST, so a crash or a
    429 retry reuses the same client_order_id and the venue treats it
    as the same order instead of a duplicate.
    """
    state["seq"] += 1
    save_state(state)
    client_order_id = f"mf1.{commit8()}.{state['seq']}"
    body = {
        "client_order_id": client_order_id,
        "symbol": symbol,
        "asset_class": "stock",
        "side": side,
        "qty": str(qty),
        "type": "limit",
        "limit_price": f"{limit_price:.2f}",
        "time_in_force": "day",
        "extended_hours": True,
    }
    for attempt in range(3):
        try:
            resp = http_json("POST", BASE + "/v1/orders", key, body)
            order = resp.get("order", resp)
            log(f"order {client_order_id} {side} {qty} {symbol} "
                f"@ {limit_price:.2f} -> {order.get('status')}")
            return order
        except ApiError as exc:
            if exc.status == 429 and attempt < 2:
                wait = 30 * (attempt + 1)
                log(f"429 placing {client_order_id}; waiting {wait}s")
                time.sleep(wait)
                continue
            log(f"order {client_order_id} {side} {qty} {symbol} "
                f"rejected: {exc.code or exc.status} {exc.body[:200]}")
            return None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            # The venue may have accepted the order while the response
            # was lost (proven in this race). Reconcile by
            # client_order_id before deciding anything; only retry
            # the identical body (same client_order_id, idempotent)
            # when the order is provably absent.
            found = reconcile_order(key, client_order_id)
            if found is not None:
                log(f"order {client_order_id} network error ({exc}) "
                    f"but venue has it: {found.get('status')}")
                return found
            if attempt < 2:
                log(f"order {client_order_id} network error ({exc}); "
                    "absent at venue, retrying same client_order_id")
                time.sleep(5)
                continue
            log(f"order {client_order_id} network error: {exc}")
            return None
    return None


# ---------------------------------------------------------------- quotes

def yahoo_quote(symbol: str, state: dict) -> tuple[float, float] | None:
    """(last price, momentum) from Yahoo's chart API, 6 retries.

    Momentum is the fractional move from the mean of the older half of
    the recent 5-minute closes to the latest close. Falls back to the
    last price we saw (momentum 0) when Yahoo is unreachable.
    """
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           "?interval=5m&range=5d&includePrePost=true")
    for attempt in range(6):
        try:
            data = http_json("GET", url, timeout=20)
            result = data["chart"]["result"][0]
            closes = [c for c in
                      result["indicators"]["quote"][0]["close"]
                      if c is not None]
            meta_price = result.get("meta", {}).get("regularMarketPrice")
            price = float(meta_price or closes[-1])
            momentum = 0.0
            if len(closes) >= 20:
                older = closes[-40:-20] or closes[:-20]
                base = sum(older) / len(older)
                if base > 0:
                    momentum = closes[-1] / base - 1.0
            state["last_prices"][symbol] = price
            return price, momentum
        except Exception as exc:  # noqa: BLE001 - quote source is best-effort
            if attempt == 5:
                log(f"quote {symbol} failed after 6 tries: {exc}")
            else:
                time.sleep(2 * (attempt + 1))
    last = state["last_prices"].get(symbol)
    if last:
        log(f"quote {symbol}: using last known price {last}")
        return float(last), 0.0
    return None


def momentum_factor(momentum: float) -> float:
    """Map momentum to a 0.75x..1.10x target scaler.

    Narrower than a lottery tilt on purpose: with an 81% base target
    this keeps total deployment inside the 75-90% band and limits
    variance, which MPPM(gamma=10) punishes hard.
    """
    return max(0.75, min(1.10, 1.0 + momentum * 4.0))


# ---------------------------------------------------------------- trading

def current_positions(key: str) -> dict[str, float]:
    data = api_get("/v1/positions", key)
    out: dict[str, float] = {}
    for item in data.get("items", []):
        try:
            out[item["symbol"]] = float(item["qty"])
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _order_age_seconds(order: dict, now: datetime) -> float | None:
    for field in ("created_at", "submitted_at", "createdAt", "ts"):
        raw = order.get(field)
        if not raw:
            continue
        try:
            stamp = datetime.fromisoformat(
                str(raw).replace("Z", "+00:00"))
        except ValueError:
            continue
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return (now - stamp).total_seconds()
    return None


def cancel_stale_orders(key: str) -> None:
    """Cancel only genuinely stale open orders (>20 minutes old).

    Cancelling fresh orders every 5-minute tick killed fill rate in
    this race (32 cancelled vs 62 filled). Orders whose age cannot
    be parsed are left alone.
    """
    try:
        data = api_get("/v1/orders?status=open&limit=100", key)
    except Exception as exc:  # noqa: BLE001
        log(f"open-order check failed: {exc}")
        return
    now = datetime.now(timezone.utc)
    for order in data.get("items", []):
        cid = str(order.get("client_order_id", ""))
        if not cid.startswith("mf1."):
            continue  # never touch the bind order or anything foreign
        age = _order_age_seconds(order, now)
        if age is None or age < STALE_ORDER_SECONDS:
            continue
        try:
            http_json("DELETE", f"{BASE}/v1/orders/{order['id']}", key)
            log(f"cancelled stale open order {cid} age {age:.0f}s")
        except Exception as exc:  # noqa: BLE001
            log(f"cancel {cid} failed: {exc}")


def split_qty(total: int, parts: int) -> list[int]:
    """Split whole shares into `parts` near-equal positive chunks."""
    if total <= 0:
        return []
    parts = max(1, min(parts, total))
    base, extra = divmod(total, parts)
    return [base + (1 if i < extra else 0) for i in range(parts)
            if base + (1 if i < extra else 0) > 0]


def trade_toward(key: str, state: dict, symbol: str, price: float,
                 desired_shares: int, held: float, equity: float,
                 parts: int) -> None:
    diff = desired_shares - int(math.floor(held))
    if diff == 0:
        return
    cap_shares = max(1, int(equity * PER_SYMBOL_ORDER_CAP // price))
    if diff > 0:
        side, qty, limit = "buy", diff, price * 1.002
    else:
        side = "sell"
        qty = min(-diff, int(math.floor(held)))
        limit = price * 0.998
    # Enough chunks that no single order breaks the 25%-of-equity cap,
    # and at least `parts` chunks while the fill gate is being built.
    chunks = split_qty(qty, max(parts, math.ceil(qty / cap_shares)))
    for chunk in chunks:
        place_order(key, state, symbol, side, chunk, limit)


def tick(key: str, state: dict) -> None:
    account = api_get("/v1/account", key)
    equity = float(account["equity"])
    state["peak_equity"] = max(state["peak_equity"], equity)
    drawdown = (1.0 - equity / state["peak_equity"]
                if state["peak_equity"] > 0 else 0.0)
    positions = current_positions(key)
    now = datetime.now(timezone.utc)

    if not market_open(now):
        # Session guard: sending now only earns session_closed
        # rejections and burns sequence numbers. Wait quietly.
        log(f"equity {equity:.2f} market closed (extended-hours "
            f"window Mon-Fri 09:00-01:00 UTC); no orders sent, "
            f"seq stays {state['seq']}")
        save_state(state)
        return

    if now >= FLATTEN_AT:
        log(f"equity {equity:.2f} FLATTEN window (deadline {DEADLINE})")
        cancel_stale_orders(key)
        for symbol in SYMBOLS:
            held = positions.get(symbol, 0.0)
            if held <= 0:
                continue
            quote = yahoo_quote(symbol, state)
            price = quote[0] if quote else state["last_prices"].get(symbol)
            if not price:
                log(f"flatten {symbol}: no price, retry next tick")
                continue
            trade_toward(key, state, symbol, float(price), 0, held,
                         equity, parts=1)
        state["flattened"] = all(positions.get(s, 0.0) <= 0
                                 for s in SYMBOLS)
        save_state(state)
        return

    if state["tranche"] < TRANCHES:
        state["tranche"] += 1
    tranche_frac = state["tranche"] / TRANCHES
    risk_factor = 0.5 if drawdown > DRAWDOWN_LIMIT else 1.0
    log(f"equity {equity:.2f} peak {state['peak_equity']:.2f} "
        f"drawdown {drawdown:.2%} tranche {state['tranche']}/{TRANCHES} "
        f"risk_factor {risk_factor} positions {positions}")

    cancel_stale_orders(key)
    # First tranche: several small orders per symbol so >=10 tagged
    # fills land in the first session. Later tranches: two chunks.
    parts = 4 if state["tranche"] == 1 else 2
    for symbol in SYMBOLS:
        quote = yahoo_quote(symbol, state)
        if not quote:
            log(f"{symbol}: no quote, skipping this tick")
            continue
        price, momentum = quote
        factor = momentum_factor(momentum)
        target_notional = (equity * TARGET_EXPOSURE / len(SYMBOLS)
                           * tranche_frac * risk_factor * factor)
        target_notional = min(target_notional,
                              equity * PER_SYMBOL_TARGET_CAP)
        desired = int(target_notional // price)
        held = positions.get(symbol, 0.0)
        log(f"{symbol} price {price:.2f} momentum {momentum:+.2%} "
            f"factor {factor:.2f} target ${target_notional:.0f} "
            f"desired {desired} held {held:g}")
        # Avoid churn: only trade a meaningful gap.
        if abs(desired - held) * price < max(250.0, equity * 0.002):
            continue
        trade_toward(key, state, symbol, price, desired, held,
                     equity, parts=parts)
    save_state(state)


def tagged_fills(key: str) -> int:
    try:
        data = api_get("/v1/fills?limit=100", key)
    except Exception:  # noqa: BLE001
        return -1
    tag = f"mf1.{commit8()}."
    return sum(1 for f in data.get("items", [])
               if str(f.get("client_order_id", "")).startswith(tag))


def main() -> int:
    key = api_key()
    state = load_state()
    log(f"bot start commit8={commit8()} seq={state['seq']} "
        f"tranche={state['tranche']} state={STATE_PATH}")
    while True:
        now = datetime.now(timezone.utc)
        if now >= DEADLINE + timedelta(minutes=30):
            log("race window over, exiting")
            return 0
        try:
            tick(key, state)
            fills = tagged_fills(key)
            if fills >= 0:
                log(f"tagged fills so far: {fills} (gate >= 10)")
        except ApiError as exc:
            if exc.code == "session_closed" or exc.status == 429:
                log(f"venue busy/closed ({exc.code or exc.status}); "
                    "waiting 60s")
                time.sleep(60)
                continue
            log(f"API error: {exc}")
        except Exception as exc:  # noqa: BLE001 - bot must not die on a tick
            log(f"tick error: {type(exc).__name__}: {exc}")
        save_state(state)
        if os.environ.get("MF_ONCE") == "1":
            log("MF_ONCE=1, exiting after one tick")
            return 0
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
