"""FastAPI application entrypoint."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routers import chronic_care, data_quality, overview, readmissions

app = FastAPI(
    title="FHIR Clinical Data Warehouse API",
    version="0.1.0",
    description="Read-only clinical analytics API over Gold DuckDB models and Silver DQ metrics.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)

app.include_router(overview.router)
app.include_router(readmissions.router)
app.include_router(chronic_care.router)
app.include_router(data_quality.router)


@app.get("/health")
def health() -> dict[str, str]:
    """Simple liveness probe."""
    return {"status": "ok"}
