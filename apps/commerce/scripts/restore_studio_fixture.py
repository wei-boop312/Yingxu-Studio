"""Isolated restore fixture: real private receipt bytes, no host/model calls."""

import hashlib
import json
from uuid import UUID, uuid4

import psycopg

from visual_platform.services.backup import require
from visual_platform.storage.s3 import S3Storage


def prepare_studio_restore(client, headers, settings, owner, user, product, source):
    def write(path, body):
        response = client.post("/api/v1/studio" + path, json=body, headers=headers)
        require(response.status_code == 201, "synthetic Studio restore API failed")
        return response.json()

    sku = write("/skus", {"product_id": product, "code": "RESTORE", "name": "Synthetic restore"})
    reference = write(
        "/skus/" + sku["id"] + "/references",
        {
            "asset_version_id": source,
            "role": "product",
            "physical_face": "FRONT",
            "confirmed": True,
        },
    )
    fact = write(
        "/skus/" + sku["id"] + "/facts",
        {
            "fact_key": "appearance",
            "label": "Synthetic",
            "value": "Synthetic restore block",
            "status": "confirmed",
            "reference_ids": [reference["id"]],
        },
    )
    project = write(
        "/projects",
        {
            "sku_id": sku["id"],
            "template": "custom",
            "slot_count": 1,
            "title": "Synthetic receipt restore",
            "platform": "amazon",
            "marketplace": "US",
            "language": "en",
            "category": "generic",
            "image_use": "GALLERY",
            "output": {"width": 256, "height": 256, "format": "png"},
        },
    )
    slot = project["slots"][0]["id"]
    plan = write(
        "/projects/" + project["id"] + "/slots/" + slot + "/plans",
        {
            "expected_revision": project["revision"],
            "goal": "Synthetic restore",
            "copy": "Synthetic",
            "fact_version_ids": [fact["id"]],
            "reference_ids": [reference["id"]],
            "allowed_faces": ["FRONT"],
            "route": "comfyui",
        },
    )
    identity = uuid4()
    with psycopg.connect(owner) as connection:
        connection.execute(
            """INSERT INTO app.studio_execution_intents
            (id,user_id,product_id,project_id,slot_id,plan_id,source_asset_version_id,
             target_url,prompt_id,profile_id,profile_sha256,execution_kind,request_hash,idempotency_key,
             status,submission_started_at,next_poll_at)
            VALUES(%s,%s,%s,%s,%s,%s,%s,'http://127.0.0.1:9',%s,'restore-synthetic',%s,
             'connection_test',%s,%s,'uncertain',now(),now()+interval '1 day')""",
            (
                identity,
                user,
                product,
                project["id"],
                slot,
                plan["id"],
                source,
                uuid4(),
                "a" * 64,
                "b" * 64,
                "restore:" + str(identity),
            ),
        )
    raw = json.dumps(
        {
            "scope": "synthetic restore receipt",
            "real_model_execution": False,
            "intent_id": str(identity),
        }
    ).encode()
    digest = hashlib.sha256(raw).hexdigest()
    key = f"studio-execution/{user}/{identity}/submission/{digest}"
    storage = S3Storage(settings)
    try:
        version = storage.put_immutable(key, raw, "application/json")
        with psycopg.connect(owner) as connection:
            connection.execute("SET LOCAL ROLE app_worker")
            connection.execute(
                "SELECT ops.append_studio_receipt(%s,'submission',%s,%s,%s,%s,%s,'application/json')",
                (identity, storage.bucket, key, version, digest, len(raw)),
            )
    finally:
        storage.close()
    note = write(
        "/executions/" + str(identity) + "/notes",
        {
            "id": str(uuid4()),
            "note": "Synthetic restore observation; unknown must not be resubmitted.",
        },
    )
    return {
        "intent_id": str(identity),
        "note_id": note["id"],
        "receipt_sha256": digest,
        "receipt_bytes": len(raw),
        "real_model_execution": False,
    }


def verify_studio_restore(fixture, settings, owner):
    with psycopg.connect(owner) as connection:
        row = connection.execute(
            "SELECT bucket,object_key,storage_version_id,sha256,byte_size FROM app.studio_execution_receipts "
            "WHERE intent_id=%s AND kind='submission'",
            (UUID(fixture["intent_id"]),),
        ).fetchone()
        state = connection.execute(
            "SELECT status,submission_started_at FROM app.studio_execution_intents WHERE id=%s",
            (UUID(fixture["intent_id"]),),
        ).fetchone()
        note = connection.execute(
            "SELECT observed_status FROM app.studio_execution_notes WHERE id=%s AND intent_id=%s",
            (UUID(fixture["note_id"]), UUID(fixture["intent_id"])),
        ).fetchone()
    require(row is not None and row[0] == settings.s3_bucket, "restored Studio receipt missing")
    require(
        state is not None and state[0] == "uncertain" and state[1] is not None,
        "restore must retain unknown submission and marker",
    )
    require(note is not None and note[0] == "uncertain", "restored operator observation missing")
    # require() raises on false, but type checkers need this explicit narrowing.
    if row is None:
        raise ValueError("restored Studio receipt missing")
    storage = S3Storage(settings)
    try:
        raw, _, _ = storage.get(row[1], version=row[2], limit=8192)
    finally:
        storage.close()
    actual_sha = hashlib.sha256(raw).hexdigest()
    require(
        actual_sha == row[3] == fixture["receipt_sha256"], "restored Studio receipt hash mismatch"
    )
    require(
        len(raw) == row[4] == fixture["receipt_bytes"], "restored Studio receipt length mismatch"
    )
    return {
        "receipt_sha256": actual_sha,
        "receipt_bytes": len(raw),
        "unknown_marker_preserved": True,
        "operator_note_preserved": True,
        "real_model_execution": False,
    }
