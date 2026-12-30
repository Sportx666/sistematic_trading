# SPEC-002: S&P 500 absolute momentum

| Field | Value |
|---|---|
| Status | draft |
| Author | drafted for owner review |
| Created | 2026-12-30 |
| Issue | owner-approved task, 2026-12-23 (no GitHub issue number) |
| Implementation | `systrade.strategies.absolute_momentum` |

This text is written before any SPEC-002 backtest code is run and before any SPEC-002 result is computed. No parameter in this file has been chosen by looking at a SPEC-002 equity curve.

Free parameters: **2** (`lookback_months`, `invested_weight`). Nothing else in this document is searched. `invested_weight` starts at 1.0 and may be reduced only by the pre-registered drawdown rule in section 6. That reduction is an in-sample fit. It must be confirmed out of sample later. It is not a search over CAGR.

## 1. Hypothesis

US equities have spent long stretches compounding faster than cash, and long stretches compounding slower. An absolute-momentum rule holds SPY only while its own trailing 12-month total return in USD is above the trailing 12-month return of 3-month US T-bills, and otherwise holds cash. The behaviour can persist because capital is slow to leave a weakening equity market and slow to re-enter a recovering one. It can fail when a 12-month window is still positive after a peak, or still negative after a trough, so the switch is late. It can also fail in a long equity bull market, where sitting in cash for part of the sample gives up return that buy-and-hold keeps. The account is AUD, so the AUD equity curve also carries USD/AUD moves.

## 2. Universe

One instrument: SPY (SPDR S&P 500 ETF Trust). No other name is traded. SPY is still listed, so survivorship bias is not an issue for this instrument. Selection bias remains: SPY is chosen today as the liquid US large-cap ETF.

Intended evaluation window: NYSE sessions from 2005-01-01 through 2016-12-31. Validation (2017-01-01 through 2019-12-31) and the locked hold-out (2020-01-01 through 2025-12-31) are not loaded, plotted, computed or printed by this spec's run.

Yahoo `AUDUSD=X` history, requested only through 2016-12-31, starts on **2006-05-16**. It does not cover the start of 2005, and May 2006 is not a full month. The test therefore starts on the first full month that has AUDUSD data: **2006-06-01 through 2016-12-31**. Sessions from 2005-01-01 through 2006-05-31 are not part of the reported equity curve. SPY and `^IRX` bars from 2005-06-01 through 2006-05-31 may be loaded only as lookback for the first 12-month signal. No price, yield or FX print after 2016-12-31 is loaded.

Liquidity: SPY is treated as eligible on every session it has a bar. The signal function does not compute dollar volume.

## 3. Data

Provider: Yahoo Finance, through the same download path as the rest of this repository (`yfinance`, `auto_adjust=False`). Cache files stay in gitignored `data/`.

| Series | Yahoo symbol | Use |
|---|---|---|
| SPY daily bars, splits and cash distributions | `SPY` | Signals read the repository's backward-adjusted close (`close_adj`), which already embeds splits and cash dividends. Fills use the raw open. P&L applies the action table: a split changes the share count, a cash dividend is credited in USD and converted to AUD. |
| AUDUSD | `AUDUSD=X` | USD per 1 AUD, the same quote convention as a dollar-per-euro series. A USD amount converts to AUD by dividing by this rate. The rate used on a session is the last print on or before that session. Parity is not assumed. A missing rate skips the order. |
| 3-month US T-bill yield | `^IRX` | Annualised yield in percent, as Yahoo publishes it (a close of 5.25 means 5.25% per year). The print used on a session is the last `^IRX` close on or before that session. |

Signals do not read the open, raw SPY prices, or volume. A missing, non-positive or non-finite adjusted close is an error. The series is not forward-filled except for the last-print rule on FX and `^IRX`. A SPY session with raw volume 0 is not a fill.

Account currency is AUD. Starting capital is A$2,000. Whole shares are not required: Trading 212 Invest offers fractional shares, and this spec assumes that. Share counts are positive real numbers.

## 4. Signal rules

Sessions are NYSE sessions. A **month-end session** is the last NYSE session of a calendar month.

**Indicators**, computed only on a month-end session `t`, using data through the close of `t`:

- Let `t_lb` be the month-end session of the calendar month `lookback_months` earlier. With the default, that is 12 months earlier.
- `SPY_TR(t) = close_adj(t) / close_adj(t_lb) - 1`. This is the 12-month total return of SPY in USD.
- On each month-end session `m`, let `y(m)` be the `^IRX` yield in percent known at that close. The monthly T-bill return is `(1 + y(m) / 100) ** (1/12) - 1`.
- `TBILL_TR(t)` is the compound of those monthly T-bill returns over the `lookback_months` month-end sessions ending at `t`: the product of `(1 + monthly return)` over those months, minus 1.

**Target**

The output on row `t` is a target weight in `{0, invested_weight}`. `0` is cash. `invested_weight` is the fraction of AUD equity held in SPY. The number stored on a non-month-end session is the target from the most recent month-end session, or `0` if no month-end session has been seen yet.

On a month-end session `t`:

