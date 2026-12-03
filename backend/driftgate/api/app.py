import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import structlog
import uvicorn
from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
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

log = structlog.get_logger()


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    tasks: list[asyncio.Task[None]] = []
    if os.getenv("DRIFTGATE_CLOUD_INPROCESS", "").lower() in {"1", "true", "yes"}:
        from driftgate.workers.heal import run_heal_worker
        from driftgate.workers.outbox import run_outbox_worker
        from driftgate.workers.pipeline import run_pipeline_worker
        from driftgate.workers.reaper import run_reaper

        vendor_srv = uvicorn.Server(
            uvicorn.Config("vendor_sim.app:app", host="127.0.0.1", port=8001, log_level="warning")
        )
        consumer_srv = uvicorn.Server(
            uvicorn.Config(
                "consumer_demo.app:app", host="127.0.0.1", port=8002, log_level="warning"
            )
        )
        vendor_srv.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        consumer_srv.install_signal_handlers = lambda: None  # type: ignore[method-assign]

        async def _serve_vendor() -> None:
            await vendor_srv.serve()

        async def _serve_consumer() -> None:
            await consumer_srv.serve()

        tasks.extend(
            [
                asyncio.create_task(_serve_vendor(), name="vendor_sim"),
                asyncio.create_task(_serve_consumer(), name="consumer_demo"),
                asyncio.create_task(run_pipeline_worker(), name="worker_pipeline"),
                asyncio.create_task(run_heal_worker(), name="worker_heal"),
                asyncio.create_task(run_reaper(), name="worker_reaper"),
                asyncio.create_task(run_outbox_worker(), name="worker_outbox"),
            ]
        )
        log.info("driftgate_cloud_inprocess_started", task_count=len(tasks))

    try:
        yield
    finally:
        for t in tasks:
            t.cancel()
        for t in tasks:
            with suppress(asyncio.CancelledError):
                await t


app = FastAPI(
    title="DriftGate API",
    version="0.1.0",
    description="Self-Healing API & Webhook Integration Plane",
    lifespan=_lifespan,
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


def attach_static_spa(target_app: FastAPI, static_dir: str | None = None) -> None:
    """Serve built Vite SPA assets and history-fallback index.html when bundled."""
    static_raw = static_dir if static_dir is not None else os.getenv("DRIFTGATE_STATIC_DIR", "")
    if not static_raw and os.getenv("DRIFTGATE_SERVE_WEB", "").lower() in {"1", "true", "yes"}:
        static_raw = "/app/web_dist"
    if not static_raw:
        return

    static_root = Path(static_raw).resolve()
    index_file = static_root / "index.html"
    if not index_file.is_file():
        return

    assets_dir = static_root / "assets"
    if assets_dir.is_dir():
        target_app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="spa_assets")

    @target_app.get("/{full_path:path}", include_in_schema=False)
    async def _serve_spa(full_path: str) -> Response:
        if full_path.startswith(("api/", "i/")) or full_path in {
            "healthz",
            "readyz",
            "metrics",
            "api",
            "i",
        }:
            raise HTTPException(status_code=404, detail="Not found")
        if full_path:
            candidate = (static_root / full_path).resolve()
            if candidate.is_relative_to(static_root) and candidate.is_file():
                return FileResponse(candidate)
        return FileResponse(index_file)


attach_static_spa(app)
