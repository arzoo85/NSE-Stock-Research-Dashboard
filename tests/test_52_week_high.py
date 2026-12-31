import unittest

from src.nse_data import normalize_live_equity_stocks


class LiveEquityNormalizationTests(unittest.TestCase):
    def test_normalizes_live_price_and_52_week_range(self):
        payload = {
            "updatedAt": "2026-12-28T18:17:32Z",
            "returned": 1,
            "stocks": [
                {
                    "symbol": "BHEL",
                    "series": "EQ",
                    "lastTradedPrice": 453.4,
                    "fiftyTwoWeekHigh": 464.0,
                    "fiftyTwoWeekLow": 200.0,
                }
            ],
        }

        normalized = normalize_live_equity_stocks(payload)

        self.assertEqual(normalized["updated_at"], "2026-12-28T18:17:32Z")
        self.assertEqual(normalized["stocks"][0]["symbol"], "BHEL")
        self.assertEqual(normalized["stocks"][0]["high_52_week"], 464.0)
        self.assertEqual(normalized["incomplete_count"], 0)

    def test_counts_rows_without_required_price_or_high(self):
        payload = {
            "updatedAt": "2026-12-28T18:17:32Z",
            "returned": 1,
            "stocks": [
                {
                    "symbol": "BHEL",
                    "series": "EQ",
                    "lastTradedPrice": 0,
                    "fiftyTwoWeekHigh": None,
                }
            ],
        }

        normalized = normalize_live_equity_stocks(payload)

        self.assertEqual(normalized["stocks"], [])
        self.assertEqual(normalized["incomplete_count"], 1)


if __name__ == "__main__":
    unittest.main()
