"""Explicit ComfyUI target policy regressions (pure standard library).

No host, no network, no credentials, no installed-version inference. These
tests pin the contract that version compatibility is an operator-bound policy
instead of the old checkpoint's hardcoded ``0.43.0`` equality guard, and that
connection-test readiness is never confused with inference readiness.
"""

import copy
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from visual_platform.providers import comfyui_target as target

URL = "http://127.0.0.1:8188"
CHECKPOINT = "v3-product-base.safetensors"
VERSION = "0.46.2"


def profile_doc(**changes):
    document = {
        "profile_id": "v3-inference-1",
        "version_policy": target.EXACT,
        "accepted_versions": [VERSION],
        "required_capabilities": dict(target.INFERENCE_CAPABILITIES),
        "required_models": [CHECKPOINT],
        "workflow": {
            "checkpoint": CHECKPOINT,
            "sampler": "euler",
            "scheduler": "normal",
            "steps": 20,
            "cfg": 7.0,
            "denoise": 0.55,
            "seed": 12345,
            "negative_prompt": "watermark, text, extra parts",
            "prompt_source": "copy_then_appearance",
            "output_node": "8",
        },
    }
    document.update(changes)
    return document


def parse(document, url=URL):
    return target.parse_profile(json.dumps(document), url=url)


def object_info(*, version=VERSION, checkpoint=CHECKPOINT, drop=()):
    info = {
        "LoadImage": {"input": {"required": {"image": [["yingxu/source.png"]]}}},
        "CheckpointLoaderSimple": {
            "input": {"required": {"ckpt_name": [[checkpoint, "other.safetensors"]]}}
        },
        "CLIPTextEncode": {"input": {"required": {"text": ["STRING", {}], "clip": ["CLIP"]}}},
        "VAEEncode": {"input": {"required": {"pixels": ["IMAGE"], "vae": ["VAE"]}}},
        "KSampler": {"input": {"required": {"model": ["MODEL"], "seed": ["INT", {}]}}},
        "VAEDecode": {"input": {"required": {"samples": ["LATENT"], "vae": ["VAE"]}}},
        "SaveImage": {"input": {"required": {"images": ["IMAGE"]}}, "output_node": True},
    }
    for name in drop:
        info.pop(name, None)
    return info


def diagnosis(profile, info=None, **changes):
    info = object_info() if info is None else info
    summary = {
        "server_version": VERSION,
        "object_info_sha256": target.canonical_sha256(info),
    }
    summary.update(changes)
    return target.classify_diagnosis(summary, info, profile)


class ParseProfileTests(unittest.TestCase):
    def test_goal_route_is_explicit_and_changes_profile_identity(self):
        document = profile_doc()
        original = parse(document)
        document["workflow"]["prompt_source"] = "goal_then_appearance"
        updated = parse(document)
        self.assertNotEqual(original.profile_sha256, updated.profile_sha256)
        self.assertEqual(updated.workflow["prompt_source"], "goal_then_appearance")

    def test_valid_profile_and_recomputed_hash(self):
        profile = parse(profile_doc())
        self.assertEqual(profile.profile_id, "v3-inference-1")
        self.assertEqual(profile.version_policy, target.EXACT)
        self.assertEqual(profile.accepted_versions, (VERSION,))
        self.assertEqual(profile.required_models, (CHECKPOINT,))
        self.assertEqual(len(profile.profile_sha256), 64)
        self.assertEqual(parse(profile_doc()).profile_sha256, profile.profile_sha256)
        changed = parse(profile_doc(required_models=[CHECKPOINT, "second.safetensors"]))
        self.assertNotEqual(changed.profile_sha256, profile.profile_sha256)

    def test_caller_supplied_hash_is_never_trusted(self):
        document = profile_doc()
        document["profile_sha256"] = "f" * 64
        with self.assertRaisesRegex(ValueError, "unknown_studio_comfy_profile_fields"):
            parse(document)

    def test_unknown_or_missing_fields_fail_closed(self):
        document = profile_doc()
        document["server_version"] = "0.43.0"
        with self.assertRaisesRegex(ValueError, "unknown_studio_comfy_profile_fields"):
            parse(document)
        document = profile_doc()
        del document["workflow"]["seed"]
        with self.assertRaisesRegex(ValueError, "invalid_workflow_profile_fields"):
            parse(document)
        with self.assertRaisesRegex(ValueError, "explicit_target_url_required"):
            target.parse_profile(json.dumps(profile_doc()), url="")

    def test_version_policy_consistency(self):
        cases = (
            (
                profile_doc(version_policy="unverified", accepted_versions=[VERSION]),
                "unverified_policy_cannot_bind_a_version",
            ),
            (
                profile_doc(accepted_versions=[VERSION, "0.99.0"]),
                "exact_policy_requires_one_accepted_version",
            ),
            (
                profile_doc(version_policy="declared_set", accepted_versions=[]),
                "declared_set_requires_accepted_versions",
            ),
            (
                profile_doc(version_policy="minimum", accepted_versions=[]),
                "minimum_policy_requires_minimum_version",
            ),
            (profile_doc(minimum_version="0.40.0"), "minimum_version_not_allowed_for_this_policy"),
            (
                profile_doc(required_models=["other.safetensors"]),
                "bound_checkpoint_must_be_in_required_models",
            ),
            (
                profile_doc(workflow={**profile_doc()["workflow"], "steps": True}),
                "invalid_workflow_profile_int:steps",
            ),
        )
        for document, code in cases:
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, code):
                parse(document)

    def test_unverified_profile_is_parseable_but_not_submittable(self):
        profile = parse(profile_doc(version_policy="unverified", accepted_versions=[]))
        self.assertEqual(profile.version_policy, target.UNVERIFIED)
        self.assertFalse(
            target.execution_enabled(SimpleNamespace(studio_execution_confirmed=True), profile)
        )


