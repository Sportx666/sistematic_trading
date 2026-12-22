# Backtest engine

Milestone M4. The engine lives in `systrade.backtest`. It does not place orders.
`LIVE_TRADING_ALLOWED` stays `False`.

## Timing

A signal uses data through the **close of session t**. The number stored on
row t is that decision. The engine queues a market order and fills it at the
**raw open of session t+1** (lag configurable, never zero). Same-bar fills
are rejected.

If the next stored bar is not the next NYSE session, there is no fill. The
order is not moved to a later open.

On each session the engine:

1. Applies splits and cash dividends with that ex-date to shares held at the
   previous close.
2. Fills due sells, then due buys, at the raw open.
3. Marks the book at the raw close.
4. Reads targets at the close and queues the next orders.

## Prices

| Use | Series |
|---|---|
| Signals, ATR, SMA, stop distance | Adjusted high, low, close |
| Fills and mark-to-market | Raw open and raw close |
| Splits | Share count times the split ratio on the ex-date |
| Dividends | Cash = shares held before the split, times cash per share in previous-close units, credited on the ex-date |

Do not fill at adjusted prices.

## Stop distance on raw fills

SPEC-001 measures `k * ATR` in adjusted points. That distance is not a raw
quote. Sizing uses the return

`stop_fraction = k * ATR(t) / close_adj(t)`

then

`risk per share (USD) = expected_raw_fill * stop_fraction`

`expected_raw_fill` is the raw open on t+1 plus entry slippage. A 5% adjusted
stop is treated as 5% of the raw fill. The share count is
`floor(USD risk budget / risk per share)`, then capped.

## Account and FX

Starting cash is €2,000. Instruments are USD. The account is EUR.

- FX is **dollars per one euro**, the rate known at the close of the signal
  session (last print on or before that close). Parity is not assumed. A
  missing rate skips the order.
- EUR risk budget = 1% of current equity. USD risk budget = that amount times
  the signal-close rate.
- A buy converts the EUR cash needed at that same signal-close rate. A sell
  converts proceeds at the exit-signal close rate. Mark-to-market uses the
  rate known at that session's close.
- Cash and positions are reported in EUR. USD notionals are stored on each
  fill.

This FX path is an implementation choice for M4. SPEC-001 requires the
signal-close rate for sizing and does not wire a source. The runner reads
`data/cache/fx/EURUSD.csv` (`session,usd_per_eur`). That file is gitignored.

## Costs

SPEC-001 section 8 defaults, labelled as the spec's assumptions, not a live
broker quote:

| Component | Default | Source |
|---|---|---|
| Commission | max(€1, 5 bp of EUR notional) per fill | SPEC-001 §8 |
| Fixed ticket fee | €0 | Assumption: the spec has no separate fixed fee |
| Half-spread | 1 bp of EUR notional per fill, cash | SPEC-001 §8 |
| Slippage | 5 bp against the trader, in the fill price | SPEC-001 §5 and §8 |
| FX conversion | 0 | Assumption: SPEC-001 does not set a conversion fee |

Notional is converted at the signal-close FX rate. A cost multiplier of 1.5
or 2 scales every component, including the €1 minimum. That is a stress, not
a parameter search.

The €1 minimum matters on this account. A €400 ticket pays 5 bp = €0.20, so
the minimum binds and a round trip pays €2 of commission (0.50% of notional)
before spread and slippage.

## Sizing

Whole shares, long only, no leverage, no shorting. SPEC-001 also applies a
25% name cap, a 4-name cap, and a skip when estimated round-trip commission
exceeds half the EUR risk budget. Entries that size to zero shares, or that
cash cannot fund, are counted and skipped.

Buy-and-hold SPY uses the same cash, FX, costs, whole shares and lag. It is
signalled long from the first close, fills at the next open, and is marked
at the last close without a closing sale.

## What this is not

An in-sample equity curve is not evidence of a live edge. The starting
universe is a survivor list. SPEC-001 validation (2017–2019) and the locked
hold-out (2020–2025) are reserved for M5 and are not run by the default
command.
