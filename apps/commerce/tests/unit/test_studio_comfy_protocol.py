"""Offline protocol regressions for the fenced Studio execution worker.

Everything is injected: a fake DB state machine, a fake immutable storage, a
fake host client and a fake pure compiler. No project entry point, service,
port, model, database or real host is started. These tests pin the ordering and
fail-closed behaviour that the real ComfyUI path must keep: marker before the
only POST, no resubmission on a lost reply, no claiming of foreign outputs.
"""

import copy
import hashlib
import json
import unittest
from types import SimpleNamespace
from uuid import uuid4

from visual_platform.providers.comfyui import ComfyUncertain, digest
from visual_platform.providers.comfyui_target import (
    EXACT,
    INFERENCE_CAPABILITIES,
    TargetProfile,
)
from visual_platform.worker import studio_comfy

URL = "http://127.0.0.1:8188"
CHECKPOINT = "v3-product-base.safetensors"
SOURCE_PNG = b"\x89PNG\r\n\x1a\n" + b"synthetic-source-bytes"
SOURCE_SHA = hashlib.sha256(SOURCE_PNG).hexdigest()


def object_info():
    """A real-shaped capability set so the bound policy can reach READY."""
    return {
        "LoadImage": {"input": {"required": {"image": [["yingxu/source.png"]]}}},
        "CheckpointLoaderSimple": {
            "input": {"required": {"ckpt_name": [[CHECKPOINT, "other.safetensors"]]}}
        },
        "CLIPTextEncode": {"input": {"required": {"text": ["STRING", {}], "clip": ["CLIP"]}}},
        "VAEEncode": {"input": {"required": {"pixels": ["IMAGE"], "vae": ["VAE"]}}},
        "KSampler": {"input": {"required": {"model": ["MODEL"], "seed": ["INT", {}]}}},
        "VAEDecode": {"input": {"required": {"samples": ["LATENT"], "vae": ["VAE"]}}},
        "SaveImage": {"input": {"required": {"images": ["IMAGE"]}}, "output_node": True},
    }


def profile():
    return TargetProfile(
        url=URL,
        profile_id="v3-inference-1",
        profile_sha256="a" * 64,
        version_policy=EXACT,
        accepted_versions=("0.46.2",),
        required_capabilities=dict(INFERENCE_CAPABILITIES),
        required_models=(CHECKPOINT,),
        workflow={},
    )


def api_prompt(input_name):
    return {
        "1": {"class_type": "LoadImage", "inputs": {"image": input_name}},
        "8": {"class_type": "SaveImage", "inputs": {"images": ["7", 0]}},
    }


def compiler(kind, plan, nodes, input_name, intent, bound_profile, binding):
    prompt = api_prompt(input_name)
    return {
        "api_prompt": prompt,
        "workflow_sha256": digest(prompt),
        "output_node_id": "8",
        "execution_kind": kind,
        "connection_only": kind != "image_inference",
        "real_model_execution": kind == "image_inference",
        "model_byte_identity": "unverified_name_only_no_download",
        "basis": {"bound": True},
        "validation": {"execution_ready": True},
    }


def build_job(**changes):
    intent = uuid4()
    prompt = uuid4()
    job = {
        "id": str(intent),
        "user_id": str(uuid4()),
        "project_id": str(uuid4()),
        "plan_id": str(uuid4()),
        "prompt_id": str(prompt),
        "plan_revision": 1,
        "plan_sha256": "b" * 64,
        "source_asset_version_id": str(uuid4()),
        "target_url": URL,
        "profile_sha256": "a" * 64,
        "execution_kind": "image_inference",
        "fencing_token": "fence-current",
        "basis_current": True,
        "submission_started_at": None,
        "cancel_requested": False,
        "source": {
            "bucket": "test-bucket",
            "object_key": "source/original.png",
            "storage_version_id": "v1",
            "sha256": SOURCE_SHA,
            "mime": "image/png",
            "canonical": True,
        },
        "plan": {
            "output_spec": {"width": 256, "height": 256, "format": "png", "max_bytes": 3_000_000},
        },
    }
    job.update(changes)
    return job


