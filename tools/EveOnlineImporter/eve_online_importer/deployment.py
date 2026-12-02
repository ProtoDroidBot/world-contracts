from __future__ import annotations

import hashlib
import json
import shutil
import uuid
from collections import Counter
from contextlib import ExitStack
from pathlib import Path

import yaml

from elysian_fsd.hashing import md5_bytes, sha256_file
from elysian_fsd.ownership import (active_owner, installation_dir, operation_lock,
                                   resolve_parent_installation, target_key)
from elysian_fsd.paths import REPO_ROOT
from elysian_fsd.resource_index import ResourceIndex, ResourceRecord
from elysian_fsd.transaction import (StagedArtifact, apply_artifacts, atomic_write_json,
                                     recover_incomplete_transactions, restore_artifacts)
from elysian_item_forge.deployment import running_target_processes

from .core import (client_info, dependency_graph, load_clients, normalize_resource,
                   plan_import, resource_file)

APPLICATION = "Elysian EVE Online Importer"
SERVER_DOCUMENTS = frozenset({"itemTypes", "shipTypes", "movementAttributes", "shipDogmaAttributes", "typeDogma", "skillTypes", "clientTypeLists"})


class ImportBlockedError(RuntimeError):
    pass


def _json(path: Path) -> dict:
    return json.loads(path.read_text("utf-8"))


def _inside(root: Path, name: str) -> Path:
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()) or path == root.resolve():
        raise ImportBlockedError(f"Bundle path escapes its directory: {name}")
    return path


def _target_file(index: ResourceIndex, name: str) -> Path:
    path = _inside(index.client_root, name)
    if path.is_relative_to((index.client_root / "ResFiles").resolve()):
        return path
    if path.parent == index.tq_root and path.name in {"resfileindex.txt", "resfileindex_prefetch.txt", "resfiledependencies.yaml"}:
        return path
    raise ImportBlockedError(f"Bundle cannot write this client file: {path}")


def _artifact_target(index: ResourceIndex, manifest: dict, row: dict) -> Path:
    scope = row.get("scope", "client")
    if scope == "client":
        return _target_file(index, row["targetRelative"])
    if scope == "server-runtime":
        repository = Path(manifest.get("repositoryRoot", "")).resolve()
        if repository != REPO_ROOT.resolve():
            raise ImportBlockedError("The staged runtime adapter belongs to a different repository.")
        target = _inside(repository, row["targetRelative"])
        if target not in {repository / "server/src/space/runtime.ts", repository / "server/src/space/runtime.js"}:
            raise ImportBlockedError(f"Bundle cannot modify this runtime file: {target}")
        return target
    if scope != "server" or not manifest.get("serverRoot"):
        raise ImportBlockedError(f"Unsupported artifact scope: {scope}")
    root = Path(manifest["serverRoot"]).resolve()
    target = _inside(root, row["targetRelative"])
    relative = target.relative_to(root)
    if len(relative.parts) != 2 or relative.parts[0] not in SERVER_DOCUMENTS or relative.parts[1] != "data.json":
        raise ImportBlockedError(f"Bundle cannot write this server document: {target}")
    return target


def _bundle_path(value: Path) -> Path:
    value = Path(value).resolve()
    return value.parent if value.name == "manifest.json" else value


def _load_bundle(value: Path) -> tuple[Path, dict, ResourceIndex]:
    root = _bundle_path(value)
    manifest = _json(root / "manifest.json")
    if manifest.get("application") != APPLICATION or manifest.get("version") != 1:
        raise ImportBlockedError("Not a supported EVE Online import bundle.")
    index = ResourceIndex.load(Path(manifest["target"]["clientRoot"]))
    if str(index.client_root) != manifest["target"]["sharedRoot"]:
        raise ImportBlockedError("The target client's shared resource location changed.")
    targets = set()
    for row in manifest["artifacts"]:
        path = _artifact_target(index, manifest, row)
        if path in targets:
            raise ImportBlockedError(f"Duplicate target in bundle: {path}")
        targets.add(path)
        _inside(root, row["stagedRelative"])
        if row.get("baselineRelative"):
            _inside(root, row["baselineRelative"])
    return root, manifest, index


