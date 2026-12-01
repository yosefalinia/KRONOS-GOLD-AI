# Pro BTB Engine — Source-Grounded Specification

Status: research/specification stage. This document is not a live trading rule set.

## Separation requirements
- Pro BTB is an independent strategy engine.
- Do not import or call the Kronos forecasting model as a Pro BTB filter.
- Do not import ICT/SMC, GOLD SMART, or SP2L conditions.
- Do not modify the existing `cloud/kronos_signal_engine.py` model or its thresholds.
- No Telegram WAIT/status/debug messages. Only final BUY/SELL alerts may be considered after the complete rules are verified and tested.
- No live signal generation or order execution from this specification alone.

## Rules directly supported by the Pro BTB training material reviewed so far

### Context / Comfort Zone
The instructor's slide says Context may include:
- any kind of price-action pattern;
- a trading range;
- a specific time of day;
- a specific price range;
- or any combination of these.

The instructor emphasizes that Context is the trader's comfort zone and that it comes from backtesting results. Therefore Context is not one universal fixed pattern and should not be hard-coded as a single mandatory shape.

### Break locations
The material names two entry locations:
- "At the C to H of Break"
- "At the edge of Break"

The exact meaning and price geometry of "C to H" have not yet been verified. Do not infer or implement its geometry until confirmed from the lesson.

### Entry methods
For each of the two locations, the lesson presents:
- Buy Limit
- Buy Stop-H
- Buy Market

Sell-side behavior is expected to be mirrored, but the exact order-placement rules need verification.

### Risk / trade management
The lesson's trade-management tool shows:
- an SL line and TP line;
- entry price for market Buy/Sell;
- lot size calculated from the entry-to-SL distance and a user-selected risk percentage;
- pending-order management and partial/full close controls.

These are features of the demonstrated management tool; they are not yet sufficient to define the strategy's exact stop/target placement rules.

The slide examples show reward/risk greater than 2, but this is not confirmed as a universal hard filter.

## Proposed research architecture (not yet a signal rule)
Keep the Context families separately identifiable for backtesting:
1. Price-action-pattern Context
2. Trading-range Context
3. Time-of-day Context
4. Price-range Context
5. Combined Context

Record the Context family, detected range/price boundaries (where applicable), breakout direction, entry method, entry/SL/TP values, and outcome separately. Do not combine them into a score unless the instructor's rules explicitly require it.

## Unresolved items — must be confirmed before live signal generation
1. Meaning and exact geometry of "C to H of Break".
2. Exact definition of a valid Break and its required candle close.
3. How Context boundaries are drawn or detected for each Context family.
4. Whether Context must be selected manually, discovered automatically, or both.
5. The timeframe(s) used by the instructor for Pro BTB. No fixed timeframe has been confirmed yet.
6. Exact SL placement for both break-entry locations.
7. Exact TP placement and whether RR > 2 is a universal rule or only an example.
8. Exact conditions for choosing Buy Limit vs Buy Stop-H vs Buy Market.
9. Setup invalidation, expiry, spread/session constraints, and duplicate-signal rules.

## Safe implementation sequence
1. Finish source review and resolve the items above.
2. Implement Context detection in shadow/diagnostic mode only.
3. Validate each Context family independently on historical data.
4. Implement the two Break locations and three entry methods only after their definitions are verified.
5. Add a separate Pro BTB journal and outcome evaluation.
6. Enable final BUY/SELL Telegram alerts only after the shadow results and rule checks are reviewed.

## Important
The strategy is not yet fully specified. Any numeric thresholds introduced by code must be explicitly labelled as configurable research assumptions, not as rules taught by the instructor. No performance or profitability is implied.