class FakeConn:
    def __init__(self, pool):
        self.pool = pool

    async def fetchval(self, query, *args):
        self.pool.queries.append(query)
        if "ops.claim_studio_intent" in query:
            self.pool.claimed += 1
            if self.pool.claimed > 1 or self.pool.job is None:
                return None
            return json.dumps(self.pool.job)
        if "ops.advance_studio_intent" in query:
            action = args[3]
            fence = args[2]
            if self.pool.stale_fence and fence == "fence-stale":
                raise RuntimeError("stale_fence_rejected")
            self.pool.events.append("advance:" + action)
            if action == "freeze":
                self.pool.status = "preparing"
                self.pool.frozen_basis = {"plan_sha256": "b" * 64}
            elif action == "start_submission":
                if self.pool.drift:
                    self.pool.status = "failed"
                    self.pool.submission_started_at = None
                else:
                    self.pool.status = "submitting"
                    self.pool.submission_started_at = "2026-12-02T00:00:00+00:00"
            elif action in ("submitted", "uncertain", "failed", "cancelled", "pending"):
                self.pool.status = action
            return True
        if "ops.append_studio_receipt" in query:
            kind = args[1]
            self.pool.events.append("receipt:" + kind)
            if self.pool.receipt_failure and kind == "submission":
                raise RuntimeError("controlled_receipt_write_failure")
            return True
        if "ops.read_studio_intent_state" in query:
            return json.dumps(
                {
                    "status": self.pool.status,
                    "submission_started_at": self.pool.submission_started_at,
                    "frozen_basis": self.pool.frozen_basis,
                }
            )
        return None


class _Acquire:
    def __init__(self, conn):
        self.conn = conn

    async def __aenter__(self):
        return self.conn

    async def __aexit__(self, *exc):
        return False


class FakePool:
    def __init__(self, job, *, drift=False, receipt_failure=False, stale_fence=False):
        self.job = job
        self.drift = drift
        self.receipt_failure = receipt_failure
        self.stale_fence = stale_fence
        self.conn = FakeConn(self)
        self.events = []
        self.queries = []
        self.claimed = 0
        self.status = "queued"
        self.submission_started_at = None
        self.frozen_basis = None

    def acquire(self):
        return _Acquire(self.conn)


class FakeStorage:
    bucket = "test-bucket"

    def put_immutable(self, key, data, mime):
        return "v1"

    def get(self, object_key, version=None, limit=None):
        return SOURCE_PNG, version, "image/png"

    def close(self):
        return None


class FakeClient:
    def __init__(self, pool, url=URL):
        self.pool = pool
        self.url = url
        self.events = []
        self.submit_calls = []
        self.submit_error = None
        self.history_data = {}
        self.queue_data = {"queue_running": [], "queue_pending": []}
        self.marker_seen_at_post = None
        self.cancellation_result = {"cancelled": True, "reason": "cancelled_pending"}
        self.pool_events_at_post = ()

    async def diagnose(self):
        self.events.append("diagnose")
        nodes = object_info()
        return (
            {"server_version": "0.46.2", "object_info_sha256": digest(nodes)},
            nodes,
        )

    async def upload_exact(self, raw, sha, intent):
        self.events.append("upload")
        return f"yingxu/{intent}/{sha}.png"

    async def submit_once(self, prompt, prompt_id, intent_id):
        self.events.append("submit_once")
        self.submit_calls.append((prompt, prompt_id, intent_id))
        self.marker_seen_at_post = self.pool.submission_started_at is not None
        self.pool_events_at_post = tuple(self.pool.events)
        if self.submit_error is not None:
            raise self.submit_error
        return SimpleNamespace(raw=b'{"prompt_id":"accepted"}')

    async def history(self, prompt_id):
        self.events.append("history")
        return self.history_data

    async def read_json(self, path, **kwargs):
        self.events.append("read_json:" + path)
        return self.queue_data

    async def request(self, method, path, **kwargs):
        self.events.append("request:" + path)
        return 200, SOURCE_PNG

    async def cancel_pending(self, prompt_id):
        self.events.append("cancel_pending")
        return self.cancellation_result

    async def close(self):
        return None


def make_worker(job, **options):
    pool = FakePool(
        job,
        **{k: options.pop(k) for k in ("drift", "receipt_failure", "stale_fence") if k in options},
    )
    client = FakeClient(pool, url=options.pop("client_url", URL))
    worker = studio_comfy.StudioComfyWorker(
        pool, FakeStorage(), client, profile(), owner="worker-1", compiler=compiler
    )
    return worker, pool, client


