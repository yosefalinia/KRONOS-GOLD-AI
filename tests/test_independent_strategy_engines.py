import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cloud"))
import independent_strategy_engines as engines


def candles(rows):
    return pd.DataFrame(rows, columns=["time", "open", "high", "low", "close"])


class StrategyEngineTests(unittest.TestCase):
    def test_round_levels_use_configured_point_size(self):
        levels = engines.detect_round_levels(2350.12, point=0.01)
        self.assertEqual({x["spacing_points"] for x in levels}, {250, 500, 1000})
        self.assertTrue(all(x["price"] > 0 for x in levels))

    def test_trend_returns_range_for_flat_market(self):
        rows = []
        for i in range(20):
            rows.append([pd.Timestamp("2026-01-01", tz="UTC") + pd.Timedelta(minutes=i),
                         100, 101, 99, 100])
        self.assertEqual(engines._trend(candles(rows), 12), "RANGE")

    def test_sp2l_m1_only_rejects_sequence_without_first_to_third_gap(self):
        # No valid first-to-third P-Gap: must not create an SP2L candidate.
        rows = []
        base = pd.Timestamp("2026-01-01", tz="UTC")
        for i in range(45):
            p = 100 + i * 0.02
            rows.append([base + pd.Timedelta(minutes=i), p, p + 0.1, p - 0.1, p + 0.03])
        m1 = candles(rows)
        m5 = candles([[base + pd.Timedelta(minutes=i*5), 100, 101, 99, 100] for i in range(25)])
        self.assertIsNone(engines.sp2l_signal(m1, point=0.01))

    def test_three_candle_average_strength_allows_one_weaker_candle(self):
        base = pd.Timestamp("2026-01-01", tz="UTC")
        rows = [
            [base, 100.0, 101.0, 99.8, 100.9],
            [base + pd.Timedelta(minutes=1), 100.9, 102.2, 100.8, 102.1],
            [base + pd.Timedelta(minutes=2), 102.1, 103.0, 101.9, 102.8],
        ]
        result = engines._three_candle_strength(candles(rows), "BUY", atr=1.0)
        self.assertTrue(result["passes"])
        self.assertGreaterEqual(result["directional_candles"], 2)
        self.assertGreaterEqual(result["avg_body_ratio"], 0.35)

    def test_sp2l_pgap_is_measured_between_first_and_third_candles(self):
        first = pd.Series({"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5})
        middle = pd.Series({"open": 100.5, "high": 102.0, "low": 100.4, "close": 101.8})
        third = pd.Series({"open": 102.0, "high": 103.0, "low": 101.5, "close": 102.8})
        self.assertAlmostEqual(engines._gap_up(first, third), 0.5)

    def test_three_candle_strength_rejects_weak_mixed_sequence(self):
        base = pd.Timestamp("2026-01-01", tz="UTC")
        rows = [
            [base, 100.0, 101.0, 99.0, 100.1],
            [base + pd.Timedelta(minutes=1), 100.1, 101.1, 99.9, 100.2],
            [base + pd.Timedelta(minutes=2), 100.2, 101.0, 99.8, 100.1],
        ]
        result = engines._three_candle_strength(candles(rows), "BUY", atr=1.0)
        self.assertFalse(result["passes"])

    def test_pro_btb_exposes_exactly_one_entry_method(self):
        rows = []
        base = pd.Timestamp("2026-01-01", tz="UTC")
        for i in range(50):
            if i < 48:
                o, h, l, c = 100.0, 101.0, 99.0, 100.0
            elif i == 48:
                o, h, l, c = 100.0, 102.0, 100.0, 101.5
            else:
                o, h, l, c = 101.5, 102.0, 100.8, 101.4
            rows.append([base + pd.Timedelta(minutes=i*5), o, h, l, c])
        signal = engines.pro_btb_signal(candles(rows), point=0.01)
        self.assertIsNotNone(signal)
        self.assertEqual(signal["entry_method"], "RETEST_CONFIRMATION")
        self.assertEqual(signal["entry_location"], "EDGE_OF_BREAK")
        self.assertNotIn("entry_methods", signal)

    def test_pro_btb_requires_breakout_then_retest(self):
        rows = []
        base = pd.Timestamp("2026-01-01", tz="UTC")
        # Stable range, then breakout bar, then no retest (last low stays above range high).
        for i in range(50):
            if i < 48:
                o, h, l, c = 100, 101, 99, 100
            elif i == 48:
                o, h, l, c = 100, 103, 100, 102
            else:
                o, h, l, c = 102, 104, 101.5, 103
            rows.append([base + pd.Timedelta(minutes=i*5), o, h, l, c])
        self.assertIsNone(engines.pro_btb_signal(candles(rows), point=0.01))


    def test_sp2l_signature_has_no_m5_dependency(self):
        import inspect
        params = list(inspect.signature(engines.sp2l_signal).parameters)
        self.assertEqual(params, ["m1", "point", "diagnostics"])


if __name__ == "__main__":
    unittest.main()

