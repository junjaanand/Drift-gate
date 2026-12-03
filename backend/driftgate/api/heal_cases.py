from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from driftgate.adapters.pg.db import get_db
from driftgate.adapters.pg.models import (
    AdapterVersion,
    HealCase,
    HealStep,
    LLMCall,
    Outbox,
    Source,
)
from driftgate.domain.codegen import render_replay_report_md
from driftgate.services.heal_engine import (
    HealActionError,
    approve_heal_case,
    reject_heal_case,
    render_patch_unified_diff,
    retry_heal_case,
    rollback_heal_case,
)

router = APIRouter(prefix="/api/heal-cases", tags=["heal-cases"])


class RetryRequest(BaseModel):
    note: str | None = None


@router.get("")
async def list_heal_cases(
    db: Annotated[AsyncSession, Depends(get_db)],
    workspace_id: Annotated[str, Query()],
) -> dict:
    try:
        ws_uuid = UUID(workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid workspace_id") from exc

    rows = (
        (
            await db.execute(
                select(HealCase)
                .where(HealCase.workspace_id == ws_uuid)
                .order_by(desc(HealCase.opened_at))
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [
            {
                "id": str(c.id),
                "source_id": str(c.source_id),
                "event_type": c.event_type,
                "state": c.state,
                "risk_tier": c.risk_tier,
                "resolver_path": c.resolver_path,
                "iteration": c.iteration,
                "drained": c.drained,
                "drain_total": c.drain_total,
                "opened_at": c.opened_at.isoformat() if c.opened_at else None,
                "resolved_at": c.resolved_at.isoformat() if c.resolved_at else None,
            }
            for c in rows
        ]
    }


@router.get("/{case_id}")
async def get_heal_case_detail(
    case_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    try:
        c_uuid = UUID(case_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid case_id") from exc

    case = (await db.execute(select(HealCase).where(HealCase.id == c_uuid))).scalar_one_or_none()
    if case is None:
        raise HTTPException(status_code=404, detail="Heal case not found")

    steps = (
        (
            await db.execute(
                select(HealStep).where(HealStep.heal_case_id == c_uuid).order_by(HealStep.seq.asc())
            )
        )
        .scalars()
        .all()
    )
    cand = None
    if case.candidate_version_id:
        cand = (
            await db.execute(
                select(AdapterVersion).where(AdapterVersion.id == case.candidate_version_id)
            )
        ).scalar_one_or_none()

    analyzing_step = next((s for s in reversed(steps) if s.node == "ANALYZING"), None)
    proposing_step = next(
        (s for s in reversed(steps) if s.node == "PROPOSING" and s.status == "completed"), None
    ) or next((s for s in reversed(steps) if s.node == "PROPOSING"), None)
    verifying_step = next((s for s in reversed(steps) if s.node == "VERIFYING"), None)
    llm_rows = (
        (
            await db.execute(
                select(LLMCall).where(LLMCall.heal_case_id == c_uuid).order_by(LLMCall.id.asc())
            )
        )
        .scalars()
        .all()
    )
    outbox_row = (
        await db.execute(
            select(Outbox)
            .where(Outbox.workspace_id == case.workspace_id, Outbox.kind == "github_pr")
            .order_by(Outbox.id.desc())
            .limit(10)
        )
    ).scalars().all()
    matching_outbox = next(
        (ob for ob in outbox_row if (ob.payload or {}).get("case_id") == str(case.id)),
        None,
    )
    source = (
        await db.execute(select(Source).where(Source.id == case.source_id))
    ).scalar_one_or_none()

    doc_analysis = (
        (verifying_step.output or {}).get("doc_analysis") if verifying_step else None
    ) or ((proposing_step.output or {}).get("doc_analysis") if proposing_step else None)
    redaction_info = (proposing_step.output or {}).get("redaction") if proposing_step else None

    pr_bundle = None
    if cand is not None:
        case8 = str(case.id)[:8]
        safe_evt = case.event_type.replace(".", "_")
        src_name = source.name if source else "source"
        replay_md = render_replay_report_md(
            case_id=str(case.id),
            event_type=case.event_type,
            version_no=cand.version_no,
            origin=cand.origin,
            verification=cand.verification or {},
        )
        pr_bundle = {
            "mode": "github_pr" if cand.pr_url else "local_preview",
            "outbox_status": matching_outbox.status if matching_outbox else "preview",
            "branch": f"driftgate/heal-{case8}-v{cand.version_no}",
            "title": f"fix({case.event_type}): heal drift (v{cand.version_no}, {cand.risk_tier})",
            "replay_report_md": replay_md,
            "mapping_path": f"adapters/{src_name}/{case.event_type}.mapping.json",
            "adapter_path": f"adapters/{safe_evt}_adapter.py",
            "tests_path": f"tests/test_{safe_evt}_v{cand.version_no}.py",
        }
        try:
            patch_diff = await render_patch_unified_diff(db, c_uuid)
        except HealActionError:
            patch_diff = ""
    else:
        patch_diff = ""

    return {
        "id": str(case.id),
        "workspace_id": str(case.workspace_id),
        "event_type": case.event_type,
        "state": case.state,
        "version": case.version,
        "risk_tier": case.risk_tier,
        "resolver_path": case.resolver_path,
        "iteration": case.iteration,
        "llm_spent_micros": case.llm_spent_micros,
        "escalation_reason": case.escalation_reason,
        "drained": case.drained,
        "drain_total": case.drain_total,
        "opened_at": case.opened_at.isoformat() if case.opened_at else None,
        "resolved_at": case.resolved_at.isoformat() if case.resolved_at else None,
        "doc_analysis": doc_analysis,
        "redaction": redaction_info,
        "pr_bundle": pr_bundle,
        "steps": [
            {
                "seq": s.seq,
                "node": s.node,
                "status": s.status,
                "summary": s.summary,
                "output": s.output,
                "error": s.error,
                "started_at": s.started_at.isoformat() if s.started_at else None,
                "finished_at": s.finished_at.isoformat() if s.finished_at else None,
            }
            for s in steps
        ],
        "llm_calls": [
            {
                "id": str(lc.id),
                "role": lc.role,
                "model": lc.model,
                "ok": lc.ok,
                "error": lc.error,
                "tokens_in": lc.tokens_in,
                "tokens_out": lc.tokens_out,
                "cost_micros": lc.cost_micros,
                "latency_ms": lc.latency_ms,
                "cache_hit": lc.cache_hit,
                "request_redacted": lc.request_redacted,
                "response": lc.response,
            }
            for lc in llm_rows
        ],
        "drift_report": (analyzing_step.output or {}).get("diff_report")
        if analyzing_step
        else None,
        "affected_count": (analyzing_step.output or {}).get("affected_count")
        if analyzing_step
        else 0,
        "evidence": (proposing_step.output or {}).get("evidence") if proposing_step else {},
        "candidate": {
            "id": str(cand.id),
            "version_no": cand.version_no,
            "origin": cand.origin,
            "status": cand.status,
            "mapping": cand.mapping,
            "verification": cand.verification,
            "rendered_code": cand.rendered_code,
            "rendered_tests": cand.rendered_tests,
            "patch_diff": patch_diff,
            "pr_url": cand.pr_url,
        }
        if cand
        else None,
    }


@router.post("/{case_id}/approve")
async def approve_case(case_id: str, db: Annotated[AsyncSession, Depends(get_db)]) -> dict:
    try:
        return await approve_heal_case(db, case_id=UUID(case_id))
    except HealActionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/{case_id}/reject")
async def reject_case(case_id: str, db: Annotated[AsyncSession, Depends(get_db)]) -> dict:
    try:
        return await reject_heal_case(db, case_id=UUID(case_id))
    except HealActionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/{case_id}/rollback")
async def rollback_case(case_id: str, db: Annotated[AsyncSession, Depends(get_db)]) -> dict:
    try:
        return await rollback_heal_case(db, case_id=UUID(case_id))
    except HealActionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/{case_id}/retry")
async def retry_case(
    case_id: str,
    db: Annotated[AsyncSession, Depends(get_db)],
    req: RetryRequest | None = None,
) -> dict:
    try:
        return await retry_heal_case(db, case_id=UUID(case_id), note=req.note if req else None)
    except HealActionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/{case_id}/patch.diff")
async def download_patch_diff(
    case_id: str, db: Annotated[AsyncSession, Depends(get_db)]
) -> Response:
    try:
        diff_text = await render_patch_unified_diff(db, UUID(case_id))
    except HealActionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return Response(
        content=diff_text,
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="heal-{case_id[:8]}.diff"'},
    )