class SubmissionOrderingTests(unittest.IsolatedAsyncioTestCase):
    async def test_upload_changes_to_unbound_asset_browser_do_not_block_one_submission(self):
        worker, pool, client = make_worker(build_job())
        original = client.diagnose
        reads = 0

        async def diagnosis():
            nonlocal reads
            summary, nodes = await original()
            reads += 1
            nodes["UnusedDatasetBrowser"] = {
                "input": {
                    "required": {
                        "folder": ["STRING", {"default": "input" if reads == 1 else "input/yingxu"}]
                    }
                }
            }
            summary["object_info_sha256"] = digest(nodes)
            return summary, nodes

        client.diagnose = diagnosis
        await worker.prepare(pool.job)
        self.assertEqual(len(client.submit_calls), 1)
        self.assertTrue(client.marker_seen_at_post)
        self.assertEqual(pool.status, "submitted")

    async def test_required_node_contract_drift_blocks_submission(self):
        job = build_job()
        worker, pool, client = make_worker(job)
        original = client.diagnose
        reads = 0

        async def diagnosis():
            nonlocal reads
            summary, nodes = await original()
            reads += 1
            if reads == 2:
                nodes["KSampler"]["input"]["required"]["steps"] = ["INT", {"min": 2}]
            summary["object_info_sha256"] = digest(nodes)
            return summary, nodes

        client.diagnose = diagnosis
        with self.assertRaisesRegex(ValueError, "target_identity_changed_during_preparation"):
            await worker.prepare(job)
        self.assertEqual(client.submit_calls, [])
        self.assertIsNone(pool.submission_started_at)

    async def test_marker_is_committed_before_the_only_post(self):
        job = build_job()
        worker, pool, client = make_worker(job)
        await worker.prepare(job)
        self.assertEqual(len(client.submit_calls), 1)
        self.assertTrue(client.marker_seen_at_post)
        self.assertIn("advance:freeze", client.pool_events_at_post)
        self.assertIn("advance:start_submission", client.pool_events_at_post)
        self.assertIn("receipt:environment", client.pool_events_at_post)
        self.assertLess(
            client.pool_events_at_post.index("advance:freeze"),
            client.pool_events_at_post.index("advance:start_submission"),
        )
        self.assertEqual(pool.status, "submitted")
        self.assertIn("receipt:submission", pool.events)

    async def test_basis_drift_closes_intent_without_any_post(self):
        job = build_job()
        worker, pool, client = make_worker(job, drift=True)
        await worker.prepare(job)
        self.assertEqual(client.submit_calls, [])
        self.assertEqual(pool.status, "failed")
        self.assertIsNone(pool.submission_started_at)
        self.assertIn("advance:start_submission", pool.events)

    async def test_queued_plan_basis_changed_refuses_preparation(self):
        job = build_job(basis_current=False)
        worker, pool, client = make_worker(job)
        with self.assertRaisesRegex(ValueError, "queued_plan_basis_changed"):
            await worker.prepare(job)
        self.assertEqual(client.submit_calls, [])
        self.assertEqual(pool.events, [])

    async def test_configured_target_or_profile_drift_never_posts(self):
        job = build_job(target_url="http://127.0.0.1:9999")
        worker, pool, client = make_worker(job)
        await worker.run_once()
        self.assertEqual(client.submit_calls, [])
        self.assertEqual(pool.status, "failed")

    async def test_cancel_before_submission_never_posts(self):
        job = build_job(cancel_requested=True)
        worker, pool, client = make_worker(job)
        await worker.run_once()
        self.assertEqual(client.submit_calls, [])
        self.assertEqual(pool.status, "cancelled")


