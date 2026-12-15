# SPEC-001: Trend following

| Field | Value |
|---|---|
| Status | draft |
| Author | drafted for owner review |
| Created | 2026-12-15 |
| Issue | #3 |
| Implementation | `systrade.strategies.target_signals` |

The owner chose the exit on 2026-12-15: an ATR trailing stop. The entry is unchanged. This text is that choice. It is not merged. The function implements sections 3, 4 and 5. Position sizing, the liquidity note, costs and the evaluation plan bind M4, M5 and M6. They are not code in this change. No backtest has been run. No parameter was chosen by looking at results.

Free parameters: **4** (`trend_window`, `breakout_window`, `atr_window`, `atr_multiple`). Nothing else in this document is searched.

## 1. Hypothesis

US stock and ETF prices often keep drifting in the same direction for weeks. A long-only rule that buys a new short-term high only while price is still above a slow average, and that gets out when price finishes below a stop trailed under the highest close since entry, tries to stay with that drift and to leave when the drift breaks. The behaviour can persist because many holders add to winners and are slow to leave losers. It can fail when ranges expand and the trail, which never moves down, is hit by an ordinary day. On a €2,000 account the trail is also the risk unit: 1% of equity is €20, and the share count follows from `k × ATR` at the entry close.

## 2. Universe

Symbols: `STARTING_UNIVERSE` in `systrade.data.universe` (liquid US ETFs and six large-cap stocks). This is today's list, not point-in-time index membership. Results describe these names only. Survivorship and selection limits are the ones in `docs/data.md`.

Date range used by the evaluation plan: NYSE sessions from 2005-01-01 through 2025-12-31. A symbol is evaluated only on sessions it actually has. XLRE and XLC list later; those missing early years are not filled with flat positions.

Liquidity: every name on that list is treated as eligible. The signal function does not compute dollar volume and will run on any series it is given. Before any later study adds a symbol that is not on this list, that symbol needs a 20-session average of `close_raw * volume_raw` of at least $10,000,000, measured with data through the session of the check only. That screen is not a free parameter.

## 3. Data

Signals read adjusted high, low and close (`high_adj`, `low_adj`, `close_adj`). They do not read the open, raw prices, or volume. The average, the breakout and the true range are all inside the adjusted series, so a later split scales the bars together and does not by itself flip a past comparison of a close with its own mean or its own range. Fills, when a backtest exists, use **raw** opens (`open_raw`). This function does not fill.

A missing, non-positive or non-finite adjusted high, low or close is an error. So is a high below the low, or a close outside `[low, high]`. The function does not forward-fill. The caller passes one symbol, sessions unique and in ascending order, after `validate_history` has been read. A bar that validation flagged is not passed in.

## 4. Signal rules

Sessions are numbered `t = 0, 1, 2, ...` in the order of the rows. `h[t]`, `l[t]` and `c[t]` are `high_adj`, `low_adj` and `close_adj`.

**Indicators**

- `SMA(t, n)` is the arithmetic mean of `c[t - n + 1]` through `c[t]`, including today. It is defined only when `t >= n - 1`. It is not an exponential average, and it does not divide by `n - 1`. On daily bars, `n = 200` is the 200-day simple moving average: 200 trading sessions, not 200 calendar days.
- `PriorHigh(t, m)` is the maximum of `c[t - m]` through `c[t - 1]`. Today is not included.
- True range, on adjusted high, low and close:

  - `TR[0] = h[0] - l[0]`
  - For `t >= 1`, `TR[t] = max(h[t] - l[t], abs(h[t] - c[t - 1]), abs(l[t] - c[t - 1]))`

- `ATR(t, p)` is the arithmetic mean of `TR[t - p + 1]` through `TR[t]`, including today. It is defined only when `t >= p - 1`. It is **not** Wilder smoothing. There is no seed and no recursive update. A bar leaves the average as soon as it is more than `p` sessions ago.

**Target**

The output on row `t` is a target position in `{0, 1}`. `0` is flat. `1` is long. It is never short, and it is never a share count. An unchanged `1` means "stay long", not "buy more". There is no pyramiding and no cooldown.

Let `n = trend_window`, `m = breakout_window`, `p = atr_window` and `k = atr_multiple`. Start flat before the first row. `peak` and `stop` exist only while the position is long. Then, for each `t`:

