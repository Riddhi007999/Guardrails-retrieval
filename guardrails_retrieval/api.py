from __future__ import annotations

from functools import lru_cache

from fastapi import Depends, FastAPI

from .engine import RetrievalEngine
from .models import RetrievalRequest, RetrievalResponse
from .repository import build_default_repository


def create_app(*, service: RetrievalEngine | object | None = None) -> FastAPI:
    app = FastAPI(title="Guardrails Retrieval API", version="1.0.0")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    if service is None:
        dependency = get_default_service
    else:
        dependency = lambda: service

    @app.post("/retrieval/guardrails", response_model=RetrievalResponse)
    def retrieve_guardrails(
        request: RetrievalRequest,
        retrieval_service: object = Depends(dependency),
    ) -> RetrievalResponse:
        return retrieval_service.retrieve(request)

    return app


@lru_cache(maxsize=1)
def get_default_service() -> RetrievalEngine:
    return RetrievalEngine(repository=build_default_repository())
