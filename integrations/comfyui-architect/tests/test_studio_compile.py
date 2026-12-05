"""Pure compile/validation regressions for the Studio execution adapter.

No host, no download, no inference. object_info is a synthetic, explicitly
declared target capability set so WorkflowValidator can genuinely validate the
compiled api_prompt (missing nodes/models must be refused, not fabricated).
"""

import hashlib
import json
import unittest
from types import SimpleNamespace
from uuid import uuid4

from workflow_architect.studio_compile import (
    IMAGE_INFERENCE,
    canonical_digest,
    compile_connection_test,
    compile_execution,
    compile_image_inference,
)

CHECKPOINT = "v3-product-base.safetensors"
SAMPLER = "euler"
SCHEDULER = "normal"


def _combo(options):
    # ComfyUI /object_info COMBO input shape.
    return [list(options), {"default": options[0]}]


def _int(default, minimum, maximum):
    return ["INT", {"default": default, "min": minimum, "max": maximum}]


def _float(default, minimum, maximum):
    return ["FLOAT", {"default": default, "min": minimum, "max": maximum}]


def object_info(input_name):
    """A minimal but real-shaped target capability set for the inference route."""
    return {
        "LoadImage": {
            "input": {"required": {"image": _combo([input_name])}},
            "output": ["IMAGE", "MASK"],
            "output_name": ["IMAGE", "MASK"],
        },
        "CheckpointLoaderSimple": {
            "input": {
                "required": {"ckpt_name": _combo([CHECKPOINT, "other.safetensors"])}
            },
            "output": ["MODEL", "CLIP", "VAE"],
        },
        "CLIPTextEncode": {
            "input": {
                "required": {"text": ["STRING", {"multiline": True}], "clip": ["CLIP"]}
            },
            "output": ["CONDITIONING"],
        },
        "VAEEncode": {
            "input": {"required": {"pixels": ["IMAGE"], "vae": ["VAE"]}},
            "output": ["LATENT"],
        },
        "KSampler": {
            "input": {
                "required": {
                    "model": ["MODEL"],
                    "positive": ["CONDITIONING"],
                    "negative": ["CONDITIONING"],
                    "latent_image": ["LATENT"],
                    "seed": _int(0, 0, 2**31 - 1),
                    "steps": _int(20, 1, 10000),
                    "cfg": _float(7.0, 0.0, 100.0),
                    "sampler_name": _combo([SAMPLER, "ddim"]),
                    "scheduler": _combo([SCHEDULER, "karras"]),
                    "denoise": _float(0.55, 0.0, 1.0),
                }
            },
            "output": ["LATENT"],
        },
        "VAEDecode": {
            "input": {"required": {"samples": ["LATENT"], "vae": ["VAE"]}},
            "output": ["IMAGE"],
        },
        "SaveImage": {
            "input": {
                "required": {
                    "images": ["IMAGE"],
                    "filename_prefix": ["STRING", {"default": "ComfyUI"}],
                }
            },
            "output": [],
            "output_node": True,
        },
    }


def frozen_plan():
    return {
        "schema_version": 1,
        "route": "comfyui",
        "sku_id": str(uuid4()),
        "project_id": str(uuid4()),
        "slot_id": str(uuid4()),
        "goal": "Evidence-bound product main image",
        "copy": "Confirmed copy text",
        "appearance_description": "Confirmed red cube, front face",
        "allowed_faces": ["FRONT"],
        "output_spec": {
            "width": 256,
            "height": 256,
            "format": "png",
            "max_bytes": 3_000_000,
        },
        "marketplace": "US",
        "language": "en",
        "image_use": "MAIN",
        "facts": [
            {
                "id": str(uuid4()),
                "fact_key": "appearance",
                "revision": 1,
                "value": "Confirmed red cube",
                "status": "confirmed",
            }
        ],
        "references": [
            {
                "id": str(uuid4()),
                "asset_version_id": str(uuid4()),
                "sha256": hashlib.sha256(b"source").hexdigest(),
                "role": "product",
                "physical_face": "FRONT",
                "confirmed": True,
            }
        ],
    }


