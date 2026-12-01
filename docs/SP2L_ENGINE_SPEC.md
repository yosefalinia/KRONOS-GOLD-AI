# SP2L Engine — Source-Grounded Specification

Status: implementation specification; shadow-only until parameter choices are validated. This is not a profitability claim.

## Engine isolation
- SP2L is independent from Kronos forecasting, Pro BTB, and ICT/SMC.
- User-selected execution timeframes: M1 primary; M5 context/helper.
- M5 must not hard-block a valid M1 setup merely because the M5 view is neutral or not aligned. Record alignment as context.
- No broker orders. Shadow alerts/journaling only until the user approves enabling final Telegram alerts.

## Core strategy concept
SP2L means Spike–2Leg. The instructor describes it as a candle-by-candle price-action method: identify a strong directional movement (spike), then trade the correction/second leg in the direction of that spike. The second leg is related to AB=CD, measured at candle level rather than only as a broad wave/Fibonacci pattern.

## Spike formation — source-supported variants
The video describes more than one way a spike can develop:
1. Breakout with follow-through and P-Gap.
2. A sequence of higher lows in a bullish move (or lower highs in a bearish move), followed by a gap.
3. A strong directional move followed immediately by a counter candle / first correction.

The instructor also describes a bullish spike as a sequence of higher lows and a bearish spike as a sequence of lower highs. It is not limited to one large candle.

### P-Gap
P-Gap is part of the validity of the breakout/spike examples. The video describes gaps between candles as evidence of forceful movement. The exact geometric formula and minimum size of P-Gap are not conclusively specified in the text available, so code must expose the gap interpretation and minimum size as configurable research parameters. Do not silently equate it with ICT FVG.

## Trend and candle reading
- Read candles individually using Open, High, Low, Close.
- Compare each candle's high/low/close with the preceding candles; do not reduce the chart to an abstract wave.
- In the video, the instructor focuses on lower timeframes M1, M5 and M15 and says this strategy is worked candle-by-candle on those timeframes.
- User's implementation choice is M1 primary and M5 helper. Do not use H1/H4 as mandatory filters.

## 2Leg / AB=CD and entry
- After a spike, expect a correction and a second leg approximately equal to the first leg (AB=CD).
- For a bullish spike, when the correction starts and price moves below the relevant prior low, the instructor describes placing a Buy Limit at the identified level; mirror for bearish setups.
- Entry can be planned before activation so the stop distance is known.
- The instructor discusses Signal Bar and Key Bar as additional confirmation concepts; these may improve entry selection but are not mandatory for every setup.
- A Follow Through candle after breakout is used to assess whether the breakout has follow-through / buyer or seller commitment. Exact close/wick thresholds are not fully specified.

## Stop, targets, scaling
- Initial SL is behind the candle/price point where the spike began.
- The instructor describes TP1 as the usual target for this strategy; TP2 can be used but is less commonly chosen because the stop may be relatively wide.
- The instructor describes a second position / 2x entry as an optional capital-management choice. It must be modelled as a separate entry with its own risk, not as martingale and not as a mandatory add-on.
- An optional additional entry is described at 50% of the distance from the entry toward the stop/target reference in the example. Exact position-sizing and activation rules need to be separately parameterized.
- The official written SP2L guide describes default TP at 1R and a supplementary entry at 50% of the entry-to-stop distance. It describes the stop behind the candle from which the spike started.

## Important levels / context
The instructor explicitly discusses trading at important levels rather than taking every spike anywhere:
- Round levels for Gold, using 250-point spacing for fast scalping; 500-point spacing for a wider spacing; and 1000-point spacing for swing-style spacing.
- Important support/resistance and supply/demand levels.
- Channel high/low.
- Price-action ranges and their breakouts.
- The instructor also discusses context/cycle-based trading.

The exact conversion of broker points to XAUUSD price units depends on symbol digits/contract quote format; code must derive point size from market data or use an explicit symbol-point setting, not hardcode a dollar step.

## User-selected timeframe mapping
- M1: primary setup detection, spike, correction, entry, SL and target calculations.
- M5: helper context only. Report trend/structure alignment and candle condition; do not make it an unconditional veto.

## Rules that remain configurable / require confirmation
1. Exact P-Gap geometry and minimum size.
2. Exact count and strength threshold for spike candles.
3. Exact AB=CD tolerance and whether measured by wick or body.
4. Exact level-selection / confluence priority.
5. Exact placement and activation details for Signal Bar / Key Bar / Follow Through.
6. Exact handling of second/third leg and whether the second entry is part of base strategy or optional.
7. Exact TP2 calculation; video mentions TP1 and TP2 but the instructor generally prefers TP1.
8. Exact risk percentage and whether to split risk across entries.

## Validation
- Keep separate setup and outcome journals.
- Avoid lookahead: only closed candles may confirm a signal.
- Evaluate at least 50 trades; 100 is preferable, as stated by the instructor.
- Report win rate, average R, drawdown, missed/expired setups, and performance by level type and M1/M5 context.
- No live alerts until the shadow rules and parameters are reviewed.