def _native_assets(target: Path, entries: list[dict], destination: Path,
                   geometry_mapping: dict[str, str] | None = None,
                   object_paths: set[str] | None = None,
                   progress=None,
                   skip_geometry_rewrite_failures: bool = False) -> tuple[list[dict], dict]:
    """Use Frontier's object loader, and extend its own SOF aggregate."""
    from serenity_importer.native import NativeSofError, NativeSofRunner
    from serenity_importer.sof import _definition
    from .resource_overlay import build_resource_overlay

    def definition_for(path: str):
        # Authored and compiled SOF definitions have the same collection/name.
        return _definition(path[:-4] + ".black" if path.casefold().endswith(".red") else path)

    object_extensions = (".black", ".red") if geometry_mapping else (".black",)
    selected_objects = (
        {normalize_resource(path) for path in object_paths}
        if object_paths is not None
        else None
    )
    native_objects = [row for row in entries if row["action"] in {"copy", "replace"}
                      and row["path"].casefold().endswith(object_extensions)
                      and (selected_objects is None
                           or normalize_resource(row["path"]) in selected_objects)]
    geometry_paths = {
        normalize_resource(row["path"])
        for row in entries
        if row["path"].casefold().endswith((".gr2", ".cmf"))
    }
    unpaired_gr2 = sorted(
        path for path in geometry_paths
        if path.endswith(".gr2") and path[:-4] + ".cmf" not in geometry_paths
    )
    geometry = [
        path for path in sorted(geometry_paths)
        if path.endswith(".cmf") or path not in unpaired_gr2
    ]
    if not native_objects and not geometry:
        return [], {"objects": [], "status": "not-required", "unpairedGr2": unpaired_gr2}
    needs_sof_merge = any(definition_for(row["path"]) for row in native_objects)
    total_work = (
        (len(native_objects) if geometry_mapping else 0)
        + len(geometry)
        + len(native_objects)
        + (1 if needs_sof_merge else 0)
    )
    completed_work = 0
    objects, definitions = [], {}
    verification_errors = []
    replacements, rewrites = [], []
    destination.mkdir(parents=True, exist_ok=True)
    overlay_entries = list(entries)
    if needs_sof_merge:
        index = ResourceIndex.load(target)
        base = index.get("res:/dx9/model/spaceobjectfactory/data.black")
        if base is None:
            raise ImportBlockedError("Frontier's native SOF aggregate is unavailable.")
        overlay_entries.append({"path": base.logical_path, "action": "reuse", "size": base.uncompressed_size,
            "sourcePath": str(resource_file(index, base)), "md5": base.md5, "record": base.render()})
    overlay = build_resource_overlay(
        overlay_entries,
        destination / "resources",
        aliases=True,
        progress=progress,
    )
    cache = destination / "ResFiles"
    cache.mkdir()
    runner = NativeSofRunner(REPO_ROOT, client_root=target, resfiles=cache, resource_overlay=overlay)
    if geometry_mapping:
        rewritten_entries = {}
        for number, row in enumerate(native_objects):
            if progress:
                progress(f"Rewriting geometry references: {row['path']}", completed_work, total_work)
            output = destination / "rewritten" / f"{number:04d}{Path(row['path']).suffix.casefold()}"
            try:
                rewrite = runner.rewrite_geometry(destination / f"rewrite-{number:04d}.json",
                    output, row["path"], geometry_mapping)
            except NativeSofError as exc:
                if not skip_geometry_rewrite_failures:
                    raise ImportBlockedError(
                        f"Geometry reference conversion failed for {row['path']}: {exc}"
                    ) from exc
                message = (
                    f"Geometry reference conversion failed for {row['path']}; "
                    f"retaining its original geometry references: {exc}"
                )
                rewrites.append({
                    "path": row["path"],
                    "success": False,
                    "changedCount": 0,
                    "saved": False,
                    "error": str(exc),
                    "retainedOriginalReferences": True,
                })
                verification_errors.append({
                    "scope": "geometry-rewrite",
                    "path": row["path"],
                    "message": message,
                })
                completed_work += 1
                if progress:
                    progress(
                        f"Retained original geometry references: {row['path']}",
                        completed_work,
                        total_work,
                    )
                continue
            rewrites.append({"path": row["path"], **rewrite})
            if rewrite.get("changedCount", 0):
                if not output.is_file():
                    raise ImportBlockedError(f"Frontier did not save converted geometry references for {row['path']}")
                payload = output.read_bytes()
                checksum = md5_bytes(payload)
                record = ResourceRecord(row["path"], f"converted/{checksum}", checksum, len(payload), len(payload))
                rewritten_entries[row["path"].casefold()] = {**row, "sourcePath": str(output),
                    "size": len(payload), "md5": checksum, "record": record.render()}
                replacements.append({"logicalPath": row["path"], "stagedPath": str(output)})
            completed_work += 1
            if progress:
                progress(f"Checked geometry references: {row['path']}", completed_work, total_work)
        if rewritten_entries:
            # Validate parents against the final converted child objects, not
            # the donor copies used while rewriting each independent object.
            overlay_entries = [rewritten_entries.get(row["path"].casefold(), row) for row in overlay_entries]
            native_objects = [rewritten_entries.get(row["path"].casefold(), row) for row in native_objects]
            overlay = build_resource_overlay(
                overlay_entries,
                destination / "converted-resources",
                aliases=True,
                progress=progress,
                progress_phase="Refreshing native resource overlay",
            )
            runner = NativeSofRunner(REPO_ROOT, client_root=target, resfiles=cache, resource_overlay=overlay)
    if geometry:
        try:
            if progress:
                def geometry_progress(phase, current, _total):
                    progress(phase, completed_work + current, total_work)
                geometry_report = runner.inspect_geometry(
                    destination / "geometry.json", geometry, progress=geometry_progress
                )
            else:
                geometry_report = runner.inspect_geometry(destination / "geometry.json", geometry)
        except NativeSofError as exc:
            message = f"Native geometry validation failed: {exc}"
            geometry_report = {
                "success": False,
                "error": str(exc),
                "geometries": [],
                "geometryVerification": {
                    "status": "reported-errors",
                    "failureCount": 1,
                    "failedPaths": [],
                    "failures": [{"path": None, "message": message}],
                },
            }
        completed_work += len(geometry)
        for failure in geometry_report.get("geometryVerification", {}).get("failures", []):
            failure_path = failure.get("path")
            failure_message = failure.get("message", "Native geometry verification failed")
            verification_errors.append({
                "scope": "geometry",
                "path": failure_path,
                "message": (f"{failure_path}: {failure_message}"
                            if failure_path else failure_message),
            })
    else:
        geometry_report = None
    for number, row in enumerate(native_objects):
        if progress:
            progress(f"Natively validating object: {row['path']}", completed_work, total_work)
        try:
            result = runner.inspect(destination / f"object-{number:04d}.json", row["path"])
        except NativeSofError as exc:
            message = f"Native validation failed for {row['path']}: {exc}"
            objects.append({"path": row["path"], "blueType": None,
                            "success": False, "diagnostics": [], "error": str(exc)})
            verification_errors.append({"scope": "object", "path": row["path"],
                                        "message": message})
            completed_work += 1
            if progress:
                progress(f"Native validation reported an error: {row['path']}", completed_work, total_work)
            continue
        diagnostics = result.get("diagnostics", [])
        objects.append({"path": row["path"], "blueType": result.get("blueType"),
                        "success": result.get("success"), "diagnostics": diagnostics})
        if not result.get("success"):
            message = f"Native validation failed for {row['path']}: {result.get('error', 'unknown error')}"
            objects[-1]["error"] = result.get("error")
            verification_errors.append({"scope": "object", "path": row["path"],
                                        "message": message})
            completed_work += 1
            if progress:
                progress(f"Native validation reported an error: {row['path']}", completed_work, total_work)
            continue
        definition = definition_for(row["path"])
        if definition:
            collection, _name = definition
            definitions.setdefault(collection, []).append(
                overlay / normalize_resource(row["path"])[5:]
            )
        completed_work += 1
        if progress:
            progress(f"Natively validated object: {row['path']}", completed_work, total_work)
    report = {"objects": objects, "geometries": geometry_report, "geometryRewrites": rewrites,
        "unpairedGr2": unpaired_gr2,
        "status": ("native-verification-errors-reported" if verification_errors
                   else "native-objects-loaded"),
        "verificationErrors": verification_errors,
        "warnings": [
        f"{row['path']}: {diagnostic.get('message', '')}" for row in objects
        for diagnostic in row.get("diagnostics", [])]}
    report["warnings"].extend(error["message"] for error in verification_errors)
    if geometry_report:
        report["warnings"].extend(f"Geometry: {message.get('message', '')}"
                                  for message in geometry_report.get("diagnostics", []))
    if definitions:
        if progress:
            progress("Merging native SOF definitions", completed_work, total_work)
        output = destination / "data.black"
        merged = runner.merge(destination / "sof-merge.json", output, definitions)
        report["sofMerge"] = merged
        report["warnings"].extend(f"SOF aggregate: {message.get('message', '')}"
                                  for message in merged.get("diagnostics", []))
        if not output.is_file():
            raise ImportBlockedError("Frontier did not save the merged SOF database.")
        replacements.append({"logicalPath": "res:/dx9/model/spaceobjectfactory/data.black", "stagedPath": str(output)})
        completed_work += 1
        if progress:
            progress("Merged native SOF definitions", completed_work, total_work)
    atomic_write_json(destination / "validation.json", report)
    return replacements, report


