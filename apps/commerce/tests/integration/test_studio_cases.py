"""Native synthetic case reuse/feedback; no real marketing or model proof."""

import json
from uuid import uuid4

import psycopg
from test_assets import AssetFixture

from visual_platform.core.identity import hash_password


class StudioCaseTests(AssetFixture):
    def write(self, path, body, *, key=None):
        response = self.client.post(
            "/api/v1/studio" + path,
            json=body,
            headers={**self.write_headers(), "idempotency-key": key or str(uuid4())},
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def view(self, project=None):
        return self.client.get("/api/v1/studio/projects/" + (project or self.project)["id"]).json()

    def setUp(self):
        super().setUp()
        uploaded = self.upload(self.png())
        self.version = self.complete(uploaded).json()["version_id"]
        self.sku = self.write(
            "/skus", {"product_id": self.product, "code": "CASE-A", "name": "Synthetic case A"}
        )
        reference = self.write(
            "/skus/" + self.sku["id"] + "/references",
            {
                "asset_version_id": self.version,
                "role": "product",
                "physical_face": "FRONT",
                "confirmed": True,
            },
        )
        fact = self.write(
            "/skus/" + self.sku["id"] + "/facts",
            {
                "fact_key": "appearance",
                "label": "Synthetic",
                "value": "Synthetic block",
                "status": "confirmed",
                "reference_ids": [reference["id"]],
            },
        )
        self.project = self.write(
            "/projects",
            {
                "sku_id": self.sku["id"],
                "template": "custom",
                "slot_count": 1,
                "title": "Synthetic case source",
                "platform": "amazon",
                "marketplace": "US",
                "language": "en",
                "category": "generic",
                "image_use": "GALLERY",
                "output": {"width": 256, "height": 256, "format": "png"},
            },
        )
        slot = self.project["slots"][0]["id"]
        plan = self.write(
            "/projects/" + self.project["id"] + "/slots/" + slot + "/plans",
            {
                "expected_revision": self.view()["revision"],
                "goal": "Synthetic case",
                "copy": "Synthetic",
                "fact_version_ids": [fact["id"]],
                "reference_ids": [reference["id"]],
                "allowed_faces": ["FRONT"],
                "route": "manual_import",
            },
        )
        self.output = self.write(
            "/projects/" + self.project["id"] + "/slots/" + slot + "/outputs",
            {
                "plan_id": plan["id"],
                "source_asset_version_id": self.version,
                "route": "manual_import",
                "source_note": "Synthetic case fixture manually imported; no model execution",
            },
        )
        self.write(
            "/outputs/" + self.output["id"] + "/reviews",
            {
                "expected_revision": self.view()["revision"],
                "decision": "passed",
                "critical": False,
                "checks": {
                    key: "passed"
                    for key in (
                        "identity",
                        "structure",
                        "accessories",
                        "copy",
                        "scene",
                        "technical",
                    )
                },
                "notes": "Compared synthetic fixture only",
            },
        )
        delivered = self.write(
            "/projects/" + self.project["id"] + "/deliveries",
            {
                "expected_revision": self.view()["revision"],
                "mode": "formal",
                "output_ids": [self.output["id"]],
            },
        )
        self.case_payload = {
            "delivery_id": delivered["id"],
            "title": "Searchable synthetic case",
            "lessons": "Preserve unknowns and rebind evidence",
        }
        self.case_key = str(uuid4())
        self.case = self.write(
            "/projects/" + self.project["id"] + "/cases",
            self.case_payload,
            key=self.case_key,
        )

    def test_search_and_reuse_require_target_evidence_without_inherited_output_or_review(self):
        found = self.client.get("/api/v1/studio/cases", params={"q": "Searchable"})
        self.assertEqual(found.status_code, 200, found.text)
        self.assertIn(self.case["id"], [item["id"] for item in found.json()["items"]])
        self.assertIsNone(self.case["marketing_data"])
        self.assertEqual(
            self.case["production_history"][0]["notes"], "Compared synthetic fixture only"
        )
        saved_again = self.write(
            "/projects/" + self.project["id"] + "/cases", self.case_payload, key=self.case_key
        )
        self.assertEqual(saved_again["id"], self.case["id"])
        self.assertTrue(saved_again["idempotent_replay"])
        new_product = self.client.post(
            "/api/v1/products",
            json={"name": "Synthetic B", "category": "generic"},
            headers=self.write_headers(),
        ).json()["id"]
        target = self.write(
            "/skus", {"product_id": new_product, "code": "CASE-B", "name": "Synthetic B"}
        )
        endpoint = "/cases/" + self.case["id"] + "/reuse"
        body = {"sku_id": target["id"], "title": "Rebound synthetic project"}
        key = str(uuid4())
        created = self.write(endpoint, body, key=key)
        replay = self.write(endpoint, body, key=key)
        self.assertEqual(created["id"], replay["id"])
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(created["product_id"], new_product)
        self.assertEqual(created["source_case_id"], self.case["id"])
        for field in ("facts", "references", "outputs", "deliveries"):
            self.assertEqual(created[field], [])
        self.assertEqual(len(created["slots"]), 1)
        self.assertNotEqual(created["slots"][0]["id"], self.project["slots"][0]["id"])
        self.assertIsNone(created["slots"][0]["plan"])
        self.assertIsNone(created["slots"][0]["current_output_id"])
        self.assertEqual(created["slots"][0]["readiness"]["status"], "missing")
        conflict = self.client.post(
            "/api/v1/studio" + endpoint,
            json={**body, "title": "Different request"},
            headers={**self.write_headers(), "idempotency-key": key},
        )
        self.assertEqual(conflict.status_code, 409, conflict.text)

    def test_feedback_is_manual_source_dated_idempotent_and_never_invented(self):
        endpoint = "/cases/" + self.case["id"] + "/feedback"
        before = self.client.get("/api/v1/studio/cases/" + self.case["id"]).json()
        self.assertEqual(before["feedback"], [])
        body = {
            "id": str(uuid4()),
            "source": "Synthetic manually reported CSV",
            "period_start": "2026-11-01",
            "period_end": "2026-11-30",
            "counts": {"impressions": 1000, "clicks": 20, "orders": None},
        }
        self.write(endpoint, body)
        replay = self.write(endpoint, body)
        self.assertTrue(replay["idempotent_replay"])
        after = self.client.get("/api/v1/studio/cases/" + self.case["id"]).json()
        self.assertEqual(len(after["feedback"]), 1)
        observation = after["feedback"][0]
        self.assertEqual(observation["counts"], body["counts"])
        self.assertEqual(observation["verification"], "manual_report_unverified")
        self.assertEqual(observation["source"], body["source"])
        self.assertIsNone(after["snapshot"]["marketing_data"])
        self.assertNotIn("winner", observation)
        with self.assertRaises(psycopg.errors.ObjectNotInPrerequisiteState):
            with psycopg.connect(self.owner) as connection:
                connection.execute(
                    "UPDATE app.studio_case_feedback SET source='rewritten' WHERE id=%s",
                    (body["id"],),
                )
        for update in ({"counts": {}}, {"period_end": "2026-10-01"}, {"source": " "}):
            invalid = self.client.post(
                "/api/v1/studio" + endpoint, json={**body, **update}, headers=self.write_headers()
            )
            self.assertEqual(invalid.status_code, 422, invalid.text)
        changed = self.client.post(
            "/api/v1/studio" + endpoint,
            json={**body, "source": "Changed source"},
            headers=self.write_headers(),
        )
        self.assertEqual(changed.status_code, 409, changed.text)

    def test_legacy_case_reconstructs_structure_from_formal_manifest_and_plan(self):
        identity = uuid4()
        manifest = {
            key: value
            for key, value in self.case["delivery"].items()
            if key not in ("platform", "image_use")
        }
        snapshot = {
            "delivery": manifest,
            "marketing_data": None,
            "reuse_policy": "Rebind evidence and review",
        }
        with psycopg.connect(self.owner) as connection:
            connection.execute(
                "INSERT INTO app.studio_cases(id,user_id,project_id,delivery_id,title,lessons,snapshot) "
                "VALUES(%s,%s,%s,%s,'Legacy synthetic case','Legacy notes',%s::jsonb)",
                (
                    identity,
                    self.user,
                    self.project["id"],
                    self.case_payload["delivery_id"],
                    json.dumps(snapshot),
                ),
            )
        restored = self.client.get("/api/v1/studio/cases/" + str(identity))
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(restored.json()["reusable_structure"], self.case["reusable_structure"])

    def test_cases_and_feedback_cannot_cross_users(self):
        other, password = uuid4(), "synthetic case isolation password"
        with psycopg.connect(self.owner) as connection:
            connection.execute(
                "INSERT INTO app.users(id,email_normalized,display_name,status) VALUES(%s,%s,'case tester','active')",
                (other, str(other) + "@test.invalid"),
            )
            connection.execute(
                "INSERT INTO auth.credentials(user_id,password_hash) VALUES(%s,%s)",
                (other, hash_password(password)),
            )
        self.client.cookies.clear()
        login = self.client.post(
            "/api/v1/auth/login",
            json={"email": str(other) + "@test.invalid", "password": password},
            headers={"origin": self.settings.origin},
        )
        self.assertEqual(login.status_code, 200, login.text)
        endpoint = "/api/v1/studio/cases/" + self.case["id"]
        self.assertEqual(self.client.get(endpoint).status_code, 404)
        self.assertEqual(self.client.get("/api/v1/studio/cases").json()["items"], [])
        reuse = self.client.post(
            endpoint + "/reuse",
            json={"sku_id": self.sku["id"], "title": "Foreign"},
            headers={**self.write_headers(), "idempotency-key": str(uuid4())},
        )
        self.assertEqual(reuse.status_code, 404, reuse.text)
        feedback = self.client.post(
            endpoint + "/feedback",
            json={
                "id": str(uuid4()),
                "source": "Synthetic foreign attempt",
                "period_start": "2026-11-01",
                "period_end": "2026-11-30",
                "counts": {"clicks": 1},
            },
            headers=self.write_headers(),
        )
        self.assertEqual(feedback.status_code, 404, feedback.text)
