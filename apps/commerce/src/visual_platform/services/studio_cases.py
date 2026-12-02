"""Freeze reusable structure without inheriting another SKU's evidence."""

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
        "platform": manifest["platform"],
        "marketplace": manifest["marketplace"],
        "language": manifest["language"],
        "image_use": manifest["image_use"],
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
