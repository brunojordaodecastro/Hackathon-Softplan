"""Aplicacao FastAPI do projeto.

Uso em desenvolvimento::

    uv run uvicorn backend.app:app --port 8000
"""

from __future__ import annotations

from fastapi import FastAPI

from backend.sinter.api import router as rotas_sinter

app = FastAPI(title="Pré-validador Sinter", version="0.1.0")
app.include_router(rotas_sinter)
