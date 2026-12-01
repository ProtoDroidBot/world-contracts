#!/usr/bin/env python3
"""Export exact Stillness cycle-7 catalogs independently of geography."""
from __future__ import annotations

import argparse
from collections import Counter
import configparser
import importlib
import importlib.util
import json
import os
from pathlib import Path
import pickle
import shutil
import sqlite3
import struct
import sys
import tempfile


def local_module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


helpers = local_module("catalog_io_helpers", "import_frontier_donor_3551616.py")
dump = local_module("catalog_normalizer", "dump_frontier_static.py")
BUILD = 3693609
FORMAT = "evejs-frontier-native-catalogs-v1"
PINS_BY_BUILD = {
    3693609: {
        "stillness/code.ccp": "8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512",
        "stillness/start.ini": "c1a2a5dc4a3985ebe61032d6ee8457827804119ce07b8d0fef73befd707231d4",
        "stillness/resfileindex.txt": "fd4a7510072cb403358f388d830c96f41404c764e15cf0577a5198786a4a4cc4",
        "index_stillness.txt": "1ce1601c931e7767e639c7c39154e330d39db4da419f8d7be4b7db80260689a6",
    },
    3712181: {
        "stillness/code.ccp": "d76a534b1a1f953ffe21aa078467f8ae1434ab29ef4efb5b7971b92065c3c228",
        "stillness/start.ini": "c8948344e85f254d8ebfaac6be2452cef0dd7df2e61defcc46434edec8a68b73",
        "stillness/resfileindex.txt": "f67c0390847c1136a4ffa153d388d763985d4c2a1fffceb33aa0e6f11f3842b8",
        "index_stillness.txt": "b020d359896fadb9f692cfc14962a7efaf9ce61ac498708f43246a2cd61669a0",
    },
    3767371: {
        "stillness/code.ccp": "7c43d81db6d05c3f3984fda56c896195687716734cd875b9691bba09ea18afc4",
        "stillness/start.ini": "2216adb08861dce684ded79c26b2509c8319c364a5f4bb7053b0dc757db8e50a",
        "stillness/resfileindex.txt": "d34760d5fb70698a543225b22c330b4a6707668144a8564a8e698dde81b44d93",
        "index_stillness.txt": "e9b6b18deaf6125ccf849c6f59e7272cea749da1f2c7c1798832da835e677987",
    },
}
NORMALIZED = {module[:-6].lower(): (key, filename) for key, module, filename in dump.NATIVE_TABLES}
NORMALIZED.update({
    "graphicids": ("graphics", "graphics.jsonl"),
    "industry_blueprints": ("frontierIndustryBlueprints", "frontierIndustryBlueprints.jsonl"),
    "industry_facilities": ("frontierIndustryFacilities", "frontierIndustryFacilities.jsonl"),
})
REQUIRED_NATIVE = set(NORMALIZED) | {"dungeons", "ecosystem"}


class DataOnlyUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        raise ValueError(f"Localization is data-only; refusing {module}.{name}")


def read_localization(path):
    with path.open("rb") as stream:
        language, messages = DataOnlyUnpickler(stream).load()
    if not isinstance(messages, dict) or not isinstance(language, (str, bytes)):
        raise ValueError("Unexpected target localization schema")
    return language.decode("ascii") if isinstance(language, bytes) else language, messages


def verify_installed(root, app_index, relative):
    logical = "app:/" + relative.removeprefix("stillness/").lower()
    row = app_index.get(logical)
    if row is None:
        raise ValueError(f"Target native input is not indexed: {relative}")
    receipt = helpers.fingerprint(root / relative)
    if receipt["bytes"] != int(row[3]) or receipt["md5"] != row[2].lower():
        raise ValueError(f"Installed target native input differs from its index: {relative}")
    return receipt


