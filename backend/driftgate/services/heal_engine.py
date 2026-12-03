import difflib
import hashlib
import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from driftgate.adapters.llm import LLMUnavailableError, ResilientLLMClient
from driftgate.adapters.pg.models import (
    Adapter,
    AdapterVersion,
    AuditLog,
    CanonicalType,
    Event,
    FieldProfile,
    GoldenSample,
    HealCase,
    HealStep,
    LLMCall,
    Outbox,
    Source,
    Workspace,
)
from driftgate.config import settings
from driftgate.domain.author import (
    build_author_prompt_bundle,
    build_mapping_patch_schema,
    validate_and_merge_author_patch,
)
from driftgate.domain.codegen import render_python_adapter, render_replay_report_md
from driftgate.domain.diffing import compute_structural_diff
from driftgate.domain.docs import (
    check_docs_agreement,
    extract_declared_changes_heuristic,
    rank_changelog_chunks,
)
from driftgate.domain.dsl import derive_input_contract, resolve_path
from driftgate.domain.ids import uuid7
from driftgate.domain.matching import match_drifted_fields
from driftgate.domain.models import PaymentSucceeded, RefundCreated
from driftgate.domain.privacy import redact_payload
from driftgate.domain.risk import compute_risk_tier, is_auto_activatable
from driftgate.domain.verify import verify_candidate_mapping

CANONICAL_MODELS = {
    "payment.succeeded": PaymentSucceeded,
    "refund.created": RefundCreated,
}


class HealActionError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        self.message = message
        super().__init__(message)


def _default_llm_client() -> ResilientLLMClient:
    return ResilientLLMClient(
        provider=settings.llm_provider,
        api_key=settings.llm_api_key,
        primary_model=settings.llm_model_author,
        fallback_model=settings.llm_model_fallback,
    )


async def _notify_heal(db: AsyncSession, case: HealCase, kind: str) -> None:
    payload = json.dumps(
        {
            "type": kind,
            "workspace_id": str(case.workspace_id),
            "heal_case_id": str(case.id),
            "state": case.state,
        }
    )
    await db.execute(text("SELECT pg_notify('dg_events', :p)"), {"p": payload})


async def _append_step(
    db: AsyncSession,
    *,
    case: HealCase,
    node: str,
    status: str,
    summary: str,
    output: dict[str, Any] | None = None,
    error: str | None = None,
) -> None:
    max_seq = (
        await db.execute(
            select(func.coalesce(func.max(HealStep.seq), 0)).where(HealStep.heal_case_id == case.id)
        )
    ).scalar_one()
    now = datetime.now(UTC)
    db.add(
        HealStep(
            id=uuid7(),
            heal_case_id=case.id,
            seq=int(max_seq) + 1,
            node=node,
            status=status,
            summary=summary,
            output=output,
            started_at=now,
            finished_at=now,
            error=error,
        )
    )


def _collect_redaction_changes(
    raw: Any, redacted: Any, prefix: str = "$"
) -> list[dict[str, str]]:
    """Summarize exact PII/secret fields scrubbed before sending payloads to an LLM."""
    changes: list[dict[str, str]] = []
    if isinstance(raw, dict) and isinstance(redacted, dict):
        for k, rv in raw.items():
            sub_path = f"{prefix}.{k}"
            if k in redacted:
                changes.extend(_collect_redaction_changes(rv, redacted[k], sub_path))
    elif isinstance(raw, list) and isinstance(redacted, list):
        for idx, (rv, dv) in enumerate(zip(raw, redacted, strict=False)):
            changes.extend(_collect_redaction_changes(rv, dv, f"{prefix}[{idx}]"))
    elif raw != redacted:
        raw_str = "***" if str(redacted) == "[REDACTED]" else str(raw)[:80]
        changes.append({"path": prefix, "before": raw_str, "after": str(redacted)[:80]})
    return changes[:25]


