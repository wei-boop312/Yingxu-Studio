import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_comfy_target_policy import URL, profile_doc

from visual_platform.services.studio_local_config import configure


class StudioLocalConfigTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.runtime = self.root / ".local/runtime.json"
        self.runtime.parent.mkdir()
        self.original = b'{"PROVIDER_PROFILE":"offline","S3_SECRET_KEY":"synthetic-private"}'
        self.runtime.write_bytes(self.original)
        self.profile = json.dumps(profile_doc())

    def apply(self, **changes):
        return configure(self.runtime, self.profile, URL, root=self.root, **changes)

    def test_default_is_disabled_preserves_unrelated_fields_and_exact_backup(self):
        result = self.apply()
        values = json.loads(self.runtime.read_text())
        self.assertEqual(values["STUDIO_COMFY_EXECUTION_CONFIRMED"], "0")
        self.assertEqual(values["S3_SECRET_KEY"], "synthetic-private")
        self.assertEqual(Path(result["private_backup"]).read_bytes(), self.original)
        self.assertFalse(result["generation_submitted"])
        self.assertFalse(result["probe_performed"])
        self.assertNotIn("synthetic-private", json.dumps(result))
        self.assertFalse((self.runtime.parent / ".studio-comfy-config.lock").exists())

    def test_explicit_enable_binds_new_profile_without_starting_any_process(self):
        result = self.apply(enable=True)
        self.assertTrue(result["execution_enabled"])
        self.assertEqual(
            json.loads(self.runtime.read_text())["STUDIO_COMFY_EXECUTION_CONFIRMED"], "1"
        )
        self.assertTrue(result["restart_required"])

    def test_unverified_profile_cannot_enable_and_failed_configuration_preserves_runtime(self):
        document = profile_doc(version_policy="unverified", accepted_versions=[])
        self.profile = json.dumps(document)
        with self.assertRaisesRegex(ValueError, "bind_verified"):
            self.apply(enable=True)
        self.assertEqual(self.runtime.read_bytes(), self.original)
        self.assertEqual(len(list(self.runtime.parent.glob("runtime.before-*"))), 0)
        self.assertFalse(self.apply()["execution_enabled"])

    def test_existing_lock_invalid_profile_and_external_runtime_are_refused(self):
        lock = self.runtime.parent / ".studio-comfy-config.lock"
        lock.write_text("other operator")
        with self.assertRaises(FileExistsError):
            self.apply()
        self.assertEqual(lock.read_text(), "other operator")
        lock.unlink()
        with self.assertRaises(ValueError):
            configure(self.root / "runtime.json", self.profile, URL, root=self.root)
        self.profile = '{"unknown":"synthetic-private"}'
        with self.assertRaises(ValueError):
            self.apply()
        self.assertEqual(self.runtime.read_bytes(), self.original)

    def test_failed_atomic_replace_retains_original_and_backup_and_releases_lock(self):
        with patch("visual_platform.services.studio_local_config.os.replace", side_effect=OSError):
            with self.assertRaises(OSError):
                self.apply()
        self.assertEqual(self.runtime.read_bytes(), self.original)
        backups = list(self.runtime.parent.glob("runtime.before-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), self.original)
        self.assertFalse((self.runtime.parent / ".studio-comfy-config.lock").exists())
        self.assertFalse(list(self.runtime.parent.glob(".runtime-*.tmp")))

    def test_paid_profile_is_not_silently_reconfigured(self):
        self.runtime.write_text('{"PROVIDER_PROFILE":"live"}')
        with self.assertRaisesRegex(ValueError, "offline_project_runtime_required"):
            self.apply()
        self.assertEqual(json.loads(self.runtime.read_text()), {"PROVIDER_PROFILE": "live"})