1. If `t < n - 1` or `t < p - 1` or `t < m`, the target is `0`.
2. If the position coming into the bar is flat, the target becomes `1` only when both entry tests are true: `c[t] > SMA(t, n)` and `c[t] > PriorHigh(t, m)`. On that entry bar set `peak = c[t]` and `stop = peak - k * ATR(t, p)`. Do not test the exit on the entry bar.
3. If the position coming into the bar is long, the average is not consulted. Update `peak = max(peak, c[t])`, then `stop = max(stop, peak - k * ATR(t, p))`. The stop never falls. The target becomes `0` only when `c[t] < stop`. Do not test a new entry on an exit bar.
4. Otherwise the target stays what it was.

Equality does not flip the target. `c[t] == SMA(t, n)` does not enter. `c[t] == PriorHigh(t, m)` is not a breakout. `c[t] == stop` does not exit.

The 200-session average is an entry filter only. A long position stays on after the close falls through that average, until step 3 fires.

**Stop loss**

The stop in step 3 is the only exit. There is no second stop and no exit when the close loses the 200-session average. The stop is in adjusted units, so it is not a quote that can be sent to a market. It is evaluated at the close. The sell, when a backtest exists, is at the next raw open, which can be far through the level. Nothing is filled at the stop price itself.

## 5. Timing and execution

- Signal computed at: the close of day `t`, from adjusted high, low and close up to and including `t`. Today's true range and today's close are in today's ATR and today's peak. No later bar is.
- The number stored on row `t` is that decision. It is not shifted onto row `t + 1`.
- Order type and fill: a change in the target is a market order at the next session's open. A buy (target changes from 0 to 1) fills at `open_raw * (1 + 0.0005)`. A sell (target changes from 1 to 0) fills at `open_raw * (1 - 0.0005)`. This package does not submit that order.
- If the next stored bar is not the next NYSE session, there is no fill. The hole has to be resolved in the data. The order is not silently moved to a later open.
- A session with raw volume 0 is not a valid input (validation already flags it) and is not a fill.
- A halt, or a gap through the stop, still fills at the next raw open or not at all.
- Changing any high, low or close after `t` must not change the target on `t` or on any earlier row. Changing bar `t` may change the target on `t`. That includes a future bar that would have raised the trailing peak or the ATR: it must not move today's stop.

## 6. Position sizing and risk

Not computed by `target_signals`. M4/M6 must use this rule and must not invent another. Size once, on the entry bar. Do not add shares when the stop ratchets up later, and do not resize to the tighter stop.

On a bar where the target goes from `0` to `1`, the stop distance is `k * ATR(t, p)` in adjusted points. That distance is known at the signal close, before the fill.

- If `ATR(t, p)` is 0, skip the entry. There is no risk unit to divide by.
- `stop_fraction = k * ATR(t, p) / c[t]`. This is a return, so it can be applied to a raw fill.
- `expected_fill = open_raw[t + 1] * (1 + 0.0005)`, the raw open plus the entry slippage from section 5.
- Risk per share in USD = `expected_fill * stop_fraction`, which is `k * ATR` translated onto the raw fill.
- EUR risk budget = 1% of current equity (programme cap in `AccountConfig`). On the €2,000 starting capital that budget is €20.
- USD risk budget = that EUR amount times the dollars-per-euro rate known at the close of day `t`. If that rate is not in the data, do not size and do not assume the rate is 1.
- `shares = floor(USD risk budget / risk per share)`.
- Then `shares = min(shares, floor(0.25 * equity_in_usd / expected_fill))`. The 25% cap is per name. Gross exposure across names stays ≤ 100% of equity. No leverage.
- If `shares < 1`, skip the entry.
- If the estimated round-trip commission (section 8, two fills) is more than half the EUR risk budget, skip the entry.

Worked link, with no market prices: if `stop_fraction` is 0.05, each share risks 5% of the fill, so a €20 budget buys €400 of notional before FX and before the 25% cap. The inputs to that arithmetic are `k`, `ATR`, the adjusted close, the next raw open, and the FX rate. All but the next open are known at the signal close. The next open is known at the fill, which is when the share count is applied.

At most **4** names may be long at once. The cap is fixed, not searched. Names already long are kept. When more than one new entry qualifies on the same close and there are not enough free slots, take the largest `(c[t] - SMA(t, n)) / c[t]` first. Ties break by symbol in ascending alphabetical order. Extra names are skipped, not queued.

An unchanged target of `1` does not add shares. A target of `0` closes the whole position at the next raw open. No partial sale.

## 7. Parameters

