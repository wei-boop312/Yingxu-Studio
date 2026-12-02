import copy
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from visual_platform.services.backup import load_backup, restore_database, sha
from visual_platform.services.config_backup import (
    REQUIRED,
    capture_configuration,
    public_settings,
    restore_configuration,
    validate_configuration,
)


class ConfigurationBackupTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.source = self.root / "repo"
        self.source.mkdir()
        self.archive = self.root / "archive"
        self.archive.mkdir()
        for name in REQUIRED:
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(("committed " + name + "\n").encode())
        (self.source / ".local").mkdir()
        (self.source / ".local/runtime.json").write_text("private-untracked-secret")
        self.git("init", "-q")
        self.git("config", "--local", "core.autocrlf", "false")
        self.git("add", "--", *REQUIRED)
        self.git(
            "-c",
            "user.name=Backup fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qm",
            "configuration fixture",
        )
        self.values = {
            "APP_ORIGIN": "http://127.0.0.1:5173",
            "COOKIE_SECURE": "0",
            "PROVIDER_PROFILE": "offline",
            "S3_REGION": "us-east-1",
            "QUEUE_PREFIX": "visual-test",
            "API_DATABASE_URL": "postgresql://private-secret",
            "S3_SECRET_KEY": "private-secret",
            "JWT_PRIVATE_KEY_FILE": "private-secret",
        }

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.source), *args],
            capture_output=True,
            check=True,
            env=dict(os.environ),
        ).stdout

    def capture(self):
        return capture_configuration(self.source, self.archive, self.values)

    def test_snapshot_restores_exact_committed_files_and_excludes_credentials(self):
        snapshot = self.capture()
        self.assertEqual(
            snapshot["application_commit"], self.git("rev-parse", "HEAD").decode().strip()
        )
        self.assertFalse(snapshot["runtime_image_verified"])
        self.assertEqual(
            set(snapshot["runtime_settings"]),
            {"APP_ORIGIN", "COOKIE_SECURE", "PROVIDER_PROFILE", "S3_REGION", "QUEUE_PREFIX"},
        )
        restored = self.root / "restored"
        result = restore_configuration(self.archive, snapshot, restored)
        self.assertEqual(result["files_verified"], len(REQUIRED))
        self.assertFalse(result["applied_to_runtime"])
        self.assertNotIn("private-secret", (restored / "application.json").read_text())
        self.assertEqual(
            validate_configuration(
                restored, json.loads((restored / "application.json").read_text())
            )["snapshot_sha256"],
            result["snapshot_sha256"],
        )
        for name in REQUIRED:
            self.assertEqual(
                (restored / "configuration" / name).read_bytes(), self.git("show", "HEAD:" + name)
            )
        self.assertFalse((restored / "configuration/.local").exists())

    def test_modified_or_untracked_implementation_cannot_hide_behind_commit_id(self):
        (self.source / "compose.yaml").write_text("uncommitted change")
        with self.assertRaisesRegex(ValueError, "commit implementation"):
            self.capture()
        self.git("checkout", "--", "compose.yaml")
        (self.source / "src").mkdir()
        (self.source / "src/new.py").write_text("untracked implementation")
        with self.assertRaisesRegex(ValueError, "commit implementation"):
            self.capture()

    def test_corruption_is_rejected_before_restore_writes(self):
        snapshot = self.capture()
        first = self.archive / "configuration" / snapshot["files"][0]["path"]
        first.write_bytes(b"corrupted")
        target = self.root / "restored"
        with self.assertRaisesRegex(ValueError, "checksum"):
            restore_configuration(self.archive, snapshot, target)
        self.assertFalse(target.exists())

    def test_unallowlisted_duplicate_and_missing_configuration_entries_are_rejected(self):
        snapshot = self.capture()
        for name in (
            "../../.local/runtime.json",
            ".local/runtime.json",
            "ops/private.pem",
            ".",
            "contracts/file.json:secret.json",
            "contracts/bad\n.json",
        ):
            altered = copy.deepcopy(snapshot)
            altered["files"][0]["path"] = name
            with self.assertRaises(ValueError):
                validate_configuration(self.archive, altered)
        duplicate = copy.deepcopy(snapshot)
        duplicate["files"].append(duplicate["files"][0])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            validate_configuration(self.archive, duplicate)
        missing = copy.deepcopy(snapshot)
        missing["files"] = missing["files"][1:]
        with self.assertRaisesRegex(ValueError, "incomplete"):
            validate_configuration(self.archive, missing)
        boolean_version = copy.deepcopy(snapshot)
        boolean_version["version"] = True
        with self.assertRaises(ValueError):
            validate_configuration(self.archive, boolean_version)
        extra = copy.deepcopy(snapshot)
        extra["password"] = "unexpected"
        with self.assertRaisesRegex(ValueError, "metadata fields"):
            validate_configuration(self.archive, extra)

    def test_public_settings_reject_credential_urls_and_manifest_secret_injection(self):
        with self.assertRaises(ValueError):
            public_settings({"APP_ORIGIN": "https://user:secret@example.invalid"})
        snapshot = self.capture()
        snapshot["runtime_settings"]["S3_SECRET_KEY"] = "injected"
        with self.assertRaisesRegex(ValueError, "unexpected or secret"):
            validate_configuration(self.archive, snapshot)

    def test_existing_configuration_output_is_never_overwritten(self):
        snapshot = self.capture()
        target = self.root / "restored"
        target.mkdir()
        (target / "keep").write_bytes(b"keep")
        with self.assertRaisesRegex(ValueError, "must be new"):
            restore_configuration(self.archive, snapshot, target)
        self.assertEqual((target / "keep").read_bytes(), b"keep")

    def test_version_two_backup_requires_configuration_preflight_before_network(self):
        snapshot = self.capture()
        (self.archive / "database.dump").write_bytes(b"dump")
        manifest = {
            "format_version": 2,
            "configuration_snapshot": snapshot,
            "database_sha256": sha(b"dump"),
            "objects": [],
            "fake_files": [],
            "source_s3_endpoint": "http://127.0.0.1:18333",
        }
        data = json.dumps(manifest).encode()
        (self.archive / "manifest.json").write_bytes(data)
        (self.archive / "manifest.sha256").write_text(sha(data))
        self.assertEqual(load_backup(self.archive), manifest)
        with patch("visual_platform.services.backup.S3Storage") as storage:
            with self.assertRaisesRegex(ValueError, "explicit separate configuration"):
                restore_database(
                    "postgresql://u:p@127.0.0.1:1/postgres",
                    SimpleNamespace(s3_endpoint="http://127.0.0.1:18334"),
                    self.root,
                    self.archive,
                    self.root / "fake",
                )
            for target in (self.archive / "output", self.root, self.root / "fake/config"):
                with self.assertRaises(ValueError):
                    restore_database(
                        "postgresql://u:p@127.0.0.1:1/postgres",
                        SimpleNamespace(s3_endpoint="http://127.0.0.1:18334"),
                        self.root,
                        self.archive,
                        self.root / "fake",
                        configuration_output=target,
                    )
            storage.assert_not_called()


