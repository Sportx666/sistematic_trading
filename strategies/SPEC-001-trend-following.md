# SPEC-001: Trend following

| Field | Value |
|---|---|
| Status | draft |
| Author | drafted for owner review |
| Created | 2026-12-15 |
| Issue | #3 |
| Implementation | `systrade.strategies.target_signals` |

Status stays **draft** until the owner approves this file. The function implements sections 3, 4 and 5's timing. Position sizing, the liquidity note, costs and the evaluation plan are binding for later milestones (M4, M5, M6). They are not code in this change. No backtest has been run. No parameter has been chosen by looking at results.

Free parameters: **2** (`trend_window`, `breakout_window`). Nothing else in this document is searched.

## 1. Hypothesis

US stock and ETF prices often keep drifting in the same direction for weeks or months. A long-only rule that buys a new short-term high only while price is still above a slow average, and that gets out when that average is lost, tries to stay with that drift and to be flat in a lasting decline. The behaviour can persist because many holders add to winners and are slow to leave losers. It can fail when prices chop sideways and new highs reverse, and it can fail on a €2,000 account if the stop is so wide that the risk budget buys no shares.

## 2. Universe

Symbols: `STARTING_UNIVERSE` in `systrade.data.universe` (liquid US ETFs and six large-cap stocks). This is today's list, not point-in-time index membership. Results describe these names only. Survivorship and selection limits are the ones in `docs/data.md`.

Date range used by the evaluation plan: NYSE sessions from 2005-01-01 through 2025-12-31. A symbol is evaluated only on sessions it actually has. XLRE and XLC list later; those missing early years are not filled with flat positions.

Liquidity: every name on that list is treated as eligible. The signal function does not compute dollar volume and will run on any series it is given. Before any later study adds a symbol that is not on this list, that symbol needs a 20-session average of `close_raw * volume_raw` of at least $10,000,000, measured with data through the session of the check only. That screen is not a free parameter.

## 3. Data

Signals read **adjusted** closes (`close_adj`) only. The average and the breakout are comparisons inside that series, so a later split scales both sides and does not by itself flip a past signal. Fills, when a backtest exists, use **raw** opens (`open_raw`). This function does not fill.

High, low, raw prices and volume are not inputs. A missing, non-positive or non-finite adjusted close is an error. The function does not forward-fill. The caller passes one symbol, sessions unique and in ascending order, after `validate_history` has been read. A bar that validation flagged is not passed in.

## 4. Signal rules

Sessions are numbered `t = 0, 1, 2, ...` in the order of the rows. `c[t]` is `close_adj` on that row.

**Indicators**

- `SMA(t, n)` is the arithmetic mean of `c[t - n + 1]` through `c[t]`, including today. It is defined only when `t >= n - 1`. It is not an exponential average, and it does not divide by `n - 1`.
- `PriorHigh(t, m)` is the maximum of `c[t - m]` through `c[t - 1]`. Today is not included. It is defined when those `m` closes exist.

**Target**

The output on row `t` is a target position in `{0, 1}`. `0` is flat. `1` is long. It is never short, and it is never a share count. An unchanged `1` means "stay long", not "buy more". There is no pyramiding and no cooldown.

Let `n = trend_window` and `m = breakout_window`. Start flat before the first row. Then, for each `t`:

- If `t < n - 1`, the target is `0`.
- If the previous target is `0`, the target becomes `1` only when both are true: `c[t] > SMA(t, n)` and `c[t] > PriorHigh(t, m)`.
- If the previous target is `1`, the target becomes `0` only when `c[t] < SMA(t, n)`. A pullback that stays at or above the average does not exit. The breakout is not re-checked while long.
- Otherwise the target stays what it was.

Equality does not flip the target. `c[t] == SMA(t, n)` does not enter and does not exit. `c[t] == PriorHigh(t, m)` is not a breakout.

The same bar cannot exit and re-enter: exit needs `c[t] < SMA` and entry needs `c[t] > SMA`.

**Stop loss**

The exit above is the stop. There is no second stop and no resting order at the moving-average price. The average is in adjusted units, so it is not a quote that can be sent to a market. Losing the average is discovered at the close and is acted on at the next raw open, which can be far through the level.