1. If `t_lb` is missing from the SPY series, or any of the `lookback_months` month-end `^IRX` prints needed for `TBILL_TR(t)` is missing, the target is `0`.
2. Otherwise the target is `invested_weight` when `SPY_TR(t) > TBILL_TR(t)`, and `0` otherwise.

Equality does not enter SPY. `SPY_TR(t) == TBILL_TR(t)` holds cash.

There is no stop, no intra-month signal, and no short.

## 5. Timing and execution

- Signal computed at: the close of a month-end session `t`, from adjusted SPY closes, `^IRX` and the calendar through `t`. No later bar is used.
- The number stored on row `t` is that decision. It is not shifted onto row `t + 1`. Non-month-end rows repeat the last month-end decision so the book does not trade between month-ends except to complete a fill already queued.
- Order type and fill: a change in the target, or a month-end rebalance back to the target weight, is a market order at the next session's open. A buy fills at `open_raw * (1 + slippage)`. A sell fills at `open_raw * (1 - slippage)`. Slippage is 5 bp at 1x costs. This package does not submit that order.
- If the next stored bar is not the next NYSE session, there is no fill. The order is not moved to a later open.
- A halt or a gap still fills at the next raw open or not at all.
- Changing any SPY close, `^IRX` print or FX rate after `t` must not change the target on `t` or on any earlier row. Changing bar `t` may change the target on `t`.

On a fill session the book is marked after the fill. If the target is `invested_weight`, the fill session rebalances so that SPY's AUD value is as close as cash, costs and the FX rate allow to `invested_weight` times AUD equity. If the target is `0`, the fill session sells the whole SPY position. Drift between month-ends is not traded.

Buy-and-hold SPY uses the same sessions, cash, FX, costs, fractional shares and lag. It is signalled long from the first close of the evaluation window, fills at the next open, stays fully invested, and is marked at the last close without a closing sale.

## 6. Position sizing and risk

When the target is invested, put a fixed fraction `w = invested_weight` of AUD equity in SPY and keep the rest in AUD cash. Gross exposure stays at or below 100% of equity. No leverage. No shorting.

Main rule, applied only on the in-sample window, at 1x costs, with cash earning 0%:

1. First run `w = 1.0`.
2. If the in-sample maximum drawdown, measured daily on AUD equity, is at or below 20%, keep `w = 1.0`.
3. If that drawdown is above 20%, set `w` to the largest multiple of 0.1 in `{0.9, 0.8, ..., 0.1}` whose in-sample daily maximum drawdown is at or below 20%.
4. If even `w = 0.1` has drawdown above 20%, record that fact. Do not invent a smaller step.

This `w` is fitted in-sample on the 20% drawdown limit. It must be confirmed out of sample later. It is not chosen to maximise CAGR, Sharpe, or the pass/fail verdict. The 1.5x and 2x cost runs, and the cash-earns-T-bill sensitivity, use the same `w` chosen at 1x. They do not retune it.

The owner's maximum-drawdown limit is 20%. The failure criterion in section 9 uses that limit at the chosen `w`.

## 7. Parameters

| Name | Default | Allowed range | Rationale |
|---|---|---|---|
| `lookback_months` | 12 | integer 12 only in this spec | Conventional absolute-momentum lookback. Not searched. |
| `invested_weight` | 1.0 | multiples of 0.1 from 0.1 to 1.0 | Fraction of equity in SPY when the signal is long. Starts at 1.0. Reduced only by the section 6 drawdown rule. |

Two free parameters. Cost multipliers 1x, 1.5x and 2x are a stress, not a parameter search. The cash-earns-T-bill run is a sensitivity, not a third parameter.

## 8. Costs assumed

Verified on 2026-12-30 against Trading 212's published Invest fees. Primary source for an Australian account: [Trading 212 AU Financial Services Guide, prepared 10 July 2026](https://www.trading212.com/legal-documentation/au/common/Financial-Services-Guide_EN.pdf). The same commission and FX figures appear on [Trading 212 Invest terms and fees](https://www.trading212.com/terms/invest) and in the [FX fee help article](https://helpcentre.trading212.com/hc/en-us/articles/360018909758-What-is-the-FX-fee-Invest-Stocks-ISA).

| Component | 1x value | Source |
|---|---|---|
| Commission | A$0 per fill | Trading 212 AU FSG: Trading Commission $0 |
| Custody | A$0 | Trading 212 AU FSG: Custody Fee $0 |
| FX conversion | 0.15% of the AUD notional converted, per side | Trading 212 AU FSG: FX Fee 0.15% when trading instruments priced in a currency other than the account currency. Help article: spot rate plus 0.15% on each such order. |
| Half-spread | 1 bp of AUD notional per fill, cash | Existing backtester default, kept by this spec |
| Slippage | 5 bp against the trader, in the fill price | Existing backtester default, kept by this spec |

The owner's understanding of zero commission plus a 0.15% currency-conversion fee per side matches these published figures. This spec models an AUD primary-currency account that converts on every SPY buy and every SPY sell. Trading 212's multi-currency feature can hold USD and avoid that fee; that path is not used here. Dividends are converted to AUD without the FX fee, matching Trading 212's statement that corporate-action payments are exempt.

