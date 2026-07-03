from __future__ import annotations

import unittest

from guardrails_retrieval.features import compute_chunk_features


class RetrievalFeatureTests(unittest.TestCase):
    def test_marks_actionable_marketing_rule_features(self) -> None:
        features = compute_chunk_features(
            section_title="Advertising and Disclosure Requirements",
            section_path=["Chapter I", "Advertising"],
            chunk_text="Advertisements must clearly disclose the annual percentage rate and shall not mislead borrowers.",
            context_text="",
        )

        self.assertTrue(features["has_marketing_terms"])
        self.assertTrue(features["has_prohibition_terms"])
        self.assertTrue(features["has_disclosure_terms"])
        self.assertTrue(features["has_claim_terms"])
        self.assertFalse(features["section_is_admin"])
        self.assertGreater(features["communication_relevance_score"], 0.6)

    def test_penalizes_definition_and_admin_sections(self) -> None:
        features = compute_chunk_features(
            section_title="Definitions and Administrative Powers",
            section_path=["Chapter I", "Definitions"],
            chunk_text="For the purposes of these rules, authority means the designated administrative officer.",
            context_text="The authority may inspect records and prescribe forms.",
        )

        self.assertFalse(features["has_marketing_terms"])
        self.assertFalse(features["has_disclosure_terms"])
        self.assertTrue(features["section_is_definition"])
        self.assertTrue(features["section_is_admin"])
        self.assertLess(features["communication_relevance_score"], 0.3)


if __name__ == "__main__":
    unittest.main()