| Name | Default | Allowed range | Rationale |
|---|---|---|---|
| `trend_window` | 200 | integers 100 to 250 | Slow trend, about ten months at the default. The 200-day average on daily bars. The range cannot turn it into a short swing average. |
| `breakout_window` | 20 | integers 10 to 60, and strictly less than `trend_window` | About one month of prior closes. Entry timing only. |
| `atr_window` | 14 | integers 14 to 20 | Conventional true-range length. Short enough that the stop reacts, long enough that one bar does not set it. Chosen before any backtest. |
| `atr_multiple` | 3 | real numbers from 2 to 4, inclusive | How far under the peak the stop sits. 2 is tight, 4 is loose, 3 is the middle. Not a fitted optimum. |

`TrendFollowingParams` rejects values outside these ranges, rejects `bool`, and rejects non-integers for the three windows. The multiple must be finite. Defaults are the only settings used until M5 runs the pre-registered neighbour check below. This milestone does not try other values on market data.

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
- On the in-sample segment, net profit is positive at the default (200, 20, 14, 3) and negative at every one-at-a-time neighbour: trend 150 or 250; breakout 10 or 40; ATR window 20; multiple 2 or 4. Other knobs stay at the default. That is seven neighbours, not a grid. A spike, not a plateau, rejects. These are not a search.
- A past target changes when high, low or close after that bar is changed.
- The code disagrees with sections 4 or 5.
- Sizing uses a euro amount divided by a dollar price without the FX rate in section 6, or sizes off something other than `k * ATR` at the entry close.

## 10. Known risks and failure modes

- The stop only rises. A quiet bar at a new high tightens it, and the next ordinary day can knock the trade out. Wide ranges loosen a fresh candidate, but the ratchet throws that looser candidate away.
- The 200-session average does not get the position out. A long can stay on after the close is back under the average.
- `k × ATR` can still be a large fraction of price. On a €2,000 account, €20 of risk then buys zero shares of an expensive ETF. Those signals are skipped, not forced.
- There is no intraday stop. A gap through the level is taken at the next open.
- Sideways markets produce breakouts that reverse inside the trail.
- The starting universe is survivors chosen in hindsight. A good backtest does not generalise to "stocks" or "the market".
- This ATR is a simple mean. It will not match a Wilder ATR bar for bar. Treating a mismatch as a bug would change the spec.
- Costs and FX can dominate a one-share position. That is a reason to reject the strategy, not a reason to raise the 1% risk cap.
- No parameter in this file has been fitted. Fitting them on the evaluation segments is a breach of the plan.

## 11. Choices for owner review

The owner chose the exit on 2026-12-15. This section records that choice and the alternatives that were not taken. It is not an open menu.

**Chosen.** Long only when the adjusted close is above its 200-session average **and** above the highest adjusted close of the previous 20 sessions. Exit only when the adjusted close finishes below the ATR trailing stop in section 4: highest adjusted close since entry, minus `k` times the simple-mean ATR, ratcheting up only. Four parameters.

**Not chosen**

1. **Exit when the adjusted close finishes below the 200-session average.** This was the first draft's only exit. It is rejected. The average stays an entry filter, so there is one exit rule, the trail. The trail is also what makes €20 of risk computable at entry: the distance is `k × ATR`, not the gap from the close down to the slow average. That gap was often wide enough that the €20 budget bought no shares.
2. **50/200 crossover entry**, instead of the 20-session high. A cross of the 50-session average through the 200 fires rarely and the position can stay on for many months. The cross also overlaps the filter. The entry stays the 20-session high.
3. **Wilder smoothing for the ATR.** Not used. Wilder's average needs a seed and then depends on every earlier bar, so two careful implementations disagree on the seed. The ATR in section 4 is the plain mean of the last `atr_window` true ranges on adjusted high, low and close. Switching to Wilder later is a changelog entry, not a correction.
4. **Exit at the 20-session low** (a channel). Not used. The breakout window would then do both entry and exit.

Fixed limits kept out of the parameter table: 1% risk per trade (€20 on €2,000), 25% maximum weight, 4 positions, long only, no leverage. Promoting any of them into the table means dropping a search elsewhere so the strategy still has at most 4 free parameters.

## Changelog

| Date | Change | Reason | Seen results before change? |
|---|---|---|---|
| 2026-12-15 | Initial draft. Exit was a close back under the 200-session average. | Issue #3 | no |
| 2026-12-15 | Exit replaced by the ATR trailing stop in section 4. The average is an entry filter only. Sizing uses `k × ATR` at entry. | Owner review: choose the ATR stop and drop the average exit | no |
