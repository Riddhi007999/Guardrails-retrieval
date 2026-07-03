from __future__ import annotations

import unittest

from guardrails_retrieval.normalization import canonicalize_tag, expand_tag_aliases


class NormalizationTests(unittest.TestCase):
    def test_maps_financial_service_aliases_to_canonical_values(self) -> None:
        self.assertEqual(canonicalize_tag("banking_financial_services"), "financial_services")
        self.assertEqual(canonicalize_tag("digital_lending_fintech"), "fintech")

    def test_expands_query_tags_for_retrieval_matching(self) -> None:
        expanded = expand_tag_aliases(["financial_services", "lending", "payments"])

        self.assertIn("financial_services", expanded)
        self.assertIn("banking_financial_services", expanded)
        self.assertIn("digital_lending_apps", expanded)
        self.assertIn("credit_cards_payments", expanded)
        self.assertIn("payment_settlement_systems", expanded)


if __name__ == "__main__":
    unittest.main()
