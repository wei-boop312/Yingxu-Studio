import hashlib
import json
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4
from zipfile import ZipFile

import psycopg
import studio_evidence
from PIL import Image
from test_assets import AssetFixture


class StudioTests(AssetFixture):
    M3_NATIVE_LOG = "work/ci-public/native-integration.log"

    def contract_record(self, name, case_id, task_id, expected, observed, assertions, limitations):
        """Capture a bounded M2 observation, without declaring a whole gate passed."""
        if not studio_evidence.enabled():
            return
        context = studio_evidence.run_context()
        directory = Path(context["dir"]).parent / "m2-evidence"
        spec = {
            "case_id": case_id,
            "task_id": task_id,
            "verification_level": "L3",
            "environment_id": studio_evidence.NATIVE_ENVIRONMENT,
            "expected": expected,
            "expected_source": "docs/execution/tasks.json " + task_id + "; related " + case_id,
        }
        entry = studio_evidence.finalize_record(
            spec,
            name,
            context,
            observed=studio_evidence.public_fields(observed, *observed),
            assertions=assertions,
            artifact_refs=[self.M3_NATIVE_LOG, "work/ci-public/m2-evidence/" + name],
            limitations=limitations,
        )
        entry["coverage"] = "named assertions only; task and gate acceptance not inferred"
        studio_evidence.write_json_atomic(directory / name, entry)

    def m3_record(
        self, name, *, observed, assertions, related_case_ids=None, limitations=None, extra_refs=()
    ):
        """Write one M3 evidence record AFTER this test's assertions passed.

        ``observed`` is built only from real responses / package bytes / status
        codes gathered in this test; ``assertions`` are real (actual, expected)
        comparisons, so studio_evidence derives the result instead of this
        helper declaring it. Local runs (switch absent) write nothing.
        """
        refs = [self.M3_NATIVE_LOG, "work/ci-public/m3-evidence/" + name]
        refs.extend(extra_refs)
        return studio_evidence.record(
            name,
            observed=observed,
            assertions=assertions,
            artifact_refs=refs,
            started_at=self.m3_started_at,
            related_case_ids=related_case_ids,
            limitations=limitations,
        )

    def test_scope_changes_keep_stable_ids_and_archived_history(self):
        output = self.import_output()["id"]
        self.approve(output)
        original = self.project_view()
        ids = [s["id"] for s in original["slots"]]
        response = self.client.put(
            "/api/v1/studio/projects/" + original["id"] + "/slots",
            json={
                "expected_revision": original["revision"],
                "slot_ids": list(reversed(ids[1:6])),
                "additions": [{"title": "Additional view", "purpose": "product"}],
            },
            headers=self.write_headers(),
        )
        self.assertEqual(response.status_code, 200, response.text)
        view = response.json()
        self.assertEqual([s["id"] for s in view["slots"][:5]], list(reversed(ids[1:6])))
        self.assertEqual([s["display_number"] for s in view["slots"]], list(range(1, 7)))
        self.assertIn(ids[0], [s["id"] for s in view["archived_slots"]])
        self.assertFalse(next(o for o in view["outputs"] if o["id"] == output)["eligible"])
        self.assertEqual(self.deliver([output], mode="draft").status_code, 409)
        restored = self.client.put(
            "/api/v1/studio/projects/" + original["id"] + "/slots",
            json={
                "expected_revision": view["revision"],
                "slot_ids": ids,
                "additions": [],
            },
            headers=self.write_headers(),
        )
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual([s["id"] for s in restored.json()["slots"]], ids)

    def test_supplement_evidence_completes_ten_without_replacing_first_eight(self):
        ids = []
        for index in range(8):
            output = self.import_output(index)["id"]
            self.approve(output)
            ids.append(output)
        partial = self.deliver(ids)
        self.assertEqual(partial.status_code, 201, partial.text)
        package = self.write(
            "/skus/" + self.sku + "/references",
            dict(
                asset_version_id=self.version,
                role="packaging",
                confirmed=True,
            ),
        ).json()["id"]
        extra = {}
        for key, value in (
            ("dimensions", "Synthetic 100 mm"),
            ("package_list", "Synthetic product only"),
        ):
            response = self.write(
                "/skus/" + self.sku + "/facts",
                dict(
                    fact_key=key,
                    label=key,
                    value=value,
                    status="confirmed",
                    reference_ids=[package],
                ),
            )
            self.assertEqual(response.status_code, 201, response.text)
            extra[key] = response.json()["id"]
        for index, key in ((8, "dimensions"), (9, "package_list")):
            planned = self.plan(
                index, fact_version_ids=[self.fact, extra[key]], reference_ids=[self.ref, package]
            )
            self.assertEqual(planned.status_code, 201, planned.text)
            output = self.import_output(index, plan=planned.json())["id"]
            self.approve(output)
            ids.append(output)
        complete = self.deliver(ids)
        self.assertEqual(complete.status_code, 201, complete.text)
        self.assertEqual(complete.json()["manifest"]["scope"], "complete")
        self.assertEqual(complete.json()["manifest"]["delivered_count"], 10)
        self.assertEqual(
            [s["current_output_id"] for s in self.project_view()["slots"][:8]], ids[:8]
        )
        self.assertEqual(self.project_view()["deliveries"][1]["manifest"]["scope"], "partial")

    def check_output_spec_change(self):
        plan = self.plan().json()
        output = self.import_output(plan=plan)["id"]
        self.approve(output)
        before = self.project_view()
        eligible_before = next(o for o in before["outputs"] if o["id"] == output)["eligible"]
        self.assertTrue(eligible_before)
        endpoint = "/api/v1/studio/projects/" + before["id"] + "/output-spec"
        spec = {**before["output_spec"], "width": before["output_spec"]["width"] + 64}
        body = {"expected_revision": before["revision"], "output": spec}
        changed = self.client.put(endpoint, json=body, headers=self.write_headers())
        self.assertEqual(changed.status_code, 200, changed.text)
        after = changed.json()
        self.assertEqual(after["revision"], before["revision"] + 1)
        self.assertEqual(after["output_spec"], spec)
        slot = next(s for s in after["slots"] if s["id"] == before["slots"][0]["id"])
        self.assertTrue(slot["plan_stale"])
        self.assertEqual(slot["plan_id"], plan["id"])
        self.assertEqual(slot["plan_sha256"], plan["sha256"])
        self.assertEqual(slot["plan"]["output_spec"], plan["snapshot"]["output_spec"])
        result = next(o for o in after["outputs"] if o["id"] == output)
        self.assertFalse(result["eligible"])
        self.assertEqual(result["review_state"], "stale")
        delivery = self.deliver([output])
        self.assertEqual(delivery.status_code, 409)
        stale = self.client.put(endpoint, json=body, headers=self.write_headers())
        self.assertEqual(stale.status_code, 409, stale.text)
        invalid = self.client.put(
            endpoint,
            json={"expected_revision": after["revision"], "output": {**spec, "width": 0}},
            headers=self.write_headers(),
        )
        self.assertEqual(invalid.status_code, 422, invalid.text)
        self.assertEqual(self.project_view()["revision"], after["revision"])
        reverted = self.client.put(
            endpoint,
            json={"expected_revision": after["revision"], "output": before["output_spec"]},
            headers=self.write_headers(),
        )
        self.assertEqual(reverted.status_code, 200, reverted.text)
        restored = reverted.json()
        restored_output = next(o for o in restored["outputs"] if o["id"] == output)
        self.assertEqual(restored["output_spec"], before["output_spec"])
        self.assertEqual(restored["output_spec_revision"], before["output_spec_revision"] + 2)
        self.assertFalse(restored_output["eligible"])
        self.assertEqual(restored_output["review_state"], "stale")
        self.assertEqual(self.deliver([output]).status_code, 409)
        return {
            "eligible_before_change": bool(eligible_before),
            "eligible_after_change": bool(result["eligible"]),
            "plan_stale": bool(slot["plan_stale"]),
            "review_state": result["review_state"],
            "old_spec": plan["snapshot"]["output_spec"],
            "frozen_spec_after_change": slot["plan"]["output_spec"],
            "new_spec": after["output_spec"],
            "formal_status": delivery.status_code,
            "stale_revision_status": stale.status_code,
            "invalid_spec_status": invalid.status_code,
            "reverted_spec_eligible": bool(restored_output["eligible"]),
            "spec_revision_before": before["output_spec_revision"],
            "spec_revision_after_revert": restored["output_spec_revision"],
        }

    def import_output(self, slot_index=0, plan=None, key=None):
        plan = plan or self.plan(slot_index).json()
        result = self.client.post(
            "/api/v1/studio/projects/"
            + self.project["id"]
            + "/slots/"
            + self.project["slots"][slot_index]["id"]
            + "/outputs",
            json=dict(
                plan_id=plan["id"],
                source_asset_version_id=self.version,
                route="manual_import",
                source_note="Synthetic fixture manually imported; not AI generated",
            ),
            headers={**self.write_headers(), "idempotency-key": key or str(uuid4())},
        )
        self.assertEqual(result.status_code, 201, result.text)
        return result.json()

    def approve(self, output_id, decision="passed"):
        result = self.write(
            "/outputs/" + output_id + "/reviews",
            dict(
                expected_revision=self.project_view()["revision"],
                decision=decision,
                critical=decision == "rework",
                checks={
                    k: "failed" if decision == "rework" and k == "structure" else "passed"
                    for k in ("identity", "structure", "accessories", "copy", "scene", "technical")
                },
                notes="Compared synthetic output with synthetic source evidence",
            ),
        )
        self.assertEqual(result.status_code, 201, result.text)
        return result.json()

    def deliver(self, ids, mode="formal", key=None):
        return self.client.post(
            "/api/v1/studio/projects/" + self.project["id"] + "/deliveries",
            json=dict(expected_revision=self.project_view()["revision"], mode=mode, output_ids=ids),
            headers={**self.write_headers(), "idempotency-key": key or str(uuid4())},
        )

    def write(self, path, body):
        return self.client.post("/api/v1/studio" + path, json=body, headers=self.write_headers())

    def setUp(self):
        super().setUp()
        # Real UTC start of THIS test run; never a build-level or hardcoded time.
        self.m3_started_at = datetime.now(timezone.utc).isoformat()
        stream = BytesIO()
        Image.new("RGB", (256, 256), "red").save(stream, "PNG")
        upload = self.upload(stream.getvalue())
        self.version = self.complete(upload).json()["version_id"]
        self.sku = self.write(
            "/skus", dict(product_id=self.product, code="A", name="Synthetic A")
        ).json()["id"]
        self.ref = self.write(
            "/skus/" + self.sku + "/references",
            dict(
                asset_version_id=self.version, role="product", physical_face="FRONT", confirmed=True
            ),
        ).json()["id"]
        self.fact = self.write(
            "/skus/" + self.sku + "/facts",
            dict(
                fact_key="appearance",
                label="外观",
                value="合成红色方块",
                status="confirmed",
                reference_ids=[self.ref],
            ),
        ).json()["id"]
        result = self.write(
            "/projects",
            dict(
                sku_id=self.sku,
                title="Synthetic suite",
                platform="amazon",
                marketplace="DE",
                language="de",
                category="generic",
                image_use="GALLERY",
                slot_count=10,
                output=dict(width=256, height=256, format="png"),
            ),
        )
        self.assertEqual(result.status_code, 201, result.text)
        self.project = result.json()

    def project_view(self):
        return self.client.get("/api/v1/studio/projects/" + self.project["id"]).json()

    def plan(self, slot=0, **changes):
        project = self.project_view()
        body = dict(
            expected_revision=project["revision"],
            goal="Evidence-bound synthetic image",
            copy="Confirmed copy",
            fact_version_ids=[self.fact],
            reference_ids=[self.ref],
            allowed_faces=["FRONT"],
        )
        body.update(changes)
        return self.write(
            "/projects/" + project["id"] + "/slots/" + project["slots"][slot]["id"] + "/plans", body
        )

    def test_per_image_use_is_frozen_and_exported_from_the_actual_output_plan(self):
        main = self.plan(image_use="MAIN").json()
        self.assertEqual(main["snapshot"]["image_use"], "MAIN")
        output_main = self.import_output(plan=main)["id"]
        self.approve(output_main)
        gallery = self.plan(slot=1).json()
        self.assertEqual(gallery["snapshot"]["image_use"], "GALLERY")
        output_gallery = self.import_output(slot_index=1, plan=gallery)["id"]
        self.approve(output_gallery)
        delivery = self.deliver([output_main, output_gallery])
        self.assertEqual(delivery.status_code, 201, delivery.text)
        manifest = delivery.json()["manifest"]
        self.assertEqual(manifest["image_use"], "GALLERY")
        self.assertEqual(
            {f["output_id"]: f["image_use"] for f in manifest["files"]},
            {output_main: "MAIN", output_gallery: "GALLERY"},
        )
        changed = self.plan(image_use="DETAIL").json()
        self.assertEqual(changed["snapshot"]["image_use"], "DETAIL")
        self.assertNotEqual(main["sha256"], changed["sha256"])
        self.assertEqual(self.deliver([output_main]).status_code, 409)
        # Draft export of an old output retains ITS immutable plan's use.
        # Looking up the current slot plan here would falsely label it DETAIL.
        draft = self.deliver([output_main], mode="draft")
        self.assertEqual(draft.status_code, 201, draft.text)
        self.assertEqual(draft.json()["manifest"]["files"][0]["image_use"], "MAIN")
        current = self.project_view()
        formal = next(d for d in current["deliveries"] if d["id"] == delivery.json()["id"])
        self.assertEqual(formal["manifest"], manifest)

    def test_eight_ready_two_missing_and_custom_market(self):
        self.assertEqual(
            [s["readiness"]["status"] for s in self.project["slots"]],
            ["ready"] * 8 + ["missing"] * 2,
        )
        self.assertEqual(
            (self.project["marketplace"], self.project["language"], self.project["image_use"]),
            ("DE", "de", "GALLERY"),
        )
        dimension_plan, package_plan, ready_plan = self.plan(8), self.plan(9), self.plan()
        self.assertEqual(dimension_plan.status_code, 409)
        self.assertEqual(package_plan.status_code, 409)
        self.assertEqual(ready_plan.status_code, 201)
        readiness = [s["readiness"] for s in self.project["slots"]]
        observed = {
            "readiness": readiness,
            "marketplace": self.project["marketplace"],
            "language": self.project["language"],
            "image_use": self.project["image_use"],
            "plan_statuses": [
                dimension_plan.status_code,
                package_plan.status_code,
                ready_plan.status_code,
            ],
        }
        self.contract_record(
            "readiness-reasons.json",
            "A08",
            "T02-04",
            "09/10缺证据时不可策划，01—08可继续；保存实际待补原因。",
            observed,
            [
                {
                    "name": "per_slot_readiness",
                    "actual": [r["status"] for r in readiness],
                    "expected": ["ready"] * 8 + ["missing"] * 2,
                },
                {
                    "name": "plan_gates",
                    "actual": observed["plan_statuses"],
                    "expected": [409, 409, 201],
                },
            ],
            ["Synthetic product; does not establish V3 evidence completeness or image quality."],
        )
        self.contract_record(
            "market-language-contracts.json",
            "A10",
            "T02-04",
            "明确选择用途、国家和语言；不自动强置US/RU/MAIN。",
            {key: observed[key] for key in ("marketplace", "language", "image_use")},
            [
                {
                    "name": "explicit_market_preserved",
                    "actual": [observed[key] for key in ("marketplace", "language", "image_use")],
                    "expected": ["DE", "de", "GALLERY"],
                }
            ],
            [
                "One explicit non-US market combination; other combinations and platform compliance require separate evidence."
            ],
        )

    def test_unknown_face_and_cross_sku_plan_are_rejected(self):
        unknown_face = self.plan(allowed_faces=["BOTTOM"])
        self.assertEqual(unknown_face.status_code, 422)
        other = self.write(
            "/skus", dict(product_id=self.product, code="B", name="Synthetic B")
        ).json()["id"]
        foreign = self.write(
            "/skus/" + other + "/references",
            dict(
                asset_version_id=self.version, role="product", physical_face="FRONT", confirmed=True
            ),
        ).json()["id"]
        cross_sku = self.plan(reference_ids=[foreign])
        self.assertEqual(cross_sku.status_code, 422)
        with psycopg.connect(self.owner) as conn:
            conn.execute("SET SESSION AUTHORIZATION app_api")
            conn.execute("SELECT set_config('app.user_id',%s,true)", (str(self.user),))
            with self.assertRaises(psycopg.errors.ForeignKeyViolation):
                conn.execute(
                    "INSERT INTO app.studio_fact_sources VALUES(%s,%s,%s,%s)",
                    (self.user, UUID(self.sku), UUID(self.fact), UUID(foreign)),
                )
        self.contract_record(
            "unknown-face-cases.json",
            "A08",
            "T02-03",
            "未确认的底面不能进入允许角度；不可借用其他SKU参考。",
            {
                "unknown_face_plan_status": unknown_face.status_code,
                "cross_sku_plan_status": cross_sku.status_code,
            },
            [
                {
                    "name": "unseen_bottom_rejected",
                    "actual": unknown_face.status_code,
                    "expected": 422,
                },
                {
                    "name": "foreign_reference_rejected",
                    "actual": cross_sku.status_code,
                    "expected": 422,
                },
            ],
            [
                "No real V3 inference. Conflicting dimensions and unevidenced accessories require separate observations."
            ],
        )

    def test_fact_revision_marks_only_dependent_slots_and_keeps_history(self):
        first = self.plan().json()
        result = self.write(
            "/skus/" + self.sku + "/facts",
            dict(
                fact_key="appearance",
                expected_revision=1,
                label="外观",
                value="修订后的合成红色方块",
                status="confirmed",
                reference_ids=[self.ref],
            ),
        )
        self.assertEqual(result.status_code, 201, result.text)
        self.assertEqual(
            [r["slot_id"] for r in result.json()["impacted_slots"]],
            [self.project["slots"][0]["id"]],
        )
        view = self.project_view()
        self.assertTrue(view["slots"][0]["plan_stale"])
        self.assertFalse(view["slots"][1]["plan_stale"])
        self.assertEqual(view["slots"][0]["plan"]["facts"][0]["id"], self.fact)
        self.assertEqual(view["slots"][0]["plan_id"], first["id"])
        observed = {
            "impacted_slot_ids": [r["slot_id"] for r in result.json()["impacted_slots"]],
            "dependent_slot_id": self.project["slots"][0]["id"],
            "dependent_stale": view["slots"][0]["plan_stale"],
            "unrelated_stale": view["slots"][1]["plan_stale"],
            "frozen_fact_id": view["slots"][0]["plan"]["facts"][0]["id"],
            "original_fact_id": self.fact,
            "retained_plan_id": view["slots"][0]["plan_id"],
            "original_plan_id": first["id"],
        }
        checks = [
            {
                "name": "only_dependent_slot_impacted",
                "actual": observed["impacted_slot_ids"],
                "expected": [observed["dependent_slot_id"]],
            },
            {"name": "dependent_stale", "actual": observed["dependent_stale"], "expected": True},
            {
                "name": "unrelated_unchanged",
                "actual": observed["unrelated_stale"],
                "expected": False,
            },
            {
                "name": "frozen_fact_retained",
                "actual": observed["frozen_fact_id"],
                "expected": observed["original_fact_id"],
            },
            {
                "name": "frozen_plan_retained",
                "actual": observed["retained_plan_id"],
                "expected": observed["original_plan_id"],
            },
        ]
        for name in ("revision-impact.json", "snapshot-reconstruction.json"):
            self.contract_record(
                name,
                "A11",
                "T02-05",
                "修改一项事实，只标记相关图号待复核，旧快照可重建。",
                observed,
                checks,
                [
                    "Appearance fact revision only; dimensions/interfaces and optimistic-write conflicts require separate observations."
                ],
            )
        stale_write = self.write(
            "/skus/" + self.sku + "/facts",
            dict(
                fact_key="appearance",
                expected_revision=1,
                label="外观",
                value="Stale client must not overwrite revision two",
                status="confirmed",
                reference_ids=[self.ref],
            ),
        )
        self.assertEqual(stale_write.status_code, 409, stale_write.text)
        self.assertEqual(stale_write.json()["error"]["code"], "revision_conflict")
        retained = next(f for f in self.project_view()["facts"] if f["fact_key"] == "appearance")
        self.assertEqual(retained["id"], result.json()["id"])
        self.assertEqual(retained["revision"], result.json()["revision"])
        self.contract_record(
            "optimistic-update.json",
            "A11",
            "T02-05",
            "旧修订号写入被拒绝，已保存事实不被覆盖。",
            {
                "stale_write_status": stale_write.status_code,
                "detail": stale_write.json()["error"]["code"],
                "retained_fact_id": retained["id"],
                "saved_fact_id": result.json()["id"],
                "retained_revision": retained["revision"],
            },
            [
                {
                    "name": "stale_write_rejected",
                    "actual": stale_write.status_code,
                    "expected": 409,
                },
                {
                    "name": "correct_conflict_reason",
                    "actual": stale_write.json()["error"]["code"],
                    "expected": "revision_conflict",
                },
                {
                    "name": "saved_fact_not_overwritten",
                    "actual": retained["id"],
                    "expected": result.json()["id"],
                },
                {
                    "name": "saved_revision_not_advanced",
                    "actual": retained["revision"],
                    "expected": result.json()["revision"],
                },
            ],
            [
                "Sequential stale-client write through real API; not a simultaneous multi-client stress test."
            ],
        )

    def test_other_user_cannot_read_project_or_sku(self):
        with psycopg.connect(self.owner) as conn:
            conn.execute("SET SESSION AUTHORIZATION app_api")
            conn.execute("SELECT set_config('app.user_id',%s,true)", (str(uuid4()),))
            role = conn.execute("SELECT current_user").fetchone()[0]
            project_count = conn.execute(
                "SELECT count(*) FROM app.studio_projects WHERE id=%s",
                (UUID(self.project["id"]),),
            ).fetchone()[0]
            sku_count = conn.execute(
                "SELECT count(*) FROM app.studio_skus WHERE id=%s", (UUID(self.sku),)
            ).fetchone()[0]
            self.assertEqual(role, "app_api")
            self.assertEqual(project_count, 0)
            self.assertEqual(sku_count, 0)

        self.contract_record(
            "ownership-rls.json",
            "A06",
            "T02-01",
            "使用实际非owner角色，跨用户读取项目和SKU被RLS隐藏。",
            {
                "database_role": role,
                "foreign_project_rows": project_count,
                "foreign_sku_rows": sku_count,
            },
            [
                {"name": "non_owner_role", "actual": role, "expected": "app_api"},
                {"name": "foreign_project_hidden", "actual": project_count, "expected": 0},
                {"name": "foreign_sku_hidden", "actual": sku_count, "expected": 0},
            ],
            [
                "Direct SELECT RLS coverage only; write-role and relation constraints remain separate requirements."
            ],
        )

    def test_manual_import_pending_review_and_critical_defect_blocks_formal(self):
        imported = self.import_output()
        output = imported["id"]
        pending_formal = self.deliver([output])
        self.assertEqual(pending_formal.status_code, 409)
        pending_view = self.project_view()
        pending_output = next(o for o in pending_view["outputs"] if o["id"] == output)
        rework_review = self.approve(output, decision="rework")
        rework_formal = self.deliver([output])
        self.assertEqual(rework_formal.status_code, 409)
        draft = self.deliver([output], mode="draft")
        self.assertEqual(draft.status_code, 201)
        passed_review = self.approve(output)
        passed_formal = self.deliver([output])
        self.assertEqual(passed_formal.status_code, 201)
        # M3 evidence: every original assertion above is kept and has passed.
        status_codes = {
            "unreviewed_formal": pending_formal.status_code,
            "rework_formal": rework_formal.status_code,
            "rework_draft": draft.status_code,
            "passed_formal": passed_formal.status_code,
        }
        import_response = studio_evidence.public_fields(
            imported, "id", "sha256", "review_state", "idempotent_replay"
        )
        pending_state = studio_evidence.public_fields(
            pending_output, "review_state", "decision", "eligible", "route", "sha256"
        )
        rework_record = studio_evidence.public_fields(
            rework_review, "id", "decision", "project_revision"
        )
        passed_record = studio_evidence.public_fields(
            passed_review, "id", "decision", "project_revision"
        )
        formal_bodies = {
            "unreviewed_formal": studio_evidence.public_fields(pending_formal.json(), "detail"),
            "rework_formal": studio_evidence.public_fields(rework_formal.json(), "detail"),
        }
        self.m3_record(
            "manual-import-flow.json",
            observed={
                "route": "manual_import",
                "import_response": import_response,
                "output_before_review": pending_state,
                "formal_delivery_status_codes": status_codes,
            },
            assertions=[
                {
                    "name": "import_review_state",
                    "actual": imported["review_state"],
                    "expected": "pending",
                },
                {
                    "name": "unreviewed_not_eligible",
                    "actual": bool(pending_output["eligible"]),
                    "expected": False,
                },
                {
                    "name": "unreviewed_formal_status",
                    "actual": pending_formal.status_code,
                    "expected": 409,
                },
                {
                    "name": "rework_formal_status",
                    "actual": rework_formal.status_code,
                    "expected": 409,
                },
                {"name": "rework_draft_status", "actual": draft.status_code, "expected": 201},
                {
                    "name": "passed_formal_status",
                    "actual": passed_formal.status_code,
                    "expected": 201,
                },
            ],
            related_case_ids=["A12", "A13"],
            limitations=[
                "Synthetic fixture, manual_import route, real_model_execution=false.",
                "Idempotent replay stays asserted in test_import_replay_returns_same_output.",
            ],
        )
        self.m3_record(
            "review-gate-api.json",
            observed={
                "api": "POST /api/v1/studio/projects/{id}/deliveries (formal)",
                "output_before_review": pending_state,
                "status_codes": status_codes,
                "error_payloads": formal_bodies,
                "rework_review_response": rework_record,
            },
            assertions=[
                {
                    "name": "api_rejects_unreviewed_formal",
                    "actual": pending_formal.status_code,
                    "expected": 409,
                },
                {
                    "name": "api_rejects_rework_formal",
                    "actual": rework_formal.status_code,
                    "expected": 409,
                },
                {
                    "name": "unreviewed_output_eligible",
                    "actual": bool(pending_output["eligible"]),
                    "expected": False,
                },
                {"name": "api_allows_draft", "actual": draft.status_code, "expected": 201},
            ],
            related_case_ids=["A13"],
            limitations=[
                "API-level rejection from the native service, not a page-level assertion.",
                "Public allowlist only: no raw headers, tokens, DSN or object keys.",
            ],
        )
        self.m3_record(
            "critical-defect-rejection.json",
            observed={
                "rework_review_response": rework_record,
                "passed_review_response": passed_record,
                "formal_delivery_status_codes": status_codes,
                "sequence": [
                    "rework_review",
                    "formal_409",
                    "draft_201",
                    "passed_review",
                    "formal_201",
                ],
            },
            assertions=[
                {
                    "name": "rework_decision",
                    "actual": rework_review["decision"],
                    "expected": "rework",
                },
                {
                    "name": "rework_formal_rejected",
                    "actual": rework_formal.status_code,
                    "expected": 409,
                },
                {"name": "draft_allowed_for_rework", "actual": draft.status_code, "expected": 201},
                {
                    "name": "passed_decision",
                    "actual": passed_review["decision"],
                    "expected": "passed",
                },
                {
                    "name": "formal_allowed_after_pass",
                    "actual": passed_formal.status_code,
                    "expected": 201,
                },
            ],
            related_case_ids=["A13"],
            limitations=["Critical structure defect is the decision=rework review plus API 409."],
        )

    def test_replacement_does_not_inherit_review_and_old_version_is_not_current(self):
        plan = self.plan().json()
        old = self.import_output(plan=plan)["id"]
        old_review = self.approve(old)
        new = self.import_output(plan=plan)["id"]
        view = self.project_view()
        old_live = next(o for o in view["outputs"] if o["id"] == old)
        new_live = next(o for o in view["outputs"] if o["id"] == new)
        self.assertFalse(new_live["eligible"])
        self.assertFalse(old_live["eligible"])
        new_delivery = self.deliver([new])
        old_delivery = self.deliver([old])
        self.assertEqual(new_delivery.status_code, 409)
        self.assertEqual(old_delivery.status_code, 409)
        self.approve(new)
        approved_before_fact = next(o for o in self.project_view()["outputs"] if o["id"] == new)
        self.assertTrue(approved_before_fact["eligible"])
        # A14 negative path: a confirmed-fact revision (NOT another replacement)
        # must also invalidate delivery eligibility. Without this branch the A14
        # evidence could be signed by the replacement subscenario alone.
        outputs_before_revision = len(view["outputs"])
        fact_revision = self.write(
            "/skus/" + self.sku + "/facts",
            dict(
                fact_key="appearance",
                expected_revision=1,
                label="外观",
                value="修订后的合成红色方块",
                status="confirmed",
                reference_ids=[self.ref],
            ),
        )
        self.assertEqual(fact_revision.status_code, 201, fact_revision.text)
        revised = self.project_view()
        revised_slot = next(
            s for s in revised["slots"] if s["id"] == self.project["slots"][0]["id"]
        )
        revised_old = next(o for o in revised["outputs"] if o["id"] == old)
        revised_new = next(o for o in revised["outputs"] if o["id"] == new)
        revised_basis = revised_old.get("basis") or {}
        formal_after_revision = self.deliver([new])
        self.assertEqual(formal_after_revision.status_code, 409, formal_after_revision.text)
        # The frozen plan, its declared output specification and the review
        # basis are immutable; the fact change only makes the slot plan stale.
        self.assertTrue(revised_slot["plan_stale"])
        self.assertEqual(str(revised_slot["plan_id"]), str(plan["id"]))
        self.assertEqual(revised_slot["plan_sha256"], plan["sha256"])
        self.assertEqual(revised_slot["plan"]["output_spec"], plan["snapshot"]["output_spec"])
        self.assertFalse(revised_old["eligible"])
        self.assertFalse(revised_new["eligible"])
        self.assertEqual(revised_new["review_state"], "stale")
        self.assertEqual(revised_old["review_state"], "stale")
        self.assertEqual(revised_basis.get("plan_sha256"), plan["sha256"])
        self.assertEqual(len(revised["outputs"]), outputs_before_revision)
        self.fact = fact_revision.json()["id"]
        spec_change = self.check_output_spec_change()
        # M3 evidence: replacement invalidates the inherited review; bindings
        # come from the live plan/import/review/view responses, not the manifest.
        plan_fields = studio_evidence.public_fields(plan, "id", "revision", "sha256")
        # view() LEFT JOINs the latest review: an unreviewed replacement has
        # basis=None (document(None) -> None). Never dereference it, and never
        # require a new unreviewed output to inherit the old review basis.
        old_basis = old_live.get("basis") or {}
        new_basis = new_live.get("basis") or {}
        self.m3_record(
            "review-version-binding.json",
            observed={
                "output_spec_change": spec_change,
                "frozen_plan": plan_fields,
                "old_output": studio_evidence.public_fields(
                    old_live,
                    "id",
                    "plan_id",
                    "review_id",
                    "sha256",
                    "eligible",
                    "asset_version_id",
                    "route",
                ),
                "new_output": studio_evidence.public_fields(
                    new_live,
                    "id",
                    "plan_id",
                    "review_id",
                    "sha256",
                    "eligible",
                    "asset_version_id",
                    "route",
                ),
                "basis_plan_sha256": {
                    "old": old_basis.get("plan_sha256"),
                    "new": new_basis.get("plan_sha256"),
                    "note": "new output is unreviewed: basis/review are absent by design",
                },
                "prior_review_response": studio_evidence.public_fields(
                    old_review, "id", "decision", "project_revision"
                ),
                "formal_status_codes": {
                    "new": new_delivery.status_code,
                    "old": old_delivery.status_code,
                },
                "fact_change": {
                    "new_eligible_before_change": bool(approved_before_fact["eligible"]),
                    "http_status_code": fact_revision.status_code,
                    "plan_stale": bool(revised_slot["plan_stale"]),
                    "plan_id": str(revised_slot["plan_id"]),
                    "plan_sha256": revised_slot["plan_sha256"],
                    "frozen_output_spec": revised_slot["plan"]["output_spec"],
                    "old_eligible": bool(revised_old["eligible"]),
                    "new_eligible": bool(revised_new["eligible"]),
                    "old_review_state": revised_old["review_state"],
                    "old_basis_plan_sha256": revised_basis.get("plan_sha256"),
                    "output_count_before": outputs_before_revision,
                    "output_count_after": len(revised["outputs"]),
                    "formal_after_revision": formal_after_revision.status_code,
                    "replacement_performed": False,
                },
            },
            assertions=[
                {
                    "name": "spec_change_starts_eligible",
                    "actual": spec_change["eligible_before_change"],
                    "expected": True,
                },
                {
                    "name": "spec_revert_does_not_restore_old_review",
                    "actual": spec_change["reverted_spec_eligible"],
                    "expected": False,
                },
                {
                    "name": "spec_change_invalidates_eligibility",
                    "actual": spec_change["eligible_after_change"],
                    "expected": False,
                },
                {
                    "name": "spec_change_marks_plan_stale",
                    "actual": spec_change["plan_stale"],
                    "expected": True,
                },
                {
                    "name": "spec_change_marks_review_stale",
                    "actual": spec_change["review_state"],
                    "expected": "stale",
                },
                {
                    "name": "spec_change_preserves_frozen_spec",
                    "actual": spec_change["frozen_spec_after_change"],
                    "expected": spec_change["old_spec"],
                },
                {
                    "name": "spec_change_blocks_formal_delivery",
                    "actual": spec_change["formal_status"],
                    "expected": 409,
                },
                {
                    "name": "new_not_eligible",
                    "actual": bool(new_live["eligible"]),
                    "expected": False,
                },
                {
                    "name": "old_not_eligible_after_replacement",
                    "actual": bool(old_live["eligible"]),
                    "expected": False,
                },
                {
                    "name": "new_has_no_inherited_review",
                    "actual": bool(new_live.get("review_id")),
                    "expected": False,
                },
                {
                    "name": "new_plan_id_bound",
                    "actual": str(new_live["plan_id"]),
                    "expected": str(plan["id"]),
                },
                {
                    "name": "old_plan_id_bound",
                    "actual": str(old_live["plan_id"]),
                    "expected": str(plan["id"]),
                },
                {
                    "name": "old_basis_plan_sha256_bound",
                    "actual": old_basis.get("plan_sha256"),
                    "expected": plan.get("sha256"),
                },
                {"name": "new_basis_absent", "actual": new_basis == {}, "expected": True},
                {
                    "name": "new_formal_rejected",
                    "actual": new_delivery.status_code,
                    "expected": 409,
                },
                {
                    "name": "old_formal_rejected",
                    "actual": old_delivery.status_code,
                    "expected": 409,
                },
                # A14: a related-fact change, not a replacement, must also
                # invalidate eligibility and keep the frozen spec/basis bound.
                {
                    "name": "fact_revision_accepted",
                    "actual": fact_revision.status_code,
                    "expected": 201,
                },
                {
                    "name": "fact_change_starts_with_eligible_output",
                    "actual": bool(approved_before_fact["eligible"]),
                    "expected": True,
                },
                {
                    "name": "fact_change_marks_plan_stale",
                    "actual": bool(revised_slot["plan_stale"]),
                    "expected": True,
                },
                {
                    "name": "fact_change_keeps_frozen_plan_id",
                    "actual": str(revised_slot["plan_id"]),
                    "expected": str(plan["id"]),
                },
                {
                    "name": "fact_change_keeps_frozen_plan_sha256",
                    "actual": revised_slot["plan_sha256"],
                    "expected": plan["sha256"],
                },
                {
                    "name": "fact_change_keeps_frozen_output_spec",
                    "actual": revised_slot["plan"]["output_spec"],
                    "expected": plan["snapshot"]["output_spec"],
                },
                {
                    "name": "fact_change_old_not_eligible",
                    "actual": bool(revised_old["eligible"]),
                    "expected": False,
                },
                {
                    "name": "fact_change_new_not_eligible",
                    "actual": bool(revised_new["eligible"]),
                    "expected": False,
                },
                {
                    "name": "fact_change_old_review_stale",
                    "actual": revised_old["review_state"],
                    "expected": "stale",
                },
                {
                    "name": "fact_change_basis_still_bound",
                    "actual": revised_basis.get("plan_sha256"),
                    "expected": plan["sha256"],
                },
                {
                    "name": "fact_change_created_no_replacement",
                    "actual": len(revised["outputs"]),
                    "expected": outputs_before_revision,
                },
                {
                    "name": "fact_change_formal_still_rejected",
                    "actual": formal_after_revision.status_code,
                    "expected": 409,
                },
            ],
            related_case_ids=["A14", "A17"],
            limitations=[
                "Plan/output/review binding read from LIVE API responses, not from a ZIP manifest.",
                "The 13-field per-file binding is additionally asserted in "
                "test_manifest_contract_binds_live_responses_for_8_and_10_packages.",
            ],
        )

    def test_eight_file_delivery_manifest_and_case_return(self):
        ids = []
        for i in range(8):
            output = self.import_output(i)["id"]
            self.approve(output)
            ids.append(output)
        result = self.deliver(ids)
        self.assertEqual(result.status_code, 201, result.text)
        delivery = result.json()
        self.assertEqual(
            (
                delivery["manifest"]["delivered_count"],
                delivery["manifest"]["total_slots"],
                delivery["manifest"]["scope"],
            ),
            (8, 10, "partial"),
        )
        self.assertEqual([s["slot_number"] for s in delivery["manifest"]["pending_slots"]], [9, 10])
        downloaded = self.client.get("/api/v1/studio/deliveries/" + delivery["id"] + "/download")
        self.assertEqual(
            downloaded.status_code,
            200,
            downloaded.text[:100] if downloaded.status_code != 200 else "",
        )
        self.assertEqual(hashlib.sha256(downloaded.content).hexdigest(), delivery["sha256"])
        with ZipFile(BytesIO(downloaded.content)) as package:
            manifest = json.loads(package.read("manifest.json"))
            self.assertEqual(len(manifest["files"]), 8)
            for item in manifest["files"]:
                self.assertEqual(
                    hashlib.sha256(package.read(item["filename"])).hexdigest(), item["sha256"]
                )
                self.assertEqual(item["source_files"], [])
        saved = self.write(
            "/projects/" + self.project["id"] + "/cases",
            dict(
                delivery_id=delivery["id"],
                title="Synthetic case",
                lessons="Keep unknown faces unknown.",
            ),
        )
        self.assertEqual(saved.status_code, 201, saved.text)
        self.assertIsNone(saved.json()["marketing_data"])

    RECORD_KEYS = {
        "output_id",
        "slot_id",
        "slot_number",
        "filename",
        "sha256",
        "asset_version_id",
        "review_id",
        "plan_id",
        "plan_revision",
        "plan_sha256",
        "image_use",
        "width",
        "height",
        "mime",
        "byte_size",
        "source_files",
        "route",
        "real_model_execution",
    }

    def expected_record(self, index, planned, imported, review, view):
        """Build every expected manifest value from LIVE service responses only.

        Nothing here is derived from the manifest itself: the plan freeze
        response, the import response, the review response and the current
        project view are the independent source of truth, so a missing or
        wrong manifest field is always detected.
        """
        output = next(o for o in view["outputs"] if o["id"] == imported["id"])
        slot = next(s for s in view["slots"] if s["id"] == self.project["slots"][index]["id"])
        self.assertEqual(output["sha256"], imported["sha256"])
        self.assertEqual(output["plan_id"], planned["id"])
        self.assertEqual(output["review_id"], review["id"])
        self.assertEqual(slot["plan_id"], planned["id"])
        self.assertEqual(slot["plan_revision"], planned["revision"])
        self.assertEqual(slot["plan_sha256"], planned["sha256"])
        self.assertEqual(output["basis"]["output_sha256"], output["sha256"])
        self.assertEqual(output["basis"]["plan_sha256"], planned["sha256"])
        self.assertEqual(output["decision"], "passed")
        self.assertTrue(output["eligible"])
        return {
            "output_id": str(imported["id"]),
            "slot_id": str(self.project["slots"][index]["id"]),
            "slot_number": index + 1,
            "sha256": output["sha256"],
            "asset_version_id": str(output["asset_version_id"]),
            "review_id": str(review["id"]),
            "plan_id": str(planned["id"]),
            "plan_revision": planned["revision"],
            "plan_sha256": planned["sha256"],
            "image_use": planned["snapshot"]["image_use"],
            "width": output["width"],
            "height": output["height"],
            "mime": output["mime"],
            "byte_size": output["byte_size"],
            "source_files": list(output["provenance"].get("source_files", [])),
            "route": output["route"],
            "real_model_execution": bool(output["provenance"].get("real_model_execution", False)),
        }

    def assert_delivery_contract(self, delivery, expectations, scope, pending_numbers):
        """Assert the plan:103 13-field contract for one downloaded package."""
        manifest = delivery["manifest"]
        project = self.project_view()
        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual(manifest["project_id"], project["id"])
        self.assertEqual(manifest["sku_id"], project["sku_id"])
        self.assertEqual(manifest["sku_code"], "A")
        self.assertEqual(
            (manifest["marketplace"], manifest["language"], manifest["image_use"]),
            (project["marketplace"], project["language"], project["image_use"]),
        )
        self.assertEqual(manifest["platform"], project["platform"])
        self.assertEqual(manifest["project_revision"], project["revision"])
        self.assertEqual(manifest["mode"], "formal")
        self.assertEqual(manifest["scope"], scope)
        self.assertEqual(manifest["delivered_count"], len(expectations))
        self.assertEqual(manifest["total_slots"], len(project["slots"]))
        self.assertTrue(manifest["created_at"])
        self.assertEqual(
            [entry["slot_number"] for entry in manifest["pending_slots"]], pending_numbers
        )
        for entry in manifest["pending_slots"]:
            self.assertTrue(entry["reason"])
            self.assertIn("待", entry["reason"])
        self.assertEqual(len(manifest["files"]), len(expectations))
        filenames = []
        for record, expected in zip(manifest["files"], expectations, strict=True):
            self.assertEqual(set(record), self.RECORD_KEYS)
            for key, value in expected.items():
                self.assertEqual(record[key], value, key)
            self.assertIsInstance(record["filename"], str)
            self.assertTrue(
                record["filename"].endswith(".png") or record["filename"].endswith(".jpg")
            )
            self.assertEqual(record["source_files"], [])
            filenames.append(record["filename"])
        self.assertEqual(len(set(filenames)), len(filenames))
        downloaded = self.client.get("/api/v1/studio/deliveries/" + delivery["id"] + "/download")
        self.assertEqual(
            downloaded.status_code,
            200,
            downloaded.text[:100] if downloaded.status_code != 200 else "",
        )
        self.assertEqual(hashlib.sha256(downloaded.content).hexdigest(), delivery["sha256"])
        with ZipFile(BytesIO(downloaded.content)) as package:
            names = set(package.namelist())
            # Only the declared, reviewed images plus the two manifests: no
            # extra unreviewed file may be smuggled into the package.
            self.assertEqual(names, set(filenames) | {"manifest.json", "交付清单.txt"})
            self.assertEqual(json.loads(package.read("manifest.json")), manifest)
            human = package.read("交付清单.txt").decode("utf-8")
            file_bytes = {name: package.read(name) for name in filenames}
        for record, expected in zip(manifest["files"], expectations, strict=True):
            self.assertEqual(
                hashlib.sha256(file_bytes[record["filename"]]).hexdigest(), expected["sha256"]
            )
        for value in (
            manifest["sku_code"],
            manifest["marketplace"],
            manifest["language"],
            manifest["image_use"],
            manifest["platform"],
            manifest["created_at"],
            manifest["scope"],
            str(manifest["delivered_count"]) + "/" + str(manifest["total_slots"]),
        ):
            self.assertIn(str(value), human)
        for record in manifest["files"]:
            for key in (
                "filename",
                "sha256",
                "output_id",
                "asset_version_id",
                "review_id",
                "plan_id",
                "plan_sha256",
                "mime",
            ):
                self.assertIn(str(record[key]), human)
            self.assertIn("revision=" + str(record["plan_revision"]), human)
            self.assertIn(str(record["width"]) + "x" + str(record["height"]), human)
            self.assertIn(str(record["byte_size"]), human)
        self.assertIn("无（未生成真实源文件，未伪造）", human)
        for entry in manifest["pending_slots"]:
            self.assertIn(entry["reason"], human)
        for secret in (
            "object_key",
            "bucket",
            "storage_version_id",
            "request_hash",
            "idempotency_key",
            "password",
            "secret",
            "token",
        ):
            self.assertNotIn(secret, human)
        return manifest, file_bytes

    def test_manifest_contract_binds_live_responses_for_8_and_10_packages(self):
        first_eight = []
        for index in range(8):
            planned_response = self.plan(index)
            self.assertEqual(planned_response.status_code, 201, planned_response.text)
            planned = planned_response.json()
            imported = self.import_output(index, plan=planned)
            review = self.approve(imported["id"])
            first_eight.append(
                self.expected_record(index, planned, imported, review, self.project_view())
            )
        partial = self.deliver([entry["output_id"] for entry in first_eight])
        self.assertEqual(partial.status_code, 201, partial.text)
        partial_manifest, partial_bytes = self.assert_delivery_contract(
            partial.json(), first_eight, "partial", [9, 10]
        )

        package_response = self.write(
            "/skus/" + self.sku + "/references",
            dict(asset_version_id=self.version, role="packaging", confirmed=True),
        )
        self.assertEqual(package_response.status_code, 201, package_response.text)
        package = package_response.json()["id"]
        extra = {}
        for key, value in (
            ("dimensions", "Synthetic 100 mm"),
            ("package_list", "Synthetic product only"),
        ):
            fact_response = self.write(
                "/skus/" + self.sku + "/facts",
                dict(
                    fact_key=key,
                    label=key,
                    value=value,
                    status="confirmed",
                    reference_ids=[package],
                ),
            )
            self.assertEqual(fact_response.status_code, 201, fact_response.text)
            extra[key] = fact_response.json()["id"]
            # A newly confirmed fact must not invalidate the eight frozen plans.
            self.assertEqual(fact_response.json()["impacted_slots"], [])
        view = self.project_view()
        first_eight_slots = {self.project["slots"][i]["id"] for i in range(8)}
        self.assertFalse(
            any(s["plan_stale"] for s in view["slots"] if s["id"] in first_eight_slots)
        )
        first_eight_ids = {entry["output_id"] for entry in first_eight}
        self.assertTrue(all(o["eligible"] for o in view["outputs"] if o["id"] in first_eight_ids))

        all_ten = list(first_eight)
        for index, key in ((8, "dimensions"), (9, "package_list")):
            planned_response = self.plan(
                index,
                fact_version_ids=[self.fact, extra[key]],
                reference_ids=[self.ref, package],
            )
            self.assertEqual(planned_response.status_code, 201, planned_response.text)
            planned = planned_response.json()
            imported = self.import_output(index, plan=planned)
            review = self.approve(imported["id"])
            all_ten.append(
                self.expected_record(index, planned, imported, review, self.project_view())
            )
        complete = self.deliver([entry["output_id"] for entry in all_ten])
        self.assertEqual(complete.status_code, 201, complete.text)
        complete_manifest, complete_bytes = self.assert_delivery_contract(
            complete.json(), all_ten, "complete", []
        )
        # The first eight versions AND their bytes are never replaced.
        self.assertEqual(complete_manifest["files"][:8], partial_manifest["files"])
        for record in partial_manifest["files"]:
            self.assertEqual(complete_bytes[record["filename"]], partial_bytes[record["filename"]])
        self.assertEqual(
            [s["current_output_id"] for s in self.project_view()["slots"][:8]],
            [entry["output_id"] for entry in first_eight],
        )
        self.assertEqual(self.project_view()["deliveries"][1]["manifest"]["scope"], "partial")
        # ---- M3 evidence: derived from the SAME live 8/10 and 10/10 run ----
        partial_delivery = partial.json()
        complete_delivery = complete.json()
        records_identical = complete_manifest["files"][:8] == partial_manifest["files"]
        bytes_identical = all(
            complete_bytes[record["filename"]] == partial_bytes[record["filename"]]
            for record in partial_manifest["files"]
        )
        current_ids_after = [s["current_output_id"] for s in self.project_view()["slots"][:8]]
        self.m3_record(
            "partial-delivery-manifest.json",
            observed={
                "partial": studio_evidence.public_fields(
                    partial_delivery, "id", "status", "sha256"
                ),
                "partial_manifest": studio_evidence.public_fields(
                    partial_manifest,
                    "schema_version",
                    "scope",
                    "delivered_count",
                    "total_slots",
                    "mode",
                    "pending_slots",
                    "files",
                    "project_revision",
                ),
                "complete": studio_evidence.public_fields(
                    complete_delivery, "id", "status", "sha256"
                ),
                "complete_manifest": studio_evidence.public_fields(
                    complete_manifest,
                    "schema_version",
                    "scope",
                    "delivered_count",
                    "total_slots",
                    "mode",
                    "pending_slots",
                    "files",
                    "project_revision",
                ),
                "first_eight_records_identical": records_identical,
                "first_eight_bytes_identical": bytes_identical,
                "first_eight_output_ids_after_complete": current_ids_after,
                "historical_delivery_scope": self.project_view()["deliveries"][1]["manifest"][
                    "scope"
                ],
            },
            assertions=[
                {
                    "name": "partial_delivered_count",
                    "actual": partial_manifest["delivered_count"],
                    "expected": 8,
                },
                {
                    "name": "partial_total_slots",
                    "actual": partial_manifest["total_slots"],
                    "expected": 10,
                },
                {
                    "name": "partial_scope",
                    "actual": partial_manifest["scope"],
                    "expected": "partial",
                },
                {
                    "name": "partial_pending_slots",
                    "actual": [s["slot_number"] for s in partial_manifest["pending_slots"]],
                    "expected": [9, 10],
                },
                {
                    "name": "complete_delivered_count",
                    "actual": complete_manifest["delivered_count"],
                    "expected": 10,
                },
                {
                    "name": "complete_scope",
                    "actual": complete_manifest["scope"],
                    "expected": "complete",
                },
                {
                    "name": "complete_pending_slots",
                    "actual": [s["slot_number"] for s in complete_manifest["pending_slots"]],
                    "expected": [],
                },
                {
                    "name": "first_eight_records_identical",
                    "actual": records_identical,
                    "expected": True,
                },
                {
                    "name": "first_eight_bytes_identical",
                    "actual": bytes_identical,
                    "expected": True,
                },
                {
                    "name": "first_eight_output_ids_unchanged",
                    "actual": current_ids_after,
                    "expected": [entry["output_id"] for entry in first_eight],
                },
                {
                    "name": "historical_delivery_still_partial",
                    "actual": self.project_view()["deliveries"][1]["manifest"]["scope"],
                    "expected": "partial",
                },
            ],
            related_case_ids=["A15", "A17"],
            limitations=[
                "Verification record with the 11 common fields, NOT a renamed copy of "
                "the product manifest.json inside the ZIP.",
                "The 8->10 increment does not redo the eight already-qualified images.",
            ],
            extra_refs=["work/ci-public/m3-evidence/m3-delivery-sample/"],
        )

        # Package integrity: re-read the two real ZIP byte streams (read-only).
        packages = {}
        for label, response, manifest in (
            ("partial", partial, partial_manifest),
            ("complete", complete, complete_manifest),
        ):
            downloaded = self.client.get(
                "/api/v1/studio/deliveries/" + response.json()["id"] + "/download"
            )
            self.assertEqual(downloaded.status_code, 200, downloaded.text[:100])
            with ZipFile(BytesIO(downloaded.content)) as package:
                names = sorted(package.namelist())
                human_name = next(name for name in names if name.endswith(".txt"))
                manifest_bytes = package.read("manifest.json")
                human_bytes = package.read(human_name)
                file_hashes = {
                    record["filename"]: hashlib.sha256(package.read(record["filename"])).hexdigest()
                    for record in manifest["files"]
                }
            declared = response.json()
            packages[label] = {
                "delivery_id": declared["id"],
                "package_sha256": hashlib.sha256(downloaded.content).hexdigest(),
                "declared_sha256": declared["sha256"],
                "namelist": names,
                "file_count": len(manifest["files"]),
                "file_sha256": file_hashes,
                "manifest_json_matches": json.loads(manifest_bytes) == manifest,
                "human_manifest_bytes": len(human_bytes),
                "human_contains_delivery_count": (
                    str(manifest["delivered_count"]) + "/" + str(manifest["total_slots"])
                ).encode("utf-8")
                in human_bytes,
                "source_files_all_empty": all(
                    record["source_files"] == [] for record in manifest["files"]
                ),
                "no_extra_unreviewed_files": set(names)
                == set(file_hashes) | {"manifest.json", human_name},
                "bindings_present": all(
                    bool(record["review_id"])
                    and record["plan_revision"] >= 1
                    and len(record["plan_sha256"]) == 64
                    and record["width"] == 256
                    and record["height"] == 256
                    for record in manifest["files"]
                ),
                "all_file_sha256_match": all(
                    file_hashes[record["filename"]] == record["sha256"]
                    for record in manifest["files"]
                ),
            }
        self.m3_record(
            "package-integrity.json",
            observed={
                "packages": packages,
                "note": "Real ZIP namelist, per-file SHA256, package SHA256, "
                "version/review/plan bindings and JSON/human consistency.",
            },
            assertions=[
                {
                    "name": "partial_package_sha256_matches",
                    "actual": packages["partial"]["package_sha256"],
                    "expected": packages["partial"]["declared_sha256"],
                },
                {
                    "name": "complete_package_sha256_matches",
                    "actual": packages["complete"]["package_sha256"],
                    "expected": packages["complete"]["declared_sha256"],
                },
                {
                    "name": "partial_manifest_json_matches",
                    "actual": packages["partial"]["manifest_json_matches"],
                    "expected": True,
                },
                {
                    "name": "complete_manifest_json_matches",
                    "actual": packages["complete"]["manifest_json_matches"],
                    "expected": True,
                },
                {
                    "name": "partial_no_extra_files",
                    "actual": packages["partial"]["no_extra_unreviewed_files"],
                    "expected": True,
                },
                {
                    "name": "complete_no_extra_files",
                    "actual": packages["complete"]["no_extra_unreviewed_files"],
                    "expected": True,
                },
                {
                    "name": "partial_source_files_empty",
                    "actual": packages["partial"]["source_files_all_empty"],
                    "expected": True,
                },
                {
                    "name": "complete_source_files_empty",
                    "actual": packages["complete"]["source_files_all_empty"],
                    "expected": True,
                },
                {
                    "name": "partial_human_json_consistent",
                    "actual": packages["partial"]["human_contains_delivery_count"],
                    "expected": True,
                },
                {
                    "name": "complete_human_json_consistent",
                    "actual": packages["complete"]["human_contains_delivery_count"],
                    "expected": True,
                },
                {
                    "name": "partial_bindings_present",
                    "actual": packages["partial"]["bindings_present"],
                    "expected": True,
                },
                {
                    "name": "complete_bindings_present",
                    "actual": packages["complete"]["bindings_present"],
                    "expected": True,
                },
                {
                    "name": "partial_all_file_sha256_match",
                    "actual": packages["partial"]["all_file_sha256_match"],
                    "expected": True,
                },
                {
                    "name": "complete_all_file_sha256_match",
                    "actual": packages["complete"]["all_file_sha256_match"],
                    "expected": True,
                },
                {
                    "name": "partial_file_count",
                    "actual": packages["partial"]["file_count"],
                    "expected": 8,
                },
                {
                    "name": "complete_file_count",
                    "actual": packages["complete"]["file_count"],
                    "expected": 10,
                },
            ],
            related_case_ids=["A17", "A15"],
            limitations=[
                "source_files kept empty; no PSD/layered source file is fabricated.",
                "Only public allowlist fields; no object_key/bucket/private URL.",
            ],
        )

    def test_fact_update_during_export_does_not_publish_stale_delivery(self):
        output = self.import_output()["id"]
        self.approve(output)
        # Controlled storage write-failure subscenario on an independent slot,
        # prepared BEFORE the fact revision so it cannot be affected by it.
        second = self.import_output(1)["id"]
        self.approve(second)
        from visual_platform.services import studio_files
        from visual_platform.storage.s3 import StorageError

        storage = self.client.app.state.storage
        with patch.object(
            storage, "put_immutable", side_effect=StorageError("controlled_m3_write_failure")
        ):
            write_failure = self.deliver([second])
        self.assertEqual(write_failure.status_code, 503, write_failure.text)
        write_view = self.project_view()
        write_statuses = [delivery["status"] for delivery in write_view["deliveries"]]
        self.assertEqual(write_statuses[0], "failed")
        self.assertNotIn("ready", write_statuses)
        self.assertNotIn("completed", write_statuses)

        original = studio_files.archive

        def changed(manifest, files):
            response = self.write(
                "/skus/" + self.sku + "/facts",
                dict(
                    fact_key="appearance",
                    expected_revision=1,
                    label="外观",
                    value="Changed synthetic evidence",
                    status="confirmed",
                    reference_ids=[self.ref],
                ),
            )
            self.assertEqual(response.status_code, 201, response.text)
            return original(manifest, files)

        with patch.object(studio_files, "archive", side_effect=changed):
            race_response = self.deliver([output])
        self.assertEqual(race_response.status_code, 409, race_response.text)
        race_view = self.project_view()
        race_statuses = [delivery["status"] for delivery in race_view["deliveries"]]
        self.assertEqual(race_statuses[0], "failed")
        self.assertNotIn("ready", race_statuses)
        self.assertNotIn("completed", race_statuses)
        # M3 evidence: both real subscenarios merged, no scenario omitted.
        self.m3_record(
            "export-race-and-failure.json",
            observed={
                "subscenarios": [
                    {
                        "name": "fact_revision_during_archive",
                        "http_status_code": race_response.status_code,
                        "error_payload": studio_evidence.public_fields(
                            race_response.json(), "detail"
                        ),
                        "delivery_status": race_statuses[0],
                    },
                    {
                        "name": "controlled_storage_write_failure",
                        "http_status_code": write_failure.status_code,
                        "error_payload": studio_evidence.public_fields(
                            write_failure.json(), "detail"
                        ),
                        "delivery_status": write_statuses[0],
                    },
                ],
                "delivery_statuses_after_both": race_statuses,
                "ready_or_completed_remaining": any(
                    status in ("ready", "completed") for status in race_statuses
                ),
                "note": "Both subscenarios executed on the real isolated native service.",
            },
            assertions=[
                {"name": "race_http_409", "actual": race_response.status_code, "expected": 409},
                {"name": "race_delivery_failed", "actual": race_statuses[0], "expected": "failed"},
                {
                    "name": "write_failure_http_503",
                    "actual": write_failure.status_code,
                    "expected": 503,
                },
                {
                    "name": "write_failure_delivery_failed",
                    "actual": write_statuses[0],
                    "expected": "failed",
                },
                {
                    "name": "no_ready_or_completed_after_race",
                    "actual": any(s in ("ready", "completed") for s in race_statuses),
                    "expected": False,
                },
                {
                    "name": "no_ready_or_completed_after_write_failure",
                    "actual": any(s in ("ready", "completed") for s in write_statuses),
                    "expected": False,
                },
            ],
            related_case_ids=["A16"],
            limitations=[
                "Write failure is a controlled StorageError injected into the "
                "isolated service, not a real outage; no ready/completed record.",
                "expected is the A16 clause; observed comes from real HTTP responses "
                "and the live deliveries view, never from a log line.",
            ],
        )

    def test_offline_fixture_route_attempts_are_observed(self):
        """Real offline_fixture route and route-rejection attempts on the isolated service.

        offline_fixture here is the synthetic sample adapter, NOT a real model
        execution: real_model_execution stays false and source_files stay empty.
        Nothing is inferred from the expected clause; every value below comes
        from an actual response or the live project view.
        """
        offline_plan = self.plan(0, route="offline_fixture")
        self.assertEqual(offline_plan.status_code, 201, offline_plan.text)
        offline_import = self.client.post(
            "/api/v1/studio/projects/"
            + self.project["id"]
            + "/slots/"
            + self.project["slots"][0]["id"]
            + "/outputs",
            json=dict(
                plan_id=offline_plan.json()["id"],
                source_asset_version_id=self.version,
                route="offline_fixture",
                source_note="Synthetic offline fixture route; not AI generated",
            ),
            headers={**self.write_headers(), "idempotency-key": str(uuid4())},
        )
        self.assertEqual(offline_import.status_code, 201, offline_import.text)
        offline = offline_import.json()
        offline_view = self.project_view()
        offline_output = next(o for o in offline_view["outputs"] if o["id"] == offline["id"])
        self.assertEqual(offline_output["route"], "offline_fixture")
        self.assertFalse(offline_output["provenance"]["real_model_execution"])
        self.assertEqual(offline_output["provenance"]["source_files"], [])
        self.assertFalse(offline_output["eligible"])
        offline_formal = self.deliver([offline["id"]])
        self.assertEqual(offline_formal.status_code, 409)

        # A manual_import plan must reject an offline_fixture import attempt.
        manual_plan = self.plan(1)
        self.assertEqual(manual_plan.status_code, 201, manual_plan.text)
        mismatch = self.client.post(
            "/api/v1/studio/projects/"
            + self.project["id"]
            + "/slots/"
            + self.project["slots"][1]["id"]
            + "/outputs",
            json=dict(
                plan_id=manual_plan.json()["id"],
                source_asset_version_id=self.version,
                route="offline_fixture",
                source_note="Route mismatch probe",
            ),
            headers={**self.write_headers(), "idempotency-key": str(uuid4())},
        )
        self.assertEqual(mismatch.status_code, 409, mismatch.text)
        # comfyui is not an allowed ImportOutput route in this closed stage.
        invalid_route = self.client.post(
            "/api/v1/studio/projects/"
            + self.project["id"]
            + "/slots/"
            + self.project["slots"][0]["id"]
            + "/outputs",
            json=dict(
                plan_id=offline_plan.json()["id"],
                source_asset_version_id=self.version,
                route="comfyui",
                source_note="Unsupported route probe",
            ),
            headers={**self.write_headers(), "idempotency-key": str(uuid4())},
        )
        self.assertEqual(invalid_route.status_code, 422, invalid_route.text)

        # A real manual_import candidate for the byte-level hash comparison.
        manual = self.import_output(2)
        manual_view = self.project_view()
        manual_output = next(o for o in manual_view["outputs"] if o["id"] == manual["id"])
        candidates = []
        for route, response, live in (
            ("offline_fixture", offline, offline_output),
            ("manual_import", manual, manual_output),
        ):
            provenance = live["provenance"]
            candidates.append(
                {
                    "route": route,
                    "candidate_sha256": response["sha256"],
                    "source_sha256": provenance.get("source_sha256"),
                    "candidate_sha256_in_provenance": provenance.get("candidate_sha256"),
                    "source_files": provenance.get("source_files", []),
                    "byte_size": live.get("byte_size"),
                    "width": live.get("width"),
                    "height": live.get("height"),
                    "mime": live.get("mime"),
                }
            )
        self.m3_record(
            "offline-attempts.json",
            observed={
                "attempts": [
                    {
                        "route": "offline_fixture",
                        "plan_status_code": offline_plan.status_code,
                        "import_status_code": offline_import.status_code,
                        "live_route": offline_output["route"],
                        "real_model_execution": offline_output["provenance"][
                            "real_model_execution"
                        ],
                        "source_files": offline_output["provenance"]["source_files"],
                        "eligible": offline_output["eligible"],
                        "formal_delivery_status_code": offline_formal.status_code,
                    },
                    {
                        "route_mismatch": "manual_import plan / offline_fixture import",
                        "status_code": mismatch.status_code,
                        "detail_payload": studio_evidence.public_fields(mismatch.json(), "detail"),
                    },
                    {
                        "unsupported_route": "comfyui",
                        "status_code": invalid_route.status_code,
                        "detail_payload": studio_evidence.public_fields(
                            invalid_route.json(), "detail"
                        ),
                    },
                ],
                "note": "offline_fixture is a synthetic sample adapter, NOT real "
                "ComfyUI/model execution and NOT a real product quality sign-off.",
            },
            assertions=[
                {
                    "name": "offline_plan_frozen",
                    "actual": offline_plan.status_code,
                    "expected": 201,
                },
                {
                    "name": "offline_import_accepted",
                    "actual": offline_import.status_code,
                    "expected": 201,
                },
                {
                    "name": "offline_live_route",
                    "actual": offline_output["route"],
                    "expected": "offline_fixture",
                },
                {
                    "name": "offline_not_real_model",
                    "actual": offline_output["provenance"]["real_model_execution"],
                    "expected": False,
                },
                {
                    "name": "offline_source_files_empty",
                    "actual": offline_output["provenance"]["source_files"],
                    "expected": [],
                },
                {
                    "name": "offline_pending_review",
                    "actual": bool(offline_output["eligible"]),
                    "expected": False,
                },
                {
                    "name": "offline_formal_blocked",
                    "actual": offline_formal.status_code,
                    "expected": 409,
                },
                {
                    "name": "route_mismatch_rejected",
                    "actual": mismatch.status_code,
                    "expected": 409,
                },
                {
                    "name": "unsupported_route_rejected",
                    "actual": invalid_route.status_code,
                    "expected": 422,
                },
            ],
            related_case_ids=["A12"],
            limitations=[
                "No real V3 product material, no model call, no paid call.",
                "offline_fixture observations are NOT relabelled manual_import records.",
            ],
        )
        self.m3_record(
            "candidate-file-hashes.json",
            observed={
                "candidates": candidates,
                "count": len(candidates),
                "note": "Real candidate bytes hashes from import responses and live "
                "provenance; not apps/web/dist build hashes.",
            },
            assertions=[
                {"name": "candidate_count", "actual": len(candidates), "expected": 2},
                {
                    "name": "offline_candidate_matches_import",
                    "actual": offline_output["provenance"].get("candidate_sha256"),
                    "expected": offline["sha256"],
                },
                {
                    "name": "manual_candidate_matches_import",
                    "actual": manual_output["provenance"].get("candidate_sha256"),
                    "expected": manual["sha256"],
                },
                {
                    "name": "offline_source_files_empty",
                    "actual": offline_output["provenance"].get("source_files", []),
                    "expected": [],
                },
                {
                    "name": "manual_source_files_empty",
                    "actual": manual_output["provenance"].get("source_files", []),
                    "expected": [],
                },
            ],
            related_case_ids=["A12", "A17"],
            limitations=[
                "Empty source_files are kept empty; no PSD/layered source is fabricated.",
                "Synthetic fixture bytes only, no real product assets.",
            ],
        )

    def test_import_replay_returns_same_output(self):
        plan = self.plan().json()
        key = str(uuid4())
        first = self.import_output(plan=plan, key=key)
        replay = self.import_output(plan=plan, key=key)
        self.assertEqual(first["id"], replay["id"])
        self.assertTrue(replay["idempotent_replay"])
