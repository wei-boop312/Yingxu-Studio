"""Tenant-scoped structure reuse and manual, source-labelled feedback."""

import json
from uuid import UUID, uuid4, uuid5

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from visual_platform.api.auth import current_user
from visual_platform.db.transactions import tenant_transaction
from visual_platform.domain.studio.contracts import CaseFeedbackWrite, CaseReuseWrite, ProjectCreate
from visual_platform.services import studio, studio_cases

router = APIRouter(prefix="/api/v1/studio/cases", tags=["studio"])


@router.get("/{identity}")
async def case_detail(identity: UUID, request: Request, user=Depends(current_user)):
    async with tenant_transaction(request.app.state.api_pool, user["id"]) as conn:
        item = await studio_cases.case(conn, identity)
        item["reusable_structure"] = await studio_cases.structure(conn, item)
        rows = await conn.fetch(
            "SELECT id,source,period_start,period_end,counts,created_at FROM app.studio_case_feedback "
            "WHERE case_id=$1 ORDER BY created_at DESC,id DESC LIMIT 100",
            identity,
        )
        item["feedback"] = [
            {
                **dict(row),
                "counts": studio.document(row["counts"]),
                "verification": "manual_report_unverified",
            }
            for row in rows
        ]
        return item


@router.post("/{identity}/reuse", status_code=201)
async def reuse_case(
    identity: UUID,
    body: CaseReuseWrite,
    request: Request,
    idempotency_key: str = Header(min_length=1, max_length=200),
    user=Depends(current_user),
):
    project_id = uuid5(user["id"], "studio-case-reuse:" + idempotency_key)
    async with tenant_transaction(request.app.state.api_pool, user["id"]) as conn:
        await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended($1,0))", str(project_id))
        item = await studio_cases.case(conn, identity)
        target = await studio.sku(conn, body.sku_id, lock=True)
        prior = await conn.fetchrow("SELECT * FROM app.studio_projects WHERE id=$1", project_id)
        if prior:
            if (
                prior["source_case_id"] != identity
                or prior["sku_id"] != body.sku_id
                or prior["title"] != body.title
            ):
                raise HTTPException(409, "idempotency_conflict")
            return {**await studio.view(conn, project_id), "idempotent_replay": True}
        template = await studio_cases.structure(conn, item)
        slots = template["slots"]
        configured = ProjectCreate.model_validate(
            {
                **{
                    key: template[key]
                    for key in (
                        "platform",
                        "marketplace",
                        "language",
                        "category",
                        "image_use",
                        "output",
                    )
                },
                "sku_id": body.sku_id,
                "title": body.title,
                "template": "custom",
                "slot_count": len(slots),
            }
        )
        await conn.execute(
            """INSERT INTO app.studio_projects
            (id,user_id,product_id,sku_id,title,platform,marketplace,language,category,image_use,output_spec,source_case_id)
            VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11::jsonb,$12)""",
            project_id,
            user["id"],
            target["product_id"],
            body.sku_id,
            body.title,
            configured.platform,
            configured.marketplace,
            configured.language,
            configured.category,
            configured.image_use,
            configured.output.model_dump_json(),
            identity,
        )
        for number, slot in enumerate(slots, 1):
            await conn.execute(
                "INSERT INTO app.studio_slots(id,user_id,project_id,display_number,title,purpose,required_fact_keys) "
                "VALUES($1,$2,$3,$4,$5,$6,$7)",
                uuid4(),
                user["id"],
                project_id,
                number,
                slot["title"],
                slot["purpose"],
                slot["required_fact_keys"],
            )
        return {**await studio.view(conn, project_id), "idempotent_replay": False}


@router.post("/{identity}/feedback", status_code=201)
async def feedback(
    identity: UUID, body: CaseFeedbackWrite, request: Request, user=Depends(current_user)
):
    async with tenant_transaction(request.app.state.api_pool, user["id"]) as conn:
        await studio_cases.case(conn, identity)
        values = body.counts.model_dump(mode="json")
        inserted = await conn.fetchval(
            "INSERT INTO app.studio_case_feedback(id,user_id,case_id,source,period_start,period_end,counts) "
            "VALUES($1,$2,$3,$4,$5,$6,$7::jsonb) ON CONFLICT(id) DO NOTHING RETURNING id",
            body.id,
            user["id"],
            identity,
            body.source,
            body.period_start,
            body.period_end,
            json.dumps(values),
        )
        if inserted is None:
            prior = await conn.fetchrow(
                "SELECT * FROM app.studio_case_feedback WHERE id=$1", body.id
            )
            if (
                not prior
                or prior["case_id"] != identity
                or prior["source"] != body.source
                or prior["period_start"] != body.period_start
                or prior["period_end"] != body.period_end
                or studio.document(prior["counts"]) != values
            ):
                raise HTTPException(409, "idempotency_conflict")
        return {
            "id": body.id,
            "idempotent_replay": inserted is None,
            "verification": "manual_report_unverified",
        }