class VersionPolicyTests(unittest.TestCase):
    def test_no_hardcoded_version_has_privilege(self):
        # 0.46.2 is only an example observed value, never an installed identity.
        ready = diagnosis(parse(profile_doc(accepted_versions=[VERSION])))
        self.assertEqual(ready.state, target.READY)
        self.assertEqual(ready.server_version, VERSION)
        old_guard = diagnosis(parse(profile_doc(accepted_versions=["0.43.0"])))
        self.assertEqual(old_guard.state, target.VERSION_NOT_ACCEPTED)
        self.assertFalse(old_guard.version_ok)
        self.assertFalse(old_guard.inference_ready)

    def test_declared_set_and_minimum(self):
        declared = parse(
            profile_doc(
                version_policy=target.DECLARED_SET,
                accepted_versions=["0.43.0", VERSION, "0.47.0"],
            )
        )
        self.assertEqual(diagnosis(declared).state, target.READY)
        rejected = parse(
            profile_doc(version_policy=target.DECLARED_SET, accepted_versions=["0.43.0"])
        )
        self.assertEqual(diagnosis(rejected).state, target.VERSION_NOT_ACCEPTED)
        minimum = parse(
            profile_doc(
                version_policy=target.MINIMUM,
                accepted_versions=[],
                minimum_version="0.40.0",
            )
        )
        self.assertEqual(diagnosis(minimum).state, target.READY)
        self.assertEqual(
            diagnosis(minimum, server_version="0.39.9").state,
            target.VERSION_NOT_ACCEPTED,
        )

    def test_unverified_policy_never_reaches_inference_ready(self):
        profile = parse(profile_doc(version_policy="unverified", accepted_versions=[]))
        verdict = diagnosis(profile)
        self.assertEqual(verdict.state, target.VERSION_UNVERIFIED)
        self.assertFalse(verdict.version_ok)
        self.assertFalse(verdict.connection_test_ready)
        self.assertFalse(verdict.inference_ready)
        self.assertFalse(verdict.generation_template_verified)

    def test_execution_gate_requires_all_three_signals(self):
        profile = parse(profile_doc())
        self.assertFalse(target.execution_enabled(SimpleNamespace(), profile))
        self.assertFalse(
            target.execution_enabled(SimpleNamespace(studio_execution_confirmed=False), profile)
        )
        self.assertTrue(
            target.execution_enabled(SimpleNamespace(studio_execution_confirmed=True), profile)
        )
        self.assertFalse(
            target.execution_enabled(SimpleNamespace(studio_execution_confirmed=True), None)
        )