async def _run_doc_analysis(
    source: Source, diff_report: dict[str, Any]
) -> dict[str, Any]:
    """Fetch allowlisted docs and return structured BM25 citations + drift agreement."""
    if not source.docs_url:
        return {
            "checked_url": None,
            "top_chunks": [],
            "declared_changes": [],
            "agrees": False,
            "docs_mismatch": False,
            "error": None,
        }
    q_tokens = (
        [str(m.get("field", "")) for m in diff_report.get("missing_fields", [])]
        + [str(tc.get("field", "")) for tc in diff_report.get("type_changed", [])]
        + [str(ap.get("path", "")).split(".")[-1] for ap in diff_report.get("added_paths", [])]
    )
    try:
        from driftgate.adapters.http.docs_fetcher import fetch_allowlisted_docs

        raw_docs = await fetch_allowlisted_docs(source.docs_url)
        ranked = rank_changelog_chunks(raw_docs, query_tokens=[t for t in q_tokens if t], top_k=4)
        declared = extract_declared_changes_heuristic(ranked)
        agrees, docs_mismatch = check_docs_agreement(
            diff_report=diff_report, declared_changes=declared
        )
        return {
            "checked_url": source.docs_url,
            "top_chunks": ranked,
            "declared_changes": declared,
            "agrees": agrees,
            "docs_mismatch": docs_mismatch,
            "error": None,
        }
    except Exception as exc:
        return {
            "checked_url": source.docs_url,
            "top_chunks": [],
            "declared_changes": [],
            "agrees": False,
            "docs_mismatch": False,
            "error": str(exc),
        }