def profile():
    return SimpleNamespace(
        profile_id="v3-inference-1",
        profile_sha256=hashlib.sha256(b"profile").hexdigest(),
        required_capabilities={
            "image_loader": "LoadImage",
            "checkpoint_loader": "CheckpointLoaderSimple",
            "text_encoder": "CLIPTextEncode",
            "sampler": "KSampler",
            "vae_encode": "VAEEncode",
            "vae_decode": "VAEDecode",
            "image_saver": "SaveImage",
        },
        required_models=(CHECKPOINT,),
        workflow={
            "checkpoint": CHECKPOINT,
            "sampler": SAMPLER,
            "scheduler": SCHEDULER,
            "steps": 20,
            "cfg": 7.0,
            "denoise": 0.55,
            "seed": 12345,
            "negative_prompt": "watermark, text, extra parts",
            "prompt_source": "copy_then_appearance",
            "output_node": "8",
        },
    )


def binding(plan, input_sha):
    return {
        "plan_id": str(uuid4()),
        "plan_revision": 1,
        "plan_sha256": hashlib.sha256(b"plan").hexdigest(),
        "source_asset_version_id": plan["references"][0]["asset_version_id"],
        "source_sha256": input_sha,
        "profile_id": "v3-inference-1",
        "profile_sha256": hashlib.sha256(b"profile").hexdigest(),
    }


def input_name(intent_id, input_sha):
    return "yingxu/" + str(intent_id) + "/" + input_sha + ".png"


class ConnectionTestScope(unittest.TestCase):
    def test_connection_only_never_claims_generation(self):
        intent = uuid4()
        sha = hashlib.sha256(b"source-bytes").hexdigest()
        name = input_name(intent, sha)
        info = {
            "LoadImage": {
                "input": {"required": {"image": _combo([name])}},
                "output": ["IMAGE", "MASK"],
            },
            "SaveImage": {
                "input": {
                    "required": {
                        "images": ["IMAGE"],
                        "filename_prefix": ["STRING", {"default": "ComfyUI"}],
                    }
                },
                "output": [],
                "output_node": True,
            },
        }
        plan = frozen_plan()
        compiled = compile_connection_test(plan, info, name, intent)
        self.assertTrue(compiled["validation"]["execution_ready"])
        self.assertTrue(compiled["connection_only"])
        self.assertFalse(compiled["real_model_execution"])
        self.assertEqual(compiled["inference_nodes"], [])
        self.assertFalse(compiled["appearance_instruction_applied"])
        self.assertEqual(compiled["api_prompt"]["1"]["inputs"]["image"], name)
        self.assertNotIn("KSampler", json.dumps(compiled["api_prompt"]))

    def test_connection_test_rejects_missing_saver_and_mutable_input(self):
        intent = uuid4()
        sha = hashlib.sha256(b"x").hexdigest()
        name = input_name(intent, sha)
        info = {
            "LoadImage": {
                "input": {"required": {"image": _combo([name])}},
                "output": ["IMAGE", "MASK"],
            }
        }
        with self.assertRaisesRegex(ValueError, "target_template_validation_failed"):
            compile_connection_test(frozen_plan(), info, name, intent)
        with self.assertRaisesRegex(ValueError, "content_addressed"):
            compile_connection_test(
                frozen_plan(), object_info(name), "mutable.png", intent
            )


