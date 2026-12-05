"""Explicit ComfyUI target policy and offline diagnosis classification.

Pure standard library. This module performs no network I/O, starts no host,
reads no credentials, imports no project runtime and never probes a target.
Every identity value is either explicitly bound by the operator in the
``STUDIO_COMFY_PROFILE`` document or observed in a real diagnosis response
that an explicitly-invoked caller passes in.

The statically installed source version (for example 0.46.2) is NOT the live
host identity and is never substituted for an observed ``server_version``. The
old checkpoint's hardcoded ``0.43.0`` equality guard is deliberately not
reproduced: version compatibility is an explicit, fail-closed policy instead.
"""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from dataclasses import dataclass, field

# Explicit version strategies. ``unverified`` is the default: a target may be
# diagnosed but no submission is allowed until an operator binds an accepted
# version (exact / declared set / minimum). No version number is hardcoded.
UNVERIFIED = "unverified"
EXACT = "exact"
DECLARED_SET = "declared_set"
MINIMUM = "minimum"
VERSION_POLICIES = (UNVERIFIED, EXACT, DECLARED_SET, MINIMUM)

# Diagnosis states. Plain strings keep the result JSON-serialisable so it can
# be frozen into the immutable submission snapshot.
NOT_CONFIGURED = "not_configured"
UNREACHABLE = "unreachable"
AUTHENTICATION_REQUIRED = "authentication_required"
INCOMPATIBLE_RESPONSE = "incompatible_response"
VERSION_UNVERIFIED = "version_unverified"
VERSION_NOT_ACCEPTED = "version_not_accepted"
MISSING_NODES = "missing_nodes"
MISSING_MODELS = "missing_models"
READY = "ready"

CONNECTION_TEST = "connection_test"
IMAGE_INFERENCE = "image_inference"
EXECUTION_KINDS = (CONNECTION_TEST, IMAGE_INFERENCE)

# Capability name -> bound node class for the constrained inference template.
# Explicitly bound by the operator profile; no node class is invented here.
INFERENCE_CAPABILITIES = {
    "image_loader": "LoadImage",
    "checkpoint_loader": "CheckpointLoaderSimple",
    "text_encoder": "CLIPTextEncode",
    "sampler": "KSampler",
    "vae_encode": "VAEEncode",
    "vae_decode": "VAEDecode",
    "image_saver": "SaveImage",
}

WORKFLOW_REQUIRED = (
    "checkpoint",
    "sampler",
    "scheduler",
    "steps",
    "cfg",
    "denoise",
    "seed",
    "negative_prompt",
    "prompt_source",
    "output_node",
)
PROMPT_SOURCES = ("copy_then_appearance", "appearance_only", "goal_then_appearance")
FLUX2_TEMPLATE = "flux2_klein_reference"
FLUX2_CAPABILITIES = {
    "image_loader": "LoadImage",
    "diffusion_loader": "UNETLoader",
    "clip_loader": "CLIPLoader",
    "vae_loader": "VAELoader",
    "text_encoder": "CLIPTextEncode",
    "image_scale": "ImageScaleToTotalPixels",
    "image_size": "GetImageSize",
    "vae_encode": "VAEEncode",
    "reference_latent": "ReferenceLatent",
    "zero_conditioning": "ConditioningZeroOut",
    "latent": "EmptyFlux2LatentImage",
    "scheduler": "Flux2Scheduler",
    "noise": "RandomNoise",
    "sampler_select": "KSamplerSelect",
    "guider": "CFGGuider",
    "sampler": "SamplerCustomAdvanced",
    "vae_decode": "VAEDecode",
    "image_saver": "SaveImage",
}
FLUX2_WORKFLOW_FIELDS = {
    "template",
    "diffusion_model",
    "text_encoder",
    "vae",
    "sampler",
    "steps",
    "cfg",
    "seed",
    "prompt_source",
    "output_node",
    "weight_dtype",
    "clip_type",
    "clip_device",
    "reference_megapixels",
    "reference_resolution_steps",
}

