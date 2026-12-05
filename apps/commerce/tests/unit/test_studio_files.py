import copy
import hashlib
import json
import unittest
from io import BytesIO
from zipfile import ZipFile

from PIL import Image, ImageCms

from visual_platform.services.studio_files import archive, candidate, readable_manifest


class CandidateFiles(unittest.TestCase):
    def test_transparent_background_is_composited_on_white(self):
        image = Image.new("RGBA", (80, 80), (200, 0, 0, 0))
        stream = BytesIO()
        image.save(stream, "PNG")
        raw = stream.getvalue()
        data, _ = candidate(
            raw,
            hashlib.sha256(raw).hexdigest(),
            {
                "width": 80,
                "height": 80,
                "format": "png",
                "max_bytes": 10000,
            },
        )
        with Image.open(BytesIO(data)) as result:
            self.assertEqual(result.getpixel((40, 40)), (255, 255, 255))

    def test_embedded_lab_profile_is_converted_to_srgb(self):
        lab = ImageCms.ImageCmsProfile(ImageCms.createProfile("LAB"))
        image = Image.new("LAB", (80, 80), (180, 128, 128))
        stream = BytesIO()
        image.save(stream, "TIFF", icc_profile=lab.tobytes())
        raw = stream.getvalue()
        data, _ = candidate(
            raw,
            hashlib.sha256(raw).hexdigest(),
            {
                "width": 80,
                "height": 80,
                "format": "png",
                "max_bytes": 10000,
            },
        )
        expected = ImageCms.profileToProfile(
            image, lab, ImageCms.createProfile("sRGB"), outputMode="RGB"
        )
        with Image.open(BytesIO(data)) as result:
            self.assertEqual(result.getpixel((40, 40)), expected.getpixel((40, 40)))

    def test_delivered_candidate_is_bounded_srgb_and_deterministic(self):
        image = Image.new("RGB", (300, 100), "red")
        stream = BytesIO()
        image.save(stream, "PNG")
        raw = stream.getvalue()
        sha = hashlib.sha256(raw).hexdigest()
        spec = {"width": 1600, "height": 1600, "format": "jpeg", "max_bytes": 3_000_000}
        first, mime = candidate(raw, sha, spec)
        self.assertEqual(first, candidate(raw, sha, spec)[0])
        self.assertEqual(mime, "image/jpeg")
        self.assertLess(len(first), 3_000_000)
        with Image.open(BytesIO(first)) as result:
            self.assertEqual(result.size, (1600, 1600))
            self.assertIn(
                "sRGB", ImageCms.getProfileDescription(BytesIO(result.info["icc_profile"]))
            )
            self.assertGreater(result.getpixel((800, 800))[0], 240)
            self.assertEqual(result.getpixel((0, 0)), (255, 255, 255))
        self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)

    def test_unexpected_input_bytes_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "source_hash_mismatch"):
            candidate(
                b"changed",
                "a" * 64,
                {"width": 100, "height": 100, "format": "png", "max_bytes": 10000},
            )


