import unittest

from src.nse_data import normalize_market_breadth, normalize_market_wrap


class MarketBreadthNormalizationTests(unittest.TestCase):
    def test_normalizes_market_breadth_counts_and_ratio(self):
        payload = {
            "date": "2026-12-28",
            "total_stocks": 3784,
            "advances": 1360,
            "declines": 2299,
            "unchanged": 125,
            "ad_ratio": 0.59,
            "total_volume": 5932511353,
        }

        self.assertEqual(
            normalize_market_breadth(payload),
            payload,
        )

    def test_rejects_market_breadth_payload_missing_required_counts(self):
        with self.assertRaisesRegex(ValueError, "missing declines"):
            normalize_market_breadth(
                {
                    "date": "2026-12-28",
                    "total_stocks": 2,
                    "advances": 1,
                    "unchanged": 1,
                    "ad_ratio": 1.0,
                }
            )

    def test_normalizes_market_wrap_and_keeps_unavailable_vix_missing(self):
        payload = {
            "date": "Monday, 28 December 2026",
            "nseTimestamp": "28-Dec-2026 15:40:00",
            "final": True,
            "benchmark": {
                "name": "Nifty 50",
                "last": 25390.65,
                "change": 110.25,
                "percChange": 0.44,
            },
            "notAvailable": ["India VIX"],
        }

        normalized = normalize_market_wrap(payload)

        self.assertEqual(normalized["session_date"], "2026-12-28")
        self.assertEqual(normalized["nifty50"]["change_pct"], 0.44)
        self.assertIsNone(normalized["india_vix"])
        self.assertEqual(normalized["not_available"], ["India VIX"])


if __name__ == "__main__":
    unittest.main()