class DiagnosisStateTests(unittest.TestCase):
    def test_unreachable_and_authentication_are_distinct(self):
        profile = parse(profile_doc())
        down = target.classify_diagnosis(None, None, profile, reachable=False)
        self.assertEqual(down.state, target.UNREACHABLE)
        self.assertFalse(down.reachable)
        self.assertIsNone(down.server_version)
        auth = target.classify_diagnosis(None, None, profile, auth_required=True)
        self.assertEqual(auth.state, target.AUTHENTICATION_REQUIRED)
        self.assertTrue(auth.reachable)
        self.assertFalse(auth.connection_test_ready)
        self.assertFalse(auth.inference_ready)

    def test_incompatible_response_is_fail_closed(self):
        profile = parse(profile_doc())
        info = object_info()
        bad_hash = target.classify_diagnosis(
            {"server_version": VERSION, "object_info_sha256": "0" * 64}, info, profile
        )
        self.assertEqual(bad_hash.state, target.INCOMPATIBLE_RESPONSE)
        empty = target.classify_diagnosis({"server_version": VERSION}, {}, profile)
        self.assertEqual(empty.state, target.INCOMPATIBLE_RESPONSE)
        missing = target.classify_diagnosis(None, info, profile)
        self.assertEqual(missing.state, target.INCOMPATIBLE_RESPONSE)

    def test_missing_nodes_and_models_are_separate_states(self):
        profile = parse(profile_doc())
        no_sampler = diagnosis(profile, object_info(drop=("KSampler",)))
        self.assertEqual(no_sampler.state, target.MISSING_NODES)
        self.assertIn("sampler:KSampler", no_sampler.missing_nodes)
        no_model = diagnosis(profile, object_info(checkpoint="other.safetensors"))
        self.assertEqual(no_model.state, target.MISSING_MODELS)
        self.assertIn(CHECKPOINT, no_model.missing_models)
        self.assertFalse(no_model.inference_ready)

    def test_connection_test_ready_is_weaker_than_inference_ready(self):
        # A connection-only target only needs loader/saver nodes and an accepted
        # version; it must NOT be reported as inference ready.
        profile = target.TargetProfile(
            url=URL,
            profile_id="connection-only",
            profile_sha256="a" * 64,
            version_policy=target.EXACT,
            accepted_versions=(VERSION,),
            required_capabilities={
                "image_loader": "LoadImage",
                "image_saver": "SaveImage",
            },
            required_models=(),
            workflow={},
        )
        verdict = diagnosis(profile, object_info())
        self.assertEqual(verdict.state, target.MISSING_MODELS)
        self.assertTrue(verdict.connection_test_ready)
        self.assertFalse(verdict.inference_ready)
        self.assertFalse(verdict.generation_template_verified)

    def test_fingerprint_is_stable_and_sensitive(self):
        profile = parse(profile_doc())
        first = diagnosis(profile)
        second = diagnosis(profile)
        self.assertEqual(first.target_fingerprint, second.target_fingerprint)
        different_version = diagnosis(profile, server_version="0.47.0")
        self.assertNotEqual(first.target_fingerprint, different_version.target_fingerprint)
        different_profile = parse(profile_doc(profile_id="v3-inference-2"))
        self.assertNotEqual(
            first.target_fingerprint,
            diagnosis(different_profile).target_fingerprint,
        )

    def test_diagnosis_dict_has_no_installed_version_claim(self):
        verdict = diagnosis(parse(profile_doc())).to_dict()
        self.assertEqual(verdict["identity_source"], "explicit_profile_plus_observed_diagnosis")
        self.assertEqual(verdict["server_version"], VERSION)
        self.assertNotIn("installed_version", verdict)
        # An arbitrary operator-bound version is accepted when observed: no
        # literal version number is privileged anywhere in the classifier.
        arbitrary = parse(profile_doc(accepted_versions=["9.9.9"]))
        self.assertEqual(diagnosis(arbitrary, server_version="9.9.9").state, target.READY)

    def test_execution_contract_ignores_unbound_asset_browser_defaults_only(self):
        profile = parse(profile_doc())
        before = object_info()
        after = copy.deepcopy(before)
        after["UnusedDatasetBrowser"] = {
            "input": {"required": {"folder": ["STRING", {"default": "input/yingxu"}]}}
        }
        self.assertNotEqual(
            diagnosis(profile, before).target_fingerprint,
            diagnosis(profile, after).target_fingerprint,
        )
        self.assertEqual(
            target.execution_contract_sha256(profile, before),
            target.execution_contract_sha256(profile, after),
        )
        after["KSampler"]["input"]["required"]["steps"] = ["INT", {"min": 2}]
        self.assertNotEqual(
            target.execution_contract_sha256(profile, before),
            target.execution_contract_sha256(profile, after),
        )

    def test_only_explicit_upload_picker_choices_are_excluded_without_mutation(self):
        profile = parse(profile_doc())
        before = object_info()
        before["LoadImage"]["input"]["required"]["image"].append({"image_upload": True})
        saved = copy.deepcopy(before)
        after = copy.deepcopy(before)
        after["LoadImage"]["input"]["required"]["image"][0].append("yingxu/new-owned-input.png")
        self.assertEqual(
            target.execution_contract_sha256(profile, before),
            target.execution_contract_sha256(profile, after),
        )
        self.assertEqual(before, saved)
        after["LoadImage"]["input"]["required"]["image"][1]["image_upload"] = False
        self.assertNotEqual(
            target.execution_contract_sha256(profile, before),
            target.execution_contract_sha256(profile, after),
        )
        unmarked = object_info()
        changed = copy.deepcopy(unmarked)
        changed["LoadImage"]["input"]["required"]["image"][0].append("different.png")
        self.assertNotEqual(
            target.execution_contract_sha256(profile, unmarked),
            target.execution_contract_sha256(profile, changed),
        )
        model_change = copy.deepcopy(before)
        model_change["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0].append(
            "new-model.safetensors"
        )
        self.assertNotEqual(
            target.execution_contract_sha256(profile, before),
            target.execution_contract_sha256(profile, model_change),
        )