class ReadableManifest(unittest.TestCase):
    """Plan:103 13-field contract for the human and machine delivery copies.

    The expected values come from an independently built manifest, never from
    the implementation's own output, so a dropped or wrong field is detected.
    """

    def setUp(self):
        self.record = {
            "output_id": "out-0001",
            "slot_id": "slot-0001",
            "slot_number": 1,
            "filename": "SYN-A_amazon_DE_de_01_vout-0001.jpg",
            "sha256": "1" * 64,
            "asset_version_id": "asset-0001",
            "review_id": "review-0001",
            "plan_id": "plan-0001",
            "plan_revision": 7,
            "plan_sha256": "2" * 64,
            "width": 1600,
            "height": 1600,
            "mime": "image/jpeg",
            "byte_size": 54321,
            "source_files": [],
            "route": "manual_import",
            "real_model_execution": False,
        }
        self.manifest = {
            "schema_version": 1,
            "created_at": "2026-12-01T09:30:00+00:00",
            "delivery_id": "delivery-0001",
            "project_id": "project-0001",
            "sku_id": "sku-0001",
            "sku_code": "SYN-A",
            "marketplace": "DE",
            "language": "de",
            "image_use": "GALLERY",
            "platform": "amazon",
            "project_revision": 4,
            "mode": "formal",
            "scope": "complete",
            "delivered_count": 1,
            "total_slots": 1,
            "files": [dict(self.record)],
            "pending_slots": [],
            "platform_rule_status": "unverified_manual_review_required",
        }

    def test_human_copy_carries_every_contract_field(self):
        human = readable_manifest(self.manifest)
        for expected in (
            # project / SKU / market-language-use / plan version / scope / time
            "project-0001",
            "SYN-A",
            "sku-0001",
            "DE",
            "de",
            "GALLERY",
            "amazon",
            "4",
            "formal",
            "complete",
            "1/1",
            "2026-12-01T09:30:00+00:00",
            # delivered slot / filename / hash / spec / output / review version
            "01",
            "SYN-A_amazon_DE_de_01_vout-0001.jpg",
            "1" * 64,
            "1600x1600",
            "image/jpeg",
            "54321",
            "out-0001",
            "asset-0001",
            "plan-0001",
            "revision=7",
            "2" * 64,
            "review-0001",
            # real source files, pending reasons and route
            "无（未生成真实源文件，未伪造）",
            "manual_import",
            "无（本包为完整范围，无待补图号）",
        ):
            self.assertIn(expected, human)
        # R2-03: bind the exact label+value lines instead of relying on loose
        # "4"/"01" substrings that other numbers in the copy could satisfy.
        self.assertIn("项目版本：4", human)
        self.assertIn("图号 01（slot_id=slot-0001）", human)
        self.assertIn("交付编号：delivery-0001", human)

    def test_per_image_use_overrides_project_default_and_legacy_falls_back(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["files"][0]["image_use"] = "MAIN"
        self.assertIn("本图用途：MAIN", readable_manifest(manifest))
        self.assertIn("本图用途：GALLERY", readable_manifest(self.manifest))

    def test_pending_slots_keep_slot_number_and_reason(self):
        manifest = dict(self.manifest)
        manifest["scope"] = "partial"
        manifest["delivered_count"] = 1
        manifest["total_slots"] = 2
        manifest["pending_slots"] = [
            {"slot_id": "slot-0002", "slot_number": 2, "reason": "待资料：fact:package_list"}
        ]
        human = readable_manifest(manifest)
        self.assertIn("待补图号及原因（1 项）", human)
        self.assertIn("slot-0002", human)
        self.assertIn("待资料：fact:package_list", human)
        self.assertNotIn("无（本包为完整范围，无待补图号）", human)

    def test_draft_review_and_real_source_files_are_reported_honestly(self):
        manifest = dict(self.manifest)
        manifest["mode"] = "draft"
        manifest["files"] = [dict(self.record, review_id=None, source_files=["原始参考.png"])]
        human = readable_manifest(manifest)
        self.assertIn("草稿交付未绑定审核", human)
        self.assertIn("原始参考.png", human)
        self.assertNotIn("无（未生成真实源文件，未伪造）", human)

    def test_no_sensitive_storage_or_credential_fields_are_emitted(self):
        human = readable_manifest(self.manifest)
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

        # R2-02: the clean fixture above contains no private fields at all, so
        # those absence assertions cannot fail even if readable_manifest()
        # started serialising the whole dict instead of projecting a whitelist.
        # Deep-copy the fixture, inject fake private fields with unique
        # non-secret sentinels at both the top level and inside every file
        # record, then assert BOTH the key names and every sentinel value stay
        # out of the human copy while legitimate business fields still appear.
        # This lets the test actually detect accidental serialisation of
        # private fields. No real credentials; no business filter is changed.
        private_keys = (
            "object_key",
            "bucket",
            "storage_version_id",
            "request_hash",
            "idempotency_key",
            "password",
            "secret",
            "token",
        )
        injected = copy.deepcopy(self.manifest)
        sentinels = []
        for key in private_keys:
            top_value = f"SENTINEL-TOP-{key}-7f3a"
            injected[key] = top_value
            sentinels.append(top_value)
        for record in injected["files"]:
            for key in private_keys:
                file_value = f"SENTINEL-FILE-{record['slot_number']:02d}-{key}-9c2e"
                record[key] = file_value
                sentinels.append(file_value)
        injected_human = readable_manifest(injected)
        for secret in private_keys:
            self.assertNotIn(secret, injected_human)
        for sentinel in sentinels:
            self.assertNotIn(sentinel, injected_human)
        for expected in (
            "project-0001",
            "SYN-A",
            "SYN-A_amazon_DE_de_01_vout-0001.jpg",
            "1" * 64,
            "out-0001",
            "review-0001",
        ):
            self.assertIn(expected, injected_human)

    def test_archive_writes_exactly_declared_files_plus_two_manifests(self):
        package = archive(self.manifest, [(self.record["filename"], b"synthetic-jpeg-bytes")])
        with ZipFile(BytesIO(package)) as zipped:
            self.assertEqual(
                set(zipped.namelist()),
                {self.record["filename"], "manifest.json", "交付清单.txt"},
            )
            self.assertEqual(json.loads(zipped.read("manifest.json")), self.manifest)
            human = zipped.read("交付清单.txt").decode("utf-8")
        self.assertIn("SYN-A", human)
        self.assertIn("1" * 64, human)
        self.assertNotIn("object_key", human)
