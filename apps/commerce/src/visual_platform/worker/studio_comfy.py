"""Fenced Studio ComfyUI execution worker.

Durable, single-submission execution core. Explicit target only (no discovery),
read-only diagnosis classification via an operator-bound version/capability
policy, genuinely inferential workflow compilation, immutable snapshots, an
atomic pre-submission basis check, a persisted submission marker before the
only POST, and strict single-output reconciliation.

Guarantees and their limits:
* The submission-start marker is committed BEFORE the only POST. A crashed
  submitter can only query the preallocated prompt id, never POST again.
* No automatic resubmission for an unknown/lost POST response; that intent
  becomes ``uncertain`` and is reconciled by read-only history/queue queries.
* This is NOT end-to-end exactly-once. A host that already accepted a lost POST
  may still execute once; boundary races are reconciled, not hidden.
* Outputs are only claimed when provably bound to this intent (history
  identity, workflow hash, slot/plan/basis, declared output node, type/size/
  byte hash). Multiple or foreign outputs are refused, never silently taking
  the first image.
* Nothing is auto-enabled: the process requires an explicit target, an
  operator-bound profile and an explicit confirmation flag in its environment.
"""

import argparse
import asyncio
import hashlib
import importlib
import json
import os
from copy import deepcopy
from types import SimpleNamespace
from uuid import UUID, uuid4, uuid5

import asyncpg

from visual_platform.core.termination import run_service
from visual_platform.db.pool import open_pool
from visual_platform.providers.comfyui import (
    ComfyAuthenticationRequired,
    ComfyUnavailable,
    ComfyUncertain,
    LocalComfy,
    digest,
)
from visual_platform.providers.comfyui_target import (
    IMAGE_INFERENCE,
    classify_diagnosis,
    execution_contract_sha256,
    parse_profile,
)
from visual_platform.services import studio_files
from visual_platform.storage.s3 import S3Storage