def source_receipts(root, build=BUILD):
    ini = configparser.ConfigParser()
    ini.read(root / "stillness/start.ini", encoding="utf-8-sig")
    expected = {"build": str(build), "sync": str(build), "appname": "FRONTIER", "version": "20.04",
                "branch": "//frontier/cycle-7", "codename": "cycle-7", "region": "ccp"}
    if any(ini.get("main", key, fallback=None) != value for key, value in expected.items()):
        raise ValueError(f"Requires exact Stillness {build} cycle-7 identity")
    files, resources, paths = {}, {}, {}
    for relative, sha in PINS_BY_BUILD[build].items():
        files[relative] = helpers.fingerprint(root / relative)
        if files[relative]["sha256"] != sha:
            raise ValueError(f"Pinned target source differs: {relative}")
    index = helpers.index_rows(root / "stillness/resfileindex.txt")
    app_index = helpers.index_rows(root / "index_stillness.txt", app=True)
    for logical, row in index.items():
        if logical.startswith("res:/staticdata/") or logical == "res:/localizationfsd/localization_fsd_en-us.pickle":
            paths[logical], resources[logical] = helpers.verify_resource(root, row)
    loaders = {}
    for logical in app_index:
        if logical.startswith("app:/bin64/") and logical.endswith("loader.pyd"):
            basename = Path(logical).name
            table = basename[:-len("loader.pyd")]
            if f"res:/staticdata/{table}.fsdbinary" in paths:
                installed = root / "stillness/bin64" / Path(app_index[logical][0]).name
                relative = installed.relative_to(root).as_posix()
                files[relative] = verify_installed(root, app_index, relative)
                loaders[table] = installed
    for table in REQUIRED_NATIVE:
        if table not in loaders:
            raise ValueError(f"Required target native catalog/loader is unavailable: {table}")
    for name in ("blue.pyd", "_pyfsd.pyd", "python312.dll", "bundle.collision"):
        relative = "stillness/bin64/" + name
        files[relative] = verify_installed(root, app_index, relative)
    for logical in ("res:/staticdata/dbuffcollections.static", "res:/localizationfsd/localization_fsd_en-us.pickle"):
        if logical not in paths:
            raise ValueError(f"Required target catalog resource unavailable: {logical}")
    return {"files": files, "resources": resources}, paths, loaders


def validate_output(root, output, force=False, *, build=BUILD):
    original = output.absolute()
    for path in (original, *original.parents):
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError("Refusing redirected catalog output")
    output = Path(os.path.abspath(original))
    resolved = output.resolve()
    protected = [root.resolve(), (root / "ResFiles").resolve(), Path(__file__).resolve().parent,
                 Path(sys.executable).resolve().parent]
    for source in protected:
        if resolved == source or resolved.is_relative_to(source) or source.is_relative_to(resolved):
            raise ValueError("Catalog output overlaps protected source/tool/runtime inputs")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        if not force:
            raise ValueError("Catalog output exists; --force requires an owned catalog snapshot")
        marker = output / "manifest.json"
        if not marker.is_file() or marker.is_symlink():
            raise ValueError("Refusing unowned catalog output replacement")
        saved = json.loads(marker.read_text(encoding="utf-8"))
        if (saved.get("format") != FORMAT or saved.get("build") != build or
                saved.get("archiveSHA256") != PINS_BY_BUILD[build]["stillness/code.ccp"]):
            raise ValueError("Refusing another catalog's output replacement")
    return output


def dbuff_rows(path):
    connection = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        connection.execute("PRAGMA query_only=ON")
        seen = set()
        for key, value in connection.execute("SELECT key,value FROM cache ORDER BY CAST(key AS INTEGER)"):
            row = json.loads(value)
            if not str(key).isdigit() or int(key) in seen or not isinstance(row, dict) or "_key" in row:
                raise ValueError("Invalid or duplicate target DBuff cache identity")
            seen.add(int(key))
            yield {"_key": int(key), **row}
    finally:
        connection.close()


