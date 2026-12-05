"""Deterministic candidate conversion and archive integrity, before review."""

import hashlib
import json
import re
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from PIL import Image, ImageCms, ImageOps

SRGB_PROFILE = (Path(__file__).resolve().parents[1] / "imaging/srgb.icc").read_bytes()


def candidate(raw, source_sha256, spec):
    if hashlib.sha256(raw).hexdigest() != source_sha256:
        raise ValueError("source_hash_mismatch")
    with Image.open(BytesIO(raw)) as original:
        original.load()
        oriented = ImageOps.exif_transpose(original)
        image = oriented.convert("RGB")
        if original.info.get("icc_profile"):
            profile_input = oriented if oriented.mode in ("RGB", "CMYK", "LAB") else image
            try:
                converted = ImageCms.profileToProfile(
                    profile_input,
                    BytesIO(original.info["icc_profile"]),
                    BytesIO(SRGB_PROFILE),
                    outputMode="RGB",
                )
                if converted is None:
                    raise ValueError("source_color_conversion_failed")
                image = converted
            except (ImageCms.PyCMSError, OSError) as error:
                raise ValueError("unsupported_source_color_profile") from error
        if "A" in oriented.getbands() or "transparency" in original.info:
            alpha = oriented.convert("RGBA").getchannel("A")
            background = Image.new("RGB", image.size, "white")
            background.paste(image, mask=alpha)
            image = background
        image = ImageOps.contain(image, (spec["width"], spec["height"]), Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", (spec["width"], spec["height"]), "white")
        canvas.paste(
            image, ((canvas.width - image.width) // 2, (canvas.height - image.height) // 2)
        )
        for quality in (95, 90, 85, 80, 75):
            stream = BytesIO()
            if spec["format"] == "png":
                canvas.save(stream, "PNG", optimize=True, icc_profile=SRGB_PROFILE)
            else:
                canvas.save(
                    stream,
                    "JPEG",
                    quality=quality,
                    optimize=True,
                    subsampling=0,
                    icc_profile=SRGB_PROFILE,
                )
            data = stream.getvalue()
            if len(data) <= spec["max_bytes"]:
                return data, "image/png" if spec["format"] == "png" else "image/jpeg"
            if spec["format"] == "png":
                break
    raise ValueError("candidate_exceeds_project_file_limit")


def filename(project, sku, slot, output):
    values = [
        sku["code"],
        project["platform"],
        project["marketplace"],
        project["language"],
        f"{slot['display_number']:02d}",
        "v" + str(output["id"])[:8],
    ]
    stem = "_".join(re.sub(r"[^A-Za-z0-9_-]", "-", str(v))[:60] or "item" for v in values)
    return stem + (".png" if output["mime"] == "image/png" else ".jpg")


def readable_manifest(manifest):
    """Human-readable delivery manifest covering the plan:103 13-field contract.

    Only whitelisted business fields are projected. Storage keys, buckets,
    object versions, idempotency/request hashes, credentials and internal URLs
    are deliberately never emitted, so the human copy stays faithful without
    leaking sensitive configuration.
    """
    lines = [
        "映序 Studio 交付清单（用户可读版）",
        f"生成时间：{manifest['created_at']}",
        f"交付编号：{manifest['delivery_id']}",
        f"项目标识：{manifest['project_id']}",
        f"SKU：{manifest['sku_code']}（{manifest['sku_id']}）",
        "市场与用途："
        f"marketplace={manifest['marketplace']}；language={manifest['language']}；"
        f"image_use={manifest['image_use']}；platform={manifest['platform']}",
        f"项目版本：{manifest['project_revision']}",
        f"交付类型：{manifest['mode']}；交付范围：{manifest['scope']}；"
        f"本包 {manifest['delivered_count']}/{manifest['total_slots']} 张",
        "平台规则状态：未核实的要求仍需按目标市场人工复核。",
        f"已交付文件（{len(manifest['files'])} 张）：",
    ]
    for item in manifest["files"]:
        review = item["review_id"] or "草稿交付未绑定审核"
        source = (
            "、".join(str(entry) for entry in item["source_files"])
            or "无（未生成真实源文件，未伪造）"
        )
        lines += [
            f"图号 {item['slot_number']:02d}（slot_id={item['slot_id']}）",
            f"  文件名：{item['filename']}",
            f"  本图用途：{item.get('image_use', manifest['image_use'])}",
            f"  文件哈希 SHA256：{item['sha256']}",
            f"  规格：{item['width']}x{item['height']} {item['mime']} {item['byte_size']} 字节",
            f"  输出版本：output_id={item['output_id']}；"
            f"asset_version_id={item['asset_version_id']}",
            f"  计划版本：plan_id={item['plan_id']}；"
            f"revision={item['plan_revision']}；sha256={item['plan_sha256']}",
            f"  审核记录：review_id={review}",
            f"  实际源文件：{source}",
            "  制作路线："
            f"{item['route']}；真实模型执行：{'是' if item['real_model_execution'] else '否'}",
        ]
    lines.append(f"待补图号及原因（{len(manifest['pending_slots'])} 项）：")
    if manifest["pending_slots"]:
        lines += [
            f"  图号 {entry['slot_number']}（slot_id={entry['slot_id']}）：{entry['reason']}"
            for entry in manifest["pending_slots"]
        ]
    else:
        lines.append("  无（本包为完整范围，无待补图号）。")
    return "\n".join(lines)


def archive(manifest, files):
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as package:

        def put(name, data):
            info = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            package.writestr(info, data)

        for name, data in files:
            put(name, data)
        put("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        put("交付清单.txt", readable_manifest(manifest))
    return stream.getvalue()
