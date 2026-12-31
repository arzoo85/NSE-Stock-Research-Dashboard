import unittest
from datetime import date

from src.query_parser import parse_period_months,parse_query,parse_turnover_date_range


class BenchmarkQueryTests(unittest.TestCase):
    def test_detects_market_wide_nifty_outperformance_prompt_without_stock_symbols(self):
        parsed=parse_query("Identify stocks outperforming Nifty in the last 3 months")

        self.assertTrue(parsed["benchmark_screen"])
        self.assertEqual(parsed["symbols"],[])
        self.assertEqual(parse_period_months("last 3 months",365),3)

    def test_detects_beating_the_index_as_a_benchmark_screen(self):
        parsed=parse_query("Which shares have beaten the index over the past 6 months?")

        self.assertTrue(parsed["benchmark_screen"])
        self.assertEqual(parse_period_months("past 6 months",365),6)

    def test_single_stock_comparison_is_not_a_market_wide_screen(self):
        parsed=parse_query("Is TCS outperforming Nifty in the last 3 months?")

        self.assertFalse(parsed["benchmark_screen"])
        self.assertEqual(parsed["symbols"],["TCS"])

    def test_detects_market_breadth_and_sentiment_questions(self):
        parsed=parse_query("Analyse today's market breadth and sentiment")

        self.assertTrue(parsed["market_breadth"])
        self.assertEqual(parsed["symbols"],[])

    def test_detects_market_wide_unusual_volume_question(self):
        parsed=parse_query("Identify stocks witnessing unusual volume activity")

        self.assertTrue(parsed["unusual_volume"])
        self.assertEqual(parsed["symbols"],[])

    def test_detects_unusual_volume_for_a_named_company(self):
        parsed=parse_query("Analyze unusual volume for TCS")

        self.assertTrue(parsed["unusual_volume"])
        self.assertEqual(parsed["symbols"],["TCS"])

    def test_detects_explicit_market_performance_question(self):
        parsed=parse_query("Show market performance over the last 3 months")

        self.assertTrue(parsed["market_performance"])

    def test_detects_market_wide_52_week_high_question(self):
        parsed=parse_query("Find stocks approaching 52 week high")

        self.assertTrue(parsed["near_52_week_high"])
        self.assertEqual(parsed["symbols"],[])

    def test_detects_52_week_high_question_for_a_named_company(self):
        parsed=parse_query("Is TCS near its 52-week high?")

        self.assertTrue(parsed["near_52_week_high"])
        self.assertEqual(parsed["symbols"],["TCS"])

    def test_detects_requests_for_investment_recommendations(self):
        parsed=parse_query("Give me stocks worth investing today")

        self.assertTrue(parsed["investment_advice"])

    def test_does_not_classify_factual_performance_as_investment_advice(self):
        parsed=parse_query("Show the best-performing stocks over the last month")

        self.assertFalse(parsed["investment_advice"])

    def test_detects_market_wide_turnover_question(self):
        parsed=parse_query("Which stock showed highest turnover for Dec 2026")

        self.assertTrue(parsed["turnover_screen"])
        self.assertEqual(parsed["symbols"],[])

    def test_turnover_month_range_ends_at_current_date_for_active_month(self):
        start,end=parse_turnover_date_range(
            "Which stock showed highest turnover for Dec 2026",
            date(2026,12,28),
        )

        self.assertEqual(start,date(2026,12,1))
        self.assertEqual(end,date(2026,12,28))


if __name__=="__main__":
    unittest.main()
