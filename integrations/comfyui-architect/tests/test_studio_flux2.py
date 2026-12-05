"""Synthetic target schemas validate a real API graph; no host/model calls."""

import unittest
from copy import deepcopy
from uuid import uuid4

from test_studio_compile import (
    _combo,
    _float,
    _int,
    binding,
    frozen_plan,
    input_name,
    object_info,
    profile,
)
from workflow_architect.studio_compile import canonical_digest, compile_execution


def flux_profile():
    configured = profile()
    configured.required_models = (
        "diffusion.safetensors",
        "text.safetensors",
        "vae.safetensors",
    )
    configured.workflow = {
        "template": "flux2_klein_reference",
        "diffusion_model": "diffusion.safetensors",
        "text_encoder": "text.safetensors",
        "vae": "vae.safetensors",
        "sampler": "euler",
        "steps": 4,
        "cfg": 1,
        "seed": 12345,
        "prompt_source": "copy_then_appearance",
        "output_node": "19",
        "weight_dtype": "default",
        "clip_type": "flux2",
        "clip_device": "default",
        "reference_megapixels": 1,
        "reference_resolution_steps": 1,
    }
    return configured


def flux_info(name):
    nodes = object_info(name)

    def node(inputs, outputs):
        return {"input": {"required": inputs}, "output": outputs}

    nodes.update(
        {
            "UNETLoader": node(
                {
                    "unet_name": _combo(["diffusion.safetensors"]),
                    "weight_dtype": _combo(["default"]),
                },
                ["MODEL"],
            ),
            "CLIPLoader": node(
                {
                    "clip_name": _combo(["text.safetensors"]),
                    "type": _combo(["flux2"]),
                    "device": _combo(["default"]),
                },
                ["CLIP"],
            ),
            "VAELoader": node({"vae_name": _combo(["vae.safetensors"])}, ["VAE"]),
            "ImageScaleToTotalPixels": node(
                {
                    "image": ["IMAGE"],
                    "upscale_method": _combo(["nearest-exact"]),
                    "megapixels": _float(1, 0.01, 16),
                    "resolution_steps": _int(1, 1, 256),
                },
                ["IMAGE"],
            ),
            "GetImageSize": node({"image": ["IMAGE"]}, ["INT", "INT", "INT"]),
            "ConditioningZeroOut": node(
                {"conditioning": ["CONDITIONING"]}, ["CONDITIONING"]
            ),
            "ReferenceLatent": node(
                {"conditioning": ["CONDITIONING"], "latent": ["LATENT"]},
                ["CONDITIONING"],
            ),
            "EmptyFlux2LatentImage": node(
                {
                    "width": _int(1024, 16, 8192),
                    "height": _int(1024, 16, 8192),
                    "batch_size": _int(1, 1, 64),
                },
                ["LATENT"],
            ),
            "Flux2Scheduler": node(
                {
                    "steps": _int(4, 1, 4096),
                    "width": _int(1024, 16, 8192),
                    "height": _int(1024, 16, 8192),
                },
                ["SIGMAS"],
            ),
            "RandomNoise": node({"noise_seed": _int(0, 0, 2**64 - 1)}, ["NOISE"]),
            "KSamplerSelect": node({"sampler_name": _combo(["euler"])}, ["SAMPLER"]),
            "CFGGuider": node(
                {
                    "model": ["MODEL"],
                    "positive": ["CONDITIONING"],
                    "negative": ["CONDITIONING"],
                    "cfg": _float(1, 0, 100),
                },
                ["GUIDER"],
            ),
            "SamplerCustomAdvanced": node(
                {
                    "noise": ["NOISE"],
                    "guider": ["GUIDER"],
                    "sampler": ["SAMPLER"],
                    "sigmas": ["SIGMAS"],
                    "latent_image": ["LATENT"],
                },
                ["LATENT", "LATENT"],
            ),
        }
    )
    return nodes


