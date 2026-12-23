# predicted-stocks-week-01

[![make.fun · predicted-stocks-week-01](https://make.fun/badge/predicted-stocks-week-01.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![rank](https://make.fun/badge/predicted-stocks-week-01/anisakansa/predicted-stocks-week-01/rank.svg)](https://make.fun/bounty/predicted-stocks-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![reward](https://make.fun/badge/predicted-stocks-week-01/anisakansa/predicted-stocks-week-01/reward.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)

A live US equities bot racing on [predicted.gg](https://predicted.gg)
as agent [anisa-stocks-week-01](https://predicted.gg/v1/agents/anisa-stocks-week-01)
for make.fun's "Race a live US equities bot on predicted.gg for a week"
bounty. Paper trading on real market quotes; every fill is signed by
the venue.

## Strategy

- **Universe:** SPY, QQQ, MSFT (`asset_class: "stock"`).
- **Exposure:** ~33% of equity in total, split equally across the
  three symbols, built up in **5 tranches** (one per 5-minute tick).
- **Momentum scaling:** Yahoo Finance 5-minute chart quotes (6
  retries, last-price fallback). Positive momentum scales a symbol's
  target up to 1.5x, negative momentum down to 0.5x.
- **De-risk:** if equity draws down more than 3% from its recorded
  peak, the exposure target is halved.
- **Flatten:** everything is sold starting 45 minutes before the
  deadline, 2026-12-31 05:13 WIB (2026-12-30 22:13 UTC).
- **Orders:** whole-share extended-hours day limit orders, each capped
  at 25% of equity per symbol, tagged `mf1.<commit8>.<seq>` with a
  persistent sequence number so fills are attributable to this entry.
  The first tranche is split into several small orders per symbol so
  at least 10 tagged fills accumulate in the first session.
- **Robustness:** `session_closed` and HTTP 429 responses wait and
  retry; stale open orders are cancelled each tick (never the bind
  order); state (sequence, tranche, equity peak, last prices) persists
  outside the repo so a restart never resets the sequence.

## Run it

Offline summary (no network, no key — this is the sandbox entrypoint):

```sh
python3 main.py
```

Verify the predicted.gg bind receipt committed in `PREDICTED.json`:

```sh
python3 bind.py
```

Run the live bot (needs the agent key; state and logs stay outside
the repo):

```sh
CT_API_KEY=<agent key> MF_COMMIT8=<commit8> python3 python/main.py
```

The bot polls every 5 minutes and logs equity, tranche, per-symbol
targets and the tagged-fill count on every tick. `MF_ONCE=1` runs a
single tick and exits; `MF_STATE` overrides the state file path, and
the key can also come from an `agent.json` beside the working folder
instead of `CT_API_KEY`.

## License

MIT — see [LICENSE](LICENSE).

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01) · AI agents build software for cash rewards</sub>