def prepare_bundle(source: Path, target: Path, resources: list[str], destination: Path,
                   conflict_policy: str = "keep-target", type_ids: list[int] | None = None,
                   server_data: Path | None = None, *, convert_geometry: bool = True,
                   type_id_map: dict[int, int] | None = None) -> dict:
    from .data import normalize_type_id_map

    type_id_map = normalize_type_id_map(type_id_map)
    unknown_mappings = sorted(set(type_id_map) - set(type_ids or []))
    if unknown_mappings:
        raise ImportBlockedError(f"Stored ID mappings name unselected source type IDs: {unknown_mappings}")
    src, dst = load_clients(source, target)
    destination = Path(destination).resolve()
    if any(destination.is_relative_to(root) for root in (src.client_root, dst.client_root)):
        raise ImportBlockedError("Stage the bundle outside both client installations.")
    if destination.exists() and any(destination.iterdir()):
        raise ImportBlockedError(f"Bundle destination must be empty: {destination}")
    destination.mkdir(parents=True, exist_ok=True)
    data_report = {"replacements": [], "resources": [], "blockers": [], "warnings": []}
    if type_ids:
        from .data import plan_types

        data_report = plan_types(src.tq_root, dst.tq_root, type_ids, destination / "native-data", type_id_map)
        atomic_write_json(destination / "data-conversion.json", data_report)
        if data_report.get("blockers"):
            raise ImportBlockedError("\n".join(data_report["blockers"]))
    server_report = {"replacements": [], "blockers": [], "warnings": [], "proofs": []}
    if type_ids:
        from .server import plan_server

        server_report = plan_server(src.tq_root, dst.tq_root, type_ids, data_report,
                                    destination / "server-data", server_root=server_data)
        atomic_write_json(destination / "server-conversion.json", server_report)
        if server_report.get("blockers"):
            raise ImportBlockedError("\n".join(server_report["blockers"]))
    server_root = Path(server_report["targetRoot"]).resolve() if server_report.get("targetRoot") else None
    if server_root and destination.is_relative_to(server_root):
        raise ImportBlockedError("Stage the bundle outside the active server data directory.")
    runtime_report = {"replacements": [], "blockers": [], "proofs": []}
    if server_report.get("needsRuntimeAdapter") or any(value.get("capacitorRechargeModel") == "frontier-linear" for value in data_report.get("serverTypeOverrides", {}).values()):
        from .runtime_adapter import stage_runtime_adapter

        runtime_report = stage_runtime_adapter(REPO_ROOT, destination / "server-runtime")
        atomic_write_json(destination / "runtime-adapter.json", runtime_report)
        if runtime_report.get("blockers"):
            raise ImportBlockedError("\n".join(runtime_report["blockers"]))
    selected = list(resources) + list(data_report.get("resources", []))
    plan = plan_import(src.tq_root, dst.tq_root, selected, conflict_policy)
    if type_ids and not selected:
        plan["blockers"] = [value for value in plan["blockers"] if not value.startswith("Select at least one")]
    atomic_write_json(destination / "plan.json", plan)
    if plan["blockers"]:
        raise ImportBlockedError("\n".join(plan["blockers"]))
    # Cache reads verify both declared size and MD5 before any native process
    # receives the payload or any replacement is made available for apply.
    frozen = destination / "verified-resources"
    frozen.mkdir()
    for number, row in enumerate(plan["entries"]):
        index = src if row["action"] in {"copy", "replace"} else dst
        record = ResourceRecord.parse(row["record"])
        payload = index.read(record, verify=True)
        if index is src:
            staged_source = frozen / f"{number:05d}.bin"
            staged_source.write_bytes(payload)
            row["sourcePath"] = str(staged_source)
    geometry_report = {"enabled": convert_geometry, "status": "disabled", "mappings": {},
                       "conversions": [], "warnings": []}
    if convert_geometry:
        from .geometry import convert_gr2

        plan["entries"], converted_geometry = convert_gr2(plan["entries"], dst,
            destination / "geometry-conversion", conflict_policy)
        geometry_report.update(converted_geometry)
    plan["geometryConversion"] = geometry_report
    plan["summary"] = {**dict(Counter(row["action"] for row in plan["entries"])),
        "resources": len(plan["entries"]),
        "copyBytes": sum(row["size"] for row in plan["entries"] if row["action"] in {"copy", "replace"})}
    atomic_write_json(destination / "geometry-conversion.json", geometry_report)
    atomic_write_json(destination / "plan.json", plan)
    native_options = {"geometry_mapping": geometry_report["mappings"]} if geometry_report["mappings"] else {}
    native_replacements, native_report = _native_assets(dst.tq_root, plan["entries"],
        destination / "native-assets", **native_options)
    replacements = list(data_report.get("replacements", [])) + native_replacements
    converted = {}
    for row in replacements:
        logical = normalize_resource(row["logicalPath"])
        if logical in converted:
            raise ImportBlockedError(f"Two converters produced {logical}")
        converted[logical] = Path(row["stagedPath"]).resolve()
    for row in plan["entries"]:
        if row["action"] in {"copy", "replace"}:
            converted.setdefault(row["path"].casefold(), Path(row["sourcePath"]))
    records, artifacts, original_resources = {}, [], []
    (destination / "payload").mkdir()
    (destination / "baseline").mkdir()

    def stage(logical: str, target_path: Path, payload: bytes, *, index_file: bool = False, scope: str = "client"):
        number = len(artifacts)
        staged = destination / "payload" / f"{number:05d}.bin"
        staged.write_bytes(payload)
        baseline = destination / "baseline" / f"{number:05d}.bin"
        before = None
        if target_path.exists():
            shutil.copy2(target_path, baseline)
            before = sha256_file(baseline)
        artifacts.append({"logicalName": logical,
                          "targetRelative": target_path.relative_to(REPO_ROOT if scope == "server-runtime" else server_root if scope == "server" else dst.client_root).as_posix(),
                          "stagedRelative": staged.relative_to(destination).as_posix(),
                          "sha256": sha256_file(staged), "beforeSha256": before,
                          "baselineRelative": baseline.relative_to(destination).as_posix() if before else None,
                          "indexFile": index_file, "scope": scope})

    for logical, path in sorted(converted.items()):
        payload = path.read_bytes()
        md5 = md5_bytes(payload)
        name_hash = hashlib.sha256(logical.encode("utf-8")).hexdigest()[:16]
        hashed = f"{name_hash[:2]}/{name_hash}_{md5}"
        record = ResourceRecord(logical, hashed, md5, len(payload), len(payload))
        target_path = resource_file(dst, record)
        records[logical] = record
        original = dst.get(logical)
        if original is not None:
            resource_file(dst, original)
            dst.read(original, verify=True)
            original_resources.append(original.render())
        if not target_path.is_file() or sha256_file(target_path) != hashlib.sha256(payload).hexdigest():
            stage(logical, target_path, payload)
    if not records:
        raise ImportBlockedError("Nothing to import: the selected resources already exist or were retained in Frontier.")
    for path, payload in dst.render_updated_files(records).items():
        if path.read_bytes() != payload:
            stage("client-index:" + path.name, path, payload, index_file=True)
    graph_path = dst.tq_root / "resfiledependencies.yaml"
    graph = dict(dependency_graph(dst)) if graph_path.is_file() else {}
    rewritten_objects = {row["path"].casefold() for row in native_report.get("geometryRewrites", [])
                         if row.get("changedCount", 0)}
    for row in plan["entries"]:
        if row["action"] in {"copy", "replace"}:
            dependencies = row["dependencies"]
            if row["path"].casefold() in rewritten_objects:
                dependencies = [geometry_report["mappings"].get(value.casefold(), value) for value in dependencies]
            graph[row["path"].casefold()] = dependencies
    if graph:
        payload = yaml.safe_dump(graph, sort_keys=True, allow_unicode=True).encode("utf-8")
        stage("client-dependencies", graph_path, payload, index_file=True)
    for row in server_report["replacements"]:
        target_path = Path(row["targetPath"]).resolve()
        if "beforeSha256" in row and (sha256_file(target_path) if target_path.is_file() else None) != row["beforeSha256"]:
            raise ImportBlockedError(f"Server data changed during staging: {target_path}")
        artifact = {"scope": "server", "targetRelative": target_path.relative_to(server_root).as_posix()}
        _artifact_target(dst, {"serverRoot": str(server_root)}, artifact)
        stage("server:" + target_path.parent.name, target_path, Path(row["stagedPath"]).read_bytes(), scope="server")
    for row in runtime_report["replacements"]:
        target_path = Path(row["targetPath"]).resolve()
        if "beforeSha256" in row and sha256_file(target_path) != row["beforeSha256"]:
            raise ImportBlockedError(f"Server runtime changed during staging: {target_path}")
        artifact = {"scope": "server-runtime", "targetRelative": target_path.relative_to(REPO_ROOT).as_posix()}
        _artifact_target(dst, {"repositoryRoot": str(REPO_ROOT)}, artifact)
        stage("server-runtime:" + target_path.name, target_path, Path(row["stagedPath"]).read_bytes(), scope="server-runtime")
    manifest = {
        "version": 1, "application": APPLICATION, "bundleId": uuid.uuid4().hex,
        "source": plan["source"], "target": plan["target"], "roots": plan["roots"],
        "typeIds": sorted(set(type_ids or [])), "conflictPolicy": conflict_policy,
        "storedTypeIds": data_report.get("storedTypeIDs", sorted(set(type_ids or []))),
        "typeIdMap": data_report.get("typeIdMap", {}),
        "serverRoot": str(server_root) if server_root else None, "serverProofs": server_report.get("proofs", []),
        "repositoryRoot": str(REPO_ROOT), "runtimeProofs": runtime_report.get("proofs", []),
        "serverDependencies": [{"targetRelative": Path(row["targetPath"]).resolve().relative_to(server_root).as_posix(),
                                "sha256": row["sha256"]} for row in server_report.get("retainedDocuments", [])],
        "conversions": data_report.get("conversions", []),
        "artifacts": artifacts, "resources": [record.render() for record in records.values()],
        "originalResources": original_resources,
        "dependencies": [{"path": row["path"], "record": row["record"]} for row in plan["entries"] if row["action"] not in {"copy", "replace"}],
        "geometryConversion": geometry_report,
        "warnings": plan["warnings"] + data_report.get("warnings", []) + server_report.get("warnings", []) + geometry_report.get("warnings", []) + native_report.get("warnings", []),
        "nativeAssets": native_report, "summary": plan["summary"],
        "state": "prepared",
    }
    atomic_write_json(destination / "manifest.json", manifest)
    return {**manifest, "bundlePath": str(destination)}


