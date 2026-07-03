from __future__ import annotations

import unittest

from pydantic import ValidationError

from guardrails_retrieval.api import create_app
from guardrails_retrieval.models import RetrievalRequest, RetrievalResponse, RetrievalResult


class FakeService:
    def __init__(self) -> None:
        self.requests: list[object] = []

    def retrieve(self, request: object) -> RetrievalResponse:
        self.requests.append(request)
        return RetrievalResponse(
            count=1,
            results=[
                RetrievalResult(
                    doc_id="doc-1",
                    source_path="Data/doc-1.pdf",
                    title="Advertising Code",
                    authority="Regulator",
                    section_path=["Chapter I", "Advertising"],
                    section_label="Section 1",
                    rule_text="Advertisements must clearly disclose the annual percentage rate.",
                    content="Advertising Code Advertisements must clearly disclose the annual percentage rate.",
                    score=0.91,
                    confidence_score=0.87,
                    matched_terms=["annual percentage rate"],
                )
            ],
        )


class RetrievalApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = FakeService()
        self.app = create_app(service=self.service)
        self.route = next(
            route
            for route in self.app.routes
            if getattr(route, "path", "") == "/retrieval/guardrails"
        )

    def test_post_retrieval_returns_expected_schema(self) -> None:
        request = RetrievalRequest.model_validate(
            {
                "industry": "banking",
                "occupation": "bank manager",
                "description": "promoting loan products",
                "audience": "borrowers",
                "product": "loan app",
                "services": ["loan origination"],
                "brand_name": "Acme",
            }
        )
        response = self.route.endpoint(request=request, retrieval_service=self.service)

        self.assertEqual(self.route.response_model, RetrievalResponse)
        self.assertEqual(response.count, 1)
        self.assertEqual(response.results[0].doc_id, "doc-1")
        self.assertEqual(response.results[0].matched_terms, ["annual percentage rate"])

    def test_uses_default_query_and_top_k(self) -> None:
        request = RetrievalRequest.model_validate(
            {
                "industry": "banking",
                "occupation": "bank manager",
                "description": "promoting loan products",
                "audience": "borrowers",
                "product": "loan app",
                "services": ["loan origination"],
                "brand_name": "Acme",
            }
        )
        response = self.route.endpoint(request=request, retrieval_service=self.service)

        self.assertEqual(response.count, 1)
        request = self.service.requests[0]
        self.assertEqual(request.top_k, 30)
        self.assertTrue(request.query.startswith("Generate structured regulatory guardrails"))

    def test_rejects_invalid_top_k(self) -> None:
        with self.assertRaises(ValidationError):
            RetrievalRequest.model_validate(
                {
                    "industry": "banking",
                    "occupation": "bank manager",
                    "description": "promoting loan products",
                    "audience": "borrowers",
                    "product": "loan app",
                    "services": ["loan origination"],
                    "brand_name": "Acme",
                    "top_k": 0,
                }
            )

    def test_rejects_missing_required_fields(self) -> None:
        with self.assertRaises(ValidationError):
            RetrievalRequest.model_validate(
                {
                    "occupation": "bank manager",
                    "description": "promoting loan products",
                    "audience": "borrowers",
                    "product": "loan app",
                    "services": ["loan origination"],
                    "brand_name": "Acme",
                }
            )


if __name__ == "__main__":
    unittest.main()
