"""Real PostgreSQL role/fence/transaction coverage; no ComfyUI calls or inference.

Fixture intents and output metadata are synthetic SQL protocol inputs. These
tests do not claim that a model produced an image or that bytes meet V3 quality.
"""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from threading import Barrier
from uuid import UUID, uuid4

import psycopg
from test_studio_execution_history import ExecutionFixture

from visual_platform.providers.comfyui_target import bound_profile


class ExecutionProtocolTests(ExecutionFixture):
    def execution_request(self, extra_reference=None):
        raw_profile = (
            Path(__file__).resolve().parents[4] / "docs/examples/studio-comfy-flux2-profile.json"
        ).read_text(encoding="utf-8")
        self.client.app.state.settings = replace(
            self.client.app.state.settings,
            studio_comfy_url="http://127.0.0.1:9",
            studio_comfy_profile=raw_profile,
        )
        profile = bound_profile(self.client.app.state.settings)
        before = self.client.get("/api/v1/studio/projects/" + self.project["id"]).json()
        slot = before["slots"][0]["id"]
        plan = self.write(
            "/projects/" + before["id"] + "/slots/" + slot + "/plans",
            {
                "expected_revision": before["revision"],
                "goal": "Synthetic API intent",
                "copy": "Synthetic",
                "fact_version_ids": [self.fact],
                "reference_ids": [self.reference] + ([extra_reference] if extra_reference else []),
                "allowed_faces": ["FRONT"],
                "route": "comfyui",
            },
        )
        current = self.client.get("/api/v1/studio/projects/" + before["id"]).json()
        return (
            "/api/v1/studio/projects/" + before["id"] + "/slots/" + slot + "/executions",
            {
                "expected_revision": current["revision"],
                "plan_id": plan["id"],
                "source_asset_version_id": self.version,
                "execution_kind": "connection_test",
                "profile_id": profile.profile_id,
                "expected_profile_sha256": profile.profile_sha256,
                "confirmed_target_execution": True,
            },
        )

    @contextmanager
    def worker_connection(self):
        with psycopg.connect(self.owner) as connection:
            connection.execute("SET ROLE app_worker")
            self.assertEqual(connection.execute("SELECT current_user").fetchone()[0], "app_worker")
            yield connection

    def create_intent(self):
        identity = self.seed_intent(self.project)
        with psycopg.connect(self.owner) as connection:
            connection.execute(
                "UPDATE app.studio_execution_intents SET next_poll_at=now() WHERE id=%s",
                (identity,),
            )
        return identity

    def claim(self, identity, owner="worker-one"):
        with self.worker_connection() as connection:
            return connection.execute(
                "SELECT ops.claim_studio_intent(%s,%s)", (identity, owner)
            ).fetchone()[0]

    def advance(self, job, action, payload=None, owner="worker-one"):
        with self.worker_connection() as connection:
            connection.execute(
                "SELECT ops.advance_studio_intent(%s,%s,%s,%s,%s::jsonb)",
                (job["id"], owner, job["fencing_token"], action, json.dumps(payload or {})),
            )

    def state(self, job, owner="worker-one"):
        with self.worker_connection() as connection:
            return connection.execute(
                "SELECT ops.read_studio_intent_state(%s,%s,%s)",
                (job["id"], owner, job["fencing_token"]),
            ).fetchone()[0]

    @staticmethod
    def snapshot(job):
        return {
            "workflow_sha256": "c" * 64,
            "input_sha256": job["source"]["sha256"],
            "execution_kind": job["execution_kind"],
            "target_fingerprint": "d" * 64,
            "output_node_id": "8",
        }

    def change_spec(self, width=320):
        before = self.client.get("/api/v1/studio/projects/" + self.project["id"]).json()
        response = self.client.put(
            "/api/v1/studio/projects/" + self.project["id"] + "/output-spec",
            json={
                "expected_revision": before["revision"],
                "output": {**before["output_spec"], "width": width},
            },
            headers=self.write_headers(),
        )
        self.assertEqual(response.status_code, 200, response.text)

    def test_frozen_basis_survives_transactions_and_unknown_submission_is_not_requeued(self):
        identity = self.create_intent()
        job = self.claim(identity)
        self.assertEqual(job["status"], "preparing")
        self.assertIsNone(self.claim(identity, "contender"))
        self.advance(job, "freeze", self.snapshot(job))
        frozen = self.state(job)["frozen_basis"]
        self.assertEqual(frozen["source_sha256"], job["source"]["sha256"])
        self.assertEqual(frozen["plan_sha256"], job["plan_sha256"])
        self.assertEqual(frozen["output_spec"], job["plan"]["output_spec"])
        with self.assertRaises(psycopg.errors.RaiseException):
            self.advance(job, "freeze", self.snapshot(job))
        self.advance(job, "start_submission")
        self.assertEqual(self.state(job)["status"], "submitting")
        with psycopg.connect(self.owner) as connection:
            connection.execute(
                "UPDATE app.studio_execution_intents SET lease_until=now()-interval '1 second' WHERE id=%s",
                (identity,),
            )
        recovered = self.claim(identity, "worker-two")
        self.assertEqual(recovered["status"], "uncertain")
        self.assertIsNotNone(recovered["submission_started_at"])
        self.assertGreater(recovered["fencing_token"], job["fencing_token"])
        self.assertEqual(recovered["frozen_basis"], frozen)
        with self.assertRaises(psycopg.errors.ObjectNotInPrerequisiteState):
            self.advance(job, "submitted")
        with self.assertRaises(psycopg.errors.ObjectNotInPrerequisiteState):
            self.state(job)
        with self.assertRaises(psycopg.errors.RaiseException):
            self.advance(recovered, "start_submission", owner="worker-two")
        with self.assertRaises(psycopg.errors.RaiseException):
            self.advance(recovered, "failed", owner="worker-two")

    def test_concurrent_native_claims_have_exactly_one_lease_owner(self):
        identity = self.create_intent()
        start = Barrier(8)

        def contender(index):
            owner = "native-contender-" + str(index)
            with self.worker_connection() as connection:
                start.wait(timeout=15)
                return connection.execute(
                    "SELECT ops.claim_studio_intent(%s,%s)", (identity, owner)
                ).fetchone()[0]

        with ThreadPoolExecutor(max_workers=8) as pool:
            claimed = list(pool.map(contender, range(8)))
        winners = [job for job in claimed if job is not None]
        self.assertEqual(len(winners), 1)
        self.assertEqual(winners[0]["status"], "preparing")
        self.assertEqual(winners[0]["fencing_token"], 1)

    def test_stale_plan_spec_is_rejected_at_freeze_and_failure_is_committed(self):
        job = self.claim(self.create_intent())
        self.change_spec()
        self.advance(job, "freeze", self.snapshot(job))
        state = self.state(job)
        self.assertEqual(state["status"], "failed")
        self.assertIsNone(state["submission_started_at"])
        self.assertIsNone(self.claim(job["id"]))

    def test_fact_change_after_freeze_closes_without_submission(self):
        job = self.claim(self.create_intent())
        self.advance(job, "freeze", self.snapshot(job))
        self.write(
            "/skus/" + self.sku + "/facts",
            {
                "fact_key": "appearance",
                "label": "Synthetic revised appearance",
                "value": "Synthetic changed block",
                "status": "confirmed",
                "expected_revision": 1,
                "reference_ids": [self.reference],
            },
        )
        self.advance(job, "start_submission")
        self.assertEqual(self.state(job)["status"], "failed")
        self.assertIsNone(self.state(job)["submission_started_at"])

    def test_spec_revert_after_freeze_still_blocks_submission(self):
        job = self.claim(self.create_intent())
        self.advance(job, "freeze", self.snapshot(job))
        self.change_spec(width=320)
        self.change_spec(width=256)
        self.advance(job, "start_submission")
        state = self.state(job)
        self.assertEqual(state["status"], "failed")
        self.assertIsNone(state["submission_started_at"])

    def test_worker_has_no_direct_tables_and_cannot_forge_source_hash(self):
        job = self.claim(self.create_intent())
        with self.assertRaises(psycopg.errors.InsufficientPrivilege):
            with self.worker_connection() as connection:
                connection.execute("SELECT * FROM app.studio_execution_intents")
        with self.assertRaises(psycopg.errors.InsufficientPrivilege):
            with self.worker_connection() as connection:
                connection.execute("UPDATE app.studio_execution_intents SET status='succeeded'")
        with self.assertRaises(psycopg.errors.RaiseException):
            self.advance(job, "freeze", {**self.snapshot(job), "input_sha256": "0" * 64})
        self.assertEqual(self.state(job)["status"], "preparing")

    def test_stale_completion_keeps_frozen_dimensions_and_does_not_promote(self):
        job = self.claim(self.create_intent())
        self.advance(job, "freeze", self.snapshot(job))
        self.advance(job, "start_submission")
        self.advance(job, "submitted", {"reason": "synthetic_protocol_fixture"})
        job = self.claim(job["id"])
        self.change_spec()
        output, version, asset = uuid4(), uuid4(), uuid4()
        provenance = {
            "execution_intent_id": job["id"],
            "prompt_id": job["prompt_id"],
            "workflow_sha256": "c" * 64,
            "output_node_id": "8",
            "host_output_sha256": "e" * 64,
            "source_note": "Synthetic SQL completion metadata; no actual host output",
        }
        with self.worker_connection() as connection:
            result = connection.execute(
                "SELECT app.complete_studio_intent(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)",
                (
                    job["id"],
                    "worker-one",
                    job["fencing_token"],
                    output,
                    version,
                    asset,
                    "fixture-bucket",
                    f"studio/{self.user}/{self.project['id']}/{version}",
                    "fixture-storage-version",
                    "f" * 64,
                    100,
                    "image/png",
                    json.dumps(provenance),
                ),
            ).fetchone()[0]
        self.assertFalse(result["current_scope"])
        with psycopg.connect(self.owner) as connection:
            dimensions = connection.execute(
                "SELECT width,height FROM app.asset_versions WHERE id=%s", (version,)
            ).fetchone()
            current = connection.execute(
                "SELECT current_output_id FROM app.studio_slots WHERE id=%s", (job["slot_id"],)
            ).fetchone()[0]
        self.assertEqual(dimensions, (256, 256))
        self.assertNotEqual(current, UUID(str(output)))
        self.assertEqual(self.state(job)["status"], "succeeded")

    def test_public_intent_hides_private_receipts_and_cancel_is_durable(self):
        identity = self.create_intent()
        response = self.client.get("/api/v1/studio/executions/" + identity)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertNotIn("HISTORY_PRIVATE_SENTINEL", response.text)
        self.assertNotIn("target_url", response.json())
        cancelled = self.client.post(
            "/api/v1/studio/executions/" + identity + "/cancel",
            headers=self.write_headers(),
        )
        self.assertEqual(cancelled.status_code, 200, cancelled.text)
        self.assertEqual(cancelled.json()["status"], "cancelled")
        self.assertTrue(cancelled.json()["cancel_requested"])
        self.assertIsNone(self.claim(identity))

    def test_intent_api_is_idempotent_and_pins_profile_without_contacting_target(self):
        endpoint, body = self.execution_request()
        headers = {**self.write_headers(), "idempotency-key": str(uuid4())}
        first = self.client.post(endpoint, json=body, headers=headers)
        self.assertEqual(first.status_code, 201, first.text)
        replay = self.client.post(endpoint, json=body, headers=headers)
        self.assertEqual(replay.status_code, 201, replay.text)
        self.assertEqual(first.json()["id"], replay.json()["id"])
        self.assertTrue(replay.json()["idempotent_replay"])
        self.assertEqual(first.json()["status"], "queued")
        mismatch = self.client.post(
            endpoint, json={**body, "expected_profile_sha256": "0" * 64}, headers=headers
        )
        self.assertEqual(mismatch.status_code, 409, mismatch.text)
        with psycopg.connect(self.owner) as connection:
            count = connection.execute(
                "SELECT count(*) FROM app.studio_execution_intents WHERE project_id=%s",
                (self.project["id"],),
            ).fetchone()[0]
        self.assertEqual(count, 1)
        closed = self.client.post(
            "/api/v1/studio/executions/" + first.json()["id"] + "/cancel",
            headers=self.write_headers(),
        )
        self.assertEqual(closed.status_code, 200, closed.text)
        next_headers = {**self.write_headers(), "idempotency-key": str(uuid4())}
        unlinked = self.client.post(endpoint, json=body, headers=next_headers)
        self.assertEqual(unlinked.status_code, 409, unlinked.text)
        retry = self.client.post(
            endpoint,
            json={**body, "previous_intent_id": first.json()["id"]},
            headers=next_headers,
        )
        self.assertEqual(retry.status_code, 201, retry.text)
        self.assertNotEqual(retry.json()["id"], first.json()["id"])
        self.assertEqual(retry.json()["previous_intent_id"], first.json()["id"])

    def test_database_rejects_a_second_active_intent_for_the_same_slot(self):
        identity = self.create_intent()
        with self.assertRaises(psycopg.errors.UniqueViolation) as rejected:
            with psycopg.connect(self.owner) as connection:
                connection.execute(
                    """INSERT INTO app.studio_execution_intents
                    (id,user_id,product_id,project_id,slot_id,plan_id,source_asset_version_id,
                     target_url,prompt_id,profile_id,profile_sha256,execution_kind,request_hash,idempotency_key)
                    SELECT %s,user_id,product_id,project_id,slot_id,plan_id,source_asset_version_id,
                     target_url,%s,profile_id,profile_sha256,execution_kind,request_hash,%s
                    FROM app.studio_execution_intents WHERE id=%s""",
                    (uuid4(), uuid4(), "duplicate-active:" + str(uuid4()), identity),
                )
        self.assertEqual(
            rejected.exception.diag.constraint_name, "studio_one_active_intent_per_slot"
        )

    def test_selected_back_reference_is_rejected_by_front_plan(self):
        upload = self.upload(self.png())
        back_version = self.complete(upload).json()["version_id"]
        reference = self.write(
            "/skus/" + self.sku + "/references",
            {
                "asset_version_id": back_version,
                "role": "product",
                "physical_face": "BACK",
                "confirmed": True,
            },
        )
        endpoint, body = self.execution_request(reference["id"])
        response = self.client.post(
            endpoint,
            json={**body, "source_asset_version_id": back_version},
            headers={**self.write_headers(), "idempotency-key": str(uuid4())},
        )
        self.assertEqual(response.status_code, 422, response.text)

    def test_manual_notes_are_append_only_and_do_not_clear_unknown_execution(self):
        job = self.claim(self.create_intent())
        self.advance(job, "freeze", self.snapshot(job))
        self.advance(job, "start_submission")
        self.advance(job, "uncertain", {"reason": "synthetic_lost_response"})
        endpoint = "/api/v1/studio/executions/" + job["id"] + "/notes"
        body = {"id": str(uuid4()), "note": "Synthetic operator observation; do not resubmit"}
        first = self.client.post(endpoint, json=body, headers=self.write_headers())
        self.assertEqual(first.status_code, 201, first.text)
        replay = self.client.post(endpoint, json=body, headers=self.write_headers())
        self.assertEqual(replay.status_code, 201, replay.text)
        self.assertTrue(replay.json()["idempotent_replay"])
        conflict = self.client.post(
            endpoint, json={**body, "note": "Changed text"}, headers=self.write_headers()
        )
        self.assertEqual(conflict.status_code, 409, conflict.text)
        listed = self.client.get(endpoint)
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(len(listed.json()["items"]), 1)
        self.assertEqual(listed.json()["items"][0]["observed_status"], "uncertain")
        live = self.client.get("/api/v1/studio/executions/" + job["id"])
        self.assertEqual(live.json()["status"], "uncertain")
        with self.assertRaises(psycopg.errors.ObjectNotInPrerequisiteState):
            with psycopg.connect(self.owner) as connection:
                connection.execute(
                    "UPDATE app.studio_execution_notes SET note='rewritten' WHERE id=%s",
                    (body["id"],),
                )