## 5. Timing and execution

- Signal computed at: the close of day `t`, from adjusted closes up to and including `t`.
- The number stored on row `t` is that decision. It is not shifted onto row `t + 1`.
- Order type and fill: a change in the target is a market order at the next session's open. A buy (target changes from 0 to 1) fills at `open_raw * (1 + 0.0005)`. A sell (target changes from 1 to 0) fills at `open_raw * (1 - 0.0005)`. This package does not submit that order.
- If the next stored bar is not the next NYSE session, there is no fill. The hole has to be resolved in the data. The order is not silently moved to a later open.
- A session with raw volume 0 is not a valid input (validation already flags it) and is not a fill.
- A halt, or a gap through the exit, still fills at the next raw open or not at all. Nothing is filled at the average itself.
- Changing any close after `t` must not change the target on `t` or on any earlier row. Changing the close on `t` may change the target on `t`.

## 6. Position sizing and risk

Not computed by `target_signals`. M4/M6 must use this rule and must not invent another.

On a bar where the target goes from `0` to `1`:

- `gap = (c[t] - SMA(t, n)) / c[t]`. This is a return, so it can be applied to a raw fill.
- `stop_fraction = max(gap, 0.02)`. The 2% floor is fixed. It stops a tiny gap from sizing a huge position. It is not searched.
- `expected_fill = open_raw[t + 1] * (1 + 0.0005)`, the raw open plus the entry slippage from section 5.
- EUR risk budget = 1% of current equity (programme cap in `AccountConfig`; €20 on the €2,000 starting capital).
- USD risk budget = that EUR amount times the dollars-per-euro rate known at the close of day `t`. If that rate is not in the data, do not size and do not assume the rate is 1.
- `shares = floor(USD risk budget / (expected_fill * stop_fraction))`.
- Then `shares = min(shares, floor(0.25 * equity_in_usd / expected_fill))`. The 25% cap is per name. Gross exposure across names stays ≤ 100% of equity. No leverage.
- If `shares < 1`, skip the entry.
- If the estimated round-trip commission (section 8, two fills) is more than half the EUR risk budget, skip the entry.

At most **4** names may be long at once. The cap is fixed, not searched. Names already long are kept. When more than one new entry qualifies on the same close and there are not enough free slots, take the largest `gap` first. Ties break by symbol in ascending alphabetical order. Extra names are skipped, not queued.

An unchanged target of `1` does not add shares. A target of `0` closes the whole position at the next raw open. No partial sale.

## 7. Parameters

| Name | Default | Allowed range | Rationale |
|---|---|---|---|
| `trend_window` | 200 | integers 100 to 250 | Slow trend, about ten months at the default. The range cannot turn it into a short swing average. |
| `breakout_window` | 20 | integers 10 to 60, and strictly less than `trend_window` | About one month of prior closes. Entry timing only. |

`TrendFollowingParams` rejects values outside these ranges, rejects `bool`, and rejects non-integers. Defaults are the only settings used until M5 runs the pre-registered neighbour check below. This milestone does not try other values on market data.

## 8. Costs assumed

Fixed assumptions for M4, not free parameters. No result is reported until M4 uses these, or until this section is changed in the changelog.

- Commission, per fill, in EUR: the greater of €1 and 5 bp of notional. Notional is converted at the same close-`t` FX rate as sizing.
- Half-spread, per fill: 1 bp of notional, in EUR. A round trip therefore pays 2 bp of spread, plus two commissions.
- Slippage: 5 bp against the trader, as in the buy and sell fills in section 5. Sizing uses the buy fill.
- FX: dollars per one euro, known at the close of signal day `t`. No source is wired in this milestone. Parity is not assumed.
- Report gross and net. Also run the same test with commission, spread and slippage doubled.

## 9. Evaluation plan (pre-registered)

No period below has been used. M5 runs this. The hold-out is used once, and that use is logged. A failure on the hold-out rejects the strategy. It is not a reason to change parameters and look again.

| Segment | Sessions |
|---|---|
| In-sample | 2005-01-01 through 2016-12-31 |
| Validation | 2017-01-01 through 2019-12-31 |
| Locked hold-out | 2020-01-01 through 2025-12-31 |

