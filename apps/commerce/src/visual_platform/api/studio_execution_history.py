"""Tenant-scoped, read-only execution history for Studio page recovery.

No host requests, submission, receipt payloads or private storage references.
Register this router alongside studio_connections during integration.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from visual_platform.api.auth import current_user
from visual_platform.db.transactions import tenant_transaction
from visual_platform.services import studio

router = APIRouter(prefix="/api/v1/studio", tags=["studio"])


@router.get("/projects/{project_id}/executions")
async def execution_history(
    project_id: UUID,
    request: Request,
    limit: int = Query(default=100, ge=1, le=100),
    before: UUID | None = None,
    user=Depends(current_user),
):
    async with tenant_transaction(request.app.state.api_pool, user["id"]) as conn:
        await studio.project(conn, project_id)
        fields = """id,project_id,slot_id,plan_id,source_asset_version_id,
            profile_id,execution_kind,status,cancel_requested,created_at,updated_at,previous_intent_id"""
        if before is not None:
            anchor = await conn.fetchrow(
                "SELECT created_at,id FROM app.studio_execution_intents "
                "WHERE project_id=$1 AND id=$2",
                project_id,
                before,
            )
            if anchor is None:
                raise HTTPException(404, "not_found")
            rows = await conn.fetch(
                f"SELECT {fields} FROM app.studio_execution_intents "
                "WHERE project_id=$1 AND (created_at,id)<($2,$3) "
                "ORDER BY created_at DESC,id DESC LIMIT $4",
                project_id,
                anchor["created_at"],
                anchor["id"],
                limit + 1,
            )
        else:
            rows = await conn.fetch(
                f"SELECT {fields} FROM app.studio_execution_intents "
                "WHERE project_id=$1 ORDER BY created_at DESC,id DESC LIMIT $2",
                project_id,
                limit + 1,
            )
        page = rows[:limit]
        items = []
        for row in page:
            item = dict(row)
            # Queued preparation can be cancelled before submission. In-flight
            # host cancellation requires its separate verified capability.
            item["can_cancel"] = (
                item["status"] in ("queued", "preparing") and not item["cancel_requested"]
            )
            items.append(item)
        return {
            "items": items,
            "next_cursor": str(page[-1]["id"]) if len(rows) > limit else None,
        }