class Flux2ProfileTests(unittest.TestCase):
    def document(self):
        return json.loads(
            (
                Path(__file__).resolve().parents[4]
                / "docs/examples/studio-comfy-flux2-profile.json"
            ).read_text(encoding="utf-8")
        )

    def test_example_is_disabled_until_observed_version_is_explicitly_bound(self):
        configured = parse(self.document())
        self.assertEqual(configured.version_policy, target.UNVERIFIED)
        self.assertFalse(
            target.execution_enabled(SimpleNamespace(studio_execution_confirmed=True), configured)
        )

    def test_models_are_verified_in_each_loader_role(self):
        document = self.document()
        document.update(version_policy=target.EXACT, accepted_versions=[VERSION])
        configured = parse(document)
        nodes = {cls: {"input": {"required": {}}} for cls in target.FLUX2_CAPABILITIES.values()}
        for cls, key, value in (
            ("UNETLoader", "unet_name", configured.workflow["diffusion_model"]),
            ("CLIPLoader", "clip_name", configured.workflow["text_encoder"]),
            ("VAELoader", "vae_name", configured.workflow["vae"]),
        ):
            nodes[cls]["input"]["required"][key] = [[value]]
        self.assertEqual(diagnosis(configured, nodes).state, target.READY)
        nodes["CLIPLoader"]["input"]["required"]["clip_name"] = [
            [configured.workflow["diffusion_model"]]
        ]
        verdict = diagnosis(configured, nodes)
        self.assertEqual(verdict.state, target.MISSING_MODELS)
        self.assertIn(configured.workflow["text_encoder"], verdict.missing_models)

    def test_missing_role_and_invalid_sampler_parameters_are_rejected(self):
        for field, value in (
            ("steps", 0),
            ("seed", True),
            ("cfg", float("nan")),
            ("clip_type", "stable_diffusion"),
            ("output_node", "8"),
        ):
            with self.subTest(field=field):
                document = self.document()
                document["workflow"][field] = value
                with self.assertRaises(ValueError):
                    parse(document)
        document = self.document()
        document["required_models"].pop()
        with self.assertRaises(ValueError):
            parse(document)


class ModelChoiceTests(unittest.TestCase):
    def test_only_real_object_info_yields_models(self):
        self.assertEqual(target.model_choices({}, "CheckpointLoaderSimple"), ())
        self.assertEqual(
            target.model_choices(object_info(), "CheckpointLoaderSimple"),
            ("other.safetensors", CHECKPOINT),
        )
        self.assertEqual(
            target.model_choices(
                {
                    "CheckpointLoaderSimple": {
                        "input": {"required": {"ckpt_name": ["COMBO", {"options": ["b", "a"]}]}}
                    }
                },
                "CheckpointLoaderSimple",
            ),
            ("a", "b"),
        )


if __name__ == "__main__":
    unittest.main()
