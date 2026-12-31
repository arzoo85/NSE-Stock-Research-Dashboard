import tempfile
import unittest
from datetime import date
from unittest.mock import patch

from src.research import run_turnover_screen


class TurnoverScreenTests(unittest.IsolatedAsyncioTestCase):
    async def test_returns_five_ranked_stocks_from_daily_value_feed(self):
        tool = {
            "server": "bhavcopy",
            "name": "get_top_by_volume",
            "description": "Get top NSE stocks sorted by value (turnover in rupees).",
            "inputSchema": {
                "type": "object",
                "required": ["date", "n", "sortBy"],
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
                },
            },
        }
        volume_analysis_tool = {
            "server": "bhavcopy",
            "name": "get_volume_analysis",
            "description": "Analyse trading volume trends for one NSE stock.",
            "inputSchema": {
                "properties": {
                    "symbol": {"type": "string"},
                    "days": {"type": "integer"},
                }
            },
        }

        class FakeConnection:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def list_tools(self):
                return [volume_analysis_tool, tool]

            async def call_tool(self, server, name, arguments):
                self.last_arguments=arguments
                return {
                    "date": "2026-12-28",
                    "requested_date": arguments["date"],
                    "stocks": [
                        {
                            "symbol": f"STOCK{rank}",
                            "traded_value": value,
                            "volume": 1000,
                            "series": "EQ",
                        }
                        for rank,value in enumerate((600,500,400,300,200,100),start=1)
                    ],
                }

        connection=FakeConnection()
        with tempfile.TemporaryDirectory() as reports_dir:
            with (
                patch("src.research.NSEConnection",return_value=connection),
                patch("src.research.REPORTS_DIR",reports_dir),
            ):
                report,_,_,path=await run_turnover_screen(
                    "Which stocks had the highest turnover on Dec 28 2026?",
                    date(2026,12,28),
                    date(2026,12,28),
                )

        self.assertEqual(connection.last_arguments["date"],"2026-12-28")
        self.assertEqual(connection.last_arguments["sortBy"],"value")
        self.assertEqual(connection.last_arguments["n"],50)
        self.assertEqual(len(report["stocks"]),5)
        self.assertEqual(
            [stock["symbol"] for stock in report["stocks"]],
            ["STOCK1","STOCK2","STOCK3","STOCK4","STOCK5"],
        )
        self.assertIn("not an exhaustive monthly",report["explanation"])
        self.assertTrue(path)


if __name__=="__main__":
    unittest.main()
