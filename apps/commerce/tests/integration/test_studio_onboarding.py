from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

import psycopg
from test_assets import AssetFixture


class StudioOnboardingTests(AssetFixture):
    def start(self, key, **changes):
        return self.client.post(
            "/api/v1/studio/project-starts",
            json={"name": "Guided synthetic product", **changes},
            headers={**self.write_headers(), "Idempotency-Key": key},
        )

    def test_single_action_creates_scoped_empty_project_and_replays_without_duplicates(self):
        key = str(uuid4())
        first = self.start(key)
        self.assertEqual(first.status_code, 201, first.text)
        project = first.json()
        self.assertEqual(len(project["slots"]), 10)
        self.assertEqual(
            (project["platform"], project["marketplace"], project["language"]),
            ("amazon", "US", "en"),
        )
        self.assertEqual(project["facts"], [])
        self.assertEqual(project["references"], [])
        self.assertEqual(project["outputs"], [])
        self.assertFalse(project["idempotent_replay"])
        replay = self.start(key)
        self.assertEqual(replay.status_code, 201, replay.text)
        self.assertEqual(replay.json()["id"], project["id"])
        self.assertTrue(replay.json()["idempotent_replay"])
        self.assertEqual(self.start(key, target="ozon_ru").status_code, 409)
        listed = self.client.get("/api/v1/studio/projects").json()["items"]
        self.assertEqual(sum(p["id"] == project["id"] for p in listed), 1)
        history = self.client.get("/api/v1/studio/projects/" + project["id"] + "/executions").json()
        self.assertEqual(history["items"], [])

    def test_concurrent_same_key_produces_one_project(self):
        key = str(uuid4())
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: self.start(key, template="detail6"), range(2)))
        self.assertEqual([r.status_code for r in results], [201, 201])
        self.assertEqual(results[0].json()["id"], results[1].json()["id"])
        self.assertEqual(sorted(r.json()["idempotent_replay"] for r in results), [False, True])
        self.assertEqual(len(results[0].json()["slots"]), 6)

    def test_mid_transaction_failure_does_not_leave_partial_product_or_sku(self):
        key, name = str(uuid4()), "Rollback synthetic " + uuid4().hex
        with patch(
            "visual_platform.services.studio.create_project_rows",
            side_effect=RuntimeError("injected onboarding failure"),
        ):
            with self.assertRaisesRegex(RuntimeError, "injected onboarding failure"):
                self.start(key, name=name)
        products = self.client.get("/api/v1/products").json()["items"]
        skus = self.client.get("/api/v1/studio/skus").json()["items"]
        self.assertFalse(any(p["name"] == name for p in products))
        self.assertFalse(any(s["name"] == name for s in skus))
        recovered = self.start(key, name=name)
        self.assertEqual(recovered.status_code, 201, recovered.text)
        self.assertFalse(recovered.json()["idempotent_replay"])

    def test_invalid_inputs_and_other_tenant_read_cannot_bypass_guided_contract(self):
        self.assertEqual(self.start(str(uuid4()), name="  ").status_code, 422)
        self.assertEqual(self.start(str(uuid4()), target="unverified_site").status_code, 422)
        project = self.start(str(uuid4())).json()
        with psycopg.connect(self.settings.api_database_url) as connection:
            connection.execute("SELECT set_config('app.user_id',%s,true)", (str(uuid4()),))
            rows = connection.execute(
                "SELECT project_id FROM app.studio_project_starts WHERE project_id=%s",
                (project["id"],),
            ).fetchall()
            self.assertEqual(rows, [])