class StudioComfyWorker:
    def __init__(self, pool, storage, client, profile, owner=None, compiler=None):
        self.pool = pool
        self.storage = storage
        self.client = client
        self.profile = profile
        self.owner = owner or str(uuid4())
        # Injectable for offline/simulated protocol tests. When None, the real
        # architect pure-Python compiler is imported lazily at prepare time.
        self.compiler = compiler

    def _compile_execution(self, *args):
        if self.compiler is not None:
            return self.compiler(*args)
        # The architect is a separately checked integration, linked by the
        # root launcher. Keep the commerce environment independently installable.
        module = importlib.import_module("workflow_architect.studio_compile")
        return module.compile_execution(*args)

    async def db(self, query, *args):
        async with self.pool.acquire() as conn:
            return await conn.fetchval(query, *args)

    async def intent_state(self, job):
        """Re-read the persisted state; drift may have closed the intent."""
        raw = await self.db(
            "SELECT ops.read_studio_intent_state($1,$2,$3)",
            UUID(job["id"]),
            self.owner,
            job["fencing_token"],
        )
        return json.loads(raw) if isinstance(raw, str) else raw

    async def advance(self, job, action, payload=None):
        await self.db(
            "SELECT ops.advance_studio_intent($1,$2,$3,$4,$5::jsonb)",
            UUID(job["id"]),
            self.owner,
            job["fencing_token"],
            action,
            json.dumps(payload or {}),
        )

    async def preserve(self, job, kind, data, mime="application/json"):
        """Store a private immutable raw receipt and record it in the DB."""
        sha = hashlib.sha256(data).hexdigest()
        key = f"studio-execution/{job['user_id']}/{job['id']}/{kind}/{sha}"
        version = await asyncio.to_thread(self.storage.put_immutable, key, data, mime)
        await self.db(
            "SELECT ops.append_studio_receipt($1,$2,$3,$4,$5,$6,$7,$8)",
            UUID(job["id"]),
            kind,
            self.storage.bucket,
            key,
            version,
            sha,
            len(data),
            mime,
        )
        return {
            "sha256": sha,
            "bucket": self.storage.bucket,
            "object_key": key,
            "storage_version_id": version,
            "byte_size": len(data),
            "mime": mime,
        }

    async def source(self, job):
        source = job["source"]
        if (
            source["bucket"] != self.storage.bucket
            or source["mime"] != "image/png"
            or not source["canonical"]
        ):
            raise ValueError("canonical_source_storage_required")
        data, _, _ = await asyncio.to_thread(
            self.storage.get,
            source["object_key"],
            version=source["storage_version_id"],
            limit=20 * 1024 * 1024,
        )
        if hashlib.sha256(data).hexdigest() != source["sha256"]:
            raise ValueError("source_hash_mismatch")
        return data

    def _classify(self, summary, nodes):
        """Classify a real read-only diagnosis via the bound policy (pure)."""
        return classify_diagnosis(summary, nodes, self.profile)

    async def prepare(self, job):
        if not job["basis_current"]:
            raise ValueError("queued_plan_basis_changed")
        kind = job["execution_kind"]

        # Read-only diagnosis of the explicitly configured target. No hardcoded
        # version: compatibility comes from the operator-bound policy.
        try:
            summary, nodes = await self.client.diagnose()
        except ComfyAuthenticationRequired as error:
            raise ValueError("target_authentication_required") from error
        first_verdict = self._classify(summary, nodes)
        if kind == IMAGE_INFERENCE:
            if not first_verdict.inference_ready:
                raise ValueError("target_not_ready_for_inference:" + first_verdict.state)
        elif not first_verdict.connection_test_ready:
            raise ValueError("target_not_ready_for_connection_test:" + first_verdict.state)

        before_contract = execution_contract_sha256(self.profile, nodes)
        before_environment = await self.preserve(
            job,
            "environment",
            json.dumps(
                {"phase": "before-upload", "summary": summary, "object_info": nodes}, sort_keys=True
            ).encode(),
        )

        raw = await self.source(job)
        input_name = await self.client.upload_exact(raw, job["source"]["sha256"], UUID(job["id"]))

        # Re-diagnose after upload: the compile/snapshot must rest on the exact
        # environment and model choices that will exist at submission time.
        try:
            summary, nodes = await self.client.diagnose()
        except ComfyAuthenticationRequired as error:
            raise ValueError("target_authentication_required_after_upload") from error
        verdict = self._classify(summary, nodes)
        if kind == IMAGE_INFERENCE:
            if not verdict.inference_ready:
                raise ValueError("target_changed_before_compile:" + verdict.state)
        elif not verdict.connection_test_ready:
            raise ValueError("target_changed_before_compile:" + verdict.state)
        # Uploading our input can change unrelated dataset/image-browser node
        # defaults in object_info. Preserve both FULL catalogs and their hashes,
        # but require the exact server version and bound execution contracts to
        # stay stable. This still fences model choices, node IO and parameters.
        after_contract = execution_contract_sha256(self.profile, nodes)
        if (
            verdict.server_version != first_verdict.server_version
            or after_contract != before_contract
        ):
            raise ValueError("target_identity_changed_during_preparation")

        binding = {
            "plan_id": job["plan_id"],
            "plan_revision": job["plan_revision"],
            "plan_sha256": job["plan_sha256"],
            "source_asset_version_id": job["source_asset_version_id"],
            "source_sha256": job["source"]["sha256"],
            "profile_id": self.profile.profile_id,
            "profile_sha256": self.profile.profile_sha256,
        }
        compiled = self._compile_execution(
            kind, job["plan"], nodes, input_name, UUID(job["id"]), self.profile, binding
        )
        environment = await self.preserve(
            job,
            "environment",
            json.dumps({"summary": summary, "object_info": nodes}, sort_keys=True).encode(),
        )
        snapshot = {
            **{k: v for k, v in compiled.items() if k not in ("basis", "frozen_basis")},
            "environment": environment,
            "environment_before_upload": before_environment,
            "pre_upload_object_info_sha256": first_verdict.object_info_sha256,
            "execution_contract_sha256": after_contract,
            "preparation_identity_scope": "exact-server-version-and-bound-execution-node-contracts",
            "source_asset_version_id": job["source_asset_version_id"],
            "input_sha256": job["source"]["sha256"],
            "input_name": input_name,
            "source_storage_version_id": job["source"]["storage_version_id"],
            "target_url": job["target_url"],
            "server_version": verdict.server_version,
            "object_info_sha256": verdict.object_info_sha256,
            "target_fingerprint": verdict.target_fingerprint,
            "profile_id": self.profile.profile_id,
            "profile_sha256": self.profile.profile_sha256,
            "execution_kind": kind,
            "connection_only": compiled["connection_only"],
            "real_model_execution": compiled["real_model_execution"],
            "model_byte_identity": compiled["model_byte_identity"],
        }
        # The DB freezes its own basis (not the worker's) and rejects drift.
        # A drift closes the intent definitively; re-read before going further.
        await self.advance(job, "freeze", snapshot)
        state = await self.intent_state(job)
        if not state or state["status"] != "preparing" or state["frozen_basis"] in (None, "{}", {}):
            return
        job["snapshot"] = snapshot
        # Atomically re-check the plan/fact/spec basis under the project row
        # lock, then persist the submission-start marker BEFORE the only POST.
        await self.advance(job, "start_submission")
        state = await self.intent_state(job)
        if not state or state["status"] != "submitting" or not state["submission_started_at"]:
            # Basis drift before submission was closed definitively by the DB.
            # No POST may happen on this path.
            return
        job["submission_started_at"] = "recorded"
        try:
            receipt = await self.client.submit_once(
                compiled["api_prompt"], UUID(job["prompt_id"]), UUID(job["id"])
            )
        except ComfyUncertain:
            await self.advance(
                job,
                "uncertain",
                {"reason": "submission_response_unknown", "supplier_cost": "unknown"},
            )
            return
        except ComfyUnavailable:
            await self.advance(
                job, "failed", {"reason": "target_workflow_rejected", "definitive": True}
            )
            return
        saved = await self.preserve(job, "submission", receipt.raw)
        await self.advance(
            job,
            "submitted",
            {
                "submission_receipt": saved,
                "supplier_cost": "unknown_no_billing_settlement_in_this_core",
            },
        )

    def graph_matches(self, job, actual, object_info=None):
        """Allow only lossless host INT-literal -> declared FLOAT coercion.

        Comfy validates FLOAT inputs in place (1 becomes 1.0). Never apply a
        generic numeric/equality fallback: booleans, INT sockets, links, class
        changes and unknown fields must remain bound by the original digest.
        """
        snapshot = job["snapshot"]
        if digest(actual) == snapshot["workflow_sha256"]:
            return True
        expected = snapshot.get("api_prompt")
        if (
            not isinstance(expected, dict)
            or not isinstance(actual, dict)
            or not isinstance(object_info, dict)
        ):
            return False
        if digest(expected) != snapshot["workflow_sha256"]:
            return False
        normalized = deepcopy(actual)
        for node_id, node in expected.items():
            observed = normalized.get(node_id)
            if not isinstance(node, dict) or not isinstance(observed, dict):
                continue
            if observed.get("class_type") != node.get("class_type"):
                continue
            definitions = object_info.get(node.get("class_type"), {}).get("input", {})
            for field, value in node.get("inputs", {}).items():
                received = observed.get("inputs", {}).get(field)
                definition = next(
                    (
                        definitions.get(group, {}).get(field)
                        for group in ("required", "optional")
                        if field in definitions.get(group, {})
                    ),
                    None,
                )
                if (
                    type(value) is int
                    and type(received) is float
                    and received == value
                    and isinstance(definition, list)
                    and definition
                    and definition[0] == "FLOAT"
                ):
                    observed["inputs"][field] = value
        return digest(normalized) == snapshot["workflow_sha256"]

    async def frozen_catalog(self, job):
        """Read the exact immutable environment receipt, never current host types."""
        receipt = job["snapshot"].get("environment", {})
        if not isinstance(receipt, dict) or receipt.get("bucket") != self.storage.bucket:
            raise ValueError("frozen_environment_receipt_required")
        raw, _, _ = await asyncio.to_thread(
            self.storage.get,
            receipt["object_key"],
            version=receipt["storage_version_id"],
            limit=20 * 1024 * 1024,
        )
        if len(raw) != receipt["byte_size"] or hashlib.sha256(raw).hexdigest() != receipt["sha256"]:
            raise ValueError("frozen_environment_receipt_integrity_mismatch")
        nodes = json.loads(raw)["object_info"]
        if digest(nodes) != job["snapshot"]["object_info_sha256"]:
            raise ValueError("frozen_node_catalog_digest_mismatch")
        return nodes

    async def observed_graph_matches(self, job, graph):
        if self.graph_matches(job, graph):
            return True
        return self.graph_matches(job, graph, await self.frozen_catalog(job))

    def verify_history(self, job, record, object_info=None):
        """Only accept history provably produced by this intent and snapshot."""
        prompt = record.get("prompt", [])
        snapshot = job["snapshot"]
        extra = prompt[3] if len(prompt) > 3 and isinstance(prompt[3], dict) else {}
        if (
            len(prompt) < 4
            or prompt[1] != job["prompt_id"]
            or not isinstance(prompt[2], dict)
            or not self.graph_matches(job, prompt[2], object_info)
            or extra.get("yingxu_intent_id") != job["id"]
            or extra.get("workflow_sha256") != snapshot["workflow_sha256"]
        ):
            raise ValueError("host_history_identity_mismatch")

    def _single_image(self, job, record):
        """Return the one provably-owned output image, or refuse the record."""
        outputs = record.get("outputs", {})
        declared = str(job["snapshot"]["output_node_id"])
        # Any image-bearing node other than the declared saver is a foreign or
        # extra output: refuse instead of silently claiming the first image.
        for node_id, node in outputs.items():
            if not isinstance(node, dict):
                raise ValueError("malformed_host_output_node")
            images = node.get("images")
            if node_id != declared and images:
                raise ValueError("unexpected_secondary_output_node")
        images = (
            outputs.get(declared, {}).get("images", [])
            if isinstance(outputs.get(declared), dict)
            else []
        )
        if len(images) != 1:
            raise ValueError("unexpected_host_output_count")
        image = images[0]
        if not isinstance(image, dict):
            raise ValueError("malformed_host_output_image")
        name = image.get("filename", "")
        if (
            image.get("type") != "output"
            or image.get("subfolder") != "yingxu"
            or not name.startswith(job["id"] + "_")
            or not name.endswith(".png")
            or any(part in name for part in ("/", "\\", ".."))
        ):
            raise ValueError("host_output_path_mismatch")
        return image, name

    async def finish(self, job, record):
        prompt = record.get("prompt")
        if not isinstance(prompt, list) or len(prompt) < 4 or not isinstance(prompt[2], dict):
            raise ValueError("host_history_identity_mismatch")
        graph = prompt[2]
        nodes = None if self.graph_matches(job, graph) else await self.frozen_catalog(job)
        self.verify_history(job, record, nodes)
        await self.preserve(job, "history", json.dumps(record, sort_keys=True).encode())
        status = record.get("status", {})
        if status.get("status_str") == "error":
            await self.advance(
                job, "failed", {"reason": "host_execution_failed", "definitive": True}
            )
            return
        if status.get("status_str") != "success" or status.get("completed") is not True:
            await self.advance(job, "pending", {"reason": "host_execution_pending"})
            return
        image, name = self._single_image(job, record)
        status_code, raw = await self.client.request(
            "GET", "/view", params=image, limit=40 * 1024 * 1024
        )
        if status_code != 200:
            raise ComfyUnavailable("host_output_not_available")
        # Private, immutable raw receipt first; the candidate is derived from
        # these exact bytes and is only registered as pending-review afterwards.
        host_output = await self.preserve(job, "output", raw, "image/png")
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("host_output_not_png")
        try:
            data, mime = await asyncio.to_thread(
                studio_files.candidate,
                raw,
                host_output["sha256"],
                job["plan"]["output_spec"],
            )
        except ValueError as error:
            raise ValueError("candidate_spec_or_hash_rejected:" + str(error)) from error
        spec = job["plan"]["output_spec"]
        if mime not in ("image/png", "image/jpeg") or len(data) > spec["max_bytes"]:
            raise ValueError("candidate_type_or_size_mismatch")

        identity = UUID(job["id"])
        version, asset, output = (
            uuid5(identity, "candidate"),
            uuid5(identity, "asset"),
            uuid5(identity, "output"),
        )
        key = f"studio/{job['user_id']}/{job['project_id']}/{version}"
        storage_version = await asyncio.to_thread(self.storage.put_immutable, key, data, mime)
        provenance = {
            "execution_intent_id": job["id"],
            "prompt_id": job["prompt_id"],
            "workflow_sha256": job["snapshot"]["workflow_sha256"],
            "output_node_id": job["snapshot"]["output_node_id"],
            "host_output_sha256": host_output["sha256"],
            "execution_kind": job["execution_kind"],
            "connection_only": job["snapshot"]["connection_only"],
            "real_model_execution": job["snapshot"]["real_model_execution"],
            "model_byte_identity": job["snapshot"]["model_byte_identity"],
            "target_fingerprint": job["snapshot"]["target_fingerprint"],
            "input_sha256": job["snapshot"]["input_sha256"],
            "host_output": host_output,
            "host_filename": name,
            "source_note": "Host output reconciled from a persisted prompt id; "
            "candidate written to immutable storage, pending manual review.",
            "source_files": [],
        }
        await self.db(
            "SELECT app.complete_studio_intent($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13::jsonb)",
            identity,
            self.owner,
            job["fencing_token"],
            output,
            version,
            asset,
            self.storage.bucket,
            key,
            storage_version,
            hashlib.sha256(data).hexdigest(),
            len(data),
            mime,
            json.dumps(provenance),
        )

    async def recover(self, job):
        """Known prompt id: query history/queue only. Never POST again."""
        history = await self.client.history(UUID(job["prompt_id"]))
        if job["prompt_id"] in history:
            await self.finish(job, history[job["prompt_id"]])
            return
        queue = await self.client.read_json("/queue")
        own = []
        for name in ("queue_running", "queue_pending"):
            for row in queue.get(name, []):
                if len(row) >= 4 and row[1] == job["prompt_id"]:
                    if (
                        not await self.observed_graph_matches(job, row[2])
                        or row[3].get("yingxu_intent_id") != job["id"]
                    ):
                        raise ValueError("host_queue_identity_mismatch")
                    own.append(row)
        if job["cancel_requested"] and own:
            result = await self.client.cancel_pending(UUID(job["prompt_id"]))
            if result["cancelled"]:
                await self.advance(
                    job, "cancelled", {"reason": result["reason"], "definitive": True}
                )
                return
            if result.get("request_sent"):
                await self.advance(
                    job, "uncertain", {"reason": result["reason"], "supplier_cost": "unknown"}
                )
                return
        await self.advance(
            job,
            "pending" if own else "uncertain",
            {
                "reason": "host_execution_observed"
                if own
                else "host_execution_not_observed_no_resubmission",
                "supplier_cost": "unknown",
            },
        )

    async def run_once(self, identity=None):
        raw = await self.db("SELECT ops.claim_studio_intent($1,$2)", identity, self.owner)
        if not raw:
            return False
        job = json.loads(raw)
        # Owned target/connection and profile: refuse drift rather than submit
        # against a different configured host or policy.
        if (
            job["target_url"] != self.client.url
            or job["profile_sha256"] != self.profile.profile_sha256
        ):
            await self.advance(
                job,
                "uncertain" if job["submission_started_at"] else "failed",
                {"reason": "configured_target_or_profile_changed", "definitive": True},
            )
            return True
        try:
            if job["submission_started_at"]:
                await self.recover(job)
            elif job["cancel_requested"]:
                await self.advance(job, "cancelled", {"reason": "cancelled_before_submission"})
            else:
                await self.prepare(job)
        except asyncio.CancelledError:
            raise
        except asyncpg.ObjectNotInPrerequisiteStateError:
            return True
        except Exception as error:
            # Never close a possibly accepted submission as a safe retry. A
            # basis drift before submission is handled by the DB closing the
            # intent definitively and the worker re-reading state after each
            # advance, so no POST ever happens on that path.
            reason = (
                "execution_requires_reconciliation"
                if job["submission_started_at"]
                else "preparation_failed"
            )
            detail = type(error).__name__
            try:
                await self.advance(
                    job,
                    "uncertain" if job["submission_started_at"] else "failed",
                    {"reason": reason, "detail": detail, "definitive": True},
                )
            except Exception:
                # A stale fence/closed intent must be left for reconciliation,
                # not forced into a success or a duplicate submission.
                pass
        return True


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--intent", type=UUID)
    args = parser.parse_args()
    target = os.environ.get("STUDIO_COMFY_URL")
    raw_profile = os.environ.get("STUDIO_COMFY_PROFILE")
    confirmed = os.environ.get("STUDIO_COMFY_EXECUTION_CONFIRMED") == "1"
    if not (target and raw_profile and confirmed):
        raise SystemExit(
            "Explicit STUDIO_COMFY_URL + STUDIO_COMFY_PROFILE + "
            "STUDIO_COMFY_EXECUTION_CONFIRMED=1 required; no host submission by default"
        )
    profile = parse_profile(raw_profile, url=target)
    settings = SimpleNamespace(
        **{
            key.lower(): os.environ[key]
            for key in ("S3_ENDPOINT", "S3_ACCESS_KEY", "S3_SECRET_KEY", "S3_BUCKET")
        },
        s3_region=os.environ.get("S3_REGION", "us-east-1"),
    )
    pool = await open_pool(os.environ["WORKER_DATABASE_URL"], "app_worker")
    storage, client = S3Storage(settings), LocalComfy(target)
    try:
        worker = StudioComfyWorker(pool, storage, client, profile)
        while True:
            await worker.run_once(args.intent)
            if args.intent:
                break
            await asyncio.sleep(2)
    finally:
        await client.close()
        storage.close()
        await pool.close()


if __name__ == "__main__":
    asyncio.run(run_service(main()))
