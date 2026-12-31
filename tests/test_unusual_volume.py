import unittest

from src.nse_data import (
    normalize_top_by_turnover,
    normalize_top_by_volume,
    normalize_volume_analysis,
)


class UnusualVolumeNormalizationTests(unittest.TestCase):
    def test_normalizes_top_volume_candidates(self):
        payload = {
            "date": "2026-12-28",
            "stocks": [
                {
                    "symbol": "TCS",
                    "volume": 1200000,
                    "pct_change": 1.5,
                    "series": "EQ",
                }
            ],
        }

        normalized = normalize_top_by_volume(payload)

        self.assertEqual(normalized["date"], "2026-12-28")
        self.assertEqual(normalized["stocks"][0]["symbol"], "TCS")
        self.assertEqual(normalized["stocks"][0]["volume"], 1200000)

    def test_normalizes_volume_vs_average_and_latest_date(self):
        payload = {
            "symbol": "TCS",
            "avg_volume": 3000000,
            "last_volume": 9000000,
            "last_vs_avg_pct": 200,
            "volume_spike_days": 1,
            "recent_5_days": [{"date": "2026-12-28", "volume": 9000000}],
        }

        normalized = normalize_volume_analysis(payload, "TCS")

        self.assertEqual(normalized["date"], "2026-12-28")
        self.assertEqual(normalized["last_vs_average_pct"], 200)
        self.assertEqual(normalized["volume_spike_days"], 1)

    def test_rejects_mismatched_volume_analysis_symbol(self):
        payload = {
            "symbol": "INFY",
            "avg_volume": 3000000,
            "last_volume": 9000000,
            "last_vs_avg_pct": 200,
            "volume_spike_days": 1,
            "recent_5_days": [{"date": "2026-12-28", "volume": 9000000}],
        }

        with self.assertRaisesRegex(ValueError, "returned INFY"):
            normalize_volume_analysis(payload, "TCS")

    def test_normalizes_daily_traded_value(self):
        payload = {
            "date": "2026-12-28",
            "requested_date": "2026-12-28",
            "stocks": [
                {
                    "symbol": "TCS",
                    "traded_value": 1250000000.5,
                    "volume": 500000,
                    "series": "EQ",
                }
            ],
        }

        normalized = normalize_top_by_turnover(payload)

        self.assertEqual(normalized["date"], "2026-12-28")
        self.assertEqual(normalized["stocks"][0]["symbol"], "TCS")
        self.assertEqual(normalized["stocks"][0]["traded_value"], 1250000000.5)


if __name__ == "__main__":
    unittest.main()
