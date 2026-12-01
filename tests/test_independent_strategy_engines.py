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

    def test_sp2l_requires_both_gap_and_correction_candidate(self):
        # No inter-candle gap: must not create an SP2L candidate.
        rows = []
        base = pd.Timestamp("2026-01-01", tz="UTC")
        for i in range(45):
            p = 100 + i * 0.02
            rows.append([base + pd.Timedelta(minutes=i), p, p + 0.1, p - 0.1, p + 0.03])
        m1 = candles(rows)
        m5 = candles([[base + pd.Timedelta(minutes=i*5), 100, 101, 99, 100] for i in range(25)])
        self.assertIsNone(engines.sp2l_signal(m1, m5, point=0.01))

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


if __name__ == "__main__":
    unittest.main()