class ReconciliationTests(unittest.IsolatedAsyncioTestCase):
    async def test_scoped_delete_ack_does_not_close_a_possibly_running_job(self):
        job = build_job()
        worker, pool, client = make_worker(job)
        await worker.prepare(job)
        job["cancel_requested"] = True
        client.queue_data["queue_pending"] = [
            [
                1,
                job["prompt_id"],
                job["snapshot"]["api_prompt"],
                {"yingxu_intent_id": job["id"]},
            ]
        ]
        client.cancellation_result = {
            "cancelled": False,
            "request_sent": True,
            "reason": "scoped_queue_delete_requested_outcome_unverified",
        }
        await worker.recover(job)
        self.assertEqual(pool.status, "uncertain")
        self.assertEqual(len(client.submit_calls), 1)
        self.assertIn("cancel_pending", client.events)

    async def test_lost_response_is_uncertain_and_recovery_never_resubmits(self):
        job = build_job()
        worker, pool, client = make_worker(job)
        client.submit_error = ComfyUncertain("response_lost")
        await worker.prepare(job)
        self.assertEqual(pool.status, "uncertain")
        self.assertEqual(len(client.submit_calls), 1)
        await worker.recover(job)
        self.assertEqual(len(client.submit_calls), 1)
        self.assertIn("history", client.events)
        self.assertIn("read_json:/queue", client.events)
        self.assertNotIn("submit_once", client.events[client.events.index("history") :])

    async def test_receipt_failure_after_post_does_not_resubmit(self):
        job = build_job()
        worker, pool, client = make_worker(job, receipt_failure=True)
        await worker.run_once()
        self.assertEqual(len(client.submit_calls), 1)
        self.assertIn("receipt:submission", pool.events)
        self.assertEqual(pool.status, "uncertain")

    async def test_stale_fence_cannot_advance_or_post(self):
        job = build_job(fencing_token="fence-stale")
        worker, pool, client = make_worker(job, stale_fence=True)
        await worker.run_once()
        self.assertEqual(client.submit_calls, [])
        self.assertEqual(pool.status, "queued")
        # An environment receipt may have been written, but a stale fence must
        # never advance the intent or reach the submission path.
        self.assertFalse(any(e.startswith("advance:") for e in pool.events))

    async def test_single_claim_returns_false_on_second_poll(self):
        job = build_job()
        worker, pool, client = make_worker(job)
        self.assertTrue(await worker.run_once())
        self.assertFalse(await worker.run_once())
        self.assertEqual(pool.claimed, 2)
        self.assertEqual(len(client.submit_calls), 1)


