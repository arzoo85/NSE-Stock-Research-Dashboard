import unittest
from pathlib import Path
from unittest.mock import AsyncMock, call, patch

from streamlit.testing.v1 import AppTest


class ResearchQuestionUITests(unittest.TestCase):
    def test_company_search_preserves_selection_and_clear_button_clears_it(self):
        quote_report = {
            "report_type": "selected_stock_quote",
            "symbols": ["TCS"],
            "tool_used": {"server": "bhavcopy", "name": "get_bulk_quote"},
            "arguments": {"symbols": ["TCS"]},
            "data": {
                "count": 1,
                "quotes": [{"symbol": "TCS", "last_price": 4000}],
            },
            "explanation": "Live NSE quote data.",
            "disclaimer": "Test disclaimer",
        }
        with (
            patch(
                "src.research.lookup_nse_symbols",
                new_callable=AsyncMock,
                side_effect=[["TCS"], ["INFY"]],
            ) as lookup_symbols,
            patch(
                "src.research.run_selected_stock_quote",
                new_callable=AsyncMock,
                return_value=(
                    quote_report,
                    {},
                    None,
                    "reports\\selected_quote.json",
                ),
            ) as run_quote,
        ):
            app = AppTest.from_file(
                str(Path(__file__).resolve().parents[1] / "streamlit_app.py")
            ).run()
            app.text_input(key="nse_company_query").set_value("TCS")
            app.button(key="search_nse_button").click().run()
            self.assertEqual(app.session_state["selected_symbols"], ["TCS"])

            app.text_input(key="nse_company_query").set_value("Infosys")
            app.button(key="search_nse_button").click().run()

            self.assertFalse(app.exception)
            self.assertEqual(
                app.session_state["selected_symbols"],
                ["TCS", "INFY"],
            )
            self.assertEqual(
                app.multiselect(key="selected_symbols").value,
                ["TCS", "INFY"],
            )
            self.assertEqual(lookup_symbols.await_count, 2)
            run_quote.assert_has_awaits([
                call(["TCS"]),
                call(["TCS", "INFY"]),
            ])

            app.button(key="clear_selected_companies").click().run()

        self.assertFalse(app.exception)
        self.assertEqual(app.session_state["selected_symbols"], [])
        self.assertEqual(app.multiselect(key="selected_symbols").value, [])
        self.assertNotIn("result", app.session_state)

    def test_selecting_nse_search_result_loads_live_quote_without_question(self):
        quote_report = {
            "report_type": "selected_stock_quote",
            "symbols": ["TCS"],
            "tool_used": {"server": "bhavcopy", "name": "get_bulk_quote"},
            "arguments": {"symbols": ["TCS"]},
            "data": {
                "count": 1,
                "quotes": [{"symbol": "TCS", "last_price": 4000}],
            },
            "explanation": "Live NSE quote data for TCS.",
            "disclaimer": "Test disclaimer",
        }
        with patch(
            "src.research.run_selected_stock_quote",
            new_callable=AsyncMock,
            return_value=(quote_report, {}, None, "reports\\selected_quote.json"),
        ) as run_quote:
            app = AppTest.from_file(
                str(Path(__file__).resolve().parents[1] / "streamlit_app.py")
            )
            app.session_state["nse_candidates"] = ["TCS", "INFY"]
            app.run()
            app.multiselect(key="selected_symbols").set_value(["TCS"]).run()

        self.assertFalse(app.exception)
        self.assertEqual(app.subheader[0].value, "Live NSE quote for selected stocks")
        self.assertEqual(len(app.dataframe), 1)
        self.assertEqual(
            app.dataframe[0].value.loc[0, "symbol"],
            "https://www.nseindia.com/get-quotes/equity?symbol=TCS",
        )
        self.assertNotIn("NSE details", app.dataframe[0].value.columns)
        self.assertEqual(len(app.expander), 0)
        run_quote.assert_awaited_once_with(["TCS"])

    def test_52_week_high_prompt_renders_live_screen(self):
        query = "Find stocks approaching their 52-week high"
        report = {
            "report_type": "near_52_week_high",
            "as_of": "2026-12-28T18:17:32Z",
            "threshold_pct": 5.0,
            "universe": "NSE live equity feed (up to 500 returned instruments)",
            "universe_count": 500,
            "scanned_count": 498,
            "incomplete_count": 2,
            "stocks": [
                {
                    "symbol": "BHEL",
                    "series": "EQ",
                    "last_price": 453.4,
                    "high_52_week": 464.0,
                    "low_52_week": 200.0,
                    "distance_from_high_pct": 2.28,
                    "status": "Within 5% of reported 52-week high",
                }
            ],
            "failures": [],
            "explanation": "One instrument was within 5% of its reported high.",
            "source": "NSE live equity feed",
            "disclaimer": "Test disclaimer",
        }
        with patch(
            "src.research.run_research",
            new_callable=AsyncMock,
            return_value=(report, {}, None, "reports\\52_week_high.json"),
        ) as run_research:
            app = AppTest.from_file(
                str(Path(__file__).resolve().parents[1] / "streamlit_app.py")
            ).run()
            app.pills[0].set_value("Near 52-week highs").run()
            self.assertEqual(
                app.text_area(key="research_question").value,
                query,
            )
            app.button(key="analyse_button").click().run()

            self.assertFalse(app.exception)
            self.assertEqual(
                app.subheader[0].value,
                "Stocks approaching 52-week highs",
            )
            self.assertEqual(len(app.dataframe), 1)

        run_research.assert_awaited_once_with(query, None, 365)

    def test_unusual_volume_prompt_shows_runtime_volume_report(self):
        query = "Identify stocks witnessing unusual volume activity"
        report = {
            "report_type": "unusual_volume",
            "as_of_date": "2026-12-28",
            "universe": "Top NSE stocks by traded volume",
            "scanned_count": 40,
            "universe_count": 50,
            "baseline_days": 30,
            "stocks": [
                {
                    "symbol": "TCS",
                    "date": "2026-12-28",
                    "volume": 9000000,
                    "average_volume": 3000000,
                    "change_vs_average_pct": 200.0,
                    "spike_days_in_30": 1,
                    "price_change_pct": 2.5,
                }
            ],
            "failures": [{"symbol": "ABC", "error": "No volume history"}],
            "failed_count": 1,
            "explanation": "One stock had unusual activity.",
            "source": "NSE live tools",
            "disclaimer": "Test disclaimer",
        }
        with patch(
            "src.research.run_research",
            new_callable=AsyncMock,
            return_value=(report, {}, None, "reports\\unusual_volume.json"),
        ) as run_research:
            app = AppTest.from_file(
                str(Path(__file__).resolve().parents[1] / "streamlit_app.py")
            ).run()
            app.pills[0].set_value("Unusual volume today").run()
            self.assertEqual(
                app.text_area(key="research_question").value,
                query,
            )
            app.button(key="analyse_button").click().run()

            self.assertFalse(app.exception)
            self.assertEqual(app.subheader[0].value, "Unusual NSE trading volume")
            self.assertEqual(len(app.dataframe), 2)

        run_research.assert_awaited_once_with(query, None, 365)

    def test_turnover_question_without_company_renders_ranked_stocks(self):
        query = "Which stock showed highest turnover for Dec 2026?"
        report = {
            "report_type": "turnover_screen",
            "date_range": {"from": "2026-12-01", "to": "2026-12-28"},
            "requested_weekdays": 20,
            "trading_dates_covered": 18,
            "daily_top_n": 50,
            "stocks": [
                {
                    "symbol": "TCS",
                    "observed_turnover_rupees": 1250000000,
                    "days_in_daily_top_50": 18,
                    "first_seen": "2026-12-01",
                    "last_seen": "2026-12-28",
                }
            ],
            "failures": [],
            "explanation": "Top observed turnover based on returned daily top-50 results.",
            "disclaimer": "Test disclaimer",
        }
        with patch(
            "src.research.run_research",
            new_callable=AsyncMock,
            return_value=(report, {}, None, "reports\\turnover.json"),
        ) as run_research:
            app = AppTest.from_file(
                str(Path(__file__).resolve().parents[1] / "streamlit_app.py")
            ).run()
            app.text_area(key="research_question").set_value(query)
            app.button(key="analyse_button").click().run()

        self.assertFalse(app.exception)
        self.assertEqual(app.subheader[0].value, "Top NSE stocks by observed turnover")
        self.assertEqual(len(app.dataframe), 1)
        self.assertTrue(
            any(
                "Dates returned: 18 across 20 weekdays requested" in caption.value
                for caption in app.caption
            )
        )
        run_research.assert_awaited_once_with(query, None, 365)

    def test_breadth_prompt_populates_question_and_switches_to_table(self):
        query = "Analyse today's market breadth and sentiment"
        report = {
            "report_type": "market_breadth",
            "breadth": {
                "date": "2026-12-28",
                "total_stocks": 3784,
                "advances": 1360,
                "declines": 2299,
                "unchanged": 125,
                "ad_ratio": 0.59,
                "total_volume": 5932511353,
            },
            "breadth_signal": "Bearish breadth",
            "signal_explanation": "A/D ratio 0.59 is below the bearish threshold.",
            "market_wrap": {
                "date_label": "Monday, 28 December 2026",
                "session_date": "2026-12-28",
                "nse_timestamp": "28-Dec-2026 15:40:00",
                "final": True,
                "nifty50": {
                    "name": "Nifty 50",
                    "last": 25390.65,
                    "change": 110.25,
                    "change_pct": 0.44,
                },
                "india_vix": {
                    "name": "India VIX",
                    "last": 12.95,
                    "change": 0.29,
                    "change_pct": 2.29,
                },
                "mainboard": {
                    "total": 2654,
                    "advances": 978,
                    "declines": 1635,
                    "unchanged": 41,
                },
                "equity_indices": None,
                "warnings": [],
                "not_available": [],
            },
            "same_session": True,
            "explanation": "NSE market breadth data for the day.",
            "warnings": [],
            "source": "NSE market breadth and market wrap",
            "disclaimer": "Test disclaimer",
        }
        with patch(
            "src.research.run_research",
            new_callable=AsyncMock,
            return_value=(report, {}, None, "reports\\market_breadth.json"),
        ) as run_research:
            app = AppTest.from_file(
                str(Path(__file__).resolve().parents[1] / "streamlit_app.py")
            ).run()
            app.pills[0].set_value("Today's breadth & sentiment").run()
            self.assertEqual(app.text_area(key="research_question").value, query)
            app.button(key="analyse_button").click().run()

            self.assertFalse(app.exception)
            self.assertFalse(app.error)
            self.assertEqual(app.subheader[0].value, "Market breadth and sentiment")
            self.assertEqual(len(app.echarts_chart), 1)
            app.segmented_control[0].set_value("Table").run()
            self.assertEqual(len(app.dataframe), 1)

        run_research.assert_awaited_once_with(query, None, 365)

    def test_analysis_runs_without_company_selection(self):
        query = "Show market performance over the last 3 months"
        report = {
            "report_type": "market_screen",
            "explanation": "No individual company was specified.",
            "scanned_count": 1,
            "universe_count": 1,
            "outperformers": [],
            "comparisons": [
                {
                    "company_name": "Tata Consultancy Services Ltd.",
                    "symbol": "TCS",
                    "stock_return_pct": 10.0,
                    "nifty_return_pct": 5.0,
                    "outperformance_pct_points": 5.0,
                    "warnings": [],
                }
            ],
            "date_range": {"from": "2026-09-28", "to": "2026-12-28"},
            "period_months": 3,
            "constituents_url": "https://example.test/constituents.csv",
            "nifty_return_pct": 5.0,
            "failures": [],
            "disclaimer": "Test disclaimer",
        }
        with patch(
            "src.research.run_research",
            new_callable=AsyncMock,
            return_value=(report, {}, None, "reports\\market.json"),
        ) as run_research:
            app_path = Path(__file__).resolve().parents[1] / "streamlit_app.py"
            app = AppTest.from_file(str(app_path)).run()
            app.text_area(key="research_question").set_value(query)
            app.button(key="analyse_button").click().run()

        self.assertFalse(app.exception)
        self.assertFalse(app.error)
        self.assertEqual(app.subheader[0].value, "Nifty 50 market-wide performance")
        run_research.assert_awaited_once_with(query, None, 365)

    def test_generic_nse_tool_result_renders_data(self):
        query = "What corporate actions did TCS announce?"
        report = {
            "report_type": "nse_tool_result",
            "tool_used": {"server": "bhavcopy", "name": "get_corporate_actions"},
            "arguments": {"symbol": "TCS"},
            "data": [{"symbol": "TCS", "purpose": "Dividend", "date": "2026-12-01"}],
            "explanation": "NSE returned 1 record.",
            "disclaimer": "Test disclaimer",
        }
        with patch(
            "src.research.run_research",
            new_callable=AsyncMock,
            return_value=(report, {}, None, "reports\\nse_data.json"),
        ) as run_research:
            app = AppTest.from_file(
                str(Path(__file__).resolve().parents[1] / "streamlit_app.py")
            ).run()
            app.text_area(key="research_question").set_value(query)
            app.button(key="analyse_button").click().run()

        self.assertFalse(app.exception)
        self.assertEqual(app.subheader[0].value, "NSE data response")
        self.assertEqual(len(app.dataframe), 1)
        run_research.assert_awaited_once_with(query, None, 365)

    def test_partial_historical_coverage_warning_is_visible(self):
        query = "Show MPIMANIPAL historical performance"
        warning = (
            "MPIMANIPAL: requested history starts 2025-12-31, but NSE returned "
            "records only from 2026-12-29 to 2026-12-29. Metrics cover the 1 "
            "available trading session(s) only."
        )
        report = {
            "metrics": {
                "MPIMANIPAL": {
                    "latest_close": 299.3,
                    "cumulative_return_pct": 0.0,
                    "latest_sma20": 299.3,
                    "latest_sma50": 299.3,
                    "volume_change_pct": None,
                }
            },
            "warnings": [warning],
            "explanation": "Historical summary.",
        }
        with patch(
            "src.research.run_research",
            new_callable=AsyncMock,
            return_value=(report, {}, None, "reports\\partial_history.json"),
        ) as run_research:
            app = AppTest.from_file(
                str(Path(__file__).resolve().parents[1] / "streamlit_app.py")
            ).run()
            app.text_area(key="research_question").set_value(query)
            app.button(key="analyse_button").click().run()

        self.assertFalse(app.exception)
        self.assertTrue(any(item.value == warning for item in app.warning))
        run_research.assert_awaited_once_with(query, None, 365)

    def test_market_status_renders_without_raw_nse_payload(self):
        query = "Is NSE market currently open or closed?"
        report = {
            "report_type": "market_status",
            "tool_used": {"server": "market", "name": "cm_get_open_bell"},
            "status": "Closed",
            "as_of": "29-Dec-2026 15:40:00",
            "checked_at": "29-Dec-2026 16:00:00 IST",
            "live": False,
            "data": {
                "live": False,
                "nseTimestamp": "29-Dec-2026 15:40:00",
                "data": [{"index": "NIFTY 50"}],
            },
            "explanation": "The regular NSE market session is over.",
            "disclaimer": "Test disclaimer",
        }
        with patch(
            "src.research.run_research",
            new_callable=AsyncMock,
            return_value=(report, {}, None, "reports\\nse_data.json"),
        ):
            app = AppTest.from_file(
                str(Path(__file__).resolve().parents[1] / "streamlit_app.py")
            ).run()
            app.text_area(key="research_question").set_value(query)
            app.button(key="analyse_button").click().run()

        self.assertFalse(app.exception)
        self.assertEqual(app.subheader[0].value, "NSE market status")
        self.assertEqual(app.metric[0].value, "Closed")
        self.assertEqual(len(app.dataframe), 0)
        self.assertEqual(len(app.json), 0)

    def test_generic_nested_market_rows_render_as_a_table(self):
        query = "Show the top 1 gainer today"
        report = {
            "report_type": "nse_tool_result",
            "tool_used": {"server": "market", "name": "nse_get_market_movers"},
            "arguments": {"indexName": "", "limit": 1},
            "data": {
                "gainers": [{"symbol": "ABC", "change_pct": 3.2}],
                "gainersUpdatedAt": "2026-12-28T15:30:00+05:30",
            },
            "explanation": "NSE returned 1 gainer for this question.",
            "disclaimer": "Test disclaimer",
        }
        with patch(
            "src.research.run_research",
            new_callable=AsyncMock,
            return_value=(report, {}, None, "reports\\nse_data.json"),
        ):
            app = AppTest.from_file(
                str(Path(__file__).resolve().parents[1] / "streamlit_app.py")
            ).run()
            app.text_area(key="research_question").set_value(query)
            app.button(key="analyse_button").click().run()

        self.assertFalse(app.exception)
        self.assertEqual(len(app.dataframe), 1)
        self.assertEqual(
            app.dataframe[0].value.iloc[0]["symbol"],
            "https://www.nseindia.com/get-quotes/equity?symbol=ABC",
        )

    def test_both_market_directions_render_as_separate_tables(self):
        query = "Give me top 5 gainers and losers on NSE"
        report = {
            "report_type": "nse_tool_result",
            "tool_used": {"server": "market", "name": "nse_get_market_movers"},
            "arguments": {"indexName": "", "limit": 5},
            "data": {
                "gainers": [{"symbol": "ABC", "perChange": 3.2}],
                "losers": [{"symbol": "XYZ", "perChange": -2.1}],
            },
            "explanation": "NSE returned 1 gainers and 1 losers for this question.",
            "disclaimer": "Test disclaimer",
        }
        with patch(
            "src.research.run_research",
            new_callable=AsyncMock,
            return_value=(report, {}, None, "reports\\nse_data.json"),
        ):
            app = AppTest.from_file(
                str(Path(__file__).resolve().parents[1] / "streamlit_app.py")
            ).run()
            app.text_area(key="research_question").set_value(query)
            app.button(key="analyse_button").click().run()

        self.assertFalse(app.exception)
        self.assertEqual(len(app.dataframe), 2)
        self.assertEqual(
            [frame.value.iloc[0]["symbol"] for frame in app.dataframe],
            [
                "https://www.nseindia.com/get-quotes/equity?symbol=ABC",
                "https://www.nseindia.com/get-quotes/equity?symbol=XYZ",
            ],
        )

    def test_multiple_index_quotes_render_as_a_table_instead_of_json(self):
        query = "What are the current values of NIFTY 50 and BANK Nifty"
        report = {
            "report_type": "nse_tool_result",
            "tool_used": {"server": "market", "name": "cm_get_index_quote"},
            "arguments": {"indexNames": ["NIFTY 50", "NIFTY BANK"]},
            "data": {
                "nseTimestamp": "2026-12-29 15:50",
                "indices": [
                    {"indexName": "NIFTY 50", "last": 25274.85},
                    {"indexName": "NIFTY BANK", "last": 62849.75},
                ],
            },
            "explanation": (
                "Current NSE index values — NIFTY 50: 25274.85, "
                "NIFTY BANK: 62849.75."
            ),
            "disclaimer": "Test disclaimer",
        }
        with patch(
            "src.research.run_research",
            new_callable=AsyncMock,
            return_value=(report, {}, None, "reports\\nse_data.json"),
        ):
            app = AppTest.from_file(
                str(Path(__file__).resolve().parents[1] / "streamlit_app.py")
            ).run()
            app.text_area(key="research_question").set_value(query)
            app.button(key="analyse_button").click().run()

        self.assertFalse(app.exception)
        self.assertEqual(len(app.dataframe), 1)
        self.assertEqual(
            app.dataframe[0].value["indexName"].tolist(),
            ["NIFTY 50", "NIFTY BANK"],
        )
        self.assertEqual(app.dataframe[0].value["last"].tolist(), [25274.85, 62849.75])
        self.assertEqual(len(app.json), 0)

    def test_investment_recommendation_does_not_render_raw_market_payload(self):
        app = AppTest.from_file(
            str(Path(__file__).resolve().parents[1] / "streamlit_app.py")
        ).run()
        app.text_area(key="research_question").set_value(
            "Give me stocks worth investing today"
        )
        app.button(key="analyse_button").click().run()

        self.assertFalse(app.exception)
        self.assertEqual(app.subheader[0].value, "Factual NSE research")
        self.assertIn("can't identify stocks as worth investing", app.info[0].value)
        self.assertEqual(len(app.dataframe), 0)
        self.assertEqual(len(app.json), 0)

    def test_unsupported_question_displays_no_fallback_message(self):
        query = "What is the weather in Mumbai tomorrow?"
        with patch(
            "src.research.run_research",
            new_callable=AsyncMock,
            side_effect=ValueError("I couldn't match this question to a live NSE data tool."),
        ):
            app = AppTest.from_file(
                str(Path(__file__).resolve().parents[1] / "streamlit_app.py")
            ).run()
            app.text_area(key="research_question").set_value(query)
            app.button(key="analyse_button").click().run()

        self.assertFalse(app.exception)
        self.assertTrue(app.error)
        self.assertIn("live NSE data tool", app.error[0].value)
        self.assertFalse(app.subheader)


if __name__ == "__main__":
    unittest.main()