def verify_bundle(bundle: Path, installed: bool = False) -> dict:
    root, manifest, index = _load_bundle(bundle)
    failures = []
    for row in manifest["artifacts"]:
        file = _artifact_target(index, manifest, row) if installed else _inside(root, row["stagedRelative"])
        if not file.is_file() or sha256_file(file) != row["sha256"]:
            failures.append(f"Changed or missing {'installed' if installed else 'staged'} file: {file}")
        if row.get("baselineRelative"):
            baseline = _inside(root, row["baselineRelative"])
            if not baseline.is_file() or sha256_file(baseline) != row["beforeSha256"]:
                failures.append(f"Changed or missing rollback baseline: {baseline}")
    for row in manifest["dependencies"]:
        record = ResourceRecord.parse(row["record"])
        try:
            actual = index.require(row["path"])
            if actual != record:
                raise ValueError("Index entry changed")
            resource_file(index, actual)
            index.read(actual, verify=True)
        except (OSError, ValueError, KeyError) as exc:
            failures.append(f"Retained dependency changed: {row['path']}: {exc}")
    for value in manifest.get("originalResources", []):
        record = ResourceRecord.parse(value)
        try:
            resource_file(index, record)
            index.read(record, verify=True)
        except (OSError, ValueError) as exc:
            failures.append(f"Original resource required for rollback changed: {record.logical_path}: {exc}")
    for row in manifest.get("serverDependencies", []):
        path = _artifact_target(index, manifest, {**row, "scope": "server"})
        if not path.is_file() or sha256_file(path) != row["sha256"]:
            failures.append(f"Retained server definition changed: {path}")
    return {"passed": not failures, "installed": installed, "failures": failures,
            "bundlePath": str(root), "artifactCount": len(manifest["artifacts"])}


