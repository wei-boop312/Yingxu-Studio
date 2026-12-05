"""Authenticated Studio execution intent API.

Only ever uses an explicitly configured loopback target and an operator-bound
capability/version/model profile. It never scans the network, never infers a
host identity from installed source, and never submits work by itself: it
persists durable intents that a fenced worker claims. Diagnostics classify an
explicitly requested read-only probe; they are not run automatically at import,
startup, or by this module's creation/query/cancel paths.
"""

from uuid import UUID, uuid5

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from visual_platform.api.auth import current_user
from visual_platform.api.studio_outputs import active_plan
from visual_platform.db.transactions import tenant_transaction
from visual_platform.domain.studio.contracts import ExecutionCreate, ExecutionNoteWrite, digest
from visual_platform.providers.comfyui import (
    ComfyAuthenticationRequired,
    ComfyUnavailable,
    LocalComfy,
)
from visual_platform.providers.comfyui_target import (
    IMAGE_INFERENCE,
    bound_profile,
    classify_diagnosis,
    execution_enabled,
)
from visual_platform.services import studio

router = APIRouter(prefix="/api/v1/studio", tags=["studio"])


def _configured(request):
    profile = bound_profile(request.app.state.settings)
    if profile is None:
        raise HTTPException(409, "comfy_target_not_configured")
    return profile


@router.get("/connections/local")
async def connection_state(request: Request, user=Depends(current_user)):
    """Configuration/diagnosis contract only; no probe, no inferred version."""
    settings = request.app.state.settings
    profile = bound_profile(settings)
    configured = profile is not None
    return {
        "configured": configured,
        "profile_id": profile.profile_id if profile else None,
        "profile_sha256": profile.profile_sha256 if profile else None,
        "version_policy": profile.version_policy if profile else "unverified",
        "accepted_versions": list(profile.accepted_versions) if profile else [],
        "required_capabilities": dict(profile.required_capabilities) if profile else {},
        "required_models": list(profile.required_models) if profile else [],
        # Live identity is only ever obtained from an explicitly requested
        # diagnosis; it is deliberately absent here.
        "server_version": None,
        "object_info_sha256": None,
        "generation_template_verified": False,
        "connection_test_declared": configured,
        "inference_profile_bound": bool(profile and profile.required_models),
        "execution_enabled": execution_enabled(settings, profile),
        "diagnosis_states": [
            "unreachable",
            "authentication_required",
            "incompatible_response",
            "version_unverified",
            "version_not_accepted",
            "missing_nodes",
            "missing_models",
            "ready",
        ],
        "notice": "No probe performed. The installed source version is not the live "
        "host identity; version compatibility is an explicit policy.",
    }


@router.post("/connections/local/diagnose")
async def diagnose(request: Request, user=Depends(current_user)):
    """Explicit, read-only diagnosis of the configured target, classified."""
    profile = _configured(request)
    client = LocalComfy(profile.url)
    try:
        try:
            summary, nodes = await client.diagnose()
        except ComfyAuthenticationRequired:
            verdict = classify_diagnosis(None, None, profile, reachable=True, auth_required=True)
            return {"configured": True, "verdict": verdict.to_dict()}
        except ComfyUnavailable:
            verdict = classify_diagnosis(None, None, profile, reachable=False)
            return {"configured": True, "verdict": verdict.to_dict()}
        verdict = classify_diagnosis(summary, nodes, profile)
        return {"configured": True, "verdict": verdict.to_dict()}
    finally:
        await client.close()


