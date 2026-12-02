"""M3 evidence capture and isolated-CI summary helpers (standard library only).

Imported by the existing native Studio integration tests, and also executed as a
CLI once at the end of the isolated GitHub CI run. This module:

* never imports project code, never starts services and never reads credentials;
* writes nothing at all unless ``STUDIO_M3_EVIDENCE=1`` is explicitly exported by
  ``scripts/ci_native.py`` (ordinary local test runs stay silent);
* only serialises observations that the caller already obtained from a real
  response, real candidate/delivery bytes, a real assertion comparison or a
  real exit code. The ``expected`` clause is stored as the plan text and is
  NEVER used to derive ``observed`` or ``result``;
* computes ``result`` from actual assertion comparisons plus presence checks,
  so a missing observation / missing assertion / stale run / missing metadata
  can never be written as PASS.

The CLI ``summarize`` refuses absent, failed, wrong-commit or wrong-run records;
it never upgrades a green overall suite into a fabricated PASS.
"""

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

ENV_ENABLED = "STUDIO_M3_EVIDENCE"
ENV_DIR = "STUDIO_M3_EVIDENCE_DIR"
ENV_RUN_ID = "STUDIO_M3_RUN_ID"
ENV_COMMIT = "STUDIO_M3_COMMIT_SHA"
ENV_STARTED = "STUDIO_M3_STARTED_AT"
ENV_FIXTURE = "STUDIO_M3_FIXTURE_MANIFEST_HASH"

REQUIRED_FIELDS = (
    "case_id",
    "task_id",
    "commit_sha",
    "started_at",
    "environment_id",
    "verification_level",
    "fixture_manifest_hash",
    "expected",
    "observed",
    "result",
    "artifact_refs",
)
ALLOWED_RESULTS = ("PASS", "FAIL", "BLOCKED", "NOT_RUN")

NATIVE_ENVIRONMENT = "native-pg-mq-s3"
BROWSER_ENVIRONMENT = "production-browser"
GATE_ENVIRONMENT = "native-pg-mq-s3+production-browser"

