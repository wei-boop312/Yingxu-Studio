"""Isolated restore fixture: real private receipt bytes, no host/model calls."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from uuid import UUID, uuid4

import psycopg

from visual_platform.db.result import required_row
from visual_platform.providers.comfyui_target import bound_profile
from visual_platform.services.backup import require
from visual_platform.storage.s3 import S3Storage


def prepare_studio_restore(client, headers, settings, worker_dsn, user, product, source):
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
    original = client.app.state.settings
    raw_profile = (
        Path(__file__).resolve().parents[3] / "docs/examples/studio-comfy-flux2-profile.json"
    ).read_text(encoding="utf-8")
    client.app.state.settings = replace(
        original, studio_comfy_url="http://127.0.0.1:9", studio_comfy_profile=raw_profile
    )
    try:
        configured = bound_profile(client.app.state.settings)
        current = client.get("/api/v1/studio/projects/" + project["id"]).json()
        response = client.post(
            "/api/v1/studio/projects/" + project["id"] + "/slots/" + slot + "/executions",
            json={
                "expected_revision": current["revision"],
                "plan_id": plan["id"],
                "source_asset_version_id": source,
                "execution_kind": "connection_test",
                "profile_id": configured.profile_id,
                "expected_profile_sha256": configured.profile_sha256,
                "confirmed_target_execution": True,
            },
            headers={**headers, "idempotency-key": "restore:" + str(uuid4())},
        )
        require(response.status_code == 201, "restore intent creation failed")
        identity = UUID(response.json()["id"])
    finally:
        client.app.state.settings = original
    # Synthetic unknown boundary for backup testing. No POST to a host is sent.
    with psycopg.connect(worker_dsn) as connection:
        job = required_row(
            connection.execute("SELECT ops.claim_studio_intent(%s,'restore-fixture')", (identity,))
        )[0]
        require(job is not None, "restore intent claim failed")
        connection.commit()
        for action, payload in (
            (
                "freeze",
                {
                    "workflow_sha256": hashlib.sha256(b"synthetic restore graph").hexdigest(),
                    "input_sha256": job["source"]["sha256"],
                    "execution_kind": "connection_test",
                    "target_fingerprint": hashlib.sha256(b"no host called").hexdigest(),
                },
            ),
            ("start_submission", {}),
            (
                "uncertain",
                {"reason": "synthetic_restore_fixture_no_host_called", "supplier_cost": "unknown"},
            ),
        ):
            connection.execute(
                "SELECT ops.advance_studio_intent(%s,'restore-fixture',%s,%s,%s::jsonb)",
                (identity, job["fencing_token"], action, json.dumps(payload)),
            )
            connection.commit()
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
        with psycopg.connect(worker_dsn) as connection:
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
        "user_id": str(user),
        "intent_id": str(identity),
        "note_id": note["id"],
        "receipt_sha256": digest,
        "receipt_bytes": len(raw),
        "real_model_execution": False,
    }


def verify_studio_restore(fixture, settings):
    with psycopg.connect(settings.api_database_url) as connection:
        connection.execute("SELECT set_config('app.user_id',%s,true)", (fixture["user_id"],))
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