def ecosystem_row(key, ecosystem):
    entry = dump.optional(ecosystem, "entryPattern")
    return {"_key": int(key), "ecosystemID": int(key),
            "entryDungeonID": int(dump.optional(entry, "dungeonID", 0) or 0),
            "name": str(dump.optional(ecosystem, "name", "") or ""),
            **{name: int(dump.optional(ecosystem, name, 0) or 0) for name in (
                "maxBrokenWorldPatterns", "maxNaturalWorldPatterns", "minBrokenWorldPatterns", "minNaturalWorldPatterns")},
            **{name: [dump.landscape_pattern_row(pattern) for pattern in (dump.optional(ecosystem, name, []) or [])]
               for name in ("naturalWorldPatterns", "brokenWorldPatterns")}}


def catalog_reference_report(tables):
    types, groups, categories = tables["types"], tables["groups"], tables["categories"]
    missing_groups = sorted({int(value.groupID) for value in types.values() if int(value.groupID) not in groups})
    missing_categories = sorted({int(value.categoryID) for value in groups.values() if int(value.categoryID) not in categories})
    if missing_groups or missing_categories:
        raise ValueError(f"Target type/group/category closure is incomplete: groups={missing_groups}; categories={missing_categories}")
    return {"typeGroupCategoryClosure": True, "types": len(types), "groups": len(groups), "categories": len(categories),
            "qualification": "Catalog reference presence only; no gameplay capability or native rendering acceptance."}


def raw_native_rows(table, rows, nonfinite):
    if callable(getattr(rows, "keys", None)):
        yield from helpers.mapping_rows(rows, nonfinite, table)
    else:
        if table in REQUIRED_NATIVE:
            raise ValueError(f"Required target catalog root is not a mapping: {table}")
        yield {"_key": "root", "_rootKind": "singleton",
               "value": helpers.normalize(rows, nonfinite, table)}


