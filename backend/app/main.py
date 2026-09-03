from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router as api_router
from app.core.database import SessionLocal, initialize_database
from app.services.graph_builder import GraphBuilder
from app.services.service_container import ServiceContainer
from app.config import settings

initialize_database()

app = FastAPI(
    title="CodeOracle API",
    description="Local-first predictive software quality analysis for code repositories.",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

container = ServiceContainer(SessionLocal, GraphBuilder())
container.register_all_services()
app.state.service_container = container

app.include_router(api_router, prefix="/api")


@app.get("/health")
async def healthcheck() -> dict[str, str]:
    return {"status": "ok", "service": "CodeOracle"}
