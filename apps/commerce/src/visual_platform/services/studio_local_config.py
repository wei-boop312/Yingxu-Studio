"""Explicit local configuration only. No network, worker or model invocation."""

import json
import os
from pathlib import Path
from uuid import uuid4

from visual_platform.providers.comfyui_target import UNVERIFIED, parse_profile


def configure(runtime, profile_text, url, *, root, enable=False):
    root = Path(root).resolve()
    runtime = Path(runtime).absolute()
    if runtime.name != "runtime.json" or not any(
        runtime.resolve().is_relative_to(root / folder) for folder in (".local", "work")
    ):
        raise ValueError("runtime_must_be_existing_private_project_profile")
    for path in (runtime, *runtime.parents):
        if path == root:
            break
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError("linked_runtime_path_refused")
    if not runtime.is_file() or runtime.stat().st_size > 200_000:
        raise ValueError("existing_bounded_runtime_required")
    if len(profile_text.encode("utf-8")) > 100_000:
        raise ValueError("profile_too_large")
    profile = parse_profile(profile_text, url=url)
    if enable and (profile.version_policy == UNVERIFIED or not profile.required_models):
        raise ValueError("bind_verified_version_policy_and_models_before_enabling")
    lock = runtime.with_name(".studio-comfy-config.lock")
    # The exclusive lock coordinates this operator tool only, not running
    # processes or unrelated editors. Restart services after configuration.
    with lock.open("x", encoding="utf-8"):
        pass
    temporary = runtime.with_name(".runtime-" + uuid4().hex + ".tmp")
    try:
        original = runtime.read_bytes()
        values = json.loads(original.decode("utf-8-sig"))
        if not isinstance(values, dict) or values.get("PROVIDER_PROFILE") != "offline":
            raise ValueError("offline_project_runtime_required")
        values.update(
            STUDIO_COMFY_URL=profile.url,
            STUDIO_COMFY_PROFILE=profile_text,
            STUDIO_COMFY_EXECUTION_CONFIRMED="1" if enable else "0",
        )
        backup = runtime.with_name("runtime.before-comfy-" + uuid4().hex + ".json")
        with backup.open("xb") as stream:
            stream.write(original)
            stream.flush()
            os.fsync(stream.fileno())
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(values, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        if runtime.read_bytes() != original:
            raise ValueError("runtime_changed_during_configuration")
        os.replace(temporary, runtime)
        return {
            "profile_id": profile.profile_id,
            "profile_sha256": profile.profile_sha256,
            "execution_enabled": enable,
            "restart_required": True,
            "probe_performed": False,
            "generation_submitted": False,
            "private_backup": str(backup),
        }
    finally:
        if temporary.exists():
            temporary.unlink()
        lock.unlink()