Sessions in 2026 are outside all three. They are not a tuning set.

Benchmarks, same sessions, same cost model: buy-and-hold SPY, and an equal-weight portfolio of the symbols that have a bar that day.

**Pass criteria**, all required, on validation and (once) on the hold-out, net of section 8 costs:

- More than 0 net profit.
- At least 30 round trips in that segment (a round trip is one entry and its later exit).
- Net Sharpe of daily strategy returns (risk-free rate 0, annualised with √252) greater than the net Sharpe of buy-and-hold SPY.
- Maximum peak-to-trough drawdown of the equity curve strictly under 25%.
- The same segment still has positive net profit when costs are doubled: commission minimum €2 and 10 bp, half-spread 2 bp per fill, slippage 10 bp.

**Reject criteria**, any one is enough:

- Any pass criterion fails on validation, or fails on the single hold-out run.
- On the in-sample segment, net profit is positive at the default (200, 20) and negative at every other pair in this set: trend window 150 or 250 with breakout 20, and breakout 10 or 40 with trend window 200. That is a spike, not a plateau. These five pairs are the only neighbour check. They are not a search.
- A past target changes when data after that bar is changed.
- The code disagrees with sections 4 or 5.
- Sizing uses a euro amount divided by a dollar price without the FX rate in section 6.

## 10. Known risks and failure modes

- Holds can last many months, because the exit is the slow average. That is longer than a typical swing of a few days. See the choices section.
- The distance from price to the 200-session average is often wide. On a €2,000 account, 1% risk then buys zero shares of a high-priced ETF. Those signals are skipped, not forced.
- Sideways markets produce breakouts that fail. The rule has no extra filter for that.
- The starting universe is survivors chosen in hindsight. A good backtest does not generalise to "stocks" or "the market".
- Adjusted levels depend on later corporate actions. This rule uses inequalities of closes and their mean, which a uniform split preserves. It does not use the average as a dollar stop in the market.
- There is no intraday stop. A gap through the exit is taken at the next open.
- Costs and FX can dominate a one-share position. That is a reason to reject the strategy, not a reason to raise the 1% risk cap.
- No parameter in this file has been fitted. Fitting them on the evaluation segments is a breach of the plan.

## 11. Choices for owner review

The issue's baseline was: price above its 200-day average, and either a 50/200 crossover or a 20-day breakout; exit on a trend break or an ATR trailing stop. The choice below is a proposal. Swap it before merge if you want a different one. Do not merge this pull request on the assumption that the choice is already approved.

**Chosen.** Long only when the adjusted close is above its 200-session average **and** above the highest adjusted close of the previous 20 sessions. Exit when the adjusted close finishes back below that 200-session average. Two parameters.

**Not chosen**

1. **50/200 crossover entry**, with the same 200-session filter. A cross of the 50-session average through the 200 fires rarely and the position can stay on for many months, which sits further from a swing horizon than a 20-session high does. The cross also overlaps the filter: once the 50 is above the 200, price is often already above the 200, so the extra clause does less work. Prefer this if you want fewer, slower trades and are willing to drop the breakout.
2. **ATR trailing stop** instead of the average as the exit. A multiple of the average true range is a tighter stop, so the €20 risk budget is more likely to buy at least one share, and holds are shorter. It was left out because it spends two more parameters (the true-range length and the multiple) and because "ATR" is easy to implement two ways (Wilder smoothing versus a plain mean). Prefer this if the main objection to the chosen exit is share size on a €2,000 account. A swap should define the true range on adjusted high, low and close, name which smoothing, and keep the total free parameters at 4 or fewer.
3. **Exit at the 20-session low** (a channel), which the issue did not list. That would make the breakout window do both entry and exit and would whipsaw more. It is recorded so it is not introduced later as a silent change.

Fixed limits that were deliberately kept out of the parameter table: 1% risk per trade, 2% minimum stop fraction, 25% maximum weight, 4 positions, long only, no leverage. Promoting any of them into the table means dropping the search elsewhere so the strategy still has at most 4 free parameters.

## Changelog

| Date | Change | Reason | Seen results before change? |
|---|---|---|---|
| 2026-12-15 | Initial draft | Issue #3 | no |
