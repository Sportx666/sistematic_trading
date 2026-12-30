# SPEC-002 in-sample report

Research only. `LIVE_TRADING_ALLOWED` is `False`. No broker was connected and no order was placed.

| Field | Value |
|---|---|
| Spec | `strategies/SPEC-002-sp500-absolute-momentum.md` (committed before this run) |
| Code commit | `146279e9fd4378603461f441afe11ff8f6ff63a2` |
| Command | `uv run python -m systrade.backtest.spec002_run` |
| SPY snapshot id | `83ee1d5de7d90c259d280f6813c4f7b53529920e20e8b75fce95616784167ae2` |
| Window | 2006-06-01 through 2016-12-31 |
| Starting capital | A$2,000 |
| Chosen `w` | **1.0** |
| Validation / hold-out | not loaded, not plotted, not computed |

Yahoo `AUDUSD=X`, requested only through 2016-12-31, starts on 2006-05-16. May 2006 is not a full month, so the test starts on 2006-06-01 as the spec requires. No price, yield or FX print after 2016-12-31 was loaded.

## Chosen weight

The main rule ran first at `w = 1.0`, 1x costs, cash earning 0%. Daily maximum drawdown on AUD equity was 19.22%, which is at or below 20%. `w` therefore stays **1.0**. That weight is an in-sample observation of the drawdown rule. It must be confirmed out of sample later. It was not chosen to maximise CAGR.

The 1.5x and 2x runs, and the cash-earns-T-bill sensitivity, use this same `w`. They did not retune it.

## Results

Sharpe uses a zero risk-free rate and `sqrt(252)` on daily AUD returns. A switch is a fill that takes SPY from flat to long, or from long to flat. Costs paid include commission (A$0), half-spread, FX fee and slippage.

| Run | Total return | CAGR | Daily max DD | Sharpe | Switches | Costs paid |
|---|---:|---:|---:|---:|---:|---:|
| SPEC-002, 1x costs, cash 0% | 159.28% | 9.43% | 19.22% | 0.665 | 9 | A$60.67 |
| Buy-and-hold SPY, 1x | 101.13% | 6.83% | 38.69% | 0.470 | 1 | A$4.19 |
| SPEC-002, 1.5x costs, cash 0% | 156.80% | 9.33% | 19.39% | 0.659 | 9 | A$90.48 |
| Buy-and-hold SPY, 1.5x | 100.92% | 6.82% | 38.69% | 0.470 | 1 | A$6.28 |
| SPEC-002, 2x costs, cash 0% | 154.34% | 9.23% | 19.57% | 0.653 | 9 | A$119.95 |
| Buy-and-hold SPY, 2x | 100.71% | 6.81% | 38.69% | 0.469 | 1 | A$8.37 |
| SPEC-002, 1x, cash earns T-bill | 163.68% | 9.60% | 18.70% | 0.675 | 9 | A$61.59 |

T-bill hurdle CAGR over the same sessions, cash compounding daily from `^IRX`, no trading costs: **0.87%**.

At 1.5x costs, SPEC-002 CAGR (9.33%) beats buy-and-hold CAGR (6.82%). SPEC-002 CAGR / max DD is 0.481; buy-and-hold is 0.176. SPEC-002 is higher on that ratio as well. Those two comparisons are reported as the spec asks. They are not extra pass gates.

## Verdict against the pre-registered failure criteria

SPEC-002 **passes** the in-sample failure criteria written before the test.

- At 1.5x costs, with cash earning 0%, CAGR is 9.33%, which is above the T-bill CAGR of 0.87%.
- At the chosen `w = 1.0`, daily maximum drawdown on the 1x main run is 19.22%, which does not exceed 20%.

This is an in-sample description of 2006-06-01 through 2016-12-31. It is not evidence of a live edge. Validation (2017-2019) and the locked hold-out (2020-2025) were not run. Nothing was tuned to pass.

## Cash-earns-T-bill sensitivity

When idle AUD cash earns the daily T-bill return converted from `^IRX`, 1x CAGR rises from 9.43% to 9.60% and daily max drawdown falls from 19.22% to 18.70%. The main verdict uses the conservative 0% cash run, as the spec requires.

## Month-end AUD equity, main run (`w = 1.0`, 1x costs, cash 0%)