async def _run_author_with_cache(
    db: AsyncSession,
    *,
    workspace: Workspace,
    case: HealCase,
    llm_client: ResilientLLMClient,
    canonical_schema: dict[str, Any],
    base_mapping: dict[str, Any],
    diff_report: dict[str, Any],
    unresolved_summary: dict[str, Any],
    q_payloads: list[dict[str, Any]],
    golden_samples: list[dict[str, Any]],
    changelog_excerpts: list[str] | None,
    prior_feedback: str | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Invoke schema-constrained LLM Author with PII redaction, cache, and budget caps."""
    if not workspace.llm_enabled:
        raise LLMUnavailableError("LLM Kill Switch is active on this workspace")
    if workspace.llm_spent_micros >= workspace.llm_budget_micros:
        raise LLMUnavailableError("Workspace LLM budget exhausted")

    current_paths = [
        p for spec in base_mapping.get("fields", {}).values() for p in (spec.get("from") or [])
    ]
    allowed_paths = sorted(set(diff_report.get("observed_paths", []) + current_paths))
    canonical_fields = sorted(
        set(
            list(canonical_schema.get("properties", {}).keys())
            + list(base_mapping["fields"].keys())
        )
    )
    patch_schema = build_mapping_patch_schema(
        allowed_paths=allowed_paths,
        canonical_fields=canonical_fields,
    )

    redacted_failing = [redact_payload(p) for p in q_payloads[:5]]
    redacted_golden = [redact_payload(g["raw"]) for g in golden_samples[:3]]

    sys_prompt, user_payload = build_author_prompt_bundle(
        canonical_schema=canonical_schema,
        active_mapping=base_mapping,
        diff_report=diff_report,
        unresolved_summary=unresolved_summary,
        redacted_failing=redacted_failing,
        redacted_golden=redacted_golden,
        changelog_excerpts=changelog_excerpts,
        prior_feedback=prior_feedback,
    )
    prompt_hash = ResilientLLMClient.compute_prompt_hash(
        llm_client.primary_model, sys_prompt, user_payload, patch_schema
    )

    cached = (
        await db.execute(
            select(LLMCall)
            .where(LLMCall.prompt_hash == prompt_hash, LLMCall.ok.is_(True))
            .order_by(LLMCall.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    if cached is not None:
        patch_obj = cached.response
        call_row = LLMCall(
            id=uuid7(),
            workspace_id=workspace.id,
            heal_case_id=case.id,
            role="author",
            model=cached.model,
            prompt_hash=prompt_hash,
            request_redacted={"user_payload": user_payload},
            response=patch_obj,
            tokens_in=0,
            tokens_out=0,
            cost_micros=0,
            latency_ms=1,
            cache_hit=True,
            ok=True,
        )
        db.add(call_row)
    else:
        try:
            resp = await llm_client.generate_structured(
                system_prompt=sys_prompt,
                user_payload=user_payload,
                json_schema=patch_schema,
            )
        except LLMUnavailableError as exc:
            db.add(
                LLMCall(
                    id=uuid7(),
                    workspace_id=workspace.id,
                    heal_case_id=case.id,
                    role="author",
                    model=llm_client.primary_model,
                    prompt_hash=prompt_hash,
                    request_redacted={"user_payload": user_payload},
                    response={"error": str(exc)},
                    tokens_in=0,
                    tokens_out=0,
                    cost_micros=0,
                    latency_ms=0,
                    cache_hit=False,
                    ok=False,
                    error=str(exc),
                )
            )
            raise

        patch_obj = resp.content
        workspace.llm_spent_micros += resp.cost_micros
        case.llm_spent_micros += resp.cost_micros
        call_row = LLMCall(
            id=uuid7(),
            workspace_id=workspace.id,
            heal_case_id=case.id,
            role="author",
            model=resp.model,
            prompt_hash=prompt_hash,
            request_redacted={"user_payload": user_payload},
            response=patch_obj,
            tokens_in=resp.tokens_in,
            tokens_out=resp.tokens_out,
            cost_micros=resp.cost_micros,
            latency_ms=resp.latency_ms,
            cache_hit=False,
            ok=True,
        )
        db.add(call_row)

    try:
        return validate_and_merge_author_patch(
            patch_obj=patch_obj,
            base_mapping=base_mapping,
            allowed_paths=allowed_paths,
            canonical_fields=canonical_fields,
        )
    except ValueError as exc:
        call_row.ok = False
        call_row.error = str(exc)
        raise


async def advance_heal_case(
    db: AsyncSession,
    case_id: UUID,
    *,
    llm_client: ResilientLLMClient | None = None,
) -> None:
    """Advance persisted heal_case state machine deterministically with advisory lock."""
    locked = (
        await db.execute(
            text("SELECT pg_try_advisory_xact_lock(hashtext(:cid))"), {"cid": str(case_id)}
        )
    ).scalar_one()
    if not locked:
        return

    case = (await db.execute(select(HealCase).where(HealCase.id == case_id))).scalar_one_or_none()
    if case is None:
        return

    if case.state == "OPENED":
        if case.debounce_until and datetime.now(UTC) < case.debounce_until:
            return
        case.state = "ANALYZING"
        case.version += 1
        await _notify_heal(db, case, "heal.state")
        await db.commit()
        return

    source = (await db.execute(select(Source).where(Source.id == case.source_id))).scalar_one()
    workspace = (
        await db.execute(select(Workspace).where(Workspace.id == case.workspace_id))
    ).scalar_one()

    adapter_row = (
        await db.execute(
            select(Adapter, AdapterVersion, CanonicalType)
            .join(AdapterVersion, AdapterVersion.id == Adapter.active_version_id)
            .join(CanonicalType, CanonicalType.id == Adapter.canonical_type_id)
            .where(Adapter.source_id == case.source_id, Adapter.event_type == case.event_type)
        )
    ).first()
    if adapter_row is None:
        case.state = "ESCALATED"
        case.escalation_reason = "No active baseline adapter found for stream"
        await _append_step(
            db,
            case=case,
            node="ANALYZING",
            status="failed",
            summary="No baseline adapter",
            error=case.escalation_reason,
        )
        await db.commit()
        return

    adapter, active_ver, canonical_type = adapter_row

    q_events = (
        (
            await db.execute(
                select(Event)
                .where(Event.heal_case_id == case.id, Event.status == "quarantined")
                .order_by(Event.received_at.asc())
            )
        )
        .scalars()
        .all()
    )
    q_payloads = [e.parsed for e in q_events if isinstance(e.parsed, dict)]
    if not q_payloads:
        return

    prof_rows = (
        (await db.execute(select(FieldProfile).where(FieldProfile.adapter_id == adapter.id)))
        .scalars()
        .all()
    )
    profiles = {p.canonical_field: p.profile for p in prof_rows}

    golden_rows = (
        (
            await db.execute(
                select(GoldenSample).where(GoldenSample.adapter_id == adapter.id).limit(50)
            )
        )
        .scalars()
        .all()
    )
    golden_samples = [
        {"raw": g.raw, "expected_canonical": g.expected_canonical} for g in golden_rows
    ]

    if case.state == "ANALYZING":
        diff_report = compute_structural_diff(
            active_ver.mapping, q_payloads[:20], canonical_schema=canonical_type.json_schema
        )
        case.state = "PROPOSING"
        case.version += 1
        await _append_step(
            db,
            case=case,
            node="ANALYZING",
            status="completed",
            summary=(
                f"Detected {len(diff_report['missing_fields'])} missing, "
                f"{len(diff_report['added_paths'])} added paths"
            ),
            output={"diff_report": diff_report, "affected_count": len(q_events)},
        )
        await _notify_heal(db, case, "heal.step")
        await db.commit()
        return

    if case.state == "PROPOSING":
        prev_analyzing = (
            await db.execute(
                select(HealStep)
                .where(HealStep.heal_case_id == case.id, HealStep.node == "ANALYZING")
                .order_by(HealStep.seq.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        raw_diff = (prev_analyzing.output or {}).get("diff_report") if prev_analyzing else None
        diff_report: dict[str, Any] = (
            raw_diff
            if isinstance(raw_diff, dict)
            else compute_structural_diff(active_ver.mapping, q_payloads[:20])
        )

        # Check prior verifier feedback, schema validation failure, or operator retry hint
        prev_verify = (
            await db.execute(
                select(HealStep)
                .where(
                    HealStep.heal_case_id == case.id,
                    HealStep.node.in_(["VERIFYING", "PROPOSING", "RETRY"]),
                    HealStep.error.is_not(None),
                )
                .order_by(HealStep.seq.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        prior_feedback = prev_verify.error if prev_verify and prev_verify.error else None

        # Step 1: Deterministic Cartographer first (zero LLM calls)
        carto = match_drifted_fields(
            active_mapping=active_ver.mapping,
            canonical_schema=canonical_type.json_schema,
            payloads=q_payloads[:10],
            diff_report=diff_report,
            profiles=profiles,
            ordering_key_paths=list(source.ordering_key_paths or []),
        )

        if carto.provisional_ordering_paths:
            for ev in q_events:
                if ev.ordering_key is None and isinstance(ev.parsed, dict):
                    for p in carto.provisional_ordering_paths:
                        ok, val = resolve_path(ev.parsed, p)
                        if ok and val is not None:
                            ev.ordering_key = str(val)
                            ev.ordering_key_provisional = True
                            break

        proposed_mapping = carto.proposed_mapping
        evidence = dict(carto.field_evidence)
        origin = "heuristic"
        redaction_preview: dict[str, Any] | None = None
        doc_analysis = await _run_doc_analysis(source, diff_report)

        # Step 2: Invoke constrained LLM Author if unresolved fields remain or retrying feedback
        if not carto.resolved_all or prior_feedback is not None:
            unresolved_summary = {
                k: [{"path": c.path, "score": c.score, "signals": c.signals} for c in v]
                for k, v in carto.unresolved_fields.items()
            }
            if not unresolved_summary and prior_feedback:
                unresolved_summary = {"feedback_target": []}

            redacted_first = redact_payload(q_payloads[0])
            redaction_preview = {
                "changes": _collect_redaction_changes(q_payloads[0], redacted_first),
                "redacted_sample": redacted_first,
            }

            client = llm_client or _default_llm_client()
            try:
                proposed_mapping, llm_ev = await _run_author_with_cache(
                    db,
                    workspace=workspace,
                    case=case,
                    llm_client=client,
                    canonical_schema=canonical_type.json_schema,
                    base_mapping=carto.proposed_mapping,
                    diff_report=diff_report,
                    unresolved_summary=unresolved_summary,
                    q_payloads=q_payloads,
                    golden_samples=golden_samples,
                    changelog_excerpts=doc_analysis.get("top_chunks") or None,
                    prior_feedback=prior_feedback,
                )
                evidence.update(llm_ev)
                origin = "llm"
            except LLMUnavailableError as exc:
                reason = (
                    f"Heuristic partial match ({len(carto.field_evidence)} fields); "
                    f"LLM Author unavailable: {exc}"
                )
                case.state = "ESCALATED"
                case.risk_tier = "R4"
                case.escalation_reason = reason
                await _append_step(
                    db,
                    case=case,
                    node="PROPOSING",
                    status="escalated",
                    summary=reason,
                    output={
                        "evidence": evidence,
                        "unresolved": unresolved_summary,
                        "redaction": redaction_preview,
                        "doc_analysis": doc_analysis,
                    },
                    error=str(exc),
                )
                await _notify_heal(db, case, "heal.state")
                await db.commit()
                return
            except ValueError as exc:
                case.iteration += 1
                if case.iteration < 3:
                    case.state = "PROPOSING"
                    case.version += 1
                    await _append_step(
                        db,
                        case=case,
                        node="PROPOSING",
                        status="failed",
                        summary=(
                            f"Proposal {case.iteration}/3 failed DSL contract; retrying"
                        ),
                        output={
                            "evidence": evidence,
                            "unresolved": unresolved_summary,
                            "redaction": redaction_preview,
                            "doc_analysis": doc_analysis,
                        },
                        error=str(exc),
                    )
                else:
                    reason = f"LLM Author failed DSL contract 3 times: {exc}"
                    case.state = "ESCALATED"
                    case.risk_tier = "R4"
                    case.escalation_reason = reason
                    await _append_step(
                        db,
                        case=case,
                        node="PROPOSING",
                        status="escalated",
                        summary=reason,
                        output={
                            "evidence": evidence,
                            "unresolved": unresolved_summary,
                            "redaction": redaction_preview,
                            "doc_analysis": doc_analysis,
                        },
                        error=str(exc),
                    )
                await _notify_heal(db, case, "heal.state")
                await db.commit()
                return

        max_ver = (
            await db.execute(
                select(func.coalesce(func.max(AdapterVersion.version_no), 0)).where(
                    AdapterVersion.adapter_id == adapter.id
                )
            )
        ).scalar_one()
        cand_id = uuid7()
        mapping_bytes = json.dumps(proposed_mapping, sort_keys=True).encode("utf-8")
        cand = AdapterVersion(
            id=cand_id,
            adapter_id=adapter.id,
            version_no=int(max_ver) + 1,
            mapping=proposed_mapping,
            mapping_hash=hashlib.sha256(mapping_bytes).hexdigest(),
            input_contract=derive_input_contract(proposed_mapping),
            status="candidate",
            origin=origin,
            parent_id=active_ver.id,
        )
        db.add(cand)
        case.candidate_version_id = cand_id
        case.resolver_path = origin
        case.iteration += 1
        case.state = "VERIFYING"
        case.version += 1

        await _append_step(
            db,
            case=case,
            node="PROPOSING",
            status="completed",
            summary=f"Proposed v{cand.version_no} via {origin} (iteration {case.iteration}/3)",
            output={
                "proposed_mapping": proposed_mapping,
                "evidence": evidence,
                "redaction": redaction_preview,
                "doc_analysis": doc_analysis,
            },
        )
        await _notify_heal(db, case, "heal.step")
        await db.commit()
        return

    if case.state == "VERIFYING" and case.candidate_version_id:
        cand = (
            await db.execute(
                select(AdapterVersion).where(AdapterVersion.id == case.candidate_version_id)
            )
        ).scalar_one()
        rendered_code, rendered_tests = render_python_adapter(
            mapping=cand.mapping,
            event_type=case.event_type,
            version_no=cand.version_no,
        )
        safe_fn = f"adapt_{case.event_type.replace('.', '_')}"
        report = verify_candidate_mapping(
            mapping=cand.mapping,
            case_payloads=q_payloads,
            golden_samples=golden_samples,
            canonical_schema=canonical_type.json_schema,
            canonical_model=CANONICAL_MODELS.get(canonical_type.name),
            invariants=list(canonical_type.invariants or []),
            profiles=profiles,
            rendered_code=rendered_code,
            rendered_fn_name=safe_fn,
        )

        # Doc Analyst cross-check (P1) — always capture structured evidence for UI/audit
        prev_an = (
            await db.execute(
                select(HealStep)
                .where(HealStep.heal_case_id == case.id, HealStep.node == "ANALYZING")
                .order_by(HealStep.seq.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        diff_rep = (prev_an.output or {}).get("diff_report", {}) if prev_an else {}
        doc_analysis = await _run_doc_analysis(source, diff_rep)
        docs_mismatch = bool(doc_analysis.get("docs_mismatch", False))

        tier, reasons = compute_risk_tier(
            mapping=cand.mapping,
            origin=cand.origin,
            verification=report,
            parent_mapping=active_ver.mapping,
            docs_mismatch=docs_mismatch,
        )
        report["risk_tier"] = tier
        report["risk_reasons"] = reasons
        cand.verification = report
        cand.risk_tier = tier
        cand.rendered_code = rendered_code
        cand.rendered_tests = rendered_tests
        case.risk_tier = tier

        if not report["hard_passed"]:
            cand.status = "rejected"
            failed_check_items = [
                {"id": c["id"], "detail": c.get("detail") or c["result"]}
                for c in report["checks"]
                if c["result"] == "fail"
            ]
            failed_checks = [f"{fc['id']}: {fc['detail']}" for fc in failed_check_items]
            feedback = "; ".join(failed_checks) or "Verification checks failed"

            if case.iteration < 3:
                case.state = "PROPOSING"
                case.version += 1
                await _append_step(
                    db,
                    case=case,
                    node="VERIFYING",
                    status="failed",
                    summary=f"Attempt {case.iteration}/3 failed; looping back to Author",
                    output={
                        "verification": report,
                        "failed_checks": failed_check_items,
                        "doc_analysis": doc_analysis,
                    },
                    error=feedback,
                )
            else:
                reason = f"Verification failed after 3 attempts: {feedback}"
                case.state = "ESCALATED"
                case.risk_tier = "R4"
                case.escalation_reason = reason
                await _append_step(
                    db,
                    case=case,
                    node="VERIFYING",
                    status="failed",
                    summary=reason,
                    output={
                        "verification": report,
                        "failed_checks": failed_check_items,
                        "doc_analysis": doc_analysis,
                    },
                    error=feedback,
                )
            await _notify_heal(db, case, "heal.state")
            await db.commit()
            return

        cand.status = "verified"
        cov = report["coverage"]
        await _append_step(
            db,
            case=case,
            node="VERIFYING",
            status="completed",
            summary=f"Sandbox passed {cov['mapped_ok']}/{cov['payloads']} (Risk {tier})",
            output={"verification": report, "doc_analysis": doc_analysis},
        )

        if is_auto_activatable(workspace.autonomy_level, tier):
            case.state = "AWAITING_APPROVAL"
            await db.commit()
            await approve_heal_case(db, case_id=case.id, actor=f"auto:{workspace.autonomy_level}")
            return

        case.state = "AWAITING_APPROVAL"
        case.version += 1
        await _notify_heal(db, case, "heal.state")
        await db.commit()


async def retry_heal_case(
    db: AsyncSession,
    *,
    case_id: UUID,
    note: str | None = None,
    actor: str = "operator",
) -> dict[str, Any]:
    """Allow operator to send case back to PROPOSING with an optional guidance note."""
    case = (
        await db.execute(select(HealCase).where(HealCase.id == case_id).with_for_update())
    ).scalar_one_or_none()
    if case is None:
        raise HealActionError(404, "Heal case not found")
    if case.state not in {"AWAITING_APPROVAL", "ESCALATED"}:
        raise HealActionError(409, f"Cannot retry heal case in state {case.state}")

    case.state = "PROPOSING"
    case.iteration = 0
    case.escalation_reason = None
    case.version += 1
    await _append_step(
        db,
        case=case,
        node="RETRY",
        status="completed",
        summary=f"Operator requested retry{': ' + note if note else ''}",
        error=note or "Operator requested fresh proposal",
    )
    db.add(
        AuditLog(
            id=uuid7(),
            workspace_id=case.workspace_id,
            actor=actor,
            action="retry_heal_case",
            subject=str(case.id),
            detail={"note": note},
        )
    )
    await _notify_heal(db, case, "heal.state")
    await db.commit()
    return {"status": "PROPOSING"}


async def approve_heal_case(
    db: AsyncSession,
    *,
    case_id: UUID,
    actor: str = "operator",
) -> dict[str, Any]:
    """Atomic single-transaction activation and ordered drain (§6.3)."""
    case = (
        await db.execute(select(HealCase).where(HealCase.id == case_id).with_for_update())
    ).scalar_one_or_none()
    if case is None:
        raise HealActionError(404, "Heal case not found")
    if case.state in {"draining", "resolved"}:
        return {"status": case.state, "idempotent": True}
    if case.state != "AWAITING_APPROVAL" or not case.candidate_version_id:
        raise HealActionError(409, f"Cannot approve heal case in state {case.state}")

    cand = (
        await db.execute(
            select(AdapterVersion).where(AdapterVersion.id == case.candidate_version_id)
        )
    ).scalar_one()

    await db.execute(
        text(
            """
            UPDATE adapter_versions
            SET status = 'superseded'
            WHERE adapter_id = :aid AND status = 'active'
            """
        ),
        {"aid": cand.adapter_id},
    )
    await db.execute(
        text(
            """
            UPDATE adapter_versions
            SET status = 'active', activated_at = now()
            WHERE id = :cid AND status = 'verified'
            """
        ),
        {"cid": cand.id},
    )
    await db.execute(
        text("UPDATE adapters SET active_version_id = :cid WHERE id = :aid"),
        {"cid": cand.id, "aid": cand.adapter_id},
    )

    drain_res = await db.execute(
        text(
            """
            UPDATE events
            SET status = 'received', next_attempt_at = now(), error = NULL
            WHERE heal_case_id = :hc AND status IN ('quarantined', 'held')
            RETURNING id
            """
        ),
        {"hc": case.id},
    )
    drain_count = len(drain_res.fetchall())

    case.state = "draining"
    case.drain_total = drain_count
    case.drained = 0
    case.version += 1

    await _append_step(
        db,
        case=case,
        node="ACTIVATING",
        status="completed",
        summary=f"Activated v{cand.version_no}; draining {drain_count} events",
        output={"drain_total": drain_count, "adapter_version_id": str(cand.id)},
    )
    db.add(
        AuditLog(
            id=uuid7(),
            workspace_id=case.workspace_id,
            actor=actor,
            action="approve_heal_case",
            subject=str(case.id),
            detail={"adapter_version_id": str(cand.id), "drain_total": drain_count},
        )
    )

    source = (await db.execute(select(Source).where(Source.id == case.source_id))).scalar_one()

    # Enqueue idempotent GitHub PR via outbox (never blocks runtime healing)
    case8 = str(case.id)[:8]
    safe_evt = case.event_type.replace(".", "_")
    replay_md = render_replay_report_md(
        case_id=str(case.id),
        event_type=case.event_type,
        version_no=cand.version_no,
        origin=cand.origin,
        verification=cand.verification or {},
    )
    pr_files = {
        f"adapters/{source.name}/{case.event_type}.mapping.json": json.dumps(
            cand.mapping, indent=2
        ),
        f"adapters/{safe_evt}_adapter.py": cand.rendered_code or "",
        f"tests/test_{safe_evt}_v{cand.version_no}.py": cand.rendered_tests or "",
        "REPLAY_REPORT.md": replay_md,
    }
    pr_title = f"fix({case.event_type}): heal drift (v{cand.version_no}, {cand.risk_tier})"
    db.add(
        Outbox(
            id=uuid7(),
            workspace_id=case.workspace_id,
            kind="github_pr",
            idempotency_key=f"github_pr:{case.id}:{cand.version_no}",
            payload={
                "case_id": str(case.id),
                "adapter_version_id": str(cand.id),
                "branch": f"driftgate/heal-{case8}-v{cand.version_no}",
                "title": pr_title,
                "body": replay_md,
                "files": pr_files,
            },
        )
    )
    await _notify_heal(db, case, "heal.state")
    await db.commit()
    return {"status": "draining", "drain_total": drain_count}


async def reject_heal_case(db: AsyncSession, *, case_id: UUID, actor: str = "operator") -> dict:
    case = (
        await db.execute(select(HealCase).where(HealCase.id == case_id).with_for_update())
    ).scalar_one_or_none()
    if case is None:
        raise HealActionError(404, "Heal case not found")
    if case.state == "closed":
        return {"status": "closed", "idempotent": True}
    if case.candidate_version_id:
        await db.execute(
            text("UPDATE adapter_versions SET status = 'rejected' WHERE id = :cid"),
            {"cid": case.candidate_version_id},
        )
    case.state = "closed"
    case.version += 1
    db.add(
        AuditLog(
            id=uuid7(),
            workspace_id=case.workspace_id,
            actor=actor,
            action="reject_heal_case",
            subject=str(case.id),
            detail={},
        )
    )
    await _notify_heal(db, case, "heal.state")
    await db.commit()
    return {"status": "closed"}


async def rollback_heal_case(db: AsyncSession, *, case_id: UUID, actor: str = "operator") -> dict:
    case = (
        await db.execute(select(HealCase).where(HealCase.id == case_id).with_for_update())
    ).scalar_one_or_none()
    if case is None:
        raise HealActionError(404, "Heal case not found")
    if not case.candidate_version_id:
        raise HealActionError(409, "No candidate version to roll back")

    cand = (
        await db.execute(
            select(AdapterVersion).where(AdapterVersion.id == case.candidate_version_id)
        )
    ).scalar_one()
    if not cand.parent_id:
        raise HealActionError(409, "No parent version to restore")

    await db.execute(
        text("UPDATE adapter_versions SET status = 'rolled_back' WHERE id = :cid"),
        {"cid": cand.id},
    )
    await db.execute(
        text("UPDATE adapter_versions SET status = 'active' WHERE id = :pid"),
        {"pid": cand.parent_id},
    )
    await db.execute(
        text("UPDATE adapters SET active_version_id = :pid WHERE id = :aid"),
        {"pid": cand.parent_id, "aid": cand.adapter_id},
    )
    rb_reason = (
        f"Rolled back v{cand.version_no} by {actor}; awaiting human review or Retry with Note"
    )
    case.state = "ESCALATED"
    case.escalation_reason = rb_reason
    case.version += 1
    await _append_step(
        db,
        case=case,
        node="ROLLBACK",
        status="escalated",
        summary=rb_reason,
        output={"restored_version_id": str(cand.parent_id)},
    )
    db.add(
        AuditLog(
            id=uuid7(),
            workspace_id=case.workspace_id,
            actor=actor,
            action="rollback_heal_case",
            subject=str(case.id),
            detail={"restored_version_id": str(cand.parent_id)},
        )
    )
    await _notify_heal(db, case, "heal.state")
    await db.commit()
    return {"status": "rolled_back", "restored_version_id": str(cand.parent_id)}


async def render_patch_unified_diff(db: AsyncSession, case_id: UUID) -> str:
    case = (await db.execute(select(HealCase).where(HealCase.id == case_id))).scalar_one_or_none()
    if case is None or not case.candidate_version_id:
        raise HealActionError(404, "Candidate patch not found")
    cand = (
        await db.execute(
            select(AdapterVersion).where(AdapterVersion.id == case.candidate_version_id)
        )
    ).scalar_one()
    parent_mapping: dict[str, Any] = {}
    if cand.parent_id:
        parent = (
            await db.execute(select(AdapterVersion).where(AdapterVersion.id == cand.parent_id))
        ).scalar_one_or_none()
        if parent:
            parent_mapping = parent.mapping

    old_lines = json.dumps(parent_mapping, indent=2, sort_keys=True).splitlines(keepends=True)
    new_lines = json.dumps(cand.mapping, indent=2, sort_keys=True).splitlines(keepends=True)
    diff = difflib.unified_diff(
        old_lines,
        new_lines,
        fromfile=f"adapters/{case.event_type}.v{cand.version_no - 1}.mapping.json",
        tofile=f"adapters/{case.event_type}.v{cand.version_no}.mapping.json",
    )
    return "".join(diff)
