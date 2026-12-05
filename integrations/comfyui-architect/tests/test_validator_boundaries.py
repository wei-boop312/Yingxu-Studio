"""Adversarial workflow contracts independent of a running ComfyUI host."""

import copy
import hashlib
import json
import os
import unittest
from datetime import UTC, datetime
from pathlib import Path

from workflow_architect.registry import CapabilityRegistry
from workflow_architect.service import ArchitectService
from workflow_architect.validator import WorkflowValidator


class ValidatorBoundaries(unittest.TestCase):
    def setUp(self):
        self.started_at = datetime.now(UTC).isoformat()
        self.registry = CapabilityRegistry()
        self.registry.refresh(
            {
                "FixtureImage": {
                    "input": {
                        "required": {
                            "steps": ["INT", {"min": 1, "max": 50}],
                            "strength": ["FLOAT", {"min": 0.0, "max": 1.0}],
                            "enabled": ["BOOLEAN", {}],
                            "label": ["STRING", {}],
                            "mode": [[1, 2], {"default": 1}],
                        }
                    },
                    "output": ["IMAGE"],
                },
                "FixturePass": {
                    "input": {"required": {"image": ["IMAGE", {}]}},
                    "output": ["IMAGE"],
                },
                "SaveImage": {
                    "input": {"required": {"images": ["IMAGE", {}]}},
                    "output": [],
                },
            }
        )
        self.compiled = {
            "api_prompt": {
                "1": {
                    "class_type": "FixtureImage",
                    "inputs": {
                        "steps": 10,
                        "strength": 0.5,
                        "enabled": True,
                        "label": "sample",
                        "mode": 1,
                    },
                },
                "2": {"class_type": "FixturePass", "inputs": {"image": ["1", 0]}},
                "3": {"class_type": "SaveImage", "inputs": {"images": ["2", 0]}},
            }
        }

    def evidence(self, name, case_id, task_id, observed, checks):
        """Record existing assertion results only in the explicit isolated CI run."""
        destination = os.environ.get("STUDIO_VALIDATOR_EVIDENCE_DIR")
        if not destination:
            return
        commit = os.environ.get("GITHUB_SHA")
        run_id = os.environ.get("GITHUB_RUN_ID")
        log_ref = os.environ.get("STUDIO_VALIDATOR_LOG_REF")
        artifact_prefix = os.environ.get("STUDIO_VALIDATOR_ARTIFACT_PREFIX")
        if (
            not os.environ.get("CI")
            or not commit
            or not run_id
            or not log_ref
            or not artifact_prefix
        ):
            raise AssertionError(
                "Validator evidence requires complete isolated CI identity"
            )
        nodes = self.registry.current().to_dict()["nodes"]
        serialized = json.dumps(nodes, sort_keys=True, ensure_ascii=False).encode(
            "utf-8"
        )
        comparisons = [
            {
                "name": key,
                "actual": actual,
                "expected": expected,
                "ok": actual == expected,
            }
            for key, actual, expected in checks
        ]
        self.assertTrue(comparisons)
        self.assertTrue(all(item["ok"] for item in comparisons))
        payload = {
            "case_id": case_id,
            "task_id": task_id,
            "commit_sha": commit,
            "started_at": self.started_at,
            "run_id": run_id,
            "environment_id": "isolated-ci-synthetic-node-catalog",
            "verification_level": "L2",
            "fixture_manifest_hash": hashlib.sha256(serialized).hexdigest(),
            "expected": "Each named comparison must match its actual validator observation.",
            "observed": observed,
            "assertions": comparisons,
            "result": "PASS" if all(item["ok"] for item in comparisons) else "FAIL",
            "artifact_refs": [
                log_ref,
                artifact_prefix + "/" + name,
            ],
            "limitations": [
                "Synthetic node definitions; no live ComfyUI, GPU or product-quality acceptance. Named cases only, not whole-task acceptance."
            ],
        }
        directory = Path(destination)
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / name).open("x", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")

    def report(self, compiled=None):
        return WorkflowValidator().validate_compiled(
            self.compiled if compiled is None else compiled, self.registry.current()
        )

    def codes(self):
        return {issue.code for issue in self.report().errors}

    def test_valid_and_boundary_parameters(self):
        observations = []
        for steps, strength in ((1, 0), (50, 1.0)):
            self.compiled["api_prompt"]["1"]["inputs"].update(
                steps=steps, strength=strength
            )
            report = self.report()
            self.assertTrue(report.valid, report.to_dict())
            observations.append(
                {"steps": steps, "strength": strength, "valid": report.valid}
            )
        self.evidence(
            "node-boundary-cases.json",
            "A03",
            "T01-02",
            {"cases": observations},
            [
                (
                    "legal_parameter_boundaries_accepted",
                    [row["valid"] for row in observations],
                    [True, True],
                ),
            ],
        )

    def test_invalid_output_indices_never_execute_or_raise(self):
        baseline = self.report()
        self.assertTrue(baseline.valid)
        observations = []
        for index in (-1, -99, 99, True, 0.5, "0", None):
            with self.subTest(index=index):
                self.compiled["api_prompt"]["2"]["inputs"]["image"] = ["1", index]
                report = self.report()
                self.assertFalse(report.valid)
                self.assertFalse(report.to_dict()["execution_ready"])
                expected_code = (
                    "INVALID_OUTPUT_INDEX" if type(index) is int else "INVALID_LINK"
                )
                self.assertIn(expected_code, {issue.code for issue in report.errors})
                observations.append(
                    {
                        "index": index,
                        "valid": report.valid,
                        "execution_ready": report.to_dict()["execution_ready"],
                        "codes": sorted(issue.code for issue in report.errors),
                        "expected_code": expected_code,
                    }
                )
        self.compiled["api_prompt"]["2"]["inputs"]["image"] = ["missing", 0]
        broken = self.report()
        broken_codes = sorted(issue.code for issue in broken.errors)
        self.assertIn("BROKEN_LINK", broken_codes)
        self.evidence(
            "validator-port-cases.json",
            "A01",
            "T01-01",
            {
                "cases": observations,
                "baseline_valid": baseline.valid,
                "broken_link_codes": broken_codes,
            },
            [
                ("legal_port_accepted", baseline.valid, True),
                (
                    "broken_link_rejected_for_correct_reason",
                    "BROKEN_LINK" in broken_codes,
                    True,
                ),
                (
                    "invalid_port_specific_codes",
                    [row["expected_code"] in row["codes"] for row in observations],
                    [True] * 7,
                ),
                (
                    "all_invalid_indices_rejected",
                    [row["valid"] for row in observations],
                    [False] * 7,
                ),
                (
                    "all_invalid_indices_not_ready",
                    [row["execution_ready"] for row in observations],
                    [False] * 7,
                ),
            ],
        )

    def test_broken_link_and_unknown_input(self):
        original = copy.deepcopy(self.compiled)
        self.compiled["api_prompt"]["2"]["inputs"]["image"] = ["missing", 0]
        broken_codes = self.codes()
        self.assertIn("BROKEN_LINK", broken_codes)
        self.compiled["api_prompt"]["1"]["inputs"]["unexpected"] = 1
        unknown_codes = self.codes()
        self.assertIn("UNKNOWN_INPUT", unknown_codes)
        self.compiled = original
        del self.compiled["api_prompt"]["1"]["inputs"]["steps"]
        missing_codes = self.codes()
        self.assertIn("MISSING_REQUIRED_INPUT", missing_codes)
        self.evidence(
            "node-required-and-unknown-cases.json",
            "A03",
            "T01-02",
            {
                "broken_link_codes": sorted(broken_codes),
                "unknown_field_codes": sorted(unknown_codes),
                "missing_required_codes": sorted(missing_codes),
            },
            [
                ("broken_link_reason", "BROKEN_LINK" in broken_codes, True),
                ("unknown_field_reason", "UNKNOWN_INPUT" in unknown_codes, True),
                (
                    "missing_required_reason",
                    "MISSING_REQUIRED_INPUT" in missing_codes,
                    True,
                ),
            ],
        )

    def test_all_cycles_rejected_including_disconnected_cycle(self):
        observations = []
        for edges in ({"2": "2"}, {"2": "4", "4": "2"}):
            with self.subTest(edges=edges):
                graph = copy.deepcopy(self.compiled)
                graph["api_prompt"]["3"]["inputs"]["images"] = ["1", 0]
                for target, source in edges.items():
                    graph["api_prompt"][target] = {
                        "class_type": "FixturePass",
                        "inputs": {"image": [source, 0]},
                    }
                report = self.report(graph)
                self.assertIn("CYCLIC_DEPENDENCY", {x.code for x in report.errors})
                observations.append(
                    {
                        "edges": edges,
                        "valid": report.valid,
                        "codes": sorted(x.code for x in report.errors),
                    }
                )
        shared = copy.deepcopy(self.compiled)
        shared["api_prompt"]["4"] = {
            "class_type": "SaveImage",
            "inputs": {"images": ["1", 0]},
        }
        shared_report = self.report(shared)
        self.assertTrue(shared_report.valid)
        self.evidence(
            "validator-graph-cases.json",
            "A02",
            "T01-01",
            {"cycles": observations, "shared_upstream_valid": shared_report.valid},
            [
                (
                    "cycle_error_codes",
                    ["CYCLIC_DEPENDENCY" in row["codes"] for row in observations],
                    [True, True],
                ),
                (
                    "cycles_rejected",
                    [row["valid"] for row in observations],
                    [False, False],
                ),
                ("shared_upstream_accepted", shared_report.valid, True),
            ],
        )

    def test_shared_upstream_is_not_a_cycle(self):
        self.compiled["api_prompt"]["4"] = {
            "class_type": "SaveImage",
            "inputs": {"images": ["1", 0]},
        }
        self.assertTrue(self.report().valid)

    def test_scalar_types_bounds_and_enumeration_are_strict(self):
        original = copy.deepcopy(self.compiled)
        observations = []
        for name, value, code in (
            ("steps", -5, "INPUT_OUT_OF_RANGE"),
            ("steps", 51, "INPUT_OUT_OF_RANGE"),
            ("steps", True, "INVALID_INPUT_TYPE"),
            ("steps", 1.5, "INVALID_INPUT_TYPE"),
            ("strength", float("nan"), "INVALID_INPUT_TYPE"),
            ("strength", float("inf"), "INVALID_INPUT_TYPE"),
            ("enabled", "true", "INVALID_INPUT_TYPE"),
            ("label", 3, "INVALID_INPUT_TYPE"),
            ("mode", True, "INVALID_WIDGET_CHOICE"),
            ("mode", "1", "INVALID_WIDGET_CHOICE"),
        ):
            with self.subTest(name=name, value=value):
                self.compiled = copy.deepcopy(original)
                self.compiled["api_prompt"]["1"]["inputs"][name] = value
                actual_codes = self.codes()
                self.assertIn(code, actual_codes)
                observations.append(
                    {
                        "field": name,
                        "value_repr": repr(value),
                        "expected_code": code,
                        "codes": sorted(actual_codes),
                    }
                )
        self.evidence(
            "node-contract-cases.json",
            "A03",
            "T01-02",
            {"cases": observations},
            [
                (
                    "specific_rejection_codes",
                    [row["expected_code"] in row["codes"] for row in observations],
                    [True] * len(observations),
                ),
            ],
        )

    def test_malformed_nodes_and_metadata_are_structured_errors(self):
        for node in (None, [], 5, "bad"):
            graph = copy.deepcopy(self.compiled)
            graph["api_prompt"]["1"] = node
            self.assertFalse(self.report(graph).valid)
        for ui in (None, [], {"extra": None}, {"extra": {"workflow_architect": None}}):
            graph = copy.deepcopy(self.compiled)
            graph["ui_workflow"] = ui
            self.assertFalse(self.report(graph).valid)

    def test_public_service_uses_same_validation(self):
        service = ArchitectService()
        service.registry = self.registry
        self.compiled["api_prompt"]["2"]["inputs"]["image"] = ["1", -99]
        report = service.validate({"compiled": self.compiled})
        self.assertFalse(report["valid"])
        self.assertFalse(report["execution_ready"])
        self.evidence(
            "public-entry-regression.json",
            "A01",
            "T01-01",
            {"service_report": report},
            [
                ("public_service_rejects_negative_port", report["valid"], False),
                ("public_service_blocks_execution", report["execution_ready"], False),
            ],
        )

    def test_registry_preserves_scalar_contract(self):
        field = self.registry.current().nodes["FixtureImage"].input_by_name("steps")
        self.assertEqual(field.minimum, 1)
        self.assertEqual(field.maximum, 50)
        self.evidence(
            "registry-snapshot.json",
            "A03",
            "T01-02",
            {"nodes": self.registry.current().to_dict()["nodes"]},
            [
                ("minimum_retained", field.minimum, 1),
                ("maximum_retained", field.maximum, 50),
            ],
        )


if __name__ == "__main__":
    unittest.main()