def export(root, output, force=False, *, build=BUILD):
    root = root.resolve()
    if root.name.lower() == "stillness":
        root = root.parent
    output = validate_output(root, output, force, build=build)
    if os.name != "nt" or sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 12) or struct.calcsize("P") != 8:
        raise RuntimeError("Target native catalogs require Windows CPython 3.12 x64")
    before, paths, loaders = source_receipts(root, build)
    output.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="." + output.name + ".initializing-", dir=output.parent))
    outputs, catalog_files, nonfinite, undecoded, loaded, root_shapes = {}, [], Counter(), {}, {}, {}
    try:
        binroot = root / "stillness/bin64"
        dll_handle = os.add_dll_directory(str(binroot))
        sys.path.append(str(binroot))
        dump.install_blue_stub()
        language, messages = read_localization(paths["res:/localizationfsd/localization_fsd_en-us.pickle"])
        def emit(relative, rows, normalized=False):
            value = helpers.write_rows(work / relative, rows)
            outputs[relative] = {**value, "size": value["bytes"]}
            if normalized:
                catalog_files.append(relative)
        for logical, physical in sorted(paths.items()):
            if logical.startswith("res:/staticdata/"):
                relative = "source-static/" + Path(logical).name
                (work / relative).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(physical, work / relative)
        for table, installed in sorted(loaders.items()):
            module_name = installed.stem
            loader = importlib.import_module(module_name)
            if Path(loader.__file__).resolve() != installed.resolve():
                raise ValueError(f"Target loader originated outside the verified installation: {module_name}")
            physical = paths[f"res:/staticdata/{table}.fsdbinary"]
            with physical.open("rb") as stream:
                header = stream.read(56)
            if len(header) != 56 or struct.unpack_from("<Q", header, 24)[0] != physical.stat().st_size - 32:
                raise ValueError(f"Invalid target cFSD header: {table}")
            rows = loader.load(str(physical))
            mapping = callable(getattr(rows, "keys", None))
            if mapping and len(rows) != struct.unpack_from("<Q", header, 40)[0]:
                raise ValueError(f"Target native root-row count differs: {table}")
            root_shapes[table] = "mapping" if mapping else "singleton"
            emit(f"sidecars/native/{table}.jsonl", raw_native_rows(table, rows, nonfinite))
            if table in NORMALIZED:
                key, filename = NORMALIZED[table]
                emit(filename, (dump.native_row(key, item, rows[item], messages) for item in dump.sorted_keys(rows)), True)
            if table in ("types", "groups", "categories", "dungeons", "ecosystem"):
                loaded[table] = rows
            print(f"Exported target {table}: {len(rows) if mapping else 'singleton'}", flush=True)
        for logical in sorted(paths):
            if logical.endswith(".fsdbinary") and Path(logical).stem not in loaders:
                undecoded[logical] = "No matching indexed installed native loader; exact binary preserved under source-static."
        dungeons, ecosystems = loaded["dungeons"], loaded["ecosystem"]
        emit("frontierDungeonTemplates.jsonl", (dump.frontier_dungeon_row(key, dungeons[key], messages) for key in dump.sorted_keys(dungeons)), True)
        emit("landscapeDungeonTemplates.jsonl", (dump.landscape_dungeon_row(key, dungeons[key]) for key in dump.sorted_keys(dungeons)), True)
        emit("landscapeEcosystems.jsonl", (ecosystem_row(key, ecosystems[key]) for key in dump.sorted_keys(ecosystems)), True)
        emit("dbuffCollections.jsonl", dbuff_rows(paths["res:/staticdata/dbuffcollections.static"]), True)
        emit("sidecars/localization.jsonl", ({"_key": key, "value": helpers.normalize(messages[key])} for key in sorted(messages)))
        collision = "assets/collision/bundle.collision"
        (work / collision).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(binroot / "bundle.collision", work / collision)
        localization = "source-static/localization_fsd_en-us.pickle"
        shutil.copyfile(paths["res:/localizationfsd/localization_fsd_en-us.pickle"], work / localization)
        references = catalog_reference_report(loaded)
        after, _, _ = source_receipts(root, build)
        if before != after:
            raise ValueError("Target source changed during catalog export")
        for file in sorted(work.rglob("*")):
            if file.is_file():
                relative = file.relative_to(work).as_posix()
                value = helpers.fingerprint(file)
                outputs.setdefault(relative, {**value, "size": value["bytes"]})
        manifest = {"format": FORMAT, "build": build, "archiveSHA256": PINS_BY_BUILD[build]["stillness/code.ccp"],
                    "source": {"before": before, "after": after}, "outputs": outputs, "catalogFiles": sorted(catalog_files),
                    "assets": {"collisionBundle": {"path": collision, **outputs[collision]}},
                    "localizationLanguage": language, "localizationMessages": len(messages),
                    "decoder": {"method": "index-verified-exact-target-native-loaders", "python": sys.version, "bits": 64},
                    "rawNonfiniteMetadata": dict(nonfinite), "undecodedResources": undecoded, "catalogValidation": references,
                    "nativeRootShapes": root_shapes,
                    "catalogScope": {"normalizedTables": len(catalog_files), "rawNativeTables": len(loaders),
                        "indexedStaticPayloads": sum(key.startswith("res:/staticdata/") for key in before["resources"]),
                        "geographyExported": False, "landscapePlacementsAvailable": False,
                        "industryPolicy": "Exact target recipe/property/facility inputs preserved; no EVE activities conversion or gameplay activation.",
                        "contentPolicy": "Target dungeon/ecosystem templates only; no absent landscape or donor placements synthesized."},
                    "gameplayCapabilitiesEnabled": [], "activeRuntime": False}
        helpers.write_json(work / "manifest.json", manifest)
        validate_output(root, output, force, build=build)
        helpers.publish(work, output)
        return manifest
    finally:
        if work.exists():
            shutil.rmtree(work)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-root", required=True, type=Path)
    parser.add_argument("--build", type=int, choices=PINS_BY_BUILD, default=BUILD)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    output = args.out or Path(__file__).resolve().parents[2] / "_local/frontier-catalogs" / str(args.build)
    manifest = export(args.client_root, output, args.force, build=args.build)
    print(helpers.canonical({"build": args.build, "output": str(output), "catalogFiles": manifest["catalogFiles"], "counts": manifest["catalogValidation"]}))


if __name__ == "__main__":
    main()
