"""Native read-side coverage; seeded intents never contact a ComfyUI host."""

from datetime import datetime, timezone
from uuid import uuid4

import psycopg
from test_assets import AssetFixture

from visual_platform.core.identity import hash_password


class ExecutionFixture(AssetFixture):
    def write(self, path, body):
        response = self.client.post(
            "/api/v1/studio" + path, json=body, headers=self.write_headers()
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def setUp(self):
        super().setUp()
        uploaded = self.upload(self.png())
        completed = self.complete(uploaded)
        self.assertEqual(completed.status_code, 200, completed.text)
        self.version = completed.json()["version_id"]
        self.sku = self.write(
            "/skus", {"product_id": self.product, "code": "HISTORY", "name": "Synthetic history"}
        )["id"]
        self.reference = self.write(
            "/skus/" + self.sku + "/references",
            {
                "asset_version_id": self.version,
                "role": "product",
                "physical_face": "FRONT",
                "confirmed": True,
            },
        )["id"]
        self.fact = self.write(
            "/skus/" + self.sku + "/facts",
            {
                "fact_key": "appearance",
                "label": "Synthetic appearance",
                "value": "Synthetic block",
                "status": "confirmed",
                "reference_ids": [self.reference],
            },
        )["id"]
        self.project = self.new_project()

    def new_project(self):
        return self.write(
            "/projects",
            {
                "sku_id": self.sku,
                "title": "Synthetic execution history",
                "platform": "amazon",
                "marketplace": "US",
                "language": "en",
                "category": "generic",
                "image_use": "GALLERY",
                "slot_count": 5,
                "output": {"width": 256, "height": 256, "format": "png"},
            },
        )

    def seed_intent(self, project, *, status="queued", slot_index=0):
        slot = project["slots"][slot_index]["id"]
        plan = self.write(
            "/projects/" + project["id"] + "/slots/" + slot + "/plans",
            {
                "expected_revision": project["revision"],
                "goal": "History fixture",
                "copy": "Synthetic",
                "fact_version_ids": [self.fact],
                "reference_ids": [self.reference],
                "allowed_faces": ["FRONT"],
                "route": "comfyui",
            },
        )
        project["revision"] = self.client.get("/api/v1/studio/projects/" + project["id"]).json()[
            "revision"
        ]
        identity = uuid4()
        with psycopg.connect(self.owner) as connection:
            connection.execute(
                """INSERT INTO app.studio_execution_intents
                (id,user_id,product_id,project_id,slot_id,plan_id,source_asset_version_id,
                 target_url,prompt_id,profile_id,profile_sha256,execution_kind,
                 request_hash,idempotency_key,status,result,created_at,next_poll_at)
                VALUES(%s,%s,%s,%s,%s,%s,%s,'http://127.0.0.1:9',%s,'history-fixture',%s,
                 'connection_test',%s,%s,%s,%s::jsonb,%s,now()+interval '1 day')""",
                (
                    identity,
                    self.user,
                    self.product,
                    project["id"],
                    slot,
                    plan["id"],
                    self.version,
                    uuid4(),
                    "b" * 64,
                    "a" * 64,
                    "history:" + str(identity),
                    status,
                    '{"private_receipt":"HISTORY_PRIVATE_SENTINEL"}',
                    datetime(2026, 12, 2, tzinfo=timezone.utc),
                ),
            )
        return str(identity)

    def history(self, project=None, **params):
        return self.client.get(
            "/api/v1/studio/projects/" + (project or self.project)["id"] + "/executions",
            params=params,
        )


class ExecutionHistoryTests(ExecutionFixture):
    def test_keyset_pages_are_complete_and_exclude_private_fields(self):
        ids = [
            self.seed_intent(self.project, status=status, slot_index=index)
            for index, status in enumerate(("queued", "failed", "preparing"))
        ]
        first = self.history(limit=2)
        self.assertEqual(first.status_code, 200, first.text)
        first_page = first.json()
        second = self.history(limit=2, before=first_page["next_cursor"])
        self.assertEqual(second.status_code, 200, second.text)
        second_page = second.json()
        items = first_page["items"] + second_page["items"]
        self.assertEqual([item["id"] for item in items], sorted(ids, reverse=True))
        self.assertIsNone(second_page["next_cursor"])
        self.assertEqual(len({item["id"] for item in items}), 3)
        expected_fields = {
            "id",
            "project_id",
            "slot_id",
            "plan_id",
            "source_asset_version_id",
            "profile_id",
            "execution_kind",
            "status",
            "cancel_requested",
            "created_at",
            "updated_at",
            "can_cancel",
            "previous_intent_id",
        }
        for item in items:
            self.assertEqual(set(item), expected_fields)
            self.assertEqual(item["project_id"], self.project["id"])
            self.assertEqual(item["can_cancel"], item["status"] in ("queued", "preparing"))
        self.assertNotIn("HISTORY_PRIVATE_SENTINEL", first.text + second.text)
        self.assertNotIn("target_url", first.text + second.text)

    def test_cursor_cannot_cross_project_and_limits_are_validated(self):
        foreign = self.new_project()
        foreign_id = self.seed_intent(foreign)
        self.assertEqual(self.history(before=foreign_id).status_code, 404)
        self.assertEqual(self.history(before=str(uuid4())).status_code, 404)
        self.assertEqual(self.history(limit=0).status_code, 422)
        self.assertEqual(self.history(limit=101).status_code, 422)
        self.assertEqual(self.history(before="invalid").status_code, 422)
        self.assertEqual(self.history().json()["items"], [])

    def test_authentication_and_cross_user_project_are_hidden(self):
        self.seed_intent(self.project)
        self.client.cookies.clear()
        self.assertEqual(self.history().status_code, 401)
        other = uuid4()
        password = "isolated history fixture password"
        with psycopg.connect(self.owner) as connection:
            connection.execute(
                "INSERT INTO app.users(id,email_normalized,display_name,status) VALUES(%s,%s,'history tester','active')",
                (other, str(other) + "@test.invalid"),
            )
            connection.execute(
                "INSERT INTO auth.credentials(user_id,password_hash) VALUES(%s,%s)",
                (other, hash_password(password)),
            )
        login = self.client.post(
            "/api/v1/auth/login",
            json={"email": str(other) + "@test.invalid", "password": password},
            headers={"origin": self.settings.origin},
        )
        self.assertEqual(login.status_code, 200, login.text)
        self.assertEqual(self.history().status_code, 404)
