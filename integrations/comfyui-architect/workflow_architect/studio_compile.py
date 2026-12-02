"""Thin, pure-Python Studio workflow compiler adapter.

Two explicitly separate routes, deliberately NOT conflated:

* ``compile_connection_test`` -- LoadImage -> SaveImage only. ``connection_only``,
  ``real_model_execution=false``. Validates transport, upload/readback, history
  and recovery. It is NOT a generation route and must never be labelled as one.
* ``compile_image_inference`` -- a constrained img2img workflow that genuinely
  contains model inference (CheckpointLoaderSimple -> CLIPTextEncode x2 ->
  VAEEncode -> KSampler -> VAEDecode -> SaveImage). It only compiles a route the
  target's real /object_info can actually validate, with an operator-bound
  workflow/model profile. Nothing is downloaded, no inference is executed here,
  and no non-existent node, model or byte hash is fabricated.

Compilation/validation reuses the architect's ``CapabilityRegistry`` and
``WorkflowValidator`` only; it deliberately does NOT import the extension's
routes, service, credentials or planner, so no extension route is registered
and no host call is made by this module.

The canonical digest matches ``visual_platform.providers.comfyui.digest`` so a
worker can re-verify history prompt bytes against ``workflow_sha256`` without
importing project code into this package.
"""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from uuid import UUID

from .registry import CapabilityRegistry
from .validator import WorkflowValidator

_CONTENT_ADDRESSED = re.compile(r"yingxu/[0-9a-f-]{36}/[0-9a-f]{64}\.png")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
CONNECTION_TEST = "connection_test"
IMAGE_INFERENCE = "image_inference"

# Node classes that carry actual model inference (as opposed to I/O/scaling).
INFERENCE_NODE_CLASSES = (
    "CheckpointLoaderSimple",
    "CLIPTextEncode",
    "VAEEncode",
    "KSampler",
    "VAEDecode",
)