class OutputIdentityTests(unittest.TestCase):
    def setUp(self):
        self.job = build_job()
        prompt = api_prompt("yingxu/x/" + SOURCE_SHA + ".png")
        self.job["snapshot"] = {
            "workflow_sha256": digest(prompt),
            "output_node_id": "8",
        }
        self.worker = studio_comfy.StudioComfyWorker(
            FakePool(self.job),
            FakeStorage(),
            FakeClient(FakePool(self.job)),
            profile(),
            compiler=compiler,
        )

    def image(self, **changes):
        item = {
            "filename": self.job["id"] + "_00001_.png",
            "type": "output",
            "subfolder": "yingxu",
        }
        item.update(changes)
        return item

    def record(self, outputs=None):
        prompt = api_prompt("yingxu/x/" + SOURCE_SHA + ".png")
        return {
            "prompt": [
                None,
                self.job["prompt_id"],
                prompt,
                {
                    "yingxu_intent_id": self.job["id"],
                    "workflow_sha256": digest(prompt),
                },
            ],
            "outputs": outputs
            if outputs is not None
            else {
                "8": {"images": [self.image()]},
            },
            "status": {"status_str": "success", "completed": True},
        }

    def test_secondary_output_node_is_refused_not_silently_taken(self):
        record = self.record(
            {
                "8": {"images": [self.image()]},
                "9": {"images": [self.image(filename="other.png")]},
            }
        )
        with self.assertRaisesRegex(ValueError, "unexpected_secondary_output_node"):
            self.worker._single_image(self.job, record)

    def test_wrong_output_count_type_or_path_is_refused(self):
        for outputs, code in (
            ({"8": {"images": []}}, "unexpected_host_output_count"),
            ({"8": {"images": [self.image(), self.image()]}}, "unexpected_host_output_count"),
            ({"8": {"images": [self.image(type="temp")]}}, "host_output_path_mismatch"),
            ({"8": {"images": [self.image(subfolder="other")]}}, "host_output_path_mismatch"),
            (
                {"8": {"images": [self.image(filename="../escape.png")]}},
                "host_output_path_mismatch",
            ),
            ({"8": {"images": ["not-a-mapping"]}}, "malformed_host_output_image"),
        ):
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, code):
                self.worker._single_image(self.job, self.record(outputs))

    def test_declared_single_output_is_accepted(self):
        image, name = self.worker._single_image(self.job, self.record())
        self.assertEqual(image["type"], "output")
        self.assertTrue(name.startswith(self.job["id"] + "_"))

    def test_history_identity_mismatch_is_refused(self):
        record = self.record()
        self.worker.verify_history(self.job, record)
        wrong_id = self.record()
        wrong_id["prompt"][1] = str(uuid4())
        with self.assertRaisesRegex(ValueError, "host_history_identity_mismatch"):
            self.worker.verify_history(self.job, wrong_id)
        wrong_workflow = self.record()
        wrong_workflow["prompt"][2] = {"different": True}
        with self.assertRaisesRegex(ValueError, "host_history_identity_mismatch"):
            self.worker.verify_history(self.job, wrong_workflow)
        wrong_intent = self.record()
        wrong_intent["prompt"][3]["yingxu_intent_id"] = str(uuid4())
        with self.assertRaisesRegex(ValueError, "host_history_identity_mismatch"):
            self.worker.verify_history(self.job, wrong_intent)
        truncated = self.record()
        truncated["prompt"] = truncated["prompt"][:2]
        with self.assertRaisesRegex(ValueError, "host_history_identity_mismatch"):
            self.worker.verify_history(self.job, truncated)

    def test_history_float_coercion_requires_frozen_float_contract_and_exact_value(self):
        record = self.record()
        expected = copy.deepcopy(record["prompt"][2])
        expected["float-node"] = {"class_type": "CFGGuider", "inputs": {"cfg": 1}}
        sha = digest(expected)
        self.job["snapshot"].update(api_prompt=expected, workflow_sha256=sha)
        record["prompt"][2] = copy.deepcopy(expected)
        record["prompt"][2]["float-node"]["inputs"]["cfg"] = 1.0
        record["prompt"][3]["workflow_sha256"] = sha
        frozen = {"CFGGuider": {"input": {"required": {"cfg": ["FLOAT", {"min": 0}]}}}}
        self.assertNotEqual(digest(record["prompt"][2]), sha)
        self.worker.verify_history(self.job, record, frozen)
        self.assertEqual(expected["float-node"]["inputs"]["cfg"], 1)
        self.assertIs(type(record["prompt"][2]["float-node"]["inputs"]["cfg"]), float)
        with self.assertRaisesRegex(ValueError, "host_history_identity_mismatch"):
            self.worker.verify_history(self.job, record)
        wrong_contract = {"CFGGuider": {"input": {"required": {"cfg": ["INT", {}]}}}}
        with self.assertRaisesRegex(ValueError, "host_history_identity_mismatch"):
            self.worker.verify_history(self.job, record, wrong_contract)
        for value in (True, 1.0001, 2.0, "1"):
            changed = copy.deepcopy(record)
            changed["prompt"][2]["float-node"]["inputs"]["cfg"] = value
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValueError, "host_history_identity_mismatch"),
            ):
                self.worker.verify_history(self.job, changed, frozen)
        changed = copy.deepcopy(record)
        changed["prompt"][2]["float-node"]["class_type"] = "ForeignGuider"
        with self.assertRaisesRegex(ValueError, "host_history_identity_mismatch"):
            self.worker.verify_history(self.job, changed, frozen)


class FrozenCatalogTests(unittest.IsolatedAsyncioTestCase):
    async def test_receipt_and_catalog_digests_are_both_required(self):
        job = build_job()
        worker, _, _ = make_worker(job)
        nodes = object_info()
        raw = json.dumps({"object_info": nodes}).encode()
        job["snapshot"] = {
            "environment": {
                "bucket": worker.storage.bucket,
                "object_key": "owned-environment",
                "storage_version_id": "immutable-v1",
                "byte_size": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
            },
            "object_info_sha256": digest(nodes),
        }
        worker.storage.get = lambda *args, **kwargs: (raw, "application/json", None)
        self.assertEqual(await worker.frozen_catalog(job), nodes)
        job["snapshot"]["object_info_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "frozen_node_catalog_digest_mismatch"):
            await worker.frozen_catalog(job)
        job["snapshot"]["object_info_sha256"] = digest(nodes)
        job["snapshot"]["environment"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "frozen_environment_receipt_integrity_mismatch"):
            await worker.frozen_catalog(job)


if __name__ == "__main__":
    unittest.main()
