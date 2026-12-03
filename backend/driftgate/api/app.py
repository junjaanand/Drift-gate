from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from driftgate.adapters.pg.db import engine
from driftgate.api.adapters import router as adapters_router
from driftgate.api.demo import router as demo_router
from driftgate.api.events import router as events_router
from driftgate.api.heal_cases import router as heal_cases_router
from driftgate.api.ingest import router as ingest_router
from driftgate.api.overview import router as overview_router
from driftgate.api.proof import router as proof_router
from driftgate.api.settings import router as settings_router
from driftgate.api.sources import router as sources_router
from driftgate.api.stream import router as stream_router
from driftgate.api.vendor import router as vendor_router

app = FastAPI(
    title="DriftGate API",
    version="0.1.0",
    description="Self-Healing API & Webhook Integration Plane",
)

app.include_router(ingest_router)
app.include_router(demo_router)
app.include_router(overview_router)
app.include_router(events_router)
app.include_router(heal_cases_router)
app.include_router(adapters_router)
app.include_router(proof_router)
app.include_router(settings_router)
app.include_router(sources_router)
app.include_router(stream_router)
app.include_router(vendor_router)


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/readyz")
async def readyz() -> Response:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    return Response(content='{"status":"ready"}', media_type="application/json")


@app.get("/metrics")
async def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
