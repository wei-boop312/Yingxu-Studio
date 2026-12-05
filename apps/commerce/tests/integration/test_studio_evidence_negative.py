"""Fail-closed negative regressions for the M3 evidence recorder/summary.

Pure standard library, no services, no credentials, no project imports and no
writes: these tests call the pure derivation/validation helpers directly, so
capture being disabled (the default) is irrelevant. They exist specifically so
a green suite or a hand-edited record cannot be turned into a fabricated PASS.
"""

import unittest

import studio_evidence as evidence

SPEC_NAME = "review-version-binding.json"
SPEC = evidence.EVIDENCE_SPECS[SPEC_NAME]


def context(**changes):
    values = {
        "run_id": "run-negative-1",
        "commit_sha": "a" * 40,
        "started_at": "2026-12-02T00:00:00+00:00",
        "fixture_manifest_hash": "b" * 64,
        "dir": "/unused",
    }
    values.update(changes)
    return values


def entry_for(assertions, *, observed=None, refs=None, result=None):
    entry = evidence.finalize_record(
        SPEC,
        SPEC_NAME,
        context(),
        observed={"real": "live observation"} if observed is None else observed,
        assertions=assertions,
        artifact_refs=["work/ci-public/native-integration.log"] if refs is None else refs,
        related_case_ids=["A14"],
    )
    if result is not None:
        entry["result"] = result
    return entry


class MalformedAssertionTests(unittest.TestCase):
    def test_mixed_valid_and_malformed_assertions_never_fabricate_pass(self):
        assertions = [
            {"name": "valid_one", "actual": 1, "expected": 1},
            "not-a-mapping",
            {"name": "missing_expected", "actual": 1},
            {"name": "", "actual": 1, "expected": 1},
            {"name": "valid_two", "actual": 2, "expected": 2},
        ]
        checks = evidence._checks_from(assertions)
        # Nothing is silently dropped: one audit row per supplied assertion.
        self.assertEqual(len(checks), len(assertions))
        malformed = [check for check in checks if check.get("malformed")]
        self.assertEqual(len(malformed), 3)
        self.assertTrue(all(check["ok"] is False for check in malformed))
        entry = entry_for(assertions)
        self.assertEqual(entry["result"], "BLOCKED")
        self.assertFalse(entry["assertion"]["checked"])
        self.assertFalse(entry["assertion"]["all_passed"])

    def test_empty_nonlist_or_mapping_assertions_are_blocked(self):
        for bad in ([], (), None, {"name": "not-a-list"}, 0):
            with self.subTest(assertions=bad):
                entry = entry_for(bad)
                self.assertEqual(entry["result"], "BLOCKED")
                self.assertTrue(entry["assertion"]["checks"][0]["malformed"])

    def test_missing_observations_or_refs_are_blocked(self):
        self.assertEqual(
            entry_for([{"name": "ok", "actual": 1, "expected": 1}], observed={})["result"],
            "BLOCKED",
        )
        self.assertEqual(
            entry_for([{"name": "ok", "actual": 1, "expected": 1}], refs=[])["result"],
            "BLOCKED",
        )

    def test_legal_none_equality_remains_a_real_check(self):
        # A genuine empty-value comparison with all required keys is legal.
        entry = entry_for([{"name": "empty_basis", "actual": None, "expected": None}])
        self.assertEqual(entry["result"], "PASS")
        self.assertTrue(entry["assertion"]["checked"])
        self.assertTrue(entry["assertion"]["all_passed"])

    def test_failing_observation_is_fail_not_pass(self):
        entry = entry_for([{"name": "eligible", "actual": True, "expected": False}])
        self.assertEqual(entry["result"], "FAIL")
        self.assertTrue(entry["assertion"]["checked"])


