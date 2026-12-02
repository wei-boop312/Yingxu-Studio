"""Freeze reusable structure without inheriting another SKU's evidence."""

from datetime import datetime
from uuid import UUID

from fastapi import HTTPException

from visual_platform.services import studio


async def frozen_structure(conn, source_project, manifest):
    files = manifest.get("files", [])
    entries = files + manifest.get("pending_slots", [])
    positions = {UUID(item["slot_id"]): item.get("slot_number") for item in entries}
    if not files or not positions or len(positions) > 50:
        raise HTTPException(409, "case_structure_unavailable")
    rows = await conn.fetch(
        "SELECT id,title,purpose,required_fact_keys FROM app.studio_slots WHERE project_id=$1 AND id=ANY($2::uuid[])",
        source_project["id"],
        list(positions),
    )
    if len(rows) != len(positions):
        raise HTTPException(409, "case_structure_unavailable")
    plan_raw = await conn.fetchval(
        "SELECT snapshot FROM app.studio_plans WHERE project_id=$1 AND id=$2",
        source_project["id"],
        UUID(files[0]["plan_id"]),
    )
    if not plan_raw:
        raise HTTPException(409, "case_structure_unavailable")
    plan = studio.document(plan_raw)
    return {
        "platform": manifest.get("platform", source_project["platform"]),
        "marketplace": manifest.get("marketplace", source_project["marketplace"]),
        "language": manifest.get("language", source_project["language"]),
        "image_use": manifest.get("image_use", source_project["image_use"]),
        "category": source_project["category"],
        "output": plan["output_spec"],
        "slots": [
            {
                "title": row["title"],
                "purpose": row["purpose"],
                "required_fact_keys": row["required_fact_keys"],
            }
            for row in sorted(rows, key=lambda row: positions[row["id"]])
        ],
    }


async def case(conn, identity):
    row = await conn.fetchrow("SELECT * FROM app.studio_cases WHERE id=$1", identity)
    if not row:
        raise HTTPException(404, "not_found")
    item = dict(row)
    item["snapshot"] = studio.document(item["snapshot"])
    return item


async def structure(conn, item):
    saved = item["snapshot"].get("reusable_structure")
    if saved:
        return saved
    # Legacy saved cases retain the formal manifest and immutable plan IDs.
    project = await studio.project(conn, item["project_id"])
    return await frozen_structure(conn, project, item["snapshot"]["delivery"])


async def production_history(conn, source_project, manifest):
    positions = {
        UUID(item["slot_id"]): item["slot_number"]
        for item in manifest["files"] + manifest.get("pending_slots", [])
    }
    rows = await conn.fetch(
        "SELECT r.id,r.output_id,r.decision,r.critical,r.notes,r.created_at,o.slot_id "
        "FROM app.studio_reviews r JOIN app.studio_outputs o ON o.id=r.output_id "
        "WHERE o.project_id=$1 AND o.slot_id=ANY($2::uuid[]) AND r.created_at<=$3 "
        "ORDER BY r.created_at DESC,r.id DESC LIMIT 200",
        source_project["id"],
        list(positions),
        datetime.fromisoformat(manifest["created_at"]),
    )
    return [
        {
            "review_id": str(row["id"]),
            "output_id": str(row["output_id"]),
            "slot_number": positions[row["slot_id"]],
            "decision": row["decision"],
            "critical": row["critical"],
            "notes": row["notes"],
            "created_at": row["created_at"].isoformat(),
        }
        for row in rows
    ]