def public_intent(row):
    kind = row["execution_kind"]
    result = studio.document(row["result"]) or {}
    public_result = {
        key: result[key]
        for key in (
            "reason",
            "detail",
            "supplier_cost",
            "definitive",
            "output_id",
            "review_state",
            "current_scope",
            "basis_drift",
            "execution_kind",
        )
        if key in result and isinstance(result[key], (str, bool, int, type(None)))
    }
    return {
        key: row[key]
        for key in (
            "id",
            "project_id",
            "slot_id",
            "plan_id",
            "prompt_id",
            "execution_kind",
            "profile_id",
            "status",
            "cancel_requested",
            "created_at",
            "updated_at",
            "previous_intent_id",
        )
    } | {
        "result": public_result,
        # Declared scope of the workflow, not proof that a host executed it.
        "connection_only": kind != IMAGE_INFERENCE,
        "real_model_execution": kind == IMAGE_INFERENCE,
        "execution_label_source": "declared_execution_kind",
    }


@router.post("/projects/{project_id}/slots/{slot_id}/executions", status_code=201)
async def create_execution(
    project_id: UUID,
    slot_id: UUID,
    body: ExecutionCreate,
    request: Request,
    idempotency_key: str = Header(min_length=1, max_length=200),
    user=Depends(current_user),
):
    settings = request.app.state.settings
    profile = _configured(request)
    if body.profile_id != profile.profile_id:
        raise HTTPException(409, "profile_id_not_bound_to_target")
    if body.expected_profile_sha256 != profile.profile_sha256:
        raise HTTPException(409, "profile_sha256_not_bound_to_target")
    if body.execution_kind == IMAGE_INFERENCE and not execution_enabled(settings, profile):
        raise HTTPException(409, "inference_execution_not_confirmed")
    # A ready generation template still needs a separate real-execution
    # acceptance; creating an intent is not a quality or host-execution claim.
    request_hash = digest(
        {
            "project_id": str(project_id),
            "slot_id": str(slot_id),
            "execution_kind": body.execution_kind,
            "profile_id": body.profile_id,
            "profile_sha256": profile.profile_sha256,
            "input": body.model_dump(mode="json"),
        }
    )
    identity = uuid5(user["id"], "studio-execution:" + idempotency_key)
    async with tenant_transaction(request.app.state.api_pool, user["id"]) as conn:
        project = await studio.project(conn, project_id, lock=True)
        prior = await conn.fetchrow(
            "SELECT * FROM app.studio_execution_intents WHERE idempotency_key=$1", idempotency_key
        )
        if prior:
            if prior["request_hash"] != request_hash:
                raise HTTPException(409, "idempotency_conflict")
            return {**public_intent(prior), "idempotent_replay": True}
        if project["revision"] != body.expected_revision:
            raise HTTPException(409, "revision_conflict")
        slot = active_plan(await studio.view(conn, project_id), slot_id, body.plan_id)
        if slot["plan"]["route"] != "comfyui":
            raise HTTPException(409, "plan_route_mismatch")
        if not any(
            r["asset_version_id"] == str(body.source_asset_version_id)
            and r["role"] == "product"
            and r["confirmed"]
            and r["physical_face"] in slot["plan"]["allowed_faces"]
            and r["physical_face"] != "UNKNOWN"
            for r in slot["plan"]["references"]
        ):
            raise HTTPException(422, "source_not_in_frozen_plan")
        active = await conn.fetchrow(
            "SELECT * FROM app.studio_execution_intents WHERE slot_id=$1 "
            "AND status NOT IN ('succeeded','failed','cancelled') ORDER BY created_at LIMIT 1",
            slot_id,
        )
        if active:
            if active["request_hash"] != request_hash:
                raise HTTPException(409, "comfy_existing_execution_requires_reconciliation")
            return {**public_intent(active), "idempotent_replay": True}
        previous = await conn.fetchval(
            "SELECT id FROM app.studio_execution_intents WHERE slot_id=$1 "
            "ORDER BY created_at DESC,id DESC LIMIT 1",
            slot_id,
        )
        if body.previous_intent_id != previous:
            raise HTTPException(409, "previous_execution_changed_refresh_required")
        row = await conn.fetchrow(
            """INSERT INTO app.studio_execution_intents
        (id,user_id,product_id,project_id,slot_id,plan_id,source_asset_version_id,
         target_url,prompt_id,profile_id,profile_sha256,execution_kind,request_hash,idempotency_key,previous_intent_id)
        VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15) RETURNING *""",
            identity,
            user["id"],
            project["product_id"],
            project_id,
            slot_id,
            body.plan_id,
            body.source_asset_version_id,
            profile.url,
            uuid5(identity, "prompt"),
            body.profile_id,
            profile.profile_sha256,
            body.execution_kind,
            request_hash,
            idempotency_key,
            body.previous_intent_id,
        )
        return {**public_intent(row), "idempotent_replay": False}