class DerivedResultTests(unittest.TestCase):
    def test_handwritten_pass_without_trace_is_rejected(self):
        entry = entry_for([{"name": "ok", "actual": 1, "expected": 1}], result="PASS")
        entry["assertion"] = {"checked": False, "all_passed": False, "checks": []}
        self.assertEqual(evidence._derive_result(entry, context(), SPEC), "BLOCKED")
        errors = []
        evidence._validate_entry(SPEC_NAME, entry, context(), errors)
        self.assertTrue(any("incomplete assertion trace" in error for error in errors))
        self.assertTrue(any("not driven by" in error for error in errors))

    def test_check_missing_actual_expected_cannot_satisfy_none_equality(self):
        # The original hole: {"name": ...} with .get("actual") == .get("expected")
        # would have been counted as a pass.
        entry = entry_for([{"name": "ok", "actual": 1, "expected": 1}], result="PASS")
        entry["assertion"]["checks"] = [{"name": "ok"}]
        self.assertNotEqual(evidence._derive_result(entry, context(), SPEC), "PASS")

    def test_explicit_malformed_marker_blocks_even_when_values_match(self):
        entry = entry_for([{"name": "ok", "actual": 1, "expected": 1}], result="PASS")
        entry["assertion"]["checks"] = [
            {
                "name": "ok",
                "actual": 1,
                "expected": 1,
                "malformed": "assertion_not_a_mapping",
            }
        ]
        self.assertEqual(evidence._derive_result(entry, context(), SPEC), "BLOCKED")

    def test_well_formed_pass_validates_but_stale_run_does_not(self):
        entry = entry_for([{"name": "ok", "actual": 1, "expected": 1}])
        clean = []
        evidence._validate_entry(SPEC_NAME, entry, context(), clean)
        self.assertEqual(clean, [])
        stale = []
        evidence._validate_entry(SPEC_NAME, entry, context(run_id="another-run"), stale)
        self.assertTrue(any("run_id mismatch" in error for error in stale))
        wrong_commit = []
        evidence._validate_entry(SPEC_NAME, entry, context(commit_sha="c" * 40), wrong_commit)
        self.assertTrue(any("commit_sha mismatch" in error for error in wrong_commit))

    def test_missing_required_field_is_reported(self):
        entry = entry_for([{"name": "ok", "actual": 1, "expected": 1}])
        del entry["observed"]
        errors = []
        evidence._validate_entry(SPEC_NAME, entry, context(), errors)
        self.assertTrue(any("missing required field observed" in error for error in errors))

    def test_summary_gate_cannot_pass_while_validation_errors_exist(self):
        # Mirrors summarize(): a validation error must make the gate non-PASS
        # even when every per-evidence result happens to read PASS.
        entry = evidence.finalize_record(
            evidence.GATE_SPEC,
            evidence.GATE_FILE,
            context(),
            observed={"evidence_results": {"a.json": {"result": "PASS"}}},
            assertions=[
                {"name": "evidence_a.json", "actual": "PASS", "expected": "PASS"},
                {"name": "no_validation_errors", "actual": 3, "expected": 0},
            ],
            artifact_refs=["work/ci-public/m3-evidence/a.json"],
        )
        self.assertEqual(entry["result"], "FAIL")


class PublicProjectionTests(unittest.TestCase):
    def test_private_keys_are_dropped_even_when_nested(self):
        projected = evidence.public_fields(
            {
                "detail": {
                    "message": "public",
                    "object_key": "private/key",
                    "bucket": "private-bucket",
                    "nested": [{"token": "secret", "value": 1}],
                },
                "status": 409,
                "secret": "top-level-secret",
            },
            "detail",
            "status",
            "secret",
        )
        self.assertEqual(
            projected,
            {"detail": {"message": "public", "nested": [{"value": 1}]}, "status": 409},
        )

    def test_non_mapping_source_is_empty_not_fabricated(self):
        self.assertEqual(evidence.public_fields(None, "status"), {})
        self.assertEqual(evidence.public_fields("not-a-mapping", "status"), {})


if __name__ == "__main__":
    unittest.main()