def canonical_digest(document):
    """Byte-stable sha256 identical to comfyui.digest (no ensure_ascii override)."""
    return hashlib.sha256(
        json.dumps(
            document, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def _require(condition, code):
    if not condition:
        raise ValueError(code)


def goal_appearance_instruction(frozen):
    """Only frozen production intent and evidence; never promote copy to fact."""
    goal = str(frozen["goal"]).strip()
    appearance = str(frozen["appearance_description"]).strip()
    _require(bool(goal) and bool(appearance), "confirmed_goal_and_appearance_required")
    return "\n".join(
        (
            "Production goal: " + goal,
            "Confirmed product appearance: " + appearance,
            "Allowed visible product faces: " + ", ".join(frozen["allowed_faces"]),
            (
                "Preserve the reference product silhouette, proportions, parts and printed markings. "
                "Do not invent unseen faces, extra parts, packaging or printed text."
            ),
        )
    )


def _validate_frozen_plan(plan, intent_id, input_name):
    """Bind and validate the immutable evidence a compiled workflow rests on."""
    _require(isinstance(plan, dict), "frozen_evidence_plan_required")
    try:
        UUID(str(intent_id))
    except (ValueError, AttributeError, TypeError):
        raise ValueError("valid_intent_uuid_required") from None
    _require(
        isinstance(input_name, str) and _CONTENT_ADDRESSED.fullmatch(input_name),
        "content_addressed_input_required",
    )
    _require(
        input_name.split("/")[1] == str(intent_id),
        "input_namespace_not_bound_to_intent",
    )
    _require(plan.get("route") == "comfyui", "comfy_plan_required")

    for key in (
        "sku_id",
        "project_id",
        "slot_id",
        "output_spec",
        "goal",
        "copy",
        "allowed_faces",
        "facts",
        "references",
        "appearance_description",
    ):
        _require(plan.get(key) is not None, "frozen_evidence_plan_incomplete:" + key)

    spec = plan["output_spec"]
    _require(isinstance(spec, dict), "output_spec_required")
    for key in ("width", "height", "format", "max_bytes"):
        _require(spec.get(key) is not None, "output_spec_incomplete:" + key)

    faces = plan["allowed_faces"]
    _require(
        isinstance(faces, list) and faces and all(isinstance(f, str) for f in faces),
        "allowed_faces_required",
    )

    facts = plan["facts"]
    _require(isinstance(facts, list) and facts, "confirmed_facts_required")
    for fact in facts:
        _require(
            isinstance(fact, dict) and fact.get("status") == "confirmed",
            "unconfirmed_fact_in_frozen_plan",
        )
        for key in ("id", "fact_key", "revision", "value"):
            _require(fact.get(key) is not None, "fact_binding_incomplete:" + key)

    refs = plan["references"]
    _require(isinstance(refs, list) and refs, "confirmed_references_required")
    product_faces = set()
    for ref in refs:
        _require(isinstance(ref, dict), "invalid_reference_binding")
        for key in (
            "id",
            "asset_version_id",
            "sha256",
            "role",
            "physical_face",
            "confirmed",
        ):
            _require(ref.get(key) is not None, "reference_binding_incomplete:" + key)
        _require(_HEX64.fullmatch(str(ref["sha256"])), "reference_sha256_invalid")
        if ref["role"] == "product" and ref["confirmed"]:
            product_faces.add(ref["physical_face"])
    _require(
        bool(product_faces & set(faces)), "confirmed_product_face_not_in_allowed_faces"
    )
    return {
        "sku_id": str(plan["sku_id"]),
        "project_id": str(plan["project_id"]),
        "slot_id": str(plan["slot_id"]),
        "goal": str(plan["goal"]),
        "copy": str(plan["copy"]),
        "appearance_description": str(plan["appearance_description"]),
        "allowed_faces": list(faces),
        "output_spec": dict(spec),
        "output_spec_revision": plan.get("output_spec_revision", 1),
        "marketplace": plan.get("marketplace"),
        "language": plan.get("language"),
        "image_use": plan.get("image_use"),
        "facts": [
            {
                "id": str(f["id"]),
                "fact_key": f["fact_key"],
                "revision": f["revision"],
                "value": f["value"],
                "status": f["status"],
            }
            for f in facts
        ],
        "references": [
            {
                "id": str(r["id"]),
                "asset_version_id": str(r["asset_version_id"]),
                "sha256": r["sha256"],
                "role": r["role"],
                "physical_face": r["physical_face"],
                "confirmed": r["confirmed"],
            }
            for r in refs
        ],
    }


def _validate_binding(binding, input_name, plan):
    """Validate the intent/plan/asset version bindings supplied by the worker."""
    _require(isinstance(binding, dict), "execution_binding_required")
    for key in (
        "plan_id",
        "plan_revision",
        "plan_sha256",
        "source_asset_version_id",
        "source_sha256",
        "profile_id",
        "profile_sha256",
    ):
        _require(binding.get(key), "execution_binding_incomplete:" + key)
    _require(_HEX64.fullmatch(str(binding["plan_sha256"])), "plan_sha256_invalid")
    _require(_HEX64.fullmatch(str(binding["profile_sha256"])), "profile_sha256_invalid")
    _require(_HEX64.fullmatch(str(binding["source_sha256"])), "source_sha256_invalid")
    input_sha = input_name.rsplit("/", 1)[-1].removesuffix(".png")
    _require(
        input_sha == binding["source_sha256"], "input_bytes_not_bound_to_source_asset"
    )
    # The source asset version must be one of the frozen, confirmed references.
    bound = {
        r["asset_version_id"]
        for r in plan["references"]
        if r["role"] == "product"
        and r["confirmed"]
        and r["physical_face"] in plan["allowed_faces"]
        and r["physical_face"] != "UNKNOWN"
        and r["sha256"] == binding["source_sha256"]
    }
    _require(
        str(binding["source_asset_version_id"]) in bound,
        "source_asset_version_not_in_frozen_plan",
    )
    return {
        "plan_id": str(binding["plan_id"]),
        "plan_revision": binding["plan_revision"],
        "plan_sha256": binding["plan_sha256"],
        "source_asset_version_id": str(binding["source_asset_version_id"]),
        "source_sha256": binding["source_sha256"],
        "profile_id": binding["profile_id"],
        "profile_sha256": binding["profile_sha256"],
        "role": "product",
    }


def _compiled_validation(prompt, object_info):
    """Validate via the architect's real capability registry + validator."""
    _require(isinstance(object_info, dict) and object_info, "object_info_required")
    validation_info = object_info
    bound_uploads = []
    # ComfyUI LoadImage validates uploaded paths via VALIDATE_INPUTS; its
    # image_upload picker lists only root files, not owned upload subfolders.
    # Augment only that declared upload input for this already bound path.
    # Never mutate the observed catalog or relax other enum/node constraints.
    for node_id, node in prompt.items():
        if node.get("class_type") != "LoadImage":
            continue
        image = node.get("inputs", {}).get("image")
        definition = (
            object_info.get("LoadImage", {})
            .get("input", {})
            .get("required", {})
            .get("image")
        )
        if (
            isinstance(image, str)
            and _CONTENT_ADDRESSED.fullmatch(image)
            and isinstance(definition, (list, tuple))
            and len(definition) > 1
            and isinstance(definition[0], (list, tuple))
            and isinstance(definition[1], dict)
            and definition[1].get("image_upload") is True
            and image not in definition[0]
        ):
            if validation_info is object_info:
                validation_info = deepcopy(object_info)
            validation_info["LoadImage"]["input"]["required"]["image"] = [
                [*definition[0], image],
                *definition[1:],
            ]
            bound_uploads.append(node_id)
    registry = CapabilityRegistry().refresh(validation_info)
    report = WorkflowValidator().validate_compiled(
        {
            "api_prompt": prompt,
            "draft": False,
            "ui_workflow": {
                "extra": {"workflow_architect": {"manual_review_required": True}}
            },
        },
        registry,
    )
    data = report.to_dict()
    data["observed_object_info_sha256"] = canonical_digest(object_info)
    data["bound_upload_input_nodes"] = bound_uploads
    data["bound_upload_readback_required"] = bool(bound_uploads)
    _require(
        data["execution_ready"],
        "target_template_validation_failed:"
        + ",".join(e["code"] for e in data["errors"]),
    )
    return data


def compile_connection_test(plan, object_info, input_name, intent_id, binding=None):
    """Connection-only transport test. Explicitly NOT a generative route."""
    _validate_frozen_plan(plan, intent_id, input_name)
    prompt = {
        "1": {"class_type": "LoadImage", "inputs": {"image": input_name}},
        "2": {
            "class_type": "SaveImage",
            "inputs": {
                "images": ["1", 0],
                "filename_prefix": "yingxu/" + str(intent_id),
            },
        },
    }
    validation = _compiled_validation(prompt, object_info)
    result = {
        "api_prompt": prompt,
        "workflow_sha256": canonical_digest(prompt),
        "plan_sha256": canonical_digest(plan),
        "execution_kind": CONNECTION_TEST,
        "connection_only": True,
        "real_model_execution": False,
        "inference_nodes": [],
        "appearance_instruction_applied": False,
        "copy_instruction_applied": False,
        "output_node_id": "2",
        "model_bindings": {},
        "model_byte_identity": "not_applicable_no_model_used",
        "notice": "LoadImage->SaveImage validates transport/upload/readback/history/recovery "
        "only. No redraw, no model inference, no quality claim, NOT a generation route.",
        "validation": validation,
    }
    if binding is not None:
        _validate_binding(
            binding, input_name, _validate_frozen_plan(plan, intent_id, input_name)
        )
    return result


def _combo_choices(object_info, class_type, name):
    node = object_info.get(class_type)
    if not isinstance(node, dict):
        return ()
    root = node.get("input", {})
    if not isinstance(root, dict):
        return ()
    for group in ("required", "optional"):
        spec = root.get(group, {}) if isinstance(root.get(group, {}), dict) else {}
        definition = spec.get(name)
        if isinstance(definition, (list, tuple)) and definition:
            first = definition[0]
            if isinstance(first, (list, tuple)):
                return tuple(str(item) for item in first)
            if (
                isinstance(first, str)
                and len(definition) > 1
                and isinstance(definition[1], dict)
            ):
                return tuple(str(item) for item in definition[1].get("options", ()))
    return ()


def compile_image_inference(plan, object_info, input_name, intent_id, profile, binding):
    """Compile a genuinely inferential, evidence-bound img2img workflow.

    ``profile`` is an operator-bound object exposing ``workflow`` (checkpoint,
    sampler, scheduler, steps, cfg, denoise, seed, negative_prompt,
    prompt_source, output_node), ``required_capabilities``, ``required_models``,
    ``profile_id`` and ``profile_sha256``. Missing nodes/models or an unverifiable
    capability make the route explicitly non-executable; nothing is invented.
    """
    frozen = _validate_frozen_plan(plan, intent_id, input_name)
    bound = _validate_binding(binding, input_name, frozen)
    _require(isinstance(object_info, dict) and object_info, "object_info_required")

    workflow = getattr(profile, "workflow", None)
    if workflow is None and isinstance(profile, dict):
        workflow = profile.get("workflow")
    _require(isinstance(workflow, dict), "bound_workflow_profile_required")

    capabilities = getattr(profile, "required_capabilities", None) or {}
    classes = (
        {name: cls for name, cls in capabilities.items()}
        if capabilities
        else {
            "image_loader": "LoadImage",
            "checkpoint_loader": "CheckpointLoaderSimple",
            "text_encoder": "CLIPTextEncode",
            "sampler": "KSampler",
            "vae_encode": "VAEEncode",
            "vae_decode": "VAEDecode",
            "image_saver": "SaveImage",
        }
    )
    for name, cls in classes.items():
        _require(cls in object_info, "missing_required_node:" + name + ":" + cls)

    loader = classes["checkpoint_loader"]
    checkpoint = workflow["checkpoint"]
    model_choices = _combo_choices(object_info, loader, "ckpt_name")
    _require(
        checkpoint in model_choices,
        "bound_model_not_verifiable_on_target:" + checkpoint,
    )
    required_models = getattr(profile, "required_models", None) or ()
    for model in required_models:
        _require(
            model in model_choices, "required_model_not_verifiable_on_target:" + model
        )

    sampler_choices = _combo_choices(object_info, classes["sampler"], "sampler_name")
    scheduler_choices = _combo_choices(object_info, classes["sampler"], "scheduler")
    _require(workflow["sampler"] in sampler_choices, "bound_sampler_not_on_target")
    _require(
        workflow["scheduler"] in scheduler_choices, "bound_scheduler_not_on_target"
    )

    # Positive instruction comes only from confirmed, frozen evidence; it is
    # never derived from the output or from an unconfirmed claim.
    if workflow["prompt_source"] == "copy_then_appearance":
        instruction = " | ".join(
            part
            for part in (
                str(frozen["copy"]).strip(),
                str(frozen["appearance_description"]).strip(),
            )
            if part
        )
    elif workflow["prompt_source"] == "appearance_only":
        instruction = str(frozen["appearance_description"]).strip()
    elif workflow["prompt_source"] == "goal_then_appearance":
        instruction = goal_appearance_instruction(frozen)
    else:
        raise ValueError("unsupported_prompt_source")
    _require(bool(instruction), "confirmed_appearance_instruction_required")

    prefix = "yingxu/" + str(intent_id)
    prompt = {
        "1": {"class_type": classes["image_loader"], "inputs": {"image": input_name}},
        "2": {"class_type": loader, "inputs": {"ckpt_name": checkpoint}},
        "3": {
            "class_type": classes["text_encoder"],
            "inputs": {
                "text": instruction,
                "clip": ["2", 1],
            },
        },
        "4": {
            "class_type": classes["text_encoder"],
            "inputs": {
                "text": workflow["negative_prompt"],
                "clip": ["2", 1],
            },
        },
        "5": {
            "class_type": classes["vae_encode"],
            "inputs": {
                "pixels": ["1", 0],
                "vae": ["2", 2],
            },
        },
        "6": {
            "class_type": classes["sampler"],
            "inputs": {
                "model": ["2", 0],
                "positive": ["3", 0],
                "negative": ["4", 0],
                "latent_image": ["5", 0],
                "seed": workflow["seed"],
                "steps": workflow["steps"],
                "cfg": float(workflow["cfg"]),
                "sampler_name": workflow["sampler"],
                "scheduler": workflow["scheduler"],
                "denoise": float(workflow["denoise"]),
            },
        },
        "7": {
            "class_type": classes["vae_decode"],
            "inputs": {
                "samples": ["6", 0],
                "vae": ["2", 2],
            },
        },
        "8": {
            "class_type": classes["image_saver"],
            "inputs": {
                "images": ["7", 0],
                "filename_prefix": prefix,
            },
        },
    }
    validation = _compiled_validation(prompt, object_info)
    workflow_sha256 = canonical_digest(prompt)
    output_node_id = _saver_node_id(
        prompt, classes["image_saver"], workflow["output_node"]
    )

    basis = {
        **frozen,
        **bound,
        "intent_id": str(intent_id),
        "execution_kind": IMAGE_INFERENCE,
        "input_name": input_name,
        "input_sha256": input_name.rsplit("/", 1)[-1].removesuffix(".png"),
        "workflow_sha256": workflow_sha256,
        "model_bindings": {"ckpt_name": checkpoint},
        # Model bytes are NOT downloaded here; only the name verified in the
        # target's real /object_info is bound. No fabricated byte hash.
        "model_byte_identity": "unverified_name_only_no_download",
        "output_spec_enforced_at": "candidate_registration",
        "platform_rule_status": "unverified_manual_review_required",
    }
    return {
        "api_prompt": prompt,
        "workflow_sha256": workflow_sha256,
        "plan_sha256": canonical_digest(plan),
        "basis_sha256": canonical_digest(basis),
        "basis": basis,
        "execution_kind": IMAGE_INFERENCE,
        "connection_only": False,
        "real_model_execution": True,
        "inference_nodes": [
            c
            for c in INFERENCE_NODE_CLASSES
            if c in {n["class_type"] for n in prompt.values()}
        ],
        "appearance_instruction_applied": True,
        "goal_instruction_applied": workflow["prompt_source"] == "goal_then_appearance",
        "copy_instruction_applied": workflow["prompt_source"] == "copy_then_appearance",
        "output_node_id": output_node_id,
        "model_bindings": {"ckpt_name": checkpoint},
        "model_byte_identity": "unverified_name_only_no_download",
        "notice": "Compiled (not executed) img2img inference workflow with a real KSampler "
        "step, bound to immutable plan/fact/asset/role/face/output-spec evidence. "
        "Output still requires size/type/hash checks, private receipt capture and "
        "manual review; compilation never equals quality approval.",
        "validation": validation,
    }


def _saver_node_id(prompt, saver_class, bound_node):
    """Derive the single real saver node from the compiled prompt and match the bound id."""
    savers = [
        node_id
        for node_id, node in prompt.items()
        if node.get("class_type") == saver_class
    ]
    _require(len(savers) == 1, "exactly_one_save_node_required")
    _require(str(bound_node) == savers[0], "bound_output_node_mismatch")
    return savers[0]


def compile_execution(
    execution_kind, plan, object_info, input_name, intent_id, profile, binding
):
    """Single dispatch entry; refuses any unknown execution kind."""
    if execution_kind == CONNECTION_TEST:
        return compile_connection_test(
            plan, object_info, input_name, intent_id, binding
        )
    if execution_kind == IMAGE_INFERENCE:
        if getattr(profile, "workflow", {}).get("template") == "flux2_klein_reference":
            from .studio_flux2 import compile_flux2_reference

            return compile_flux2_reference(
                plan, object_info, input_name, intent_id, profile, binding
            )
        return compile_image_inference(
            plan, object_info, input_name, intent_id, profile, binding
        )
    raise ValueError("unsupported_execution_kind:" + str(execution_kind))