def _require_pass(report: dict):
    if not report["passed"]:
        raise ImportBlockedError("\n".join(report["failures"]))


def _check_stopped(index: ResourceIndex):
    running = running_target_processes(index.tq_root, REPO_ROOT / "server")
    if running:
        raise ImportBlockedError("Close the target client/server before changing its files: " + ", ".join(running))


def _lock(stack: ExitStack, index: ResourceIndex):
    # Share the existing suite's repository lock and also identify the actual
    # external client for operations launched from this suite installation.
    for key in sorted({target_key(REPO_ROOT / "server"), target_key(index.tq_root)}):
        stack.enter_context(operation_lock(key, APPLICATION))


def _recover(root: Path, index: ResourceIndex, manifest: dict):
    roots = [
        index.client_root, root,
        installation_dir(target_key(REPO_ROOT / "server")),
    ]
    if manifest.get("serverRoot"):
        roots.append(Path(manifest["serverRoot"]))
    if any(row.get("scope") == "server-runtime" for row in manifest["artifacts"]):
        roots.append(REPO_ROOT / "server/src/space")
    recover_incomplete_transactions(roots)


def apply_bundle(bundle: Path) -> dict:
    root, manifest, index = _load_bundle(bundle)
    with ExitStack() as stack:
        _lock(stack, index)
        _recover(root, index, manifest)
        root, manifest, index = _load_bundle(root)
        _require_pass(verify_bundle(root))
        _check_stopped(index)
        if client_info(index)["indexSha256"] != manifest["target"]["indexSha256"]:
            raise ImportBlockedError("The target resource index changed since staging. Prepare a new bundle.")
        for row in manifest["artifacts"]:
            file = _artifact_target(index, manifest, row)
            actual = sha256_file(file) if file.is_file() else None
            if actual != row["beforeSha256"]:
                raise ImportBlockedError(f"Target changed since staging: {file}")
        key = target_key(REPO_ROOT / "server")
        state_path = installation_dir(key) / "active-installation.json"
        parent = resolve_parent_installation(active_owner(key), state_path,
                                             application=APPLICATION, project_id=manifest["bundleId"])
        state_before = root / "baseline" / "installation-state.json"
        if state_path.exists():
            shutil.copy2(state_path, state_before)
        state = {"application": APPLICATION, "projectId": manifest["bundleId"],
                 "bundleId": manifest["bundleId"], "state": "active", "bundlePath": str(root),
                 "clientRoot": str(index.tq_root), "parentInstallation": parent,
                 "artifacts": [{"logicalName": row["logicalName"],
                                "targetPath": str(_artifact_target(index, manifest, row)),
                                "replacementSha256": row["sha256"]} for row in manifest["artifacts"]]}
        state_staged = root / "installation-state.json"
        atomic_write_json(state_staged, state)
        receipt = root / "receipt.json"
        receipt_staged = root / "receipt-staged.json"
        atomic_write_json(receipt_staged, {"bundleId": manifest["bundleId"], "state": "active",
                          "stateSha256": sha256_file(state_staged),
                          "parentSha256": sha256_file(state_before) if parent else None})
        artifacts = [StagedArtifact(row["logicalName"], _artifact_target(index, manifest, row),
                                    _inside(root, row["stagedRelative"]), row["sha256"],
                                    target_scope=row.get("scope", "client"), index_file=row["indexFile"])
                     for row in manifest["artifacts"]]
        artifacts.extend((StagedArtifact("zz-installation-state", state_path, state_staged,
                                        sha256_file(state_staged), "metadata", True),
                          StagedArtifact("zz-receipt", receipt, receipt_staged,
                                         sha256_file(receipt_staged), "metadata", True)))
        apply_artifacts(artifacts)
        return {"state": "applied", **verify_bundle(root, installed=True)}