@router.get("/executions/{identity}")
async def get_execution(identity: UUID, request: Request, user=Depends(current_user)):
    async with tenant_transaction(request.app.state.api_pool, user["id"]) as conn:
        row = await conn.fetchrow(
            "SELECT * FROM app.studio_execution_intents WHERE id=$1", identity
        )
        if not row:
            raise HTTPException(404, "not_found")
        return public_intent(row)


@router.post("/executions/{identity}/cancel")
async def cancel_execution(identity: UUID, request: Request, user=Depends(current_user)):
    async with tenant_transaction(request.app.state.api_pool, user["id"]) as conn:
        if not await conn.fetchval(
            "SELECT id FROM app.studio_execution_intents WHERE id=$1", identity
        ):
            raise HTTPException(404, "not_found")
        return studio.document(await conn.fetchval("SELECT app.cancel_studio_intent($1)", identity))


@router.get("/executions/{identity}/notes")
async def execution_notes(identity: UUID, request: Request, user=Depends(current_user)):
    async with tenant_transaction(request.app.state.api_pool, user["id"]) as conn:
        if not await conn.fetchval(
            "SELECT id FROM app.studio_execution_intents WHERE id=$1", identity
        ):
            raise HTTPException(404, "not_found")
        rows = await conn.fetch(
            "SELECT id,note,observed_status,created_at FROM app.studio_execution_notes "
            "WHERE intent_id=$1 ORDER BY created_at DESC,id DESC LIMIT 100",
            identity,
        )
        return {"items": [dict(row) for row in rows]}


@router.post("/executions/{identity}/notes", status_code=201)
async def append_execution_note(
    identity: UUID, body: ExecutionNoteWrite, request: Request, user=Depends(current_user)
):
    # Append-only operator observation. It never closes an unknown submission,
    # changes costs, grants a retry or sends a host request.
    if not body.note.strip():
        raise HTTPException(422, "empty_execution_note")
    async with tenant_transaction(request.app.state.api_pool, user["id"]) as conn:
        row = await conn.fetchrow(
            "SELECT status FROM app.studio_execution_intents WHERE id=$1", identity
        )
        if not row:
            raise HTTPException(404, "not_found")
        prior = await conn.fetchrow("SELECT * FROM app.studio_execution_notes WHERE id=$1", body.id)
        if prior:
            if prior["intent_id"] != identity or prior["note"] != body.note:
                raise HTTPException(409, "idempotency_conflict")
            return {"id": body.id, "idempotent_replay": True}
        inserted = await conn.fetchval(
            "INSERT INTO app.studio_execution_notes(id,user_id,intent_id,note,observed_status) "
            "VALUES($1,$2,$3,$4,$5) ON CONFLICT(id) DO NOTHING RETURNING id",
            body.id,
            user["id"],
            identity,
            body.note,
            row["status"],
        )
        if inserted is None:
            prior = await conn.fetchrow(
                "SELECT * FROM app.studio_execution_notes WHERE id=$1", body.id
            )
            if not prior or prior["intent_id"] != identity or prior["note"] != body.note:
                raise HTTPException(409, "idempotency_conflict")
            return {"id": body.id, "idempotent_replay": True}
        return {"id": body.id, "idempotent_replay": False}
