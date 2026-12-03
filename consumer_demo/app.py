import hashlib
import hmac
import json
import os
import time
from uuid import UUID

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictInt
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from driftgate.config import normalize_pg_async_url

app = FastAPI(title="Consumer Demo Ledger", version="0.2.0")

DATABASE_URL = normalize_pg_async_url(
    os.getenv("DATABASE_URL", "postgresql+asyncpg://driftgate:driftgate@postgres:5432/driftgate")
)
DOWNSTREAM_SECRET = os.getenv(
    "DOWNSTREAM_DEFAULT_SECRET", "dev-downstream-signing-secret-change-me"
)

engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

# Per-process demo chaos toggle: normal | 429 | 503 | 422
CHAOS_STATE: dict[str, int] = {"mode_code": 200, "remaining_faults": 0}


class ChaosModeRequest(BaseModel):
    mode: str = "normal"  # normal | 429 | 503 | 422
    fault_count: int = 5


class CanonicalOrder(BaseModel):
    id: str = Field(min_length=1)
    charge_id: str = Field(min_length=1)
    amount_cents: StrictInt = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    customer_id: str = Field(min_length=1)
    status: str = Field(min_length=1)
    occurred_at: str = Field(min_length=1)


def verify_plane_sig(header: str, raw_body: bytes, secret: str) -> None:
    if not header:
        raise HTTPException(status_code=401, detail="Missing X-DriftGate-Signature")
    ts_val: int | None = None
    v1_sig: str | None = None
    for part in header.split(","):
        if "=" in part:
            k, v = part.strip().split("=", 1)
            if k == "t":
                ts_val = int(v)
            elif k == "v1":
                v1_sig = v
    if ts_val is None or v1_sig is None or abs(int(time.time()) - ts_val) > 300:
        raise HTTPException(status_code=401, detail="Invalid or expired signature")
    expected = hmac.new(
        secret.encode("utf-8"), f"{ts_val}.".encode("utf-8") + raw_body, hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected, v1_sig):
        raise HTTPException(status_code=401, detail="Signature mismatch")


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/control/chaos")
async def set_chaos_mode(req: ChaosModeRequest) -> dict:
    mode_map = {"normal": 200, "429": 429, "503": 503, "422": 422}
    code = mode_map.get(req.mode, 200)
    CHAOS_STATE["mode_code"] = code
    CHAOS_STATE["remaining_faults"] = req.fault_count if code != 200 else 0
    return {"mode": req.mode, "remaining_faults": CHAOS_STATE["remaining_faults"]}


@app.post("/events")
async def apply_event(
    request: Request,
    x_driftgate_signature: str = Header(default=""),
    x_driftgate_workspace_id: str = Header(default=""),
    idempotency_key: str = Header(default=""),
    x_driftgate_adapter_version: str | None = Header(default=None),
) -> JSONResponse:
    raw_body = await request.body()
    verify_plane_sig(x_driftgate_signature, raw_body, DOWNSTREAM_SECRET)

    if CHAOS_STATE["remaining_faults"] > 0 and CHAOS_STATE["mode_code"] != 200:
        CHAOS_STATE["remaining_faults"] -= 1
        code = CHAOS_STATE["mode_code"]
        if code == 429:
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": "2"},
                content={"error": "Consumer rate limited (simulated storm)"},
            )
        if code == 503:
            return JSONResponse(
                status_code=503,
                content={"error": "Consumer temporarily unavailable (simulated)"},
            )
        if code == 422:
            return JSONResponse(
                status_code=422,
                content={"error": "amount_cents must be >= 100 and currency must match ledger"},
            )

    try:
        ws_id = str(UUID(x_driftgate_workspace_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid workspace header") from exc

    if not idempotency_key:
        raise HTTPException(status_code=400, detail="Missing Idempotency-Key")

    try:
        parsed = json.loads(raw_body)
        order = CanonicalOrder.model_validate(parsed)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Canonical validation failed: {exc}") from exc

    async with SessionLocal() as db:
        await db.execute(
            text(
                """
                INSERT INTO consumer_demo.ledger
                    (id, workspace_id, idempotency_key, canonical, healed_via_adapter_version)
                VALUES
                    (gen_random_uuid(), :ws, :idem, CAST(:canon AS jsonb), :ver)
                ON CONFLICT (workspace_id, idempotency_key) DO NOTHING
                """
            ),
            {
                "ws": ws_id,
                "idem": idempotency_key,
                "canon": json.dumps(order.model_dump()),
                "ver": x_driftgate_adapter_version,
            },
        )
        await db.commit()

    return JSONResponse(status_code=200, content={"status": "applied", "idempotency_key": idempotency_key})


@app.get("/ledger")
async def get_ledger(workspace_id: str) -> dict:
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                text(
                    """
                    SELECT idempotency_key, canonical, healed_via_adapter_version, applied_at
                    FROM consumer_demo.ledger
                    WHERE workspace_id = :ws
                    ORDER BY applied_at DESC
                    LIMIT 100
                    """
                ),
                {"ws": workspace_id},
            )
        ).mappings().all()

    total_cents = sum(int(r["canonical"]["amount_cents"]) for r in rows)
    return {
        "workspace_id": workspace_id,
        "count": len(rows),
        "total_amount_cents": total_cents,
        "items": [dict(r) for r in rows],
    }
