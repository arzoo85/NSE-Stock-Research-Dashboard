import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
from unittest.mock import patch

from src.agent import (
    build_nse_tool_arguments,
    is_market_status_query,
    requested_current_index_names,
    select_nse_data_tool,
)
from src.research import (
    _company_search_term,
    _filter_dynamic_payload,
    _market_status_summary,
    ResearchInputError,
    run_research,
    run_selected_stock_quote,
)


class DynamicNseToolTests(unittest.TestCase):
    def test_extracts_company_name_from_free_form_question(self):
        self.assertEqual(
            _company_search_term("How volatile is Tata Steel over last month?"),
            "tata steel",
        )

    def test_selects_tool_from_live_catalogue_descriptions(self):
        tools = [
            {
                "server": "bhavcopy",
                "name": "get_volatility",
                "description": "Calculate historical volatility for an NSE stock.",
                "inputSchema": {
                    "type": "object",
                    "required": ["symbol", "days"],
                    "properties": {
                        "symbol": {"type": "string"},
                        "days": {"type": "integer", "minimum": 10, "maximum": 252},
                    },
                },
            },
            {
                "server": "bhavcopy",
                "name": "get_index_history",
                "description": "Get daily history for an NSE index.",
                "inputSchema": {"type": "object", "properties": {}},
            },
        ]

        selected = select_nse_data_tool(
            "How volatile is TATASTEEL over the last month?",
            tools,
            ["TATASTEEL"],
        )

        self.assertEqual(selected["name"], "get_volatility")

    def test_turnover_question_matches_live_traded_value_schema(self):
        tools = [
            {
                "server": "bhavcopy",
                "name": "get_volume_analysis",
                "description": "Analyse trading volume trends for one NSE stock.",
                "inputSchema": {
                    "properties": {
                        "symbol": {"type": "string"},
                        "days": {"type": "integer"},
                    }
                },
            },
            {
                "server": "bhavcopy",
                "name": "get_top_by_volume",
                "description": (
                    "Get the top NSE stocks sorted by volume or value "
                    "(turnover in rupees)."
                ),
                "inputSchema": {
                    "properties": {
                        "date": {
                            "type": "string",
                            "description": "Trading date",
                        },
                        "n": {
                            "type": "integer",
                            "description": "Number of stocks; Max: 50",
                        },
                        "sortBy": {
                            "type": "string",
                            "description": "Sort metric: volume or value (turnover)",
                        },
                    }
                },
            },
        ]

        selected = select_nse_data_tool(
            "Which stock showed highest turnover for Dec 2026?",
            tools,
        )

        self.assertEqual(selected["name"], "get_top_by_volume")

    def test_builds_schema_valid_arguments_for_top_movers(self):
        tool = {
            "name": "nse_get_market_movers",
            "inputSchema": {
                "type": "object",
                "required": ["indexName", "limit"],
                "properties": {
                    "indexName": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                },
            },
        }

        arguments = build_nse_tool_arguments(tool, "Show top 20 gainers", None, 365)

        self.assertEqual(arguments, {"indexName": "", "limit": 20})
        bank_arguments = build_nse_tool_arguments(
            tool,
            "Show top gainers for Nifty Bank",
            None,
            365,
        )
        self.assertEqual(bank_arguments["indexName"], "BANKNIFTY")

    def test_builds_direction_argument_for_top_movers(self):
        tool = {
            "name": "get_top_movers",
            "inputSchema": {
                "type": "object",
                "required": ["date", "n", "direction"],
                "properties": {
                    "date": {"type": "string"},
                    "n": {"type": "integer"},
                    "direction": {
                        "type": "string",
                        "description": (
                            "Direction: 'gain' for top gainers, "
                            "'loss' for top losers."
                        ),
                    },
                },
            },
        }

        gainers = build_nse_tool_arguments(tool, "Show top 5 gainers on NSE")
        losers = build_nse_tool_arguments(tool, "Show top 5 losers on NSE")

        self.assertEqual(gainers["direction"], "gain")
        self.assertEqual(losers["direction"], "loss")
        self.assertEqual(gainers["n"], 5)
        self.assertEqual(losers["n"], 5)
        with self.assertRaisesRegex(ValueError, "Specify whether"):
            build_nse_tool_arguments(tool, "Show top movers on NSE")

    def test_maps_direction_to_schema_enum_values(self):
        tool = {
            "name": "get_top_movers",
            "inputSchema": {
                "required": ["direction"],
                "properties": {
                    "direction": {
                        "type": "string",
                        "enum": ["gainers", "losers"],
                    },
                },
            },
        }

        arguments = build_nse_tool_arguments(tool, "Show the top losers")

        self.assertEqual(arguments, {"direction": "losers"})

    def test_current_values_for_multiple_indices_select_exact_index_quote_tool(self):
        quote_tool = {
            "server": "market",
            "name": "cm_get_index_quote",
            "description": "Get the full live quote for one NSE index by exact name.",
            "inputSchema": {
                "type": "object",
                "required": ["indexName"],
                "properties": {"indexName": {"type": "string"}},
            },
        }
        query = "What are the current values of NIFTY 50 and BANK Nifty"

        self.assertEqual(
            requested_current_index_names(query),
            ["Nifty 50", "Nifty Bank"],
        )
        self.assertEqual(
            requested_current_index_names(
                "What are the Nifty 50 bank 50 current values"
            ),
            ["Nifty 50", "Nifty Bank"],
        )
        self.assertEqual(
            build_nse_tool_arguments(
                quote_tool,
                "What are the bank50 current values",
            ),
            {"indexName": "NIFTY BANK"},
        )
        self.assertEqual(select_nse_data_tool(query, [quote_tool]), quote_tool)
        self.assertEqual(
            build_nse_tool_arguments(
                quote_tool,
                "Current value of Nifty Bank",
            ),
            {"indexName": "NIFTY BANK"},
        )

    def test_unrelated_question_does_not_select_an_arbitrary_tool(self):
        tools = [
            {
                "server": "bhavcopy",
                "name": "get_market_mood",
                "description": "Read NSE market mood, breadth and VIX.",
                "inputSchema": {},
            }
        ]

        self.assertIsNone(select_nse_data_tool("Weather forecast for Mumbai", tools))

    def test_q3_results_question_does_not_match_incidental_index_result_wording(self):
        index_tool = {
            "server": "market",
            "name": "cm_get_live_indices",
            "description": (
                "Get the latest live values of NSE indices. "
                "Pass a group to narrow the result."
            ),
            "inputSchema": {
                "required": ["group", "nameFilter"],
                "properties": {
                    "group": {"type": "string"},
                    "nameFilter": {"type": "string"},
                },
            },
        }

        self.assertIsNone(
            select_nse_data_tool(
                "Tell me the Q3 result of Infy",
                [index_tool],
                ["INFY"],
            )
        )

    def test_q3_results_question_matches_a_live_quarterly_results_tool(self):
        results_tool = {
            "server": "bhavcopy",
            "name": "get_quarterly_results",
            "description": "Get quarterly financial results for an NSE company.",
            "inputSchema": {"properties": {"symbol": {"type": "string"}}},
        }

        self.assertEqual(
            select_nse_data_tool(
                "Tell me the Q3 result of Infy",
                [results_tool],
                ["INFY"],
            ),
            results_tool,
        )

    def test_company_valuation_question_does_not_return_index_valuation(self):
        tools = [
            {
                "server": "bhavcopy",
                "name": "get_index_valuation",
                "description": "Get P/E and P/B valuation ratios for an NSE index.",
                "inputSchema": {},
            },
            {
                "server": "market",
                "name": "nse_get_market_movers",
                "description": "Get top gaining and losing NSE stocks.",
                "inputSchema": {},
            },
        ]

        self.assertIsNone(
            select_nse_data_tool("Which stocks have the highest P/E ratio?", tools)
        )

    def test_market_cause_question_uses_closing_bell_data(self):
        closing_bell = {"name": "cm_get_closing_bell"}
        tools = [closing_bell, {"name": "get_stock_vs_index"}]

        selected = select_nse_data_tool("Explain why the market moved today", tools)

        self.assertEqual(selected, closing_bell)

    def test_market_status_question_uses_open_bell_feed(self):
        open_bell = {
            "server": "market",
            "name": "cm_get_open_bell",
            "inputSchema": {},
        }
        tools = [open_bell, {"server": "market", "name": "cm_get_live_indices"}]
        query = "Is NSE market currently open or closed?"

        self.assertTrue(is_market_status_query(query))
        self.assertEqual(select_nse_data_tool(query, tools), open_bell)
        self.assertIsNone(select_nse_data_tool(query, []))

    def test_market_movers_response_keeps_only_the_requested_direction(self):
        data = {
            "gainers": [{"symbol": "ABC"}],
            "losers": [{"symbol": "XYZ"}],
            "asOf": "2026-12-28",
        }

        filtered = _filter_dynamic_payload(
            "Show the top gainers today",
            {"name": "nse_get_market_movers"},
            data,
        )

        self.assertEqual(filtered, {"gainers": [{"symbol": "ABC"}], "asOf": "2026-12-28"})

    def test_market_status_uses_live_flag_only_during_regular_session(self):
        ist = timezone(timedelta(hours=5, minutes=30))
        during_session = datetime(2026, 12, 29, 10, 0, tzinfo=ist)
        after_close = datetime(2026, 12, 29, 16, 0, tzinfo=ist)

        self.assertEqual(
            _market_status_summary({"live": True}, during_session)["status"],
            "Open",
        )
        self.assertEqual(
            _market_status_summary({"live": False}, during_session)["status"],
            "Unconfirmed",
        )
        self.assertEqual(
            _market_status_summary({"live": True}, after_close)["status"],
            "Closed",
        )


class DynamicNseResearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_single_direction_mover_queries_pass_direction_to_nse(self):
        top_movers_tool = {
            "server": "bhavcopy",
            "name": "get_top_movers",
            "description": "Get the top N gaining or losing NSE stocks on a date.",
            "inputSchema": {
                "required": ["date", "n", "direction"],
                "properties": {
                    "date": {"type": "string"},
                    "n": {"type": "integer"},
                    "direction": {
                        "type": "string",
                        "description": (
                            "Direction: 'gain' for top gainers, "
                            "'loss' for top losers."
                        ),
                    },
                },
            },
        }

        class FakeConnection:
            def __init__(self):
                self.calls = []

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def list_tools(self):
                return [top_movers_tool]

            async def call_tool(self, server, name, arguments):
                self.calls.append((server, name, arguments))
                return SimpleNamespace(
                    isError=False,
                    structuredContent=[{"symbol": "ABC"}],
                )

        connection = FakeConnection()
        with tempfile.TemporaryDirectory() as reports_dir:
            with (
                patch("src.research.NSEConnection", return_value=connection),
                patch("src.research.REPORTS_DIR", reports_dir),
            ):
                for query in (
                    "Show top 5 gainers on NSE",
                    "Show top 5 losers on NSE",
                ):
                    await run_research(query)

        self.assertEqual(len(connection.calls), 2)
        self.assertEqual(
            [call[2]["direction"] for call in connection.calls],
            ["gain", "loss"],
        )
        self.assertEqual([call[2]["n"] for call in connection.calls], [5, 5])

    async def test_market_status_query_returns_plain_status_report(self):
        open_bell_tool = {
            "server": "market",
            "name": "cm_get_open_bell",
            "inputSchema": {"properties": {}},
        }

        class FakeConnection:
            def __init__(self):
                self.calls = []

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def list_tools(self):
                return [open_bell_tool]

            async def call_tool(self, server, name, arguments):
                self.calls.append((server, name, arguments))
                return SimpleNamespace(
                    isError=False,
                    structuredContent={
                        "live": False,
                        "nseTimestamp": "29-Dec-2026 15:40:00",
                        "data": [{"index": "NIFTY 50"}],
                    },
                )

        connection = FakeConnection()
        ist = timezone(timedelta(hours=5, minutes=30))
        after_close = datetime(2026, 12, 29, 16, 0, tzinfo=ist)
        with tempfile.TemporaryDirectory() as reports_dir:
            with (
                patch("src.research.NSEConnection", return_value=connection),
                patch("src.research.REPORTS_DIR", reports_dir),
                patch("src.research._current_nse_time", return_value=after_close),
            ):
                report, _, _, _ = await run_research(
                    "Is NSE market currently open or closed?"
                )

        self.assertEqual(
            connection.calls,
            [("market", "cm_get_open_bell", {})],
        )
        self.assertEqual(report["report_type"], "market_status")
        self.assertEqual(report["status"], "Closed")
        self.assertEqual(report["as_of"], "29-Dec-2026 15:40:00")
        self.assertNotIn("Available fields", report["explanation"])

    async def test_both_market_directions_use_tool_that_returns_both_lists(self):
        directional_tool = {
            "server": "bhavcopy",
            "name": "get_top_movers",
            "description": "Get the top NSE stocks gaining or losing.",
            "inputSchema": {
                "required": ["date", "n", "direction"],
                "properties": {
                    "date": {"type": "string"},
                    "n": {"type": "integer"},
                    "direction": {"type": "string"},
                },
            },
        }
        combined_tool = {
            "server": "market",
            "name": "nse_get_market_movers",
            "description": (
                "PRIMARY TOOL for top gainers and top losers on NSE."
            ),
            "inputSchema": {
                "required": ["indexName", "limit"],
                "properties": {
                    "indexName": {"type": "string"},
                    "limit": {"type": "integer"},
                },
            },
        }

        class FakeConnection:
            def __init__(self):
                self.calls = []

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def list_tools(self):
                return [directional_tool, combined_tool]

            async def call_tool(self, server, name, arguments):
                self.calls.append((server, name, arguments))
                return SimpleNamespace(
                    isError=False,
                    structuredContent={
                        "gainers": [
                            {"symbol": f"GAINER{i}"} for i in range(5)
                        ],
                        "losers": [
                            {"symbol": f"LOSER{i}"} for i in range(5)
                        ],
                    },
                )

        connection = FakeConnection()
        with tempfile.TemporaryDirectory() as reports_dir:
            with (
                patch("src.research.NSEConnection", return_value=connection),
                patch("src.research.REPORTS_DIR", reports_dir),
            ):
                report, _, _, _ = await run_research(
                    "Give me top 5 gainers and losers on NSE"
                )

        self.assertEqual(
            connection.calls,
            [("market", "nse_get_market_movers", {"indexName": "", "limit": 5})],
        )
        self.assertEqual(len(report["data"]["gainers"]), 5)
        self.assertEqual(len(report["data"]["losers"]), 5)
        self.assertEqual(
            report["explanation"],
            "NSE returned 5 gainers and 5 losers for this question.",
        )

    async def test_multiple_current_index_quotes_are_returned_as_rows(self):
        quote_tool = {
            "server": "market",
            "name": "cm_get_index_quote",
            "description": "Get the full live quote for one NSE index by exact name.",
            "inputSchema": {
                "type": "object",
                "required": ["indexName"],
                "properties": {"indexName": {"type": "string"}},
            },
        }

        class FakeConnection:
            def __init__(self):
                self.calls = []

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def list_tools(self):
                return [quote_tool]

            async def call_tool(self, server, name, arguments):
                self.calls.append((server, name, arguments))
                return SimpleNamespace(
                    isError=False,
                    structuredContent={
                        "nseTimestamp": "2026-12-29 15:50",
                        "updatedAt": "2026-12-29T15:50:00+05:30",
                        "group": "derivatives",
                        "index": {
                            "indexName": arguments["indexName"],
                            "last": 25274.85 if arguments["indexName"] == "NIFTY 50" else 62849.75,
                        },
                    },
                )

        connection = FakeConnection()
        with tempfile.TemporaryDirectory() as reports_dir:
            with (
                patch("src.research.NSEConnection", return_value=connection),
                patch("src.research.REPORTS_DIR", reports_dir),
            ):
                report, _, _, _ = await run_research(
                    "What are the current values of NIFTY 50 and BANK Nifty"
                )

        self.assertEqual(
            connection.calls,
            [
                ("market", "cm_get_index_quote", {"indexName": "NIFTY 50"}),
                ("market", "cm_get_index_quote", {"indexName": "NIFTY BANK"}),
            ],
        )
        self.assertEqual(
            report["data"]["indices"],
            [
                {"indexName": "NIFTY 50", "last": 25274.85},
                {"indexName": "NIFTY BANK", "last": 62849.75},
            ],
        )
        self.assertIn("NIFTY 50: 25274.85", report["explanation"])
        self.assertIn("NIFTY BANK: 62849.75", report["explanation"])

    async def test_missing_quarterly_results_tool_reports_unavailable_feed(self):
        index_tool = {
            "server": "market",
            "name": "cm_get_live_indices",
            "description": (
                "Get the latest live values of NSE indices. "
                "Pass a group to narrow the result."
            ),
            "inputSchema": {
                "required": ["group", "nameFilter"],
                "properties": {
                    "group": {"type": "string"},
                    "nameFilter": {"type": "string"},
                },
            },
        }

        class FakeConnection:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def list_tools(self):
                return [index_tool]

            async def call_tool(self, *_args):
                raise AssertionError("An unrelated index tool must not be called.")

        with (
            patch("src.research.NSEConnection", return_value=FakeConnection()),
            patch("src.research.REPORTS_DIR", tempfile.gettempdir()),
        ):
            with self.assertRaisesRegex(
                ResearchInputError,
                "does not currently provide a company quarterly-results tool",
            ):
                await run_research("Tell me the Q3 result of Infy", ["INFY"])

    async def test_selected_stock_quote_calls_catalogue_matched_nse_tool(self):
        quote_tool = {
            "server": "bhavcopy",
            "name": "get_bulk_quote",
            "description": "Get the latest live quote for multiple NSE stocks.",
            "inputSchema": {
                "type": "object",
                "required": ["symbols"],
                "properties": {
                    "symbols": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of NSE stock symbols.",
                    }
                },
            },
        }

        class FakeConnection:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def list_tools(self):
                return [quote_tool]

            async def call_tool(self, server, name, arguments):
                self.called = (server, name, arguments)
                return SimpleNamespace(
                    isError=False,
                    structuredContent={
                        "quotes": [
                            {"symbol": symbol, "last_price": 4000}
                            for symbol in arguments["symbols"]
                        ]
                    },
                )

        connection = FakeConnection()
        with tempfile.TemporaryDirectory() as reports_dir:
            with (
                patch("src.research.NSEConnection", return_value=connection),
                patch("src.research.REPORTS_DIR", reports_dir),
            ):
                report, frames, comparison, path = await run_selected_stock_quote(
                    ["tcs", "INFY"]
                )

        self.assertEqual(connection.called, (
            "bhavcopy",
            "get_bulk_quote",
            {"symbols": ["TCS", "INFY"]},
        ))
        self.assertEqual(report["report_type"], "selected_stock_quote")
        self.assertEqual(report["symbols"], ["TCS", "INFY"])
        self.assertEqual(report["data"]["quotes"][0]["symbol"], "TCS")
        self.assertEqual(frames, {})
        self.assertIsNone(comparison)
        self.assertTrue(path)

    async def test_unrecognized_company_question_uses_matching_live_tool(self):
        tool = {
            "server": "bhavcopy",
            "name": "get_volatility",
            "description": "Calculate historical volatility for an NSE stock.",
            "inputSchema": {
                "type": "object",
                "required": ["symbol", "days"],
                "properties": {
                    "symbol": {"type": "string"},
                    "days": {"type": "integer", "minimum": 10, "maximum": 252},
                },
            },
        }

        class FakeConnection:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def list_tools(self):
                return [tool]

            async def call_tool(self, server, name, arguments):
                self.called = (server, name, arguments)
                return SimpleNamespace(
                    isError=False,
                    structuredContent={
                        "symbol": arguments["symbol"],
                        "volatility_pct": 24.5,
                        "days": arguments["days"],
                    },
                )

        connection = FakeConnection()
        with tempfile.TemporaryDirectory() as reports_dir:
            with (
                patch("src.research.NSEConnection", return_value=connection),
                patch("src.research.REPORTS_DIR", reports_dir),
            ):
                report, frames, comparison, path = await run_research(
                    "How volatile is TATASTEEL over the last month?",
                    ["TATASTEEL"],
                    365,
                )

        self.assertEqual(report["report_type"], "nse_tool_result")
        self.assertEqual(report["tool_used"]["name"], "get_volatility")
        self.assertEqual(connection.called[2], {"symbol": "TATASTEEL", "days": 21})
        self.assertEqual(report["data"]["volatility_pct"], 24.5)
        self.assertEqual(frames, {})
        self.assertIsNone(comparison)
        self.assertTrue(path)


if __name__ == "__main__":
    unittest.main()