| Month-end | Equity (AUD) |
|---|---:|
| 2006-06-30 | 2000.00 |
| 2006-07-31 | 1942.00 |
| 2006-08-31 | 1991.07 |
| 2006-09-29 | 2090.67 |
| 2006-10-31 | 2077.18 |
| 2006-11-30 | 2082.04 |
| 2006-12-29 | 2109.35 |
| 2007-01-31 | 2177.31 |
| 2007-02-28 | 2103.63 |
| 2007-03-30 | 2069.51 |
| 2007-04-30 | 2107.63 |
| 2007-05-31 | 2182.92 |
| 2007-06-29 | 2101.12 |
| 2007-07-31 | 2026.14 |
| 2007-08-31 | 2141.31 |
| 2007-09-28 | 2050.21 |
| 2007-10-31 | 1975.65 |
| 2007-11-30 | 1998.40 |
| 2007-12-31 | 2001.36 |
| 2008-01-31 | 1835.93 |
| 2008-02-29 | 1839.67 |
| 2008-03-31 | 1839.67 |
| 2008-04-30 | 1839.67 |
| 2008-05-30 | 1839.67 |
| 2008-06-30 | 1839.67 |
| 2008-07-31 | 1839.67 |
| 2008-08-29 | 1839.67 |
| 2008-09-30 | 1839.67 |
| 2008-10-31 | 1839.67 |
| 2008-11-28 | 1839.67 |
| 2008-12-31 | 1839.67 |
| 2009-01-30 | 1839.67 |
| 2009-02-27 | 1839.67 |
| 2009-03-31 | 1839.67 |
| 2009-04-30 | 1839.67 |
| 2009-05-29 | 1839.67 |
| 2009-06-30 | 1839.67 |
| 2009-07-31 | 1839.67 |
| 2009-08-31 | 1839.67 |
| 2009-09-30 | 1839.67 |
| 2009-10-30 | 1839.67 |
| 2009-11-30 | 1903.15 |
| 2009-12-31 | 1981.06 |
| 2010-01-29 | 1939.14 |
| 2010-02-26 | 1973.81 |
| 2010-03-31 | 2048.91 |
| 2010-04-30 | 2059.77 |
| 2010-05-28 | 2069.36 |
| 2010-06-30 | 1976.83 |
| 2010-07-30 | 1964.54 |
| 2010-08-31 | 1902.65 |
| 2010-09-30 | 1907.41 |
| 2010-10-29 | 1973.26 |
| 2010-11-30 | 1998.02 |
| 2010-12-31 | 2016.18 |
| 2011-01-31 | 2122.42 |
| 2011-02-28 | 2137.41 |
| 2011-03-31 | 2101.64 |
| 2011-04-29 | 2039.90 |
| 2011-05-31 | 2061.50 |
| 2011-06-30 | 2028.39 |
| 2011-07-29 | 1932.25 |
| 2011-08-31 | 1881.44 |
| 2011-09-30 | 1914.33 |
| 2011-10-31 | 1942.44 |
| 2011-11-30 | 2061.20 |
| 2011-12-30 | 2057.33 |
| 2012-01-31 | 2061.97 |
| 2012-02-29 | 2108.93 |
| 2012-03-30 | 2265.67 |
| 2012-04-30 | 2233.02 |
| 2012-05-31 | 2261.41 |
| 2012-06-29 | 2221.30 |
| 2012-07-31 | 2137.57 |
| 2012-08-31 | 2237.52 |
| 2012-09-28 | 2259.97 |
| 2012-10-31 | 2234.10 |
| 2012-11-30 | 2233.10 |
| 2012-12-31 | 2261.21 |
| 2013-01-31 | 2370.49 |
| 2013-02-28 | 2444.51 |
| 2013-03-28 | 2484.81 |
| 2013-04-30 | 2558.14 |
| 2013-05-31 | 2801.26 |
| 2013-06-28 | 2879.29 |
| 2013-07-31 | 3097.66 |
| 2013-08-30 | 3054.10 |
| 2013-09-30 | 3023.74 |
| 2013-10-31 | 3107.31 |
| 2013-11-29 | 3335.35 |
| 2013-12-31 | 3484.62 |
| 2014-01-31 | 3409.20 |
| 2014-02-28 | 3498.41 |
| 2014-03-31 | 3414.12 |
| 2014-04-30 | 3432.36 |
| 2014-05-30 | 3498.33 |
| 2014-06-30 | 3530.34 |
| 2014-07-31 | 3516.93 |
| 2014-08-29 | 3644.13 |
| 2014-09-30 | 3856.93 |
| 2014-10-31 | 3899.58 |
| 2014-11-28 | 4147.78 |
| 2014-12-31 | 4309.41 |
| 2015-01-30 | 4397.52 |
| 2015-02-27 | 4630.59 |
| 2015-03-31 | 4645.95 |
| 2015-04-30 | 4493.99 |
| 2015-05-29 | 4751.92 |
| 2015-06-30 | 4646.78 |
| 2015-07-31 | 4997.94 |
| 2015-08-31 | 4794.31 |
| 2015-09-30 | 4763.64 |
| 2015-10-30 | 4764.80 |
| 2015-11-30 | 4701.11 |
| 2015-12-31 | 4556.37 |
| 2016-01-29 | 4451.35 |
| 2016-02-29 | 4414.72 |
| 2016-03-31 | 4414.72 |
| 2016-04-29 | 4463.83 |
| 2016-05-31 | 4816.33 |
| 2016-06-30 | 4655.72 |
| 2016-07-29 | 4798.07 |
| 2016-08-31 | 4796.24 |
| 2016-09-30 | 4731.32 |
| 2016-10-31 | 4667.74 |
| 2016-11-30 | 4913.24 |
| 2016-12-30 | 5185.51 |

