import unittest

from src.nse_data import normalize_governance_announcements


class GovernanceAnnouncementTests(unittest.TestCase):
    def test_filters_by_issue_terms_and_symbol(self):
        payload = [
            {
                "symbol": "TCS",
                "sm_name": "Tata Consultancy Services Limited",
                "an_dt": "01-Dec-2026 10:00:00",
                "sort_date": "2026-12-01 10:00:00",
                "desc": "Updates",
                "attchmntText": "TCS launches a digital governance platform.",
                "voiceSummary": "The company is refining a digital governance tool.",
            },
            {
                "symbol": "TCS",
                "sm_name": "Tata Consultancy Services Limited",
                "an_dt": "02-Dec-2026 10:00:00",
                "sort_date": "2026-12-02 10:00:00",
                "desc": "Regulatory Action",
                "attchmntText": "NSE reports a fine for non-compliance.",
                "voiceSummary": "The company disclosed a regulatory penalty.",
                "attchmntFile": "https://nsearchives.nseindia.com/corporate/filing.pdf",
            },
            {
                "symbol": "TCS",
                "desc": "Updates",
                "attchmntText": "TCS made a disclosure.",
                "voiceSummary": "A whistleblower complaint alleges fraud.",
                "sort_date": "2026-12-03 10:00:00",
            },
            {
                "symbol": "INFY",
                "desc": "Regulatory Action",
                "attchmntText": "A fraud investigation was disclosed.",
            },
        ]

        result = normalize_governance_announcements(payload, "TCS")

        self.assertEqual(result["announcements_checked"], 4)
        self.assertEqual(result["matches_found"], 2)
        disclosure = result["disclosures"][0]
        self.assertEqual(disclosure["matched_terms"], ["fraud", "whistleblower"])
        self.assertEqual(disclosure["summary_source"], "NSE-provided summary")
        self.assertTrue(
            result["disclosures"][1]["filing_url"].startswith(
                "https://nsearchives.nseindia.com/"
            )
        )

    def test_rejects_non_nse_attachment_url(self):
        payload = [
            {
                "symbol": "TCS",
                "desc": "Regulatory Action",
                "attchmntText": "A fraud investigation was disclosed.",
                "attchmntFile": "https://example.com/filing.pdf",
            }
        ]

        result = normalize_governance_announcements(payload, "TCS")

        self.assertIsNone(result["disclosures"][0]["filing_url"])

    def test_rejects_unexpected_payload(self):
        with self.assertRaisesRegex(ValueError, "was not a list"):
            normalize_governance_announcements({"data": []}, "TCS")
