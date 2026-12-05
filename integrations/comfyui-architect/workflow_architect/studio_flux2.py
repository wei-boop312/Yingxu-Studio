"""Pure Flux2 Klein reference-image API compiler; no host calls or model loading.

Graph structure adapted from Comfy-Org/workflow_templates at
e0f557447323530e50be99fc3b2208a275d9ae78, single-reference subgraph of
templates/image_flux2_klein_image_edit_4b_distilled.json (MIT).
See docs/provenance/studio-flux2-workflow.json and the retained upstream license.
The UI template itself is not submitted: this builds a bound API graph and
validates every node/input against the supplied target object_info.
"""

from .studio_compile import (
    IMAGE_INFERENCE,
    _combo_choices,
    _compiled_validation,
    _require,
    _saver_node_id,
    _validate_binding,
    _validate_frozen_plan,
    canonical_digest,
    goal_appearance_instruction,
)


def compile_flux2_reference(plan, object_info, input_name, intent_id, profile, binding):
    frozen = _validate_frozen_plan(plan, intent_id, input_name)
    bound = _validate_binding(binding, input_name, frozen)
    workflow = profile.workflow
    _require(
        workflow.get("template") == "flux2_klein_reference", "flux2_template_required"
    )
    for cls, field, value in (
        ("UNETLoader", "unet_name", workflow["diffusion_model"]),
        ("UNETLoader", "weight_dtype", workflow["weight_dtype"]),
        ("CLIPLoader", "clip_name", workflow["text_encoder"]),
        ("CLIPLoader", "type", workflow["clip_type"]),
        ("CLIPLoader", "device", workflow["clip_device"]),
        ("VAELoader", "vae_name", workflow["vae"]),
        ("KSamplerSelect", "sampler_name", workflow["sampler"]),
    ):
        _require(
            value in _combo_choices(object_info, cls, field),
            "flux2_target_choice_missing:" + cls + ":" + field,
        )
    _require(workflow["clip_type"] == "flux2", "flux2_encoder_type_required")
    model_bindings = {
        key: workflow[key] for key in ("diffusion_model", "text_encoder", "vae")
    }
    _require(
        set(profile.required_models) == set(model_bindings.values()),
        "flux2_model_binding_mismatch",
    )
    instruction = str(frozen["appearance_description"]).strip()
    if workflow["prompt_source"] == "copy_then_appearance":
        instruction = " | ".join(
            part for part in (str(frozen["copy"]).strip(), instruction) if part
        )
    elif workflow["prompt_source"] == "goal_then_appearance":
        instruction = goal_appearance_instruction(frozen)
    else:
        _require(
            workflow["prompt_source"] == "appearance_only", "invalid_prompt_source"
        )
    _require(instruction, "confirmed_instruction_required")

    def node(cls, **inputs):
        return {"class_type": cls, "inputs": inputs}

    # Reference encoding follows the pinned single-reference graph. Sampling
    # dimensions come from the FROZEN output spec, not the conditioning image.
    # Flux2 requires a 16px latent grid; disclose any small upward rounding and
    # retain exact final delivery dimensions in candidate registration.
    sampling = {
        key: ((frozen["output_spec"][key] + 15) // 16) * 16
        for key in ("width", "height")
    }
    prompt = {
        "1": node("LoadImage", image=input_name),
        "2": node(
            "UNETLoader",
            unet_name=workflow["diffusion_model"],
            weight_dtype=workflow["weight_dtype"],
        ),
        "3": node(
            "CLIPLoader",
            clip_name=workflow["text_encoder"],
            type=workflow["clip_type"],
            device=workflow["clip_device"],
        ),
        "4": node("VAELoader", vae_name=workflow["vae"]),
        "5": node(
            "ImageScaleToTotalPixels",
            image=["1", 0],
            upscale_method="nearest-exact",
            megapixels=float(workflow["reference_megapixels"]),
            resolution_steps=workflow["reference_resolution_steps"],
        ),
        "6": node("GetImageSize", image=["5", 0]),
        "7": node("CLIPTextEncode", clip=["3", 0], text=instruction),
        "8": node("ConditioningZeroOut", conditioning=["7", 0]),
        "9": node("VAEEncode", pixels=["5", 0], vae=["4", 0]),
        "10": node("ReferenceLatent", conditioning=["7", 0], latent=["9", 0]),
        "11": node("ReferenceLatent", conditioning=["8", 0], latent=["9", 0]),
        "12": node("EmptyFlux2LatentImage", **sampling, batch_size=1),
        "13": node("Flux2Scheduler", steps=workflow["steps"], **sampling),
        "14": node("RandomNoise", noise_seed=workflow["seed"]),
        "15": node("KSamplerSelect", sampler_name=workflow["sampler"]),
        "16": node(
            "CFGGuider",
            model=["2", 0],
            positive=["10", 0],
            negative=["11", 0],
            cfg=float(workflow["cfg"]),
        ),
        "17": node(
            "SamplerCustomAdvanced",
            noise=["14", 0],
            guider=["16", 0],
            sampler=["15", 0],
            sigmas=["13", 0],
            latent_image=["12", 0],
        ),
        "18": node("VAEDecode", samples=["17", 0], vae=["4", 0]),
        "19": node(
            "SaveImage", images=["18", 0], filename_prefix="yingxu/" + str(intent_id)
        ),
    }
    validation = _compiled_validation(prompt, object_info)
    output_node = _saver_node_id(prompt, "SaveImage", workflow["output_node"])
    workflow_sha = canonical_digest(prompt)
    basis = {
        **frozen,
        **bound,
        "intent_id": str(intent_id),
        "execution_kind": IMAGE_INFERENCE,
        "input_name": input_name,
        "input_sha256": binding["source_sha256"],
        "workflow_sha256": workflow_sha,
        "model_bindings": model_bindings,
        "model_byte_identity": "unverified_name_only_no_download",
        "sampling_dimensions": sampling,
        "sampling_dimension_policy": "frozen-output-spec-rounded-up-to-16px-grid",
        "output_spec_enforced_at": "inference_dimensions_and_candidate_registration",
        "platform_rule_status": "unverified_manual_review_required",
    }
    return {
        "api_prompt": prompt,
        "workflow_sha256": workflow_sha,
        "plan_sha256": canonical_digest(plan),
        "basis_sha256": canonical_digest(basis),
        "basis": basis,
        "execution_kind": IMAGE_INFERENCE,
        "connection_only": False,
        "real_model_execution": True,
        "inference_nodes": [
            "UNETLoader",
            "CLIPLoader",
            "VAEEncode",
            "ReferenceLatent",
            "SamplerCustomAdvanced",
            "VAEDecode",
        ],
        "appearance_instruction_applied": True,
        "goal_instruction_applied": workflow["prompt_source"] == "goal_then_appearance",
        "copy_instruction_applied": workflow["prompt_source"] == "copy_then_appearance",
        "output_node_id": output_node,
        "model_bindings": model_bindings,
        "model_byte_identity": "unverified_name_only_no_download",
        "sampling_dimensions": sampling,
        "sampling_dimension_policy": "frozen-output-spec-rounded-up-to-16px-grid",
        "notice": "Compiled, not executed. Flux2 single-reference inference requires live target capability/version checks, model license approval and manual V3 quality review.",
        "validation": validation,
    }