US regulatory sell fees (SEC and FINRA) are listed on Trading 212's UK help pages and are not listed on the AU FSG fee table. They are not modelled. SPY's own expense ratio is already in the traded price and is not added again.

A cost multiplier of 1.5 or 2 scales every component, including the 0.15% FX fee, the half-spread and the slippage. Commission stays A$0 at every multiplier. That is a stress, not a parameter search.

Report results at 1x, 1.5x and 2x.

## 9. Evaluation plan (pre-registered)

No SPEC-002 result has been computed. The hold-out is not used. A later failure on validation or on the hold-out rejects the strategy. It is not a reason to change parameters and look again.

| Segment | Sessions |
|---|---|
| In-sample (this run) | 2006-06-01 through 2016-12-31, because AUDUSD does not cover a full month at the start of 2005 |
| Validation | 2017-01-01 through 2019-12-31, reserved, not run |
| Locked hold-out | 2020-01-01 through 2025-12-31, reserved, not run |

Sessions after 2016-12-31 are outside this run. The runner must refuse any input date after 2016-12-31.

Main run: cash earns 0% in AUD. Sensitivity: the same rules, same `w`, cash earns the T-bill return. Daily T-bill accrual on AUD cash uses the `^IRX` yield known at that close: cash is multiplied by `(1 + y / 100) ** (1/252)`.

Benchmark: buy-and-hold SPY in AUD, same sessions, same starting cash, same FX series, same costs, fractional shares, fill lag of one session.

T-bill hurdle for the failure test: a cash series that starts at A$2,000 on the first evaluation session and compounds the daily T-bill return above, with no trading costs. Its CAGR is the T-bill CAGR.

**Failure criteria**, written before the test. SPEC-002 **fails in-sample** if either of these is true at the chosen `w`:

- At 1.5x costs, with cash earning 0%, SPEC-002 CAGR does not beat the T-bill CAGR (strictly greater is required to beat).
- Daily maximum drawdown of AUD equity exceeds 20% at the chosen `w`, on the 1x main run.

Also report, without turning them into extra pass gates:

- Whether SPEC-002 beats buy-and-hold on CAGR at 1.5x costs.
- Whether SPEC-002 beats buy-and-hold on CAGR divided by maximum drawdown at 1.5x costs. If buy-and-hold maximum drawdown is 0, that ratio is undefined and is reported as such.

Do not tune anything to pass. Do not change `lookback_months`. Do not change costs after seeing results. Do not load 2017-2025.

Metrics reported for each of 1x, 1.5x and 2x costs, and for buy-and-hold: total return, CAGR, daily max drawdown, Sharpe, number of switches, and total costs paid. Sharpe uses a zero risk-free rate and `sqrt(252)` on daily AUD returns, matching the existing backtester. A switch is a fill session on which the SPY share count goes from 0 to positive, or from positive to 0. Month-end rebalances that stay invested are not switches. Also report the chosen `w`, the cash-earns-T-bill sensitivity, and a month-end AUD equity table.

## 10. Known risks and failure modes

- A 12-month window reacts late. The 2008 decline and the 2009 recovery are the obvious places a monthly rule can be wrong, and they sit inside this in-sample window. That is a reason to distrust a pretty in-sample curve, not a reason to shorten the lookback after seeing it.
- Cash at 0% in AUD is the conservative main run. It understates a broker that pays interest, and it ignores that `^IRX` is a USD yield while idle cash in this account is AUD.
- AUDUSD starts on 2006-05-16 in this Yahoo download, so 2005 and the first five months of 2006 are not in the reported test. A result on 2006-2016 is not a result on 2005-2016.
- Yahoo can revise old bars. `^IRX` is a yield index, not a total-return T-bill series. The monthly conversion `(1 + y/100) ** (1/12) - 1` is an approximation.
- FX conversion uses the last Yahoo print on or before the session, not the live interbank rate Trading 212 would have shown at the open.
- The 0.15% FX fee is applied on every buy and sell. A multi-currency AUD account that holds USD would pay that fee less often. This spec does not take that cheaper path.
- Fractional-share precision limits and the A$1 minimum order on Trading 212 are ignored. On A$2,000 those limits are small, not zero.
- US regulatory sell fees are omitted, as section 8 says.
- Survivorship is not an issue for SPY itself. The choice of SPY is still a choice made today.
- `invested_weight` below 1.0, if the drawdown rule fires, is fitted on this same in-sample window. Out-of-sample confirmation is required before that weight is treated as a property of the strategy.
- An in-sample pass is not evidence of a live edge. This repository still cannot place orders. `LIVE_TRADING_ALLOWED` stays `False`.

## Changelog

| Date | Change | Reason | Seen results before change? |
|---|---|---|---|
| 2026-12-30 | Initial draft. In-sample start moved to 2006-06-01 because Yahoo AUDUSD=X begins on 2006-05-16. | Owner-approved SPEC-002 task, 2026-12-23. Spec written before any SPEC-002 backtest. | no |
