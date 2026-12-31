import tempfile
import unittest
from datetime import date,timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from src.nse_data import fetch_symbol
from src.research import run_historical_research,run_research
from src.query_parser import parse_turnover_date_range


class MarketWideResearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_market_breadth_prompt_uses_dedicated_research(self):
        query = "Analyse today's market breadth and sentiment"
        with patch(
            "src.research.run_market_breadth",
            new_callable=AsyncMock,
        ) as run_breadth:
            await run_research(query, None, 365)

        run_breadth.assert_awaited_once_with(query)

    async def test_explicit_market_performance_uses_market_wide_nifty_screen(self):
        query = "Show market performance over the last 3 months"
        with patch(
            "src.research.run_benchmark_screen",
            new_callable=AsyncMock,
        ) as run_screen:
            await run_research(query, None, 365)

        run_screen.assert_awaited_once_with(query, 3, include_all=True)

    async def test_unusual_volume_prompt_uses_live_volume_screen(self):
        query = "Identify stocks witnessing unusual volume activity"
        with patch(
            "src.research.run_unusual_volume_screen",
            new_callable=AsyncMock,
        ) as run_screen:
            await run_research(query, None, 365)

        run_screen.assert_awaited_once_with(query, None)

    async def test_52_week_high_prompt_uses_live_equity_screen(self):
        query = "Find stocks approaching 52 week high"
        with patch(
            "src.research.run_52_week_high_screen",
            new_callable=AsyncMock,
        ) as run_screen:
            await run_research(query, None, 365)

        run_screen.assert_awaited_once_with(query, None)

    async def test_company_52_week_high_prompt_keeps_the_company(self):
        query = "Is TCS near its 52-week high?"
        with patch(
            "src.research.run_52_week_high_screen",
            new_callable=AsyncMock,
        ) as run_screen:
            await run_research(query, None, 365)

        run_screen.assert_awaited_once_with(query, ["TCS"])

    async def test_company_unusual_volume_prompt_keeps_the_company(self):
        query = "Analyze unusual volume for TCS"
        with patch(
            "src.research.run_unusual_volume_screen",
            new_callable=AsyncMock,
        ) as run_screen:
            await run_research(query, None, 365)

        run_screen.assert_awaited_once_with(query, ["TCS"])

    async def test_explicit_outperformance_prompt_keeps_outperformer_filter(self):
        query = "Identify stocks outperforming Nifty in the last 3 months"
        with patch(
            "src.research.run_benchmark_screen",
            new_callable=AsyncMock,
        ) as run_screen:
            await run_research(query, None, 365)

        run_screen.assert_awaited_once_with(query, 3)

    async def test_recognized_company_history_keeps_existing_analysis_path(self):
        query = "Show TCS historical performance"
        with patch(
            "src.research.run_historical_research",
            new_callable=AsyncMock,
        ) as run_history:
            await run_research(query, None, 365)

        run_history.assert_awaited_once_with(query, ["TCS"], 365)

    async def test_market_wide_turnover_prompt_uses_period_screen(self):
        query = "Which stock showed highest turnover for Dec 2026"
        start_date,end_date=parse_turnover_date_range(query)
        with patch(
            "src.research.run_turnover_screen",
            new_callable=AsyncMock,
        ) as run_screen:
            await run_research(query, None, 365)

        run_screen.assert_awaited_once_with(query,start_date,end_date,None)

    async def test_unmatched_question_does_not_fall_back_to_nifty(self):
        query = "What is the weather in Mumbai tomorrow?"

        class FakeConnection:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def list_tools(self):
                return [{
                    "server": "bhavcopy",
                    "name": "get_market_breadth",
                    "description": "Get NSE market breadth for a trading date.",
                    "inputSchema": {},
                }]

        with patch(
            "src.research.NSEConnection",
            return_value=FakeConnection(),
        ):
            with self.assertRaisesRegex(ValueError, "couldn't match"):
                await run_research(query, None, 365)

    async def test_investment_recommendation_returns_safe_factual_alternatives(self):
        query = "Is TCS a good buy?"

        with tempfile.TemporaryDirectory() as reports_dir:
            with patch("src.research.REPORTS_DIR", reports_dir):
                report, frames, comparison, path = await run_research(
                    query,
                    None,
                    365,
                )

        self.assertEqual(report["report_type"], "investment_advice_boundary")
        self.assertIn("can't identify stocks as worth investing", report["explanation"])
        self.assertTrue(report["alternatives"])
        self.assertEqual(frames, {})
        self.assertIsNone(comparison)
        self.assertTrue(path)

class HistoricalNseHistoryTests(unittest.IsolatedAsyncioTestCase):
    def _history_tool(self):
        return {
            "server":"bhavcopy",
            "name":"get_stock_history",
            "inputSchema":{
                "required":["symbol","months","endDate"],
                "properties":{
                    "symbol":{"type":"string"},
                    "months":{"type":"integer"},
                    "endDate":{"type":"string"},
                },
            },
        }

    async def test_missing_older_chunk_keeps_available_data_and_warns(self):
        today=date.today()
        history_tool=self._history_tool()
        first_response=SimpleNamespace(
            isError=False,
            structuredContent={
                "symbol":"MPIMANIPAL",
                "data":[{
                    "symbol":"MPIMANIPAL",
                    "date":(today-timedelta(days=1)).isoformat(),
                    "close":299.3,
                    "volume":1000,
                }],
                "next_end_date":(today-timedelta(days=100)).isoformat(),
            },
        )
        older_chunk_error=SimpleNamespace(
            isError=False,
            structuredContent={
                "error":"Symbol not found: MPIMANIPAL",
                "hint":"Use search_symbols tool to find valid symbols",
            },
        )

        class FakeConnection:
            def __init__(self):
                self.calls=[]

            async def __aenter__(self):
                return self

            async def __aexit__(self,*_args):
                return None

            async def list_tools(self):
                return [history_tool]

            async def call_tool(self,server,name,arguments):
                self.calls.append((server,name,arguments))
                return [first_response,older_chunk_error][len(self.calls)-1]

        connection=FakeConnection()
        with tempfile.TemporaryDirectory() as reports_dir:
            with (
                patch("src.research.NSEConnection",return_value=connection),
                patch("src.research.REPORTS_DIR",reports_dir),
                patch("src.research.select_tool_with_llm",return_value=None),
                patch("src.research.explain_with_llm",return_value="Historical summary."),
            ):
                report,frames,_,_=await run_historical_research(
                    "Show MPIMANIPAL historical performance",
                    ["MPIMANIPAL"],
                    365,
                )

        self.assertEqual(len(connection.calls),2)
        self.assertEqual(len(frames["MPIMANIPAL"]),1)
        self.assertEqual(report["metrics"]["MPIMANIPAL"]["observations"],1)
        self.assertIn("Metrics cover the 1 available trading session(s) only.",report["warnings"][0])

    async def test_symbol_not_found_on_first_chunk_still_fails(self):
        history_tool=self._history_tool()
        error_response=SimpleNamespace(
            isError=False,
            structuredContent={"error":"Symbol not found: INVALID"},
        )

        class FakeConnection:
            async def list_tools(self):
                return [history_tool]

            async def call_tool(self,*_args):
                return error_response

            async def __aenter__(self):
                return self

            async def __aexit__(self,*_args):
                return None

        async with FakeConnection() as connection:
            with self.assertRaisesRegex(ValueError,"Symbol not found: INVALID"):
                await fetch_symbol(
                    "INVALID",
                    365,
                    connection,
                    await connection.list_tools(),
                )


if __name__ == "__main__":
    unittest.main()
