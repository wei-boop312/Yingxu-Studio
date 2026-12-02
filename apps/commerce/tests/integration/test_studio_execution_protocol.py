"""Real PostgreSQL role/fence/transaction coverage; no ComfyUI calls or inference.

Fixture intents and output metadata are synthetic SQL protocol inputs. These
tests do not claim that a model produced an image or that bytes meet V3 quality.
"""

import json
from contextlib import contextmanager
from uuid import UUID, uuid4

import psycopg
from test_studio_execution_history import ExecutionFixture


class ExecutionProtocolTests(ExecutionFixture):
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

    def change_spec(self):
        before = self.client.get("/api/v1/studio/projects/" + self.project["id"]).json()
        response = self.client.put(
            "/api/v1/studio/projects/" + self.project["id"] + "/output-spec",
            json={
                "expected_revision": before["revision"],
                "output": {**before["output_spec"], "width": 320},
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