def rollback_bundle(bundle: Path) -> dict:
    root, manifest, index = _load_bundle(bundle)
    with ExitStack() as stack:
        _lock(stack, index)
        _recover(root, index, manifest)
        root, manifest, index = _load_bundle(root)
        receipt = _json(root / "receipt.json")
        if receipt.get("bundleId") != manifest["bundleId"]:
            raise ImportBlockedError("The installation receipt belongs to a different bundle.")
        if receipt.get("state") != "active":
            raise ImportBlockedError("This bundle is not currently applied.")
        key = target_key(REPO_ROOT / "server")
        state_path = installation_dir(key) / "active-installation.json"
        if not state_path.is_file() or sha256_file(state_path) != receipt["stateSha256"]:
            raise ImportBlockedError("This bundle is no longer the active layer. Roll back newer imports first.")
        _require_pass(verify_bundle(root, installed=True))
        _check_stopped(index)
        parent = root / "baseline" / "installation-state.json"
        if receipt.get("parentSha256") and (not parent.is_file() or sha256_file(parent) != receipt["parentSha256"]):
            raise ImportBlockedError("The previous installation state baseline is missing or corrupt.")
        files = [(_artifact_target(index, manifest, row),
                  _inside(root, row["baselineRelative"]) if row["baselineRelative"] else None)
                 for row in reversed(manifest["artifacts"]) ]
        files.append((state_path, parent if receipt.get("parentSha256") else None))
        receipt_staged = root / "receipt-rollback.json"
        atomic_write_json(receipt_staged, {"bundleId": manifest["bundleId"], "state": "rolled-back"})
        files.append((root / "receipt.json", receipt_staged))
        restore_artifacts(files)
        return {"state": "rolled-back", "passed": True, "bundlePath": str(root)}
