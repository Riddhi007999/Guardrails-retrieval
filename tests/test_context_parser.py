from __future__ import annotations

import unittest
import re

from guardrails_retrieval.models import RetrievalRequest
from guardrails_retrieval.parser import ContextParser


class ContextParserTests(unittest.TestCase):
    def test_generates_canonical_healthcare_profile(self) -> None:
        request = RetrievalRequest(
            industry="Medical",
            occupation="Multispeciality Hospital",
            description=(
                "Trisha Multispeciality Hospital is a NABH-accredited multispeciality hospital in Ahmedabad, "
                "providing comprehensive tertiary healthcare services, advanced diagnostics, patient safety, "
                "and compassionate care across orthopaedics, joint replacement surgery, robotic knee replacement, "
                "ophthalmology, neurology, neurosurgery, nephrology, dermatology, ICU, diagnostic imaging, "
                "modular operation theatres, inpatient care, and outpatient care."
            ),
            audience=(
                "Orthopaedic and joint replacement patients, families looking for trusted multispeciality "
                "healthcare services, and patients requiring specialized medical care."
            ),
            product="Comprehensive multispeciality healthcare services",
            services=[
                "Orthopaedics",
                "Joint Replacement Surgery",
                "Robotic Knee Replacement",
                "Ophthalmology",
                "Neurology",
                "Neurosurgery",
                "Nephrology",
                "Dermatology",
                "ICU",
                "Diagnostic & Imaging Services",
            ],
            brand_name="Trisha Multispeciality Hospital",
        )

        profile = ContextParser(api_key="").parse(request)

        self.assertIn("healthcare", profile["industry_tags"])
        self.assertIn("patients", profile["audience_tags"])
        self.assertIn("medical", profile["industry_tags"])
        self.assertIn("clinical", profile["industry_tags"])
        self.assertIn("diagnostics", profile["service_tags"])
        self.assertIn("hospital_services", profile["service_tags"])
        self.assertIn("claims_regulation", profile["domain_tags"])
        self.assertIn("consumer_protection", profile["domain_tags"])
        self.assertIn("disclosure", profile["domain_tags"])
        self.assertIn("healthcare_regulation", profile["domain_tags"])
        self.assertNotIn("advertising_compliance", profile["domain_tags"])
        self.assertIn("misleading_claims", profile["risk_tags"])
        self.assertIn("performance_claims", profile["risk_tags"])
        self.assertIn("false_medical_claims", profile["risk_tags"])
        self.assertIn("substantiation_required", profile["risk_tags"])
        self.assertIn("advanced", profile["claim_tags"])
        self.assertIn("trust", profile["claim_tags"])
        self.assertIn("medical", profile["tokens"])
        self.assertIn("patient", profile["tokens"])
        self.assertIn("treatment", profile["tokens"])
        self.assertIn("misleading", profile["tokens"])
        self.assertIn("claims", profile["tokens"])
        self.assertIn("medical claims", profile["embedding_query_text"])

        for field in ("industry_tags", "domain_tags", "service_tags", "audience_tags", "claim_tags", "risk_tags", "tokens"):
            for value in profile[field]:
                self.assertEqual(value, value.lower())
                self.assertLessEqual(len(value.split()), 2)
                self.assertNotIn(" ", value)

    def test_llm_failures_fall_back_to_deterministic_profile(self) -> None:
        request = RetrievalRequest(
            industry="Medical",
            occupation="Multispeciality Hospital",
            description="Advanced hospital care.",
            audience="patients",
            product="healthcare services",
            services=["diagnostics"],
            brand_name="Trisha Hospital",
        )

        parser = ContextParser(api_key="dummy")
        parser.use_llm = True
        parser._parse_with_llm = lambda _request: (_ for _ in ()).throw(RuntimeError("boom"))  # type: ignore[attr-defined]

        profile = parser.parse(request)

        self.assertIn("healthcare", profile["industry_tags"])
        self.assertIn("patients", profile["audience_tags"])
        self.assertIn("claims_regulation", profile["domain_tags"])
        self.assertIn("healthcare_regulation", profile["domain_tags"])
        self.assertIn("misleading_claims", profile["risk_tags"])

    def test_generates_canonical_finance_profile_without_sentence_tags(self) -> None:
        request = RetrievalRequest(
            industry="Financial Services",
            occupation="Founder",
            description=(
                "A neobank offering instant loan approvals, credit, interest savings, fees, charges, "
                "and disclosure-heavy marketing."
            ),
            audience="Gig economy workers and consumers",
            product="Digital lending and wallet app",
            services=["lending", "payments", "wallet", "Alternative credit scoring", "P2P transfers", "High-yield savings"],
            brand_name="Acme Neobank",
        )

        profile = ContextParser(api_key="").parse(request)

        self.assertIn("financial_services", profile["industry_tags"])
        self.assertIn("banking", profile["industry_tags"])
        self.assertIn("lending", profile["industry_tags"])
        self.assertIn("consumers", profile["audience_tags"])
        self.assertIn("borrowers", profile["audience_tags"])
        self.assertIn("lending", profile["service_tags"])
        self.assertIn("payments", profile["service_tags"])
        self.assertIn("wallet", profile["service_tags"])
        self.assertIn("advertising_compliance", profile["domain_tags"])
        self.assertIn("marketing_compliance", profile["domain_tags"])
        self.assertIn("consumer_protection", profile["domain_tags"])
        self.assertIn("financial_services_regulation", profile["domain_tags"])
        self.assertIn("disclosure", profile["domain_tags"])
        self.assertIn("claims_regulation", profile["domain_tags"])
        self.assertIn("misleading_claims", profile["risk_tags"])
        self.assertIn("substantiation_required", profile["risk_tags"])
        self.assertIn("savings", profile["service_tags"])
        self.assertIn("credit_scoring", profile["service_tags"])
        self.assertIn("instant", profile["claim_tags"])
        self.assertIn("high_yield", profile["claim_tags"])
        self.assertIn("returns_claims", profile["risk_tags"])
        self.assertIn("loan", profile["tokens"])
        self.assertIn("credit", profile["tokens"])
        self.assertIn("interest", profile["tokens"])
        self.assertIn("fees", profile["tokens"])
        self.assertIn("charges", profile["tokens"])
        self.assertIn("misleading", profile["tokens"])
        self.assertIn("financial services", profile["embedding_query_text"])

        for field in ("industry_tags", "domain_tags", "service_tags", "audience_tags", "claim_tags", "risk_tags", "tokens"):
            for value in profile[field]:
                self.assertRegex(value, r"^[a-z0-9]+(?:_[a-z0-9]+)*$")
                self.assertLessEqual(len(value.split("_")), 3)


if __name__ == "__main__":
    unittest.main()
