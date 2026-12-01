# Pro BTB Engine — Source-Grounded Specification

Status: implementation specification; shadow-only until all entry/SL details are verified and tested.

## Engine isolation
- Pro BTB is independent from Kronos forecasting, SP2L, and ICT/SMC.
- No changes to the existing `cloud/kronos_signal_engine.py` model or its thresholds.
- No broker orders. Keep its signal journal and performance evaluation separate.
- Telegram should only receive final BUY/SELL alerts after shadow validation; WAIT and diagnostics remain in GitHub logs.

## Core concept
Pro BTB means Professional Back To Breakeven. Its basic sequence is:
1. Price breaks an important level.
2. Price returns to the breakout / breakeven level.
3. The trader enters in the direction of the main trend after the return/retest.

The official written guide distinguishes Pro BTB from SP2L: Pro BTB acts after the breakout when price returns to the breakout level; SP2L acts within the sharp spike-and-correction movement.

## Context / Comfort Zone
The instructor's slide says Context may include:
- any kind of price-action pattern;
- a trading range;
- a specific time of day;
- a specific price range;
- or any combination of these.

The instructor emphasizes that Context is the trader's comfort zone and comes from backtesting results. Therefore Context is not one universal fixed pattern and should not be hard-coded as one mandatory shape.

Keep Context families separately identifiable for testing:
1. Price-action-pattern Context
2. Trading-range Context
3. Time-of-day Context
4. Price-range Context
5. Combined Context

## Important breakout levels and direction
The official guide says a key support/resistance level should be broken and the setup is stronger when the breakout aligns with the higher-timeframe trend. The video slide examples also show the two locations:
- "At the C to H of Break"
- "At the edge of Break"

The exact meaning/geometry of "C to H" has not been conclusively verified. Do not invent the formula. Keep it as an unresolved entry-location label until the precise definition is extracted.

## Six standard entry methods
The official Pro BTB guide presents six entry methods:
1. Buy Limit at the breakeven / breakout return level.
2. Buy Stop, or manual entry after the reversal candle closes.
3. Buy Market after the reversal candle closes.
4. Buy Limit at the broken level.
5. Buy Stop at the high of the breakout candle.
6. Buy Market with candle confirmation.

Sell-side behavior is mirrored. The video describes the three order styles Buy Limit, Buy Stop-H and Buy Market for each of the two entry locations. Exact mapping of all labels to the six official cases should be kept explicit in code/config and not collapsed into a single entry rule.

## Confirmation
The official guide says wait for price to return to the broken level and show candlestick confirmation; do not enter immediately on the breakout alone. The examples describe a return/retest and continuation in the direction of the main trend.

## Risk and management
- The official guide describes SL behind the breakout candle or slightly beyond the broken level.
- The official guide recommends TP of at least 2R / greater than 2R.
- The training slide's Map Manager calculates lot size from entry-to-SL distance and user-selected risk percentage; this is a position-sizing tool, not a reason to hardcode a risk percentage.
- Exact stop choice between breakout candle and broken level, exact TP placement, and pending-order cancellation/invalidation rules remain configurable until fully verified.

## Timeframe
The official written guide says short timeframes such as M5 and M15 are often preferred, while higher timeframes can also be used. No single mandatory timeframe was fixed in the reviewed training slide. Use a configurable Pro BTB timeframe; initial research default may be M5, explicitly labelled as a test default, not an instructor rule.

## Unresolved items — do not silently invent
1. Exact meaning and geometry of "C to H of Break".
2. Exact candle criteria for a valid breakout (body, close, wick, P-Gap/other conditions).
3. Automatic/manual definition of each Context type and how Context is selected from backtest.
4. Exact mapping between the two video entry locations and all six official entry cases.
5. Exact reversal-candle / confirmation requirements for each method.
6. Exact SL placement precedence and buffer.
7. Exact TP calculation; official guide supports >=2R as a recommendation, but examples and individual trader preferences may vary.
8. Setup expiry, invalidation, spread/session constraints, and duplicate-signal rules.

## Safe implementation sequence
1. Finish source review and parameterize unresolved definitions.
2. Implement Context and breakout/retest detection in shadow mode.
3. Record each Context family and each of the six entry methods separately.
4. Backtest each family/method separately; do not combine them into a score unless the instructor's rules require it.
5. Enable final BUY/SELL Telegram alerts only after the shadow results and rule checks are reviewed.

No performance or profitability is implied.