class InferenceCompile(unittest.TestCase):
    def test_goal_route_reaches_checkpoint_encoder_without_marketing_copy(self):
        intent = uuid4()
        plan = frozen_plan()
        sha = plan["references"][0]["sha256"]
        name = input_name(intent, sha)
        configured = profile()
        configured.workflow["prompt_source"] = "goal_then_appearance"
        plan["copy"] = "UNVERIFIED CLAIM"
        compiled = compile_image_inference(
            plan, object_info(name), name, intent, configured, binding(plan, sha)
        )
        text = compiled["api_prompt"]["3"]["inputs"]["text"]
        self.assertIn(plan["goal"], text)
        self.assertNotIn(plan["copy"], text)
        self.assertTrue(compiled["goal_instruction_applied"])
        self.assertFalse(compiled["copy_instruction_applied"])

    def _compile(self):
        intent = uuid4()
        sha = hashlib.sha256(b"source").hexdigest()
        name = input_name(intent, sha)
        info = object_info(name)
        plan = frozen_plan()
        return compile_image_inference(
            plan, info, name, intent, profile(), binding(plan, sha)
        )

    def test_compiles_a_real_inference_workflow(self):
        compiled = self._compile()
        classes = {n["class_type"] for n in compiled["api_prompt"].values()}
        self.assertIn("KSampler", classes)
        self.assertIn("CheckpointLoaderSimple", classes)
        sampler = next(
            n for n in compiled["api_prompt"].values() if n["class_type"] == "KSampler"
        )
        self.assertIs(type(sampler["inputs"]["cfg"]), float)
        self.assertIs(type(sampler["inputs"]["denoise"]), float)
        self.assertTrue(compiled["validation"]["execution_ready"])
        self.assertEqual(compiled["execution_kind"], IMAGE_INFERENCE)
        self.assertTrue(compiled["real_model_execution"])
        self.assertFalse(compiled["connection_only"])
        self.assertTrue(compiled["appearance_instruction_applied"])
        self.assertTrue(compiled["copy_instruction_applied"])
        self.assertEqual(
            compiled["workflow_sha256"], canonical_digest(compiled["api_prompt"])
        )
        self.assertEqual(compiled["api_prompt"]["2"]["inputs"]["ckpt_name"], CHECKPOINT)

    def test_binding_is_immutable_and_evidence_driven(self):
        compiled = self._compile()
        basis = compiled["basis"]
        self.assertEqual(basis["output_spec"]["width"], 256)
        self.assertEqual(basis["allowed_faces"], ["FRONT"])
        self.assertEqual(basis["facts"][0]["status"], "confirmed")
        self.assertEqual(basis["references"][0]["role"], "product")
        self.assertEqual(
            basis["model_byte_identity"], "unverified_name_only_no_download"
        )
        self.assertEqual(basis["input_sha256"], compiled["basis"]["source_sha256"])
        self.assertEqual(compiled["basis_sha256"], canonical_digest(basis))
        # The positive instruction comes only from confirmed frozen evidence.
        prompt_text = compiled["api_prompt"]["3"]["inputs"]["text"]
        self.assertIn("Confirmed red cube", prompt_text)
        self.assertIn("Confirmed copy text", prompt_text)

    def test_missing_model_or_node_is_refused_not_fabricated(self):
        intent = uuid4()
        sha = hashlib.sha256(b"source").hexdigest()
        name = input_name(intent, sha)
        plan = frozen_plan()
        b = binding(plan, sha)
        info = object_info(name)
        del info["KSampler"]
        with self.assertRaisesRegex(ValueError, "missing_required_node"):
            compile_image_inference(plan, info, name, intent, profile(), b)
        info2 = object_info(name)
        info2["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"] = _combo(
            ["only-other.safetensors"]
        )
        with self.assertRaisesRegex(ValueError, "bound_model_not_verifiable_on_target"):
            compile_image_inference(plan, info2, name, intent, profile(), b)

    def test_unconfirmed_fact_or_missing_spec_is_refused(self):
        intent = uuid4()
        sha = hashlib.sha256(b"q").hexdigest()
        name = input_name(intent, sha)
        plan = frozen_plan()
        plan["facts"][0]["status"] = "unknown"
        with self.assertRaisesRegex(ValueError, "unconfirmed_fact"):
            compile_image_inference(
                plan, object_info(name), name, intent, profile(), binding(plan, sha)
            )
        plan = frozen_plan()
        plan["output_spec"].pop("max_bytes")
        with self.assertRaisesRegex(ValueError, "output_spec_incomplete"):
            compile_image_inference(
                plan, object_info(name), name, intent, profile(), binding(plan, sha)
            )

    def test_dispatch_rejects_unknown_kind(self):
        intent = uuid4()
        sha = hashlib.sha256(b"source").hexdigest()
        name = input_name(intent, sha)
        plan = frozen_plan()
        with self.assertRaisesRegex(ValueError, "unsupported_execution_kind"):
            compile_execution(
                "bogus",
                plan,
                object_info(name),
                name,
                intent,
                profile(),
                binding(plan, sha),
            )
        dispatched = compile_execution(
            "connection_test",
            plan,
            object_info(name),
            name,
            intent,
            profile(),
            binding(plan, sha),
        )
        self.assertTrue(dispatched["connection_only"])


if __name__ == "__main__":
    unittest.main()