class NestedApplicationConfigurationTests(unittest.TestCase):
    """Regression for WB-W02-RESTORE-FIX-01.

    The commerce application lives at apps/commerce while Git is rooted at the
    enclosing repository root. These tests build real temporary Git repositories
    (not mocks of the implementation) and exercise the repository-relative
    prefix, clean-implementation guard, --full-tree pathspecs, archive name
    restoration and snapshot versioning. Existing standalone-root assertions in
    ConfigurationBackupTests are intentionally left untouched.
    """

    PREFIX = "apps/commerce"

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.repository = self.root / "repo"
        self.application = self.repository / "apps" / "commerce"
        self.application.mkdir(parents=True)
        self.archive = self.root / "archive"
        self.archive.mkdir()
        for name in REQUIRED:
            path = self.application / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(("nested committed " + name + "\n").encode())
        # A committed application-relative rules JSON proves that directory
        # pathspecs are scoped too, not only the top-level required files.
        rule = self.application / "rules" / "seeds" / "pricing.json"
        rule.parent.mkdir(parents=True)
        rule.write_bytes(b'{"nested":"rule"}\n')
        # Committed decoys with the SAME required names at the repository root
        # and in a sibling application must never enter the archive.
        self.decoys = (
            "compose.yaml",
            "pyproject.toml",
            "uv.lock",
            "apps/other/compose.yaml",
            "apps/other/pyproject.toml",
            "apps/other/uv.lock",
        )
        for name in self.decoys:
            path = self.repository / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"DECOY-not-the-application\n")
        # An untracked private file inside the application is not a config file.
        private = self.application / ".local" / "runtime.json"
        private.parent.mkdir(parents=True)
        private.write_text("private-untracked-secret")
        self.git("init", "-q")
        self.git("config", "--local", "core.autocrlf", "false")
        tracked = [self.PREFIX + "/" + name for name in REQUIRED]
        tracked.append(self.PREFIX + "/rules/seeds/pricing.json")
        tracked.extend(self.decoys)
        self.git("add", "--", *tracked)
        self.git(
            "-c",
            "user.name=Backup fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qm",
            "nested configuration fixture",
        )
        self.values = {
            "APP_ORIGIN": "http://127.0.0.1:5173",
            "COOKIE_SECURE": "0",
            "PROVIDER_PROFILE": "offline",
            "S3_REGION": "us-east-1",
            "QUEUE_PREFIX": "visual-test",
            "API_DATABASE_URL": "postgresql://private-secret",
            "S3_SECRET_KEY": "private-secret",
        }

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.repository), *args],
            capture_output=True,
            check=True,
            env=dict(os.environ),
        ).stdout

    def capture(self):
        return capture_configuration(self.application, self.archive, self.values)

    def committed(self, name):
        return self.git("show", "HEAD:" + self.PREFIX + "/" + name)

    def test_nested_capture_scopes_pathspecs_and_excludes_root_and_sibling_decoys(self):
        snapshot = self.capture()
        self.assertEqual(snapshot["version"], 2)
        self.assertEqual(snapshot["application_root"], self.PREFIX)
        self.assertEqual(
            snapshot["application_commit"], self.git("rev-parse", "HEAD").decode().strip()
        )
        expected = set(REQUIRED) | {"rules/seeds/pricing.json"}
        paths = {item["path"] for item in snapshot["files"]}
        self.assertEqual(paths, expected)
        for name in paths:
            self.assertFalse(name.startswith(self.PREFIX + "/"))
            self.assertNotIn(b"DECOY", (self.archive / "configuration" / name).read_bytes())
            self.assertEqual(
                (self.archive / "configuration" / name).read_bytes(), self.committed(name)
            )
        restored = self.root / "restored"
        result = restore_configuration(self.archive, snapshot, restored)
        self.assertEqual(result["files_verified"], len(expected))
        self.assertEqual(result["status"], "verified_snapshot_restored")
        self.assertFalse(result["applied_to_runtime"])
        for name in paths:
            self.assertEqual((restored / "configuration" / name).read_bytes(), self.committed(name))
        self.assertNotIn("private-secret", (restored / "application.json").read_text())
        self.assertEqual(
            validate_configuration(
                restored, json.loads((restored / "application.json").read_text())
            )["snapshot_sha256"],
            result["snapshot_sha256"],
        )
        self.assertFalse((restored / "configuration/.local").exists())

    def test_nested_tracked_implementation_change_is_refused(self):
        (self.application / "compose.yaml").write_text("uncommitted nested change")
        with self.assertRaisesRegex(ValueError, "commit implementation"):
            self.capture()
        self.git("checkout", "--", self.PREFIX + "/compose.yaml")
        self.assertEqual(
            (self.application / "compose.yaml").read_bytes(), self.committed("compose.yaml")
        )

    def test_nested_untracked_implementation_file_is_refused(self):
        new_file = self.application / "src" / "new.py"
        new_file.parent.mkdir(parents=True, exist_ok=True)
        new_file.write_text("untracked implementation")
        with self.assertRaisesRegex(ValueError, "commit implementation"):
            self.capture()
        self.assertFalse((self.archive / "configuration").exists())

    def test_nested_committed_configuration_symlink_is_refused(self):
        # Build a real committed Git mode 120000 entry without needing NTFS
        # symlink privileges: hash the link target as a blob, inject a 120000
        # index entry with update-index --cacheinfo, then materialize it as a
        # plain text file using core.symlinks=false scoped to this throwaway
        # repository only. Capture must refuse the symlink mode instead of
        # following the target into the private runtime file.
        relative = self.PREFIX + "/rules/seeds/pricing.json"
        target = "../../.local/runtime.json"
        link = self.application / "rules" / "seeds" / "pricing.json"
        link.unlink()
        blob = (
            subprocess.run(
                ["git", "-C", str(self.repository), "hash-object", "-w", "--stdin"],
                input=target.encode(),
                capture_output=True,
                check=True,
                env=dict(os.environ),
            )
            .stdout.decode()
            .strip()
        )
        self.git("update-index", "--add", "--cacheinfo", "120000," + blob + "," + relative)
        # --local keeps the setting in this temporary repo's .git/config only;
        # no machine-wide, user-wide or project Git configuration is changed.
        self.git("config", "--local", "core.symlinks", "false")
        self.git("checkout-index", "-f", "--", relative)
        self.git(
            "-c",
            "user.name=Backup fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qm",
            "symlink configuration fixture",
        )
        # Prove the fixture is a real 120000 blob whose checkout is a regular,
        # clean file, so the refusal below comes from the symlink-mode guard
        # and not from the dirty-implementation gate.
        listing = self.git("ls-tree", "HEAD", "--", relative).decode()
        self.assertTrue(listing.startswith("120000 blob "), listing)
        self.assertIn(relative, listing)
        self.assertFalse(link.is_symlink())
        self.assertEqual(link.read_bytes(), target.encode())
        self.assertFalse(self.git("status", "--porcelain", "--", relative))
        self.assertFalse(
            self.git(
                "status",
                "--porcelain",
                "--untracked-files=normal",
                "--",
                self.PREFIX + "/rules",
            )
        )
        with self.assertRaisesRegex(ValueError, "symlinks/submodules"):
            self.capture()

    def test_nested_snapshot_rejects_escaping_paths_secrets_and_forged_prefix(self):
        snapshot = self.capture()
        for name in (
            "../../.local/runtime.json",
            ".local/runtime.json",
            "ops/private.pem",
            self.PREFIX + "/pyproject.toml",
            "../compose.yaml",
            "contracts/bad\n.json",
        ):
            altered = copy.deepcopy(snapshot)
            altered["files"][0]["path"] = name
            with self.assertRaises(ValueError):
                validate_configuration(self.archive, altered)
        injected = copy.deepcopy(snapshot)
        injected["runtime_settings"]["S3_SECRET_KEY"] = "injected"
        with self.assertRaisesRegex(ValueError, "unexpected or secret"):
            validate_configuration(self.archive, injected)
        for prefix in (
            "",
            ".",
            "./",
            "..",
            "apps/./commerce",
            "apps/../commerce",
            "/apps/commerce",
            "apps\\commerce",
            "apps//commerce",
            "apps/commerce/",
            "apps/*",
            "apps/com?erce",
            "apps/[c]ommerce",
            "apps/com" + chr(10) + "merce",
            "apps/com" + chr(0) + "merce",
            "apps/commerce" + chr(127),
            3,
            None,
        ):
            forged = copy.deepcopy(snapshot)
            forged["application_root"] = prefix
            with self.assertRaises(ValueError):
                validate_configuration(self.archive, forged)

    def test_repository_root_cannot_substitute_for_the_application_root(self):
        # Using the enclosing Git root as source would read root-level decoys;
        # the required application set is incomplete there and must be refused.
        with self.assertRaisesRegex(ValueError, "required configuration files missing"):
            capture_configuration(self.repository, self.archive, self.values)

    def test_source_outside_its_git_repository_is_refused(self):
        outside = self.root / "outside"
        outside.mkdir()
        with self.assertRaises(ValueError):
            capture_configuration(outside, self.archive, self.values)

    def test_standalone_root_keeps_legacy_version_one_snapshot(self):
        standalone = self.root / "standalone"
        standalone.mkdir()
        for name in REQUIRED:
            path = standalone / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(("legacy committed " + name + "\n").encode())

        def run(*args):
            return subprocess.run(
                ["git", "-C", str(standalone), *args],
                capture_output=True,
                check=True,
                env=dict(os.environ),
            ).stdout

        run("init", "-q")
        run("config", "--local", "core.autocrlf", "false")
        run("add", "--", *REQUIRED)
        run(
            "-c",
            "user.name=Backup fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qm",
            "legacy standalone fixture",
        )
        legacy_archive = self.root / "legacy-archive"
        legacy_archive.mkdir()
        snapshot = capture_configuration(standalone, legacy_archive, self.values)
        self.assertEqual(snapshot["version"], 1)
        self.assertNotIn("application_root", snapshot)
        self.assertEqual(
            set(snapshot),
            {
                "version",
                "application_commit",
                "source_tree",
                "runtime_image_verified",
                "provenance",
                "runtime_settings",
                "files",
            },
        )
        self.assertEqual({item["path"] for item in snapshot["files"]}, set(REQUIRED))
        self.assertEqual(
            validate_configuration(legacy_archive, snapshot)["files_verified"], len(REQUIRED)
        )
        restored = self.root / "legacy-restored"
        result = restore_configuration(legacy_archive, snapshot, restored)
        self.assertEqual(result["status"], "verified_snapshot_restored")
        for name in REQUIRED:
            self.assertEqual(
                (restored / "configuration" / name).read_bytes(), run("show", "HEAD:" + name)
            )
        # Versioning is explicit: neither silently upgrading v1 nor adding the
        # field to v1 is accepted, and a forged empty v2 prefix is refused.
        upgraded = copy.deepcopy(snapshot)
        upgraded["version"] = 2
        with self.assertRaisesRegex(ValueError, "metadata fields"):
            validate_configuration(legacy_archive, upgraded)
        smuggled = copy.deepcopy(snapshot)
        smuggled["application_root"] = self.PREFIX
        with self.assertRaisesRegex(ValueError, "metadata fields"):
            validate_configuration(legacy_archive, smuggled)
        forged = copy.deepcopy(snapshot)
        forged["version"] = 2
        forged["application_root"] = ""
        with self.assertRaises(ValueError):
            validate_configuration(legacy_archive, forged)