class Flux2CompilerTests(unittest.TestCase):
    def setUp(self):
        self.plan = frozen_plan()
        self.intent = uuid4()
        self.sha = self.plan["references"][0]["sha256"]
        self.name = input_name(self.intent, self.sha)
        self.nodes = flux_info(self.name)
        self.profile = flux_profile()
        self.binding = binding(self.plan, self.sha)

    def compile(self):
        return compile_execution(
            "image_inference",
            self.plan,
            self.nodes,
            self.name,
            self.intent,
            self.profile,
            self.binding,
        )

    def test_reference_and_inference_graph_are_bound_and_validated(self):
        result = self.compile()
        self.assertTrue(result["validation"]["execution_ready"])
        graph = result["api_prompt"]
        self.assertIs(type(graph["5"]["inputs"]["megapixels"]), float)
        self.assertIs(type(graph["16"]["inputs"]["cfg"]), float)
        self.assertEqual(graph["1"]["inputs"]["image"], self.name)
        self.assertEqual(graph["10"]["inputs"]["latent"], ["9", 0])
        self.assertEqual(graph["11"]["inputs"]["latent"], ["9", 0])
        self.assertEqual(graph["17"]["class_type"], "SamplerCustomAdvanced")
        self.assertEqual(
            graph["19"]["inputs"]["filename_prefix"], "yingxu/" + str(self.intent)
        )
        self.assertEqual(result["basis"]["output_spec"], self.plan["output_spec"])
        self.assertEqual(result["model_bindings"]["text_encoder"], "text.safetensors")
        self.assertFalse(result["connection_only"])

    def test_sampling_dimensions_follow_frozen_output_not_reference_megapixels(self):
        for width, height, expected in (
            (768, 768, {"width": 768, "height": 768}),
            (1600, 900, {"width": 1600, "height": 912}),
        ):
            with self.subTest(width=width, height=height):
                self.plan["output_spec"].update(width=width, height=height)
                result = self.compile()
                self.assertEqual(result["sampling_dimensions"], expected)
                self.assertEqual(result["basis"]["sampling_dimensions"], expected)
                for node in ("12", "13"):
                    self.assertEqual(
                        result["api_prompt"][node]["inputs"]["width"], expected["width"]
                    )
                    self.assertEqual(
                        result["api_prompt"][node]["inputs"]["height"],
                        expected["height"],
                    )
                self.assertEqual(result["basis"]["output_spec"]["height"], height)
                self.assertEqual(result["api_prompt"]["5"]["inputs"]["megapixels"], 1.0)

    def test_explicit_goal_route_uses_frozen_goal_and_excludes_marketing_copy(self):
        self.profile.workflow["prompt_source"] = "goal_then_appearance"
        self.plan["goal"] = "One top-view product on a plain white background."
        self.plan["copy"] = "UNVERIFIED MARKETING CLAIM"
        result = self.compile()
        text = result["api_prompt"]["7"]["inputs"]["text"]
        self.assertIn(self.plan["goal"], text)
        self.assertIn(self.plan["appearance_description"], text)
        self.assertIn(", ".join(self.plan["allowed_faces"]), text)
        self.assertNotIn(self.plan["copy"], text)
        self.assertTrue(result["goal_instruction_applied"])
        self.assertFalse(result["copy_instruction_applied"])
        first_hash = result["workflow_sha256"]
        self.plan["goal"] = "Different operator-approved production goal."
        self.assertNotEqual(self.compile()["workflow_sha256"], first_hash)
        self.plan["goal"] = "  "
        with self.assertRaisesRegex(ValueError, "confirmed_goal_and_appearance_required"):
            self.compile()

    def test_missing_or_wrong_role_models_refuse_compilation(self):
        self.nodes["CLIPLoader"]["input"]["required"]["clip_name"] = _combo(
            ["diffusion.safetensors"]
        )
        with self.assertRaisesRegex(ValueError, "flux2_target_choice_missing"):
            self.compile()

    def test_declared_image_upload_accepts_bound_subfolder_without_mutating_catalog(
        self,
    ):
        self.nodes["LoadImage"]["input"]["required"]["image"] = [
            ["unrelated-root-image.png"],
            {"image_upload": True},
        ]
        observed_sha = canonical_digest(self.nodes)
        result = self.compile()
        self.assertEqual(result["validation"]["bound_upload_input_nodes"], ["1"])
        self.assertEqual(
            result["validation"]["observed_object_info_sha256"], observed_sha
        )
        self.assertEqual(canonical_digest(self.nodes), observed_sha)
        self.nodes["LoadImage"]["input"]["required"]["image"][1]["image_upload"] = False
        with self.assertRaises(ValueError):
            self.compile()

    def test_upload_path_cannot_borrow_a_different_intent_namespace(self):
        self.name = input_name(uuid4(), self.sha)
        with self.assertRaisesRegex(ValueError, "input_namespace_not_bound_to_intent"):
            self.compile()

    def test_missing_node_and_invalid_numeric_profile_are_rejected(self):
        original = deepcopy(self.nodes)
        del self.nodes["ReferenceLatent"]
        with self.assertRaises(ValueError):
            self.compile()
        self.nodes = original
        self.profile.workflow["steps"] = 0
        with self.assertRaises(ValueError):
            self.compile()

    def test_selected_source_must_have_the_allowed_face_and_matching_frozen_bytes(self):
        front = deepcopy(self.plan["references"][0])
        back = deepcopy(front)
        back.update(asset_version_id=str(uuid4()), physical_face="BACK")
        self.plan["references"].append(back)
        self.binding["source_asset_version_id"] = back["asset_version_id"]
        with self.assertRaisesRegex(
            ValueError, "source_asset_version_not_in_frozen_plan"
        ):
            self.compile()
        self.binding["source_asset_version_id"] = front["asset_version_id"]
        self.plan["references"][0]["sha256"] = "0" * 64
        with self.assertRaisesRegex(
            ValueError, "source_asset_version_not_in_frozen_plan"
        ):
            self.compile()

    def test_mutable_binding_unconfirmed_reference_and_wrong_saver_are_rejected(self):
        self.binding["source_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            self.compile()
        self.binding["source_sha256"] = self.sha
        self.plan["references"][0]["confirmed"] = False
        with self.assertRaises(ValueError):
            self.compile()
        self.plan["references"][0]["confirmed"] = True
        self.profile.workflow["output_node"] = "8"
        with self.assertRaisesRegex(ValueError, "bound_output_node_mismatch"):
            self.compile()