The first month-end, 2006-06-30, is still A$2,000 because the first signal fills at the next open. Equity is flat at A$1,839.67 from February 2008 through October 2009, which is the cash leg at 0% after the rule left SPY. The book is marked at the last close and is not sold at the end.

## Caveats

- **Survivorship.** SPY is still listed, so survivorship bias is not an issue for this instrument. Choosing SPY today is still a selection made in hindsight.
- **Data source.** SPY bars, splits and dividends, `AUDUSD=X` and `^IRX` come from Yahoo Finance via `yfinance`. Yahoo can revise old prints. Adjusted SPY closes are computed in this repository from raw bars and the action table. Yahoo `Adj Close` is not stored.
- **AUDUSD start.** Yahoo `AUDUSD=X` in this download starts on 2006-05-16, so 2005 and January-May 2006 are not in the reported test. A result on 2006-2016 is not a result on 2005-2016.
- **FX-fee assumption.** The run charges Trading 212's published 0.15% FX fee on every SPY buy and every SPY sell, because the account is modelled as converting AUD on each trade. Source: [Trading 212 AU Financial Services Guide, 10 July 2026](https://www.trading212.com/legal-documentation/au/common/Financial-Services-Guide_EN.pdf). Commission is A$0 on that same page. A multi-currency account that holds USD could avoid some of those conversions. That cheaper path was not used. Dividends are converted without the FX fee.
- **Spread and slippage.** Half-spread 1 bp and slippage 5 bp are the existing backtester defaults, not a Trading 212 quote. Trading 212 states that it converts at the live interbank rate and does not add a spread markup on the FX fee. The 1 bp half-spread is still applied as a cash cost on each fill.
- **Cash at 0%.** The main run pays nothing on idle AUD cash. `^IRX` is a USD T-bill yield. The sensitivity that credits that yield to AUD cash is not the verdict run.
- **`^IRX` conversion.** Monthly T-bill return is `(1 + y/100) ** (1/12) - 1`. Daily accrual is `(1 + y/100) ** (1/252) - 1`. `^IRX` is a yield index, not a T-bill total-return series.
- **Fractional shares.** Whole shares are not required. Trading 212's A$1 minimum order and fractional-share precision limits are ignored.
- **US regulatory sell fees.** SEC and FINRA fees appear on Trading 212 UK help pages and are not on the AU FSG fee table. They are not modelled.
- **Timing.** Signals use the month-end close. Fills use the next raw open. The last month-end of the sample, 2016-12-30, does not fill, because the next session is in 2017 and that date is forbidden.
- **Validation flags on SPY.** `validate_history` reported `missing_session` on 2007-01-02 (national day of mourning, a one-off closure outside this calendar), `missing_session` on 2012-10-29 and 2012-10-30 (Hurricane Sandy), and `unexpected_session` on 2010-12-31 (the repository calendar treats that Friday as the observed New Year holiday; Yahoo stored a bar). Those flags were read. The bars were not rewritten.
- **Drawdown room.** 19.22% is under 20% by less than one percentage point. A later sample can breach the limit at `w = 1.0`.
- **In-sample only.** 2017-2025 was not loaded. An in-sample pass does not confirm `w`, and it does not authorise live trading.
- **Costs paid** include slippage as well as half-spread and the FX fee. Commission is zero at every multiplier.