# expected = verbatim clause from docs/execution/acceptance-cases.json (A12-A17)
# or docs/execution/tasks.json (T03-01/02/05 acceptance). It is stored, not used.
EVIDENCE_SPECS = {
    "manual-import-flow.json": {
        "case_id": "A12",
        "task_id": "T03-01",
        "verification_level": "L3",
        "environment_id": NATIVE_ENVIRONMENT,
        "expected": "制作成功只转待审核；替换文件生成新版本，不继承旧审核。"
        "重复导入请求幂等，失败和取消不产生虚假成品数。",
        "expected_source": "docs/execution/tasks.json T03-01.acceptance[0..1]",
    },
    "offline-attempts.json": {
        "case_id": "A12",
        "task_id": "T03-01",
        "verification_level": "L3",
        "environment_id": NATIVE_ENVIRONMENT,
        "expected": "同一执行适配合同支持 manual_import、offline_fixture 和后续 comfyui；"
        "离线输出显著标识为样例，不展示为模型真实执行。",
        "expected_source": "docs/execution/tasks.json T03-01.implementation[0..1]",
    },
    "candidate-file-hashes.json": {
        "case_id": "A12",
        "task_id": "T03-01",
        "verification_level": "L3",
        "environment_id": NATIVE_ENVIRONMENT,
        "expected": "先按项目规格形成交付候选文件，再进入内容审核；保存转换前后哈希和可选实际源文件。",
        "expected_source": "docs/execution/tasks.json T03-01.implementation[2]",
    },
    "studio-browser-flow.json": {
        "case_id": "A12",
        "task_id": "T03-02",
        "verification_level": "L4",
        "environment_id": BROWSER_ENVIRONMENT,
        "expected": "真实浏览器可从创建项目一路操作至交付；刷新后从服务端恢复。",
        "expected_source": "docs/execution/tasks.json T03-02.acceptance[0]",
    },
    "reload-recovery.json": {
        "case_id": "A12",
        "task_id": "T03-02",
        "verification_level": "L4",
        "environment_id": BROWSER_ENVIRONMENT,
        "expected": "真实浏览器可从创建项目一路操作至交付；刷新后从服务端恢复。",
        "expected_source": "docs/execution/tasks.json T03-02.acceptance[0]",
    },
    "browser-screenshots/index.json": {
        "case_id": "A12",
        "task_id": "T03-02",
        "verification_level": "L4",
        "environment_id": BROWSER_ENVIRONMENT,
        "expected": "真实浏览器可从创建项目一路操作至交付；刷新后从服务端恢复。",
        "expected_source": "docs/execution/tasks.json T03-02.acceptance[0]",
    },
    "review-gate-api.json": {
        "case_id": "A13",
        "task_id": "T03-03",
        "verification_level": "L3",
        "environment_id": NATIVE_ENVIRONMENT,
        "expected": "接口错面或错配件时进入返工，正式交付 API 拒绝。",
        "expected_source": "docs/execution/acceptance-cases.json A13.expected",
    },
    "critical-defect-rejection.json": {
        "case_id": "A13",
        "task_id": "T03-03",
        "verification_level": "L3",
        "environment_id": NATIVE_ENVIRONMENT,
        "expected": "接口错面或错配件时进入返工，正式交付 API 拒绝。",
        "expected_source": "docs/execution/acceptance-cases.json A13.expected",
    },
    "review-version-binding.json": {
        "case_id": "A14",
        "task_id": "T03-03",
        "verification_level": "L3",
        "environment_id": NATIVE_ENVIRONMENT,
        "expected": "替换输出、改交付规格或关联事实后，不继承旧版本的交付资格。",
        "expected_source": "docs/execution/acceptance-cases.json A14.expected",
    },
    "partial-delivery-manifest.json": {
        "case_id": "A15",
        "task_id": "T03-04",
        "verification_level": "L3",
        "environment_id": NATIVE_ENVIRONMENT,
        "expected": "09/10 缺资料，01—08 继续并交付；清单明确 8/10，项目保持未完成。",
        "expected_source": "docs/execution/acceptance-cases.json A15.expected",
    },
    "package-integrity.json": {
        "case_id": "A17",
        "task_id": "T03-04",
        "verification_level": "L3",
        "environment_id": NATIVE_ENVIRONMENT,
        "expected": "清单与独立文件数量、图号、审核版本、规格和哈希完全一致；无虚构源文件。",
        "expected_source": "docs/execution/acceptance-cases.json A17.expected",
    },
    "export-race-and-failure.json": {
        "case_id": "A16",
        "task_id": "T03-04",
        "verification_level": "L3",
        "environment_id": NATIVE_ENVIRONMENT,
        "expected": "打包时修订事实或写入失败，不产生过期的正式完成记录。",
        "expected_source": "docs/execution/acceptance-cases.json A16.expected",
    },
}

GATE_SPEC = {
    "case_id": "A12",
    "task_id": "T03-05",
    "verification_level": "L3+L4",
    "environment_id": GATE_ENVIRONMENT,
    "expected": "第 9 章所有标注 M3 的必需用例通过；服务缺失或测试跳过不算通过。",
    "expected_source": "docs/execution/tasks.json T03-05.acceptance[0]",
}

BROWSER_GENERATED = (
    "studio-browser-flow.json",
    "reload-recovery.json",
    "browser-screenshots/index.json",
)
VALIDATED_EVIDENCE = tuple(EVIDENCE_SPECS)
SCREENSHOT_NAMES = (
    "browser-studio-plan-desktop.png",
    "browser-studio-partial-delivery.png",
    "browser-studio-complete-delivery.png",
    "browser-studio-mobile.png",
)
SAMPLE_NAMES = (
    "synthetic-studio-partial.zip",
    "synthetic-studio-complete.zip",
)
OBSERVATIONS_FILE = "_browser-observations.json"
GATE_FILE = "m3-business-gate.json"
RECORD_FILE = "m3-browser-record.md"
BIZ_CLOSED_STATE = "PENDING_ROOT_ACCEPTANCE"


class EvidenceContextError(RuntimeError):
    """Raised when the CI-owned public run metadata is incomplete."""


def _jsonable(value):
    try:
        json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return False
    return True


