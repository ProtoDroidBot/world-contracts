"""Stage verified CMF geometry without modifying client caches or donor meshes."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from elysian_fsd.paths import REPO_ROOT
from elysian_fsd.resource_index import ResourceIndex, ResourceRecord

from .core import dependency_graph, normalize_resource, resource_file
from .resource_overlay import _logical_path


class GeometryConversionError(RuntimeError):
    pass


def _converter() -> tuple[str, Path]:
    configured = os.environ.get("ELYSIAN_GR2_TO_CMF")
    cli = Path(configured).expanduser() if configured else REPO_ROOT.parent / "toolstorage/gr2-to-cmf/cli.mjs"
    if cli.is_dir():
        cli /= "cli.mjs"
    cli = cli.resolve()
    if not cli.is_file():
        raise GeometryConversionError(f"GR2-to-CMF converter not found: {cli}. Set ELYSIAN_GR2_TO_CMF to its cli.mjs or directory.")
    configured_node = os.environ.get("ELYSIAN_NODE")
    node = shutil.which(configured_node or "node")
    if node is None:
        raise GeometryConversionError("GR2-to-CMF conversion requires Node.js 22 or newer. Install Node or set ELYSIAN_NODE to node.exe.")
    try:
        version = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10, check=False,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GeometryConversionError(f"Unable to check Node.js for GR2-to-CMF conversion: {exc}") from exc
    match = re.fullmatch(r"v(\d+)\.\d+\.\d+(?:[-+].*)?", version.stdout.strip())
    if version.returncode or not match or int(match.group(1)) < 22:
        raise GeometryConversionError(f"GR2-to-CMF conversion requires Node.js 22 or newer; found {version.stdout.strip() or version.stderr.strip()!r}.")
    return node, cli


def _verified_payload(row: dict) -> bytes:
    logical = _logical_path(row["path"])
    record = ResourceRecord.parse(row["record"])
    if normalize_resource(record.logical_path) != logical:
        raise GeometryConversionError(f"Geometry index path differs from the plan: {logical}")
    if type(row["size"]) is not int or row["size"] != record.uncompressed_size:
        raise GeometryConversionError(f"Geometry index size differs from the plan: {logical}")
    if not re.fullmatch(r"[0-9a-fA-F]{32}", row["md5"]) or row["md5"].casefold() != record.md5:
        raise GeometryConversionError(f"Geometry index MD5 differs from the plan: {logical}")
    payload = Path(row["sourcePath"]).read_bytes()
    if len(payload) != row["size"]:
        raise GeometryConversionError(f"Size mismatch for geometry resource {logical}")
    if hashlib.md5(payload).hexdigest() != record.md5:
        raise GeometryConversionError(f"MD5 mismatch for geometry resource {logical}")
    return payload


def _cmf(payload: bytes, logical: str) -> None:
    if len(payload) < 8 or payload[:8] != b"cmff\x01\x00\x00\x00":
        raise GeometryConversionError(f"Expected binary CMF version 1 for {logical}; a renamed GR2 is not a CMF conversion.")


def _convert(node: str, cli: Path, payload: bytes, root: Path, logical: str) -> tuple[Path, bytes, dict]:
    root.mkdir()
    source, output, report_path = root / "input.gr2", root / "output.cmf", root / "report.json"
    source.write_bytes(payload)
    try:
        process = subprocess.run([node, str(cli), str(source), str(output), "--report", str(report_path)],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
                                 check=False, cwd=str(cli.parent), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as exc:
        raise GeometryConversionError(f"GR2-to-CMF conversion timed out after 180 seconds: {logical}") from exc
    except OSError as exc:
        raise GeometryConversionError(f"Cannot run GR2-to-CMF converter for {logical}: {exc}") from exc
    if process.returncode:
        detail = (process.stderr.strip() or process.stdout.strip())[-4000:]
        raise GeometryConversionError(f"GR2-to-CMF conversion failed for {logical}: {detail or 'exit code ' + str(process.returncode)}")
    try:
        report = json.loads(report_path.read_text("utf-8"))
        if (report.get("converter") != "eo-gr2-to-ef-cmf" or report.get("version") != "1.0.0"
                or report.get("failed") != [] or len(report.get("succeeded", [])) != 1):
            raise ValueError("converter did not report one verified successful conversion")
        options = report.get("options", {})
        if options.get("dropMorphTargets") is not False:
            raise ValueError("converter did not confirm lossless morph-target handling")
        converted = report["succeeded"][0]
        result = output.read_bytes()
        _cmf(result, logical)
        expected = {"sourceSha256": hashlib.sha256(payload).hexdigest(),
                    "outputSha256": hashlib.sha256(result).hexdigest(), "inputBytes": len(payload),
                    "outputBytes": len(result), "cmfVersion": 1,
                    "verification": "CRC and decoded geometry, areas, skeletons, and animation curves passed"}
        if any(converted.get(key) != value for key, value in expected.items()):
            raise ValueError("converter hashes, sizes, CMF version or CRC/geometry verification do not match")
        if Path(converted["input"]).resolve() != source.resolve() or Path(converted["output"]).resolve() != output.resolve():
            raise ValueError("converter report names unexpected input or output files")
        if not isinstance(converted.get("warnings"), list) or any(not isinstance(item, str) for item in converted["warnings"]):
            raise ValueError("converter warning report is malformed")
        content = ("meshes", "skeletons", "animations")
        if any(not isinstance(converted.get(key), list) for key in content):
            raise ValueError("converter content report is malformed")
        if not any(converted[key] for key in content):
            raise ValueError("converter produced no mesh, skeleton, or animation data")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise GeometryConversionError(f"Invalid GR2-to-CMF output for {logical}: {exc}") from exc
    return output, result, converted


def _entry(logical: str, path: Path, payload: bytes, original: dict, action: str) -> dict:
    digest = hashlib.md5(payload).hexdigest()
    name_hash = hashlib.sha256(logical.encode("utf-8")).hexdigest()[:16]
    record = ResourceRecord(logical, f"{name_hash[:2]}/{name_hash}_{digest}", digest, len(payload), len(payload))
    return {"path": logical, "action": action, "sourcePath": str(path), "size": len(payload),
            "md5": digest, "record": record.render(), "dependencies": [],
            "selected": original.get("selected", False), "requiredBy": original.get("requiredBy"),
            "geometryConversion": True}


def convert_gr2(entries: list[dict], target: ResourceIndex, destination: Path,
                conflict_policy: str = "keep-target", *,
                skip_failures: bool = False,
                progress: Callable[[str, int, int], None] | None = None) -> tuple[list[dict], dict]:
    """Add CMFs and return only verified mappings for imported GR2 resources.

    Original GR2 entries remain available for retained objects unless the
    caller explicitly requests best-effort conversion with ``skip_failures``.
    Reference rewriting and Frontier native preparation belong to the staging
    caller.
    """
    if conflict_policy not in {"keep-target", "replace", "error"}:
        raise GeometryConversionError("Conflict policy must be keep-target, replace, or error.")
    effective = {}
    for row in entries:
        logical = _logical_path(row["path"])
        if logical in effective:
            raise GeometryConversionError(f"Duplicate geometry plan resource: {logical}")
        effective[logical] = dict(row)
    requested = [row for logical, row in effective.items()
                 if logical.endswith(".gr2") and row.get("action") in {"copy", "replace"}]
    report = {"status": "not-required", "mappings": {}, "conversions": [], "reused": [],
              "skipped": [], "warnings": [],
              "converter": "eo-gr2-to-ef-cmf", "version": "1.0.0"}
    target_graph = dependency_graph(target) if (target.tq_root / "resfiledependencies.yaml").is_file() else {}
    candidates = []
    for row in requested:
        logical = normalize_resource(row["path"])
        replacement = logical[:-4] + ".cmf"
        paired = effective.get(replacement)
        reuse_status = "existing-cmf"
        if paired is None:
            target_record = target.get(replacement)
            if target_record is not None:
                paired = {
                    "path": target_record.logical_path,
                    "action": "reuse",
                    "sourcePath": str(resource_file(target, target_record)),
                    "size": target_record.uncompressed_size,
                    "md5": target_record.md5,
                    "record": target_record.render(),
                    "dependencies": target_graph.get(replacement, []),
                    "selected": False,
                    "requiredBy": logical,
                }
                reuse_status = "target-cmf"
        if paired is None:
            candidates.append(row)
            continue
        try:
            _cmf(_verified_payload(paired), replacement)
        except GeometryConversionError as exc:
            if not skip_failures:
                raise
            detail = str(exc)
            report["skipped"].append({"source": logical, "target": replacement, "reason": detail})
            report["warnings"].append(
                f"Skipped invalid existing GR2/CMF pair; neither resource will be imported: "
                f"{logical}, {replacement}: {detail}"
            )
            effective.pop(logical, None)
            effective.pop(replacement, None)
            continue
        effective[replacement] = paired
        report["mappings"][logical] = replacement
        report["reused"].append({"source": logical, "target": replacement,
                                  "status": reuse_status})
    if not candidates:
        if report["skipped"]:
            report["status"] = "skipped"
        elif report["reused"]:
            report["status"] = "already-converted"
        return list(effective.values()), report
    root = Path(destination).resolve()
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise GeometryConversionError(f"Geometry conversion destination must be empty: {root}")
    if root.is_relative_to(target.client_root.resolve()) or any(Path(row["sourcePath"]).resolve().is_relative_to(root) for row in entries):
        raise GeometryConversionError("Geometry conversion destination must be outside the target client and source files.")
    verified_payloads = None if skip_failures else [_verified_payload(row) for row in candidates]
    node, cli = _converter()
    report.update(status="converted", executable=node, converterPath=str(cli))
    root.mkdir(parents=True, exist_ok=True)
    total = len(candidates)
    for number, row in enumerate(candidates):
        logical = normalize_resource(row["path"])
        replacement = logical[:-4] + ".cmf"
        if progress:
            progress(f"Converting GR2: {logical}", number, total)
        try:
            payload = _verified_payload(row) if verified_payloads is None else verified_payloads[number]
            output, converted, proof = _convert(node, cli, payload, root / f"{number:05d}", logical)
            previous = effective.get(replacement)
            target_record = target.get(replacement)
            if previous is None and target_record is not None:
                previous = {"path": target_record.logical_path, "action": "reuse", "sourcePath": str(resource_file(target, target_record)),
                            "size": target_record.uncompressed_size, "md5": target_record.md5, "record": target_record.render(),
                            "dependencies": target_graph.get(replacement, []), "selected": False, "requiredBy": logical}
            disposition = "converted"
            chosen = _entry(replacement, output, converted, row, "replace" if target_record else "copy")
            if previous is not None:
                existing = _verified_payload(previous)
                _cmf(existing, replacement)
                equal = existing == converted
                if not equal and conflict_policy == "error":
                    raise GeometryConversionError(f"Converted CMF conflicts with an existing resource: {replacement}")
                if equal or conflict_policy == "keep-target":
                    missing = [path for path in previous.get("dependencies", []) if normalize_resource(path) not in effective]
                    if missing:
                        raise GeometryConversionError(f"Retained CMF has dependencies outside the verified import plan: {replacement}: {', '.join(missing)}")
                    chosen = dict(previous)
                    if previous["action"] in {"reuse", "keep-target"}:
                        chosen["action"] = "reuse" if equal else "keep-target"
                    disposition = "reuse" if equal else "keep-target"
                    if not equal:
                        report["warnings"].append(f"Retaining the existing CMF instead of converted geometry: {replacement}")
                else:
                    disposition = "replace"
        except GeometryConversionError as exc:
            if not skip_failures:
                raise
            detail = str(exc)
            report["skipped"].append({"source": logical, "reason": detail})
            report["warnings"].append(
                f"Skipped GR2 resource that failed conversion; it will not be imported: {logical}: {detail}"
            )
            effective.pop(logical, None)
            if progress:
                progress(f"Skipped GR2: {logical}", number + 1, total)
            continue
        chosen["geometryConversion"] = True
        effective[replacement] = chosen
        report["mappings"][logical] = replacement
        report["conversions"].append({"source": logical, "target": replacement, "status": disposition,
                                      "effectiveMd5": chosen["md5"], "effectiveSize": chosen["size"],
                                      "reportPath": str(output.parent / "report.json"), **proof})
        # The logical name takes precedence over the converter's temporary input label.
        report["conversions"][-1]["source"] = logical
        report["warnings"].extend(f"{logical}: {warning}" for warning in proof["warnings"])
        if progress:
            progress(f"Converted GR2: {logical}", number + 1, total)
    if report["skipped"]:
        report["status"] = "converted-with-skips" if report["conversions"] else "skipped"
    (root / "conversion.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return list(effective.values()), report
