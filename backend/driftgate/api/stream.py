import asyncio
import json
from collections.abc import AsyncGenerator

import asyncpg
from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from driftgate.config import settings

router = APIRouter(prefix="/api", tags=["stream"])


def _asyncpg_dsn() -> str:
    return settings.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)


@router.get("/stream")
async def stream_events(
    request: Request,
    workspace_id: str = Query(...),
) -> StreamingResponse:
    """Server-Sent Events backed by PostgreSQL LISTEN/NOTIFY with 15s heartbeat."""

    async def event_generator() -> AsyncGenerator[str, None]:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=256)
        conn: asyncpg.Connection | None = None

        def on_notify(_conn: asyncpg.Connection, _pid: int, _channel: str, payload: str) -> None:
            try:
                data = json.loads(payload)
                if data.get("workspace_id") == workspace_id:
                    queue.put_nowait(payload)
            except Exception:
                pass

        try:
            active_conn = await asyncpg.connect(_asyncpg_dsn())
            conn = active_conn
            await active_conn.add_listener("dg_events", on_notify)
            yield "event: connected\ndata: {}\n\n"

            while not await request.is_disconnected():
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"event: update\ndata: {msg}\n\n"
                except TimeoutError:
                    yield ": heartbeat\n\n"
        finally:
            if conn is not None:
                try:
                    await conn.remove_listener("dg_events", on_notify)
                except Exception:
                    pass
                await conn.close()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
