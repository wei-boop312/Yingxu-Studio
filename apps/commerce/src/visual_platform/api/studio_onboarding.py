"""Create metadata in one transaction; never infer facts, upload or generate."""

from typing import Literal
from uuid import uuid5

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import Field, model_validator

from visual_platform.api.auth import current_user
from visual_platform.db.transactions import tenant_transaction
from visual_platform.domain.platforms import Platform
from visual_platform.domain.schemas import StrictModel
from visual_platform.domain.studio.contracts import ProjectCreate, digest
from visual_platform.services import studio

router = APIRouter(prefix="/api/v1/studio", tags=["studio"])
TARGETS: dict[str, tuple[Platform, str, str]] = {
    "amazon_us": ("amazon", "US", "en"),
    "temu_us": ("temu", "US", "en"),
    "ozon_ru": ("ozon", "RU", "ru"),
}


class ProjectStart(StrictModel):
    name: str = Field(strict=True, min_length=1, max_length=240)
    target: Literal["amazon_us", "temu_us", "ozon_ru"] = "amazon_us"
    template: Literal["sop10", "detail6"] = "sop10"

    @model_validator(mode="after")
    def meaningful_name(self):
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("product_name_required")
        return self


@router.post("/project-starts", status_code=201)
async def start_project(
    body: ProjectStart,
    request: Request,
    idempotency_key: str = Header(min_length=1, max_length=200),
    user=Depends(current_user),
):
    identity = uuid5(user["id"], "studio-project-start:" + idempotency_key)
    request_hash = digest(body.model_dump(mode="json"))
    async with tenant_transaction(request.app.state.api_pool, user["id"]) as conn:
        # Serialise the same key even before its row exists. A lost response
        # can be retried with the same key without duplicating any entity.
        await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended($1,0))", str(identity))
        prior = await conn.fetchrow("SELECT * FROM app.studio_project_starts WHERE id=$1", identity)
        if prior:
            if prior["request_hash"] != request_hash:
                raise HTTPException(409, "idempotency_conflict")
            return {**await studio.view(conn, prior["project_id"]), "idempotent_replay": True}
        product, sku_id, project_id = (
            uuid5(identity, name) for name in ("product", "sku", "project")
        )
        await conn.execute(
            "INSERT INTO app.products(id,user_id,name,category) VALUES($1,$2,$3,'generic')",
            product,
            user["id"],
            body.name,
        )
        sku = await conn.fetchrow(
            "INSERT INTO app.studio_skus(id,user_id,product_id,code,name) VALUES($1,$2,$3,$4,$5) RETURNING *",
            sku_id,
            user["id"],
            product,
            "YS-" + identity.hex[:10].upper(),
            body.name,
        )
        platform, marketplace, language = TARGETS[body.target]
        configured = ProjectCreate(
            sku_id=sku_id,
            title=body.name,
            platform=platform,
            marketplace=marketplace,
            language=language,
            category="generic",
            image_use="GALLERY",
            template=body.template,
            slot_count=6 if body.template == "detail6" else 10,
        )
        project = await studio.create_project_rows(
            conn, user["id"], sku, configured, identity=project_id
        )
        await conn.execute(
            "INSERT INTO app.studio_project_starts(id,user_id,request_hash,project_id) VALUES($1,$2,$3,$4)",
            identity,
            user["id"],
            request_hash,
            project_id,
        )
        return {**project, "idempotent_replay": False}
