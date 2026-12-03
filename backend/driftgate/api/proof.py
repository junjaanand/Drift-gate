import json
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from driftgate.adapters.pg.db import get_db
from driftgate.config import settings

router = APIRouter(prefix="/api", tags=["proof"])
EVAL_JSON_PATH = Path(__file__).resolve().parents[3] / "docs" / "eval" / "results.json"


@router.get("/proof")
async def get_proof_metrics(db: Annotated[AsyncSession, Depends(get_db)]) -> dict:
    """Return live Postgres operational aggregates + committed make eval outputs."""
    agg = (
        (
            await db.execute(
                text(
                    """
                SELECT
                    count(*) AS total_cases,
                    count(*) FILTER (WHERE resolver_path = 'heuristic') AS heuristic_cases,
                    count(*) FILTER (WHERE resolver_path = 'llm') AS llm_cases,
                    count(*) FILTER (WHERE state = 'resolved') AS resolved_cases,
                    coalesce(sum(llm_spent_micros), 0) AS total_llm_micros
                FROM heal_cases
                """
                )
            )
        )
        .mappings()
        .one()
    )

    eval_data = None
    if EVAL_JSON_PATH.exists():
        eval_data = json.loads(EVAL_JSON_PATH.read_text(encoding="utf-8"))

    return {
        "llm_status": {
            "configured": bool(settings.llm_api_key.strip()),
            "provider": settings.llm_provider,
            "primary_model": settings.llm_model_author,
            "fallback_model": settings.llm_model_fallback,
        },
        "live_aggregates": {
            "total_cases": int(agg["total_cases"]),
            "heuristic_cases": int(agg["heuristic_cases"]),
            "llm_cases": int(agg["llm_cases"]),
            "resolved_cases": int(agg["resolved_cases"]),
            "total_llm_micros": int(agg["total_llm_micros"]),
        },
        "eval_results": eval_data,
    }