# Nested values must not re-introduce private keys under an allowed top-level
# field (for example a "detail" payload or a manifest "files" list).
_PRIVATE_KEYS = frozenset(
    {
        "object_key",
        "bucket",
        "storage_version_id",
        "request_hash",
        "idempotency_key",
        "password",
        "secret",
        "token",
        "access_key",
        "secret_key",
        "s3_access_key",
        "s3_secret_key",
        "authorization",
        "cookie",
        "dsn",
        "database_url",
        "api_key",
        "private_key",
        "signature",
        "upload_url",
        "download_url",
        "email",
    }
)


def _sanitize_public(value, depth=0):
    """Recursively keep only public scalar/structure data, dropping private keys."""
    if depth > 6:
        return None
    if isinstance(value, dict):
        return {
            str(key): _sanitize_public(item, depth + 1)
            for key, item in value.items()
            if str(key).lower() not in _PRIVATE_KEYS
        }
    if isinstance(value, (list, tuple)):
        return [_sanitize_public(item, depth + 1) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return None


def public_fields(source, *allowed):
    """Project a real response/mapping onto an explicit public-field allowlist.

    Nothing outside ``allowed`` is copied, and every projected value is
    recursively sanitised so a nested payload cannot leak raw headers, tokens,
    DSNs, object keys, bucket names or signed URLs into evidence files.
    """
    if not isinstance(source, dict):
        return {}
    result = {}
    for key in allowed:
        if key not in source or str(key).lower() in _PRIVATE_KEYS:
            continue
        cleaned = _sanitize_public(source[key])
        if _jsonable(cleaned):
            result[key] = cleaned
    return result


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _nonempty(value):
    if value is None:
        return False
    if isinstance(value, (str, bytes, list, tuple, dict, set)):
        return len(value) > 0
    return True


def enabled():
    return os.environ.get(ENV_ENABLED) == "1"


def run_context():
    """Return the CI-owned public run identity; refuse incomplete metadata."""
    if not enabled():
        raise EvidenceContextError("M3 evidence capture is not enabled for this run")
    values = {
        "run_id": os.environ.get(ENV_RUN_ID, ""),
        "commit_sha": os.environ.get(ENV_COMMIT, ""),
        "started_at": os.environ.get(ENV_STARTED, ""),
        "fixture_manifest_hash": os.environ.get(ENV_FIXTURE, ""),
        "dir": os.environ.get(ENV_DIR, ""),
    }
    missing = sorted(key for key, value in values.items() if not value)
    if missing:
        raise EvidenceContextError("incomplete M3 run metadata: " + ",".join(missing))
    return values


def write_json_atomic(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".m3-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _checks_from(assertions):
    """Turn real (actual, expected) assertion pairs into an audit trace.

    A malformed assertion must NEVER be silently dropped: dropping it could
    let the remaining valid pairs fabricate a PASS. Instead each malformed item
    is recorded as an explicit failed check with a diagnostic reason. A real
    ``None == None`` comparison stays legal (the KEYS are required, not
    non-null values), so genuine empty-value comparisons are not rejected.
    """
    checks = []
    if not isinstance(assertions, (list, tuple)) or len(assertions) == 0:
        return [
            {
                "name": "assertions_missing_or_empty",
                "actual": "none",
                "expected": "non-empty assertion list",
                "ok": False,
                "malformed": "assertions_missing_or_empty",
            }
        ]
    for index, item in enumerate(assertions):
        if not isinstance(item, dict):
            checks.append(_malformed_check(index, "assertion_not_a_mapping"))
            continue
        if "actual" not in item or "expected" not in item:
            checks.append(_malformed_check(index, "missing_actual_or_expected"))
            continue
        name = item.get("name")
        if not isinstance(name, str) or not name:
            checks.append(_malformed_check(index, "missing_or_empty_name"))
            continue
        checks.append(
            {
                "name": name,
                "actual": item["actual"],
                "expected": item["expected"],
                "ok": item["actual"] == item["expected"],
            }
        )
    return checks


def _malformed_check(index, reason):
    return {
        "name": "malformed_assertion_" + str(index),
        "actual": reason,
        "expected": "well-formed assertion with name/actual/expected",
        "ok": False,
        "malformed": reason,
    }


def finalize_record(
    spec,
    spec_name,
    context,
    *,
    observed,
    assertions,
    artifact_refs,
    started_at=None,
    related_case_ids=None,
    limitations=None,
):
    """Build one 11-field record; result is derived, never supplied by the caller."""
    started = started_at or context["started_at"]
    checks = _checks_from(assertions)
    malformed = any(check.get("malformed") for check in checks)
    checked = len(checks) > 0 and not malformed
    all_passed = checked and all(check["ok"] for check in checks)
    observed_present = isinstance(observed, dict) and _nonempty(observed)
    refs_ok = (
        isinstance(artifact_refs, (list, tuple))
        and len(artifact_refs) > 0
        and all(isinstance(ref, str) and ref for ref in artifact_refs)
    )
    metadata_ok = all(
        (
            bool(context["run_id"]),
            bool(context["commit_sha"]),
            bool(context["fixture_manifest_hash"]),
            bool(started),
        )
    )
    if not (checked and observed_present and refs_ok and metadata_ok):
        result = "BLOCKED"
    elif not all_passed:
        result = "FAIL"
    else:
        result = "PASS"
    entry = {
        "case_id": spec["case_id"],
        "task_id": spec["task_id"],
        "commit_sha": context["commit_sha"],
        "started_at": started,
        "environment_id": spec["environment_id"],
        "verification_level": spec["verification_level"],
        "fixture_manifest_hash": context["fixture_manifest_hash"],
        "expected": spec["expected"],
        "observed": observed,
        "result": result,
        "artifact_refs": list(artifact_refs),
        "related_case_ids": list(related_case_ids or []),
        "limitations": list(limitations or []),
        "run_id": context["run_id"],
        "evidence_name": spec_name,
        "expected_source": spec["expected_source"],
        "assertion": {"checked": checked, "all_passed": all_passed, "checks": checks},
    }
    return entry


def record(
    spec_name,
    *,
    observed,
    assertions,
    artifact_refs,
    started_at=None,
    related_case_ids=None,
    limitations=None,
):
    """Write one evidence file AFTER the originating assertions succeeded.

    Returns the derived result, or None when capture is disabled (local runs).
    """
    if not enabled():
        return None
    if spec_name not in EVIDENCE_SPECS:
        raise EvidenceContextError("unknown evidence name: " + spec_name)
    context = run_context()
    entry = finalize_record(
        EVIDENCE_SPECS[spec_name],
        spec_name,
        context,
        observed=observed,
        assertions=assertions,
        artifact_refs=artifact_refs,
        started_at=started_at,
        related_case_ids=related_case_ids,
        limitations=limitations,
    )
    write_json_atomic(Path(context["dir"]) / spec_name, entry)
    return entry["result"]


def _derive_result(entry, context, spec):
    """Recompute the only legitimate result from the record's own real data."""
    observed = entry.get("observed")
    trace = entry.get("assertion") if isinstance(entry.get("assertion"), dict) else {}
    checks = trace.get("checks")
    checked = (
        isinstance(checks, list)
        and len(checks) > 0
        and not any(isinstance(check, dict) and check.get("malformed") for check in checks)
    )

    def _valid_check(check):
        # A malformed check missing actual/expected must NOT satisfy None==None,
        # and an explicit malformed marker can never be counted as a pass.
        if not isinstance(check, dict):
            return False
        if check.get("malformed"):
            return False
        if not all(key in check for key in ("name", "actual", "expected")):
            return False
        if not isinstance(check["name"], str) or not check["name"]:
            return False
        return check["actual"] == check["expected"]

    all_passed = checked and all(_valid_check(check) for check in checks)
    observed_ok = isinstance(observed, dict) and _nonempty(observed)
    refs = entry.get("artifact_refs")
    refs_ok = (
        isinstance(refs, list)
        and len(refs) > 0
        and all(isinstance(ref, str) and ref for ref in refs)
    )
    meta_ok = (
        entry.get("run_id") == context["run_id"]
        and entry.get("commit_sha") == context["commit_sha"]
        and entry.get("fixture_manifest_hash") == context["fixture_manifest_hash"]
        and entry.get("environment_id") == spec["environment_id"]
        and entry.get("verification_level") == spec["verification_level"]
        and bool(entry.get("started_at"))
        and bool(entry.get("expected"))
    )
    if not (checked and observed_ok and refs_ok and meta_ok):
        return "BLOCKED"
    if not all_passed:
        return "FAIL"
    return "PASS"


def _validate_entry(name, entry, context, errors):
    spec = EVIDENCE_SPECS[name]
    for field in REQUIRED_FIELDS:
        if field not in entry:
            errors.append(name + ": missing required field " + field)
    if any(error.startswith(name + ": missing required field") for error in errors):
        return
    if entry.get("run_id") != context["run_id"]:
        errors.append(name + ": run_id mismatch (stale or wrong-run record)")
    if entry.get("commit_sha") != context["commit_sha"]:
        errors.append(name + ": commit_sha mismatch (wrong commit)")
    if entry.get("fixture_manifest_hash") != context["fixture_manifest_hash"]:
        errors.append(name + ": fixture_manifest_hash mismatch")
    if entry.get("environment_id") != spec["environment_id"]:
        errors.append(name + ": environment_id not the declared isolated identity")
    if entry.get("verification_level") != spec["verification_level"]:
        errors.append(name + ": verification_level not the declared L3/L4 level")
    if entry.get("case_id") != spec["case_id"] or entry.get("task_id") != spec["task_id"]:
        errors.append(name + ": case_id/task_id do not match the evidence contract")
    if entry.get("result") not in ALLOWED_RESULTS:
        errors.append(name + ": result outside PASS/FAIL/BLOCKED/NOT_RUN")
        return
    trace = entry.get("assertion") if isinstance(entry.get("assertion"), dict) else {}
    if entry["result"] == "PASS" and (
        trace.get("checked") is not True or trace.get("all_passed") is not True
    ):
        errors.append(name + ": PASS record has an incomplete assertion trace")
    derived = _derive_result(entry, context, spec)
    if entry["result"] != derived:
        errors.append(name + ": result is not driven by observations/assertions")
    if derived != "PASS":
        errors.append(name + ": derived result is " + derived + " (not PASS)")


def _load_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _context_from_args(args):
    return {
        "run_id": args.run_id or os.environ.get(ENV_RUN_ID, ""),
        "commit_sha": args.commit_sha or os.environ.get(ENV_COMMIT, ""),
        "started_at": args.started_at or os.environ.get(ENV_STARTED, ""),
        "fixture_manifest_hash": args.fixture_hash or os.environ.get(ENV_FIXTURE, ""),
        "dir": str(args.dir),
    }


def _build_browser_evidence(args, context, observations, errors):
    """Generate the three browser evidence files from real browser observations."""
    directory = Path(args.dir)
    assertions = observations.get("assertions")
    if not isinstance(assertions, list) or not assertions:
        errors.append("browser observations: assertion list missing")
        assertions = []
    flow_observed = {
        "stages": observations.get("stages", []),
        "flow": observations.get("flow", {}),
        "viewport_390px": observations.get("viewport", {}),
        "route": "manual_import",
        "real_model_execution": False,
    }
    reload_names = ("reload_recovered", "partial_state_persisted_after_reload")
    reload_assertions = [
        item for item in assertions if isinstance(item, dict) and item.get("name") in reload_names
    ]
    if not reload_assertions:
        errors.append("browser observations: reload assertions missing")
    flow_refs = [
        "work/ci-public/browser-production.log",
        "work/ci-public/m3-evidence/" + OBSERVATIONS_FILE,
    ]
    entries = {
        "studio-browser-flow.json": finalize_record(
            EVIDENCE_SPECS["studio-browser-flow.json"],
            "studio-browser-flow.json",
            context,
            observed=flow_observed,
            assertions=assertions,
            artifact_refs=flow_refs,
            started_at=observations.get("started_at") or context["started_at"],
            related_case_ids=["A12", "A15"],
            limitations=observations.get("limitations", []),
        ),
        "reload-recovery.json": finalize_record(
            EVIDENCE_SPECS["reload-recovery.json"],
            "reload-recovery.json",
            context,
            observed={
                "reload": observations.get("reload", {}),
                "stages": [
                    stage
                    for stage in observations.get("stages", [])
                    if isinstance(stage, dict) and "reload" in str(stage.get("name", ""))
                ],
            },
            assertions=reload_assertions,
            artifact_refs=flow_refs,
            started_at=observations.get("started_at") or context["started_at"],
            related_case_ids=["A12"],
            limitations=observations.get("limitations", []),
        ),
    }
    for name, entry in entries.items():
        write_json_atomic(directory / name, entry)

    # Screenshot index: hash the CURRENT png bytes, never duplicate images.
    shots = []
    shot_assertions = []
    declared = {
        str(item.get("name")): item
        for item in observations.get("screenshots", [])
        if isinstance(item, dict)
    }
    for shot_name in SCREENSHOT_NAMES:
        source = Path(args.commerce_root) / "docs" / "evidence" / shot_name
        recorded = declared.get(shot_name, {})
        actual_sha = sha256_file(source) if source.is_file() else ""
        expected_sha = recorded.get("sha256", "")
        shots.append(
            {
                "name": shot_name,
                "path": "apps/commerce/docs/evidence/" + shot_name,
                "bytes": source.stat().st_size if source.is_file() else 0,
                "sha256": actual_sha,
                "current_run": bool(actual_sha),
            }
        )
        shot_assertions.append(
            {
                "name": "screenshot_present_" + shot_name,
                "actual": bool(actual_sha),
                "expected": True,
            }
        )
        shot_assertions.append(
            {
                "name": "screenshot_hash_matches_browser_" + shot_name,
                "actual": actual_sha == expected_sha and bool(actual_sha),
                "expected": True,
            }
        )
    index_entry = finalize_record(
        EVIDENCE_SPECS["browser-screenshots/index.json"],
        "browser-screenshots/index.json",
        context,
        observed={
            "screenshots": shots,
            "count": len(shots),
            "note": "Current-run png referenced by index only; no image duplicated, "
            "no historical docs/execution/evidence/browser screenshot referenced.",
        },
        assertions=shot_assertions,
        artifact_refs=["apps/commerce/docs/evidence/" + name for name in SCREENSHOT_NAMES],
        started_at=observations.get("started_at") or context["started_at"],
        related_case_ids=["A12"],
        limitations=observations.get("limitations", []),
    )
    write_json_atomic(directory / "browser-screenshots" / "index.json", index_entry)
    return index_entry, shots


def _verify_samples(args, observations, errors):
    """Hash the two copied sample packages from their real bytes."""
    declared = {
        str(item.get("name")): item
        for item in observations.get("samples", [])
        if isinstance(item, dict)
    }
    samples = []
    for name in SAMPLE_NAMES:
        path = Path(args.dir) / "m3-delivery-sample" / name
        actual = sha256_file(path) if path.is_file() else ""
        expected = declared.get(name, {}).get("sha256", "")
        match = bool(actual) and actual == expected
        samples.append(
            {
                "name": name,
                "path": "work/ci-public/m3-evidence/m3-delivery-sample/" + name,
                "bytes": path.stat().st_size if path.is_file() else 0,
                "sha256": actual,
                "bytes_match_browser_observation": match,
            }
        )
        if not match:
            errors.append("m3-delivery-sample/" + name + ": byte hash mismatch or absent")
    return samples


def _write_browser_record(args, context, observations, shots, samples, gate_result, gaps):
    lines = [
        "# M3 浏览器真实运行记录（当前隔离 CI）",
        "",
        "- task_id: WB-W02-M3-EVIDENCE-01 / T03-05",
        "- commit_sha: " + context["commit_sha"],
        "- run_id: " + context["run_id"],
        "- started_at: " + str(observations.get("started_at") or context["started_at"]),
        "- environment_id: " + BROWSER_ENVIRONMENT,
        "- verification_level: L4（生产构建前端 + 真实本地服务）",
        "- fixture_manifest_hash: " + context["fixture_manifest_hash"],
        "- m3_behavior: " + gate_result,
        "- BIZ_CLOSED: " + BIZ_CLOSED_STATE,
        "",
        "## 已观测阶段（真实响应，非推断）",
        "",
    ]
    stages = observations.get("stages", [])
    if not stages:
        lines.append("- 本次未取得阶段记录；不得据此记 PASS。")
    for stage in stages:
        if not isinstance(stage, dict):
            continue
        name = str(stage.get("name", ""))
        observed = stage.get("observed", {})
        assertion = stage.get("assertion", {})
        lines.append(
            "- "
            + name
            + ": observed="
            + json.dumps(observed, ensure_ascii=False, sort_keys=True)
            + " ; assertion_checked="
            + str(bool(assertion.get("checked")))
            + " ; assertion_passed="
            + str(bool(assertion.get("passed")))
        )
    flow = observations.get("flow", {})
    lines += [
        "",
        "## 流程结论（原全流程与 10/10 断言之后才写入）",
        "",
        "- 部分交付 / 完整交付: "
        + str(flow.get("partial_delivery", "NOT_OBSERVED"))
        + " / "
        + str(flow.get("complete_delivery", "NOT_OBSERVED")),
        "- reload 服务端恢复: "
        + json.dumps(observations.get("reload", {}), ensure_ascii=False, sort_keys=True),
        "- 390px 视口: "
        + json.dumps(observations.get("viewport", {}), ensure_ascii=False, sort_keys=True),
        "- 样例包（本次浏览器验证过的两个包，按原字节复制）:",
    ]
    for sample in samples:
        lines.append(
            "  - "
            + sample["name"]
            + " -> "
            + sample["path"]
            + " ; sha256="
            + sample["sha256"]
            + " ; bytes="
            + str(sample["bytes"])
        )
    lines += ["", "## 当前截图索引（不重复造图、不引用历史根 docs 截图）", ""]
    for shot in shots:
        lines.append(
            "- "
            + shot["name"]
            + " -> "
            + shot["path"]
            + " ; sha256="
            + shot["sha256"]
            + " ; current_run="
            + str(shot["current_run"])
        )
    lines += [
        "",
        "## 边界与缺口",
        "",
        "- 合成 fixture 的 offline/manual 样例路线，real_model_execution=false；"
        "不是真实模型执行、不是真实商品质量签收。",
        "- 仅本包 M3 观察留档；M0-M2 缺失证据、A05 覆盖、真实执行 M4 与真实画质 M5 待后续对账。",
        "- BIZ_CLOSED 保持 PENDING_ROOT_ACCEPTANCE；不标 EXECUTION_CLOSED / PROJECT_ACCEPTED。",
        "- 汇总缺口: " + (json.dumps(gaps, ensure_ascii=False) if gaps else "无"),
        "",
        "限制（浏览器原始记录）: "
        + json.dumps(observations.get("limitations", []), ensure_ascii=False),
        "",
    ]
    Path(args.dir, RECORD_FILE).write_text("\n".join(lines), encoding="utf-8")


def summarize(args):
    context = _context_from_args(args)
    errors = []
    for key in ("run_id", "commit_sha", "started_at", "fixture_manifest_hash", "dir"):
        if not context[key]:
            errors.append("summary: missing run metadata " + key)
    directory = Path(args.dir)
    if not directory.is_dir():
        errors.append("summary: evidence directory absent: " + str(directory))
        return 1

    observations = {}
    observations_path = directory / OBSERVATIONS_FILE
    if not observations_path.is_file():
        errors.append("summary: browser observations absent: " + OBSERVATIONS_FILE)
    else:
        try:
            observations = _load_json(observations_path)
        except (OSError, ValueError) as error:
            errors.append("summary: browser observations unreadable: " + str(error))
            observations = {}
        for key in ("run_id", "commit_sha", "fixture_manifest_hash"):
            if observations.get(key) != context[key]:
                errors.append("summary: browser observations " + key + " mismatch")
        if not observations.get("started_at"):
            errors.append("summary: browser observations started_at missing")
        if observations.get("environment_id") != BROWSER_ENVIRONMENT:
            errors.append("summary: browser observations environment_id mismatch")

    shots = []
    if not any(error.startswith("summary: browser observations") for error in errors):
        _, shots = _build_browser_evidence(args, context, observations, errors)
    samples = _verify_samples(args, observations, errors)

    entries = {}
    for name in VALIDATED_EVIDENCE:
        path = directory / name
        if not path.is_file():
            errors.append("evidence missing: " + name)
            continue
        try:
            entry = _load_json(path)
        except (OSError, ValueError) as error:
            errors.append("evidence unreadable: " + name + " (" + str(error) + ")")
            continue
        entries[name] = entry
        _validate_entry(name, entry, context, errors)

    # The gate is driven ONLY by the derived per-evidence results, never by the
    # overall suite result and never by a hand-written PASS.
    gate_assertions = [
        {"name": "evidence_" + name, "actual": entry.get("result"), "expected": "PASS"}
        for name, entry in sorted(entries.items())
    ]
    # Fail-closed: any validation/sample/screenshot error must also make the
    # gate record itself non-PASS, not only m3_behavior and the CLI exit code.
    gate_assertions.append({"name": "no_validation_errors", "actual": len(errors), "expected": 0})
    for name in VALIDATED_EVIDENCE:
        if name not in entries:
            gate_assertions.append(
                {"name": "evidence_present_" + name, "actual": False, "expected": True}
            )
    for sample in samples:
        gate_assertions.append(
            {
                "name": "sample_hash_" + sample["name"],
                "actual": sample["bytes_match_browser_observation"],
                "expected": True,
            }
        )
    for shot in shots:
        gate_assertions.append(
            {
                "name": "screenshot_current_" + shot["name"],
                "actual": shot["current_run"],
                "expected": True,
            }
        )
    gate_observed = {
        "evidence_results": {
            name: {
                "result": entry.get("result"),
                "case_id": entry.get("case_id"),
                "task_id": entry.get("task_id"),
            }
            for name, entry in sorted(entries.items())
        },
        "evidence_count": len(entries),
        "required_evidence_count": len(VALIDATED_EVIDENCE),
        "screenshots": shots,
        "samples": samples,
        "gaps": list(errors),
        "m3_behavior": "PASS" if not errors else "BLOCKED",
        "BIZ_CLOSED": BIZ_CLOSED_STATE,
        "remaining_scope": [
            "M0-M2 规定证据产物仍待后续真实测试后落盘",
            "A05 两会话同一意图覆盖待复核",
            "真实 V3 十图质量、ComfyUI 真实连接与真实画质 M4/M5 保持未验收；合成 B 仅验证隔离",
        ],
        "not_signed": ["BIZ_CLOSED", "EXECUTION_CLOSED", "PROJECT_ACCEPTED"],
    }
    gate_entry = finalize_record(
        GATE_SPEC,
        GATE_FILE,
        context,
        observed=gate_observed,
        assertions=gate_assertions,
        artifact_refs=["work/ci-public/m3-evidence/" + name for name in VALIDATED_EVIDENCE]
        + ["work/ci-public/m3-evidence/m3-delivery-sample/" + name for name in SAMPLE_NAMES],
        related_case_ids=["A12", "A13", "A14", "A15", "A16", "A17"],
        limitations=[
            "汇总仅依据本次运行各证据的派生 result；不读取 native-result.json 的整体 result。",
            "本包只补 M3 真实观察留档；M0-M2 与 A05 缺口未关闭，BIZ_CLOSED 不签。",
        ],
    )
    gate_entry["m3_behavior"] = gate_observed["m3_behavior"]
    gate_entry["BIZ_CLOSED"] = BIZ_CLOSED_STATE
    write_json_atomic(directory / GATE_FILE, gate_entry)
    _write_browser_record(
        args,
        context,
        observations,
        shots,
        samples,
        gate_observed["m3_behavior"],
        errors,
    )

    if errors:
        print("M3 evidence summary REJECTED (" + str(len(errors)) + " issues):", flush=True)
        for issue in errors:
            print("  - " + issue, flush=True)
        print("m3_behavior=BLOCKED BIZ_CLOSED=" + BIZ_CLOSED_STATE, flush=True)
        return 1
    print(
        "M3 evidence summary accepted: " + str(len(entries)) + " records, m3_behavior=PASS, "
        "BIZ_CLOSED=" + BIZ_CLOSED_STATE,
        flush=True,
    )
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="M3 isolated-CI evidence summary")
    subparsers = parser.add_subparsers(dest="command", required=True)
    summary = subparsers.add_parser("summarize")
    summary.add_argument("--dir", required=True, type=Path)
    summary.add_argument("--commerce-root", required=True, type=Path)
    summary.add_argument("--run-id", default="")
    summary.add_argument("--commit-sha", default="")
    summary.add_argument("--started-at", default="")
    summary.add_argument("--fixture-hash", default="")
    args = parser.parse_args(argv)
    if args.command == "summarize":
        return summarize(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