_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def canonical_sha256(document):
    """Byte-stable digest matching providers.comfyui.digest (stdlib only)."""
    return hashlib.sha256(
        json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _version_tuple(value):
    parts = re.findall(r"\d+", str(value or ""))
    return tuple(int(part) for part in parts[:4]) if parts else None


def _at_least(observed, minimum):
    left, right = _version_tuple(observed), _version_tuple(minimum)
    if left is None or right is None:
        return False
    width = max(len(left), len(right))
    return left + (0,) * (width - len(left)) >= right + (0,) * (width - len(right))


@dataclass(frozen=True)
class TargetProfile:
    """An explicitly configured, user-bound ComfyUI target and policy."""

    url: str
    profile_id: str
    profile_sha256: str
    version_policy: str = UNVERIFIED
    accepted_versions: tuple[str, ...] = ()
    minimum_version: str | None = None
    required_capabilities: dict[str, str] = field(default_factory=dict)
    required_models: tuple[str, ...] = ()
    workflow: dict = field(default_factory=dict)

    def capability_classes(self):
        return {name: cls for name, cls in self.required_capabilities.items()}


def parse_profile(raw, *, url):
    """Parse and strictly validate an explicitly bound profile document.

    Fails closed on any unknown field, wrong type or internally inconsistent
    version policy. ``profile_sha256`` is always recomputed from the canonical
    profile bytes; a caller-supplied hash is never trusted.
    """
    if not isinstance(url, str) or not url:
        raise ValueError("explicit_target_url_required")
    try:
        data = json.loads(raw) if isinstance(raw, str) else None
    except (TypeError, ValueError) as error:
        raise ValueError("invalid_studio_comfy_profile_json") from error
    if not isinstance(data, dict):
        raise ValueError("invalid_studio_comfy_profile_json")

    known = {
        "profile_id",
        "version_policy",
        "accepted_versions",
        "minimum_version",
        "required_capabilities",
        "required_models",
        "workflow",
    }
    if set(data) - known:
        raise ValueError("unknown_studio_comfy_profile_fields")

    profile_id = data.get("profile_id")
    if not isinstance(profile_id, str) or not 1 <= len(profile_id) <= 120:
        raise ValueError("invalid_profile_id")

    policy = data.get("version_policy", UNVERIFIED)
    if policy not in VERSION_POLICIES:
        raise ValueError("unsupported_version_policy")

    accepted = data.get("accepted_versions", [])
    if not isinstance(accepted, list) or any(not isinstance(v, str) or not v for v in accepted):
        raise ValueError("invalid_accepted_versions")
    minimum = data.get("minimum_version")
    if minimum is not None and (not isinstance(minimum, str) or not minimum):
        raise ValueError("invalid_minimum_version")

    if policy == UNVERIFIED and (accepted or minimum):
        raise ValueError("unverified_policy_cannot_bind_a_version")
    if policy == EXACT and len(accepted) != 1:
        raise ValueError("exact_policy_requires_one_accepted_version")
    if policy == DECLARED_SET and not accepted:
        raise ValueError("declared_set_requires_accepted_versions")
    if policy == MINIMUM and not minimum:
        raise ValueError("minimum_policy_requires_minimum_version")
    if policy in (EXACT, DECLARED_SET) and minimum:
        raise ValueError("minimum_version_not_allowed_for_this_policy")

    capabilities = data.get("required_capabilities", dict(INFERENCE_CAPABILITIES))
    if (
        not isinstance(capabilities, dict)
        or not capabilities
        or any(
            not isinstance(k, str) or not k or not isinstance(v, str) or not v
            for k, v in capabilities.items()
        )
    ):
        raise ValueError("invalid_required_capabilities")

    models = data.get("required_models", [])
    if not isinstance(models, list) or any(not isinstance(m, str) or not m for m in models):
        raise ValueError("invalid_required_models")

    workflow = data.get("workflow", {})
    if isinstance(workflow, dict) and workflow.get("template") == FLUX2_TEMPLATE:
        _validate_flux2_profile(workflow, capabilities, models)
    else:
        _validate_checkpoint_profile(workflow, models)

    binding = {
        "profile_id": profile_id,
        "version_policy": policy,
        "accepted_versions": list(accepted),
        "minimum_version": minimum,
        "required_capabilities": capabilities,
        "required_models": list(models),
        "workflow": workflow,
    }
    return TargetProfile(
        url=url,
        profile_id=profile_id,
        profile_sha256=canonical_sha256(binding),
        version_policy=policy,
        accepted_versions=tuple(accepted),
        minimum_version=minimum,
        required_capabilities=dict(capabilities),
        required_models=tuple(models),
        workflow=dict(workflow),
    )


def _validate_checkpoint_profile(workflow, models):
    if not isinstance(workflow, dict) or set(workflow) != set(WORKFLOW_REQUIRED):
        raise ValueError("invalid_workflow_profile_fields")
    for key in ("checkpoint", "sampler", "scheduler", "negative_prompt", "output_node"):
        if not isinstance(workflow[key], str) or not workflow[key]:
            raise ValueError("invalid_workflow_profile_string:" + key)
    for key in ("steps", "seed"):
        if type(workflow[key]) is not int or workflow[key] < 0:
            raise ValueError("invalid_workflow_profile_int:" + key)
    for key in ("cfg", "denoise"):
        if type(workflow[key]) not in (int, float) or not 0 <= float(workflow[key]) <= 100:
            raise ValueError("invalid_workflow_profile_number:" + key)
    if workflow["prompt_source"] not in PROMPT_SOURCES:
        raise ValueError("invalid_prompt_source")
    if workflow["checkpoint"] not in models:
        raise ValueError("bound_checkpoint_must_be_in_required_models")


def _validate_flux2_profile(workflow, capabilities, models):
    if set(workflow) != FLUX2_WORKFLOW_FIELDS or capabilities != FLUX2_CAPABILITIES:
        raise ValueError("invalid_flux2_profile_fields_or_capabilities")
    for key in (
        "diffusion_model",
        "text_encoder",
        "vae",
        "sampler",
        "weight_dtype",
        "clip_type",
        "clip_device",
        "output_node",
    ):
        if not isinstance(workflow[key], str) or not workflow[key]:
            raise ValueError("invalid_flux2_profile_string:" + key)
    if set(models) != {workflow[k] for k in ("diffusion_model", "text_encoder", "vae")}:
        raise ValueError("flux2_model_roles_must_be_bound")
    if workflow["clip_type"] != "flux2" or workflow["output_node"] != "19":
        raise ValueError("invalid_flux2_encoder_or_output_node")
    for key, low, high in (
        ("steps", 1, 4096),
        ("seed", 0, 2**64 - 1),
        ("reference_resolution_steps", 1, 256),
    ):
        if type(workflow[key]) is not int or not low <= workflow[key] <= high:
            raise ValueError("invalid_flux2_profile_int:" + key)
    for key, number_low, number_high in (("cfg", 0, 100), ("reference_megapixels", 0.01, 16)):
        if (
            type(workflow[key]) not in (int, float)
            or not number_low <= workflow[key] <= number_high
        ):
            raise ValueError("invalid_flux2_profile_number:" + key)
    if workflow["prompt_source"] not in PROMPT_SOURCES:
        raise ValueError("invalid_prompt_source")


def bound_profile(settings):
    """Build the explicitly bound profile from Settings, or None if unconfigured."""
    url = getattr(settings, "studio_comfy_url", None)
    raw = getattr(settings, "studio_comfy_profile", None)
    if not url or not raw:
        return None
    return parse_profile(raw, url=url)


def execution_enabled(settings, profile):
    """Submission gate: explicit configuration + explicit confirmation + policy bound."""
    return bool(
        profile is not None
        and getattr(settings, "studio_execution_confirmed", False)
        and profile.version_policy != UNVERIFIED
    )


def model_choices(object_info, loader_class):
    """Return verifiable model names from a real /object_info node definition."""
    node = object_info.get(loader_class) if isinstance(object_info, dict) else None
    if not isinstance(node, dict):
        return ()
    root = node.get("input", {})
    if not isinstance(root, dict):
        return ()
    choices: set[str] = set()
    for group in ("required", "optional"):
        spec = root.get(group, {})
        if not isinstance(spec, dict):
            continue
        for name, definition in spec.items():
            if not isinstance(definition, (list, tuple)) or not definition:
                continue
            first = definition[0]
            if isinstance(first, (list, tuple)):
                if name in ("ckpt_name", "model_name", "unet_name", "vae_name", "clip_name"):
                    choices.update(str(item) for item in first)
            elif isinstance(first, str) and len(definition) > 1 and isinstance(definition[1], dict):
                if name in ("ckpt_name", "model_name", "unet_name", "vae_name", "clip_name"):
                    choices.update(str(item) for item in definition[1].get("options", ()))
    return tuple(sorted(choices))


def execution_contract_sha256(profile: TargetProfile, object_info: dict) -> str:
    """Fingerprint bound execution nodes, not unrelated asset browser defaults.

    Full object_info integrity remains independently verified and retained.
    Only the bound image loader's explicitly upload-enabled image picker may
    vary: exact owned input bytes/path are separately checked before compile.
    Loader flags, all other inputs, outputs and model choices stay significant.
    """
    classes = set(profile.required_capabilities.values())
    contracts = {name: deepcopy(object_info.get(name)) for name in sorted(classes)}
    loader = contracts.get(profile.required_capabilities.get("image_loader", ""))
    if isinstance(loader, dict):
        inputs = loader.get("input")
        if isinstance(inputs, dict):
            for group in ("required", "optional"):
                fields = inputs.get(group)
                if not isinstance(fields, dict):
                    continue
                definition = fields.get("image")
                if (
                    isinstance(definition, list)
                    and len(definition) > 1
                    and isinstance(definition[0], list)
                    and all(isinstance(item, str) for item in definition[0])
                    and isinstance(definition[1], dict)
                    and definition[1].get("image_upload") is True
                ):
                    definition[0] = ["<owned-image-upload-bound-and-read-back-separately>"]
    return canonical_sha256(contracts)


@dataclass(frozen=True)
class TargetDiagnosis:
    state: str
    reachable: bool
    server_version: str | None
    object_info_sha256: str | None
    node_count: int
    version_policy: str
    version_ok: bool
    version_basis: str
    capabilities: dict[str, str | None]
    missing_nodes: tuple[str, ...]
    missing_models: tuple[str, ...]
    connection_test_ready: bool
    inference_ready: bool
    generation_template_verified: bool
    target_fingerprint: str
    notices: tuple[str, ...]

    def to_dict(self):
        return {
            "state": self.state,
            "reachable": self.reachable,
            "server_version": self.server_version,
            "object_info_sha256": self.object_info_sha256,
            "node_count": self.node_count,
            "version_policy": self.version_policy,
            "version_ok": self.version_ok,
            "version_basis": self.version_basis,
            "capabilities": dict(self.capabilities),
            "missing_nodes": list(self.missing_nodes),
            "missing_models": list(self.missing_models),
            "connection_test_ready": self.connection_test_ready,
            "inference_ready": self.inference_ready,
            "generation_template_verified": self.generation_template_verified,
            "target_fingerprint": self.target_fingerprint,
            "notices": list(self.notices),
            "identity_source": "explicit_profile_plus_observed_diagnosis",
        }


def classify_diagnosis(
    summary, object_info, profile, *, reachable=True, auth_required=False, http_status=None
):
    """Classify a real diagnosis into an explicit capability/version verdict.

    No request is made here. ``summary``/``object_info`` must come from an
    explicitly invoked read-only diagnosis of the configured target.
    """
    notices: list[str] = []
    server_version = None
    info_sha = None
    node_count = 0
    capabilities: dict[str, str | None] = {name: None for name in profile.required_capabilities}
    missing_nodes: list[str] = []
    missing_models: list[str] = []
    version_ok = False
    version_basis = "not_evaluated"
    # A connection-only transport test needs reachability, an accepted version
    # policy and the loader/saver nodes; it does NOT need inference nodes or
    # bound models. Inference readiness is a strictly stronger, separate gate.
    transport_ready = False
    connection_nodes_present = False

    fingerprint_source = {
        "url": profile.url,
        "profile_sha256": profile.profile_sha256,
        "version_policy": profile.version_policy,
        "accepted_versions": list(profile.accepted_versions),
        "minimum_version": profile.minimum_version,
        "required_capabilities": dict(profile.required_capabilities),
        "required_models": list(profile.required_models),
        "server_version": None,
        "object_info_sha256": None,
    }

    def result(state):
        return TargetDiagnosis(
            state=state,
            reachable=reachable and state not in (UNREACHABLE,),
            server_version=server_version,
            object_info_sha256=info_sha,
            node_count=node_count,
            version_policy=profile.version_policy,
            version_ok=version_ok,
            version_basis=version_basis,
            capabilities=capabilities,
            missing_nodes=tuple(missing_nodes),
            missing_models=tuple(missing_models),
            connection_test_ready=transport_ready and connection_nodes_present,
            inference_ready=state == READY,
            generation_template_verified=state == READY,
            target_fingerprint=canonical_sha256({**fingerprint_source, "state": state}),
            notices=tuple(notices),
        )

    if not reachable:
        notices.append("configured target did not answer a read-only diagnosis")
        return result(UNREACHABLE)
    if auth_required or http_status in (401, 403):
        notices.append("target refused the request with an authentication status")
        return result(AUTHENTICATION_REQUIRED)
    if not isinstance(summary, dict) or not isinstance(object_info, dict) or not object_info:
        notices.append("diagnosis payload is missing, malformed or empty")
        return result(INCOMPATIBLE_RESPONSE)

    server_version = str(summary.get("server_version", "unknown"))
    info_sha = canonical_sha256(object_info)
    node_count = len(object_info)
    declared_sha = summary.get("object_info_sha256")
    if not isinstance(declared_sha, str) or not _HEX64.fullmatch(declared_sha):
        notices.append("diagnosis did not carry a valid object_info_sha256")
        return result(INCOMPATIBLE_RESPONSE)
    if declared_sha != info_sha:
        notices.append("object_info bytes do not match the diagnosis digest")
        return result(INCOMPATIBLE_RESPONSE)
    fingerprint_source["server_version"] = server_version
    fingerprint_source["object_info_sha256"] = info_sha

    for name, cls in profile.required_capabilities.items():
        if cls in object_info:
            capabilities[name] = cls
        else:
            missing_nodes.append(name + ":" + cls)

    loader = profile.required_capabilities.get("checkpoint_loader")
    observed_models = model_choices(object_info, loader) if loader else ()
    if profile.workflow.get("template") == FLUX2_TEMPLATE:
        observed_models = tuple(
            model
            for role, key in (
                ("diffusion_loader", "diffusion_model"),
                ("clip_loader", "text_encoder"),
                ("vae_loader", "vae"),
            )
            if (model := profile.workflow[key])
            in model_choices(object_info, profile.required_capabilities[role])
        )
    for model in profile.required_models:
        if model not in observed_models:
            missing_models.append(model)
    if not profile.required_models:
        missing_models.append("<no_model_bound>")

    if profile.version_policy == UNVERIFIED:
        version_basis = "no operator-bound version policy; execution refused"
        notices.append(version_basis)
    elif profile.version_policy == EXACT:
        version_ok = server_version == profile.accepted_versions[0]
        version_basis = "exact:" + profile.accepted_versions[0]
    elif profile.version_policy == DECLARED_SET:
        version_ok = server_version in profile.accepted_versions
        version_basis = "declared_set:" + ",".join(profile.accepted_versions)
    elif profile.version_policy == MINIMUM:
        version_ok = _at_least(server_version, profile.minimum_version)
        version_basis = "minimum:" + str(profile.minimum_version)
    if profile.version_policy != UNVERIFIED and not version_ok:
        notices.append(
            "observed server_version " + server_version + " not accepted by " + version_basis
        )
    transport_ready = version_ok
    loader = profile.required_capabilities.get("image_loader")
    saver = profile.required_capabilities.get("image_saver")
    connection_nodes_present = bool(
        loader and saver and loader in object_info and saver in object_info
    )

    if profile.version_policy == UNVERIFIED:
        return result(VERSION_UNVERIFIED)
    if not version_ok:
        return result(VERSION_NOT_ACCEPTED)
    if missing_nodes:
        notices.append("required node classes are not present on the target")
        return result(MISSING_NODES)
    if missing_models:
        notices.append("bound model names are not verifiable in the target object_info")
        return result(MISSING_MODELS)
    notices.append("version policy, node capabilities and bound models all verified")
    return result(READY)
