#!/usr/bin/env python3
"""Install Creation Presets and local inventory data in a verified archive."""

import argparse
import hashlib
import json
from pathlib import Path
import sys
from zipfile import BadZipFile, ZipFile

from patch_frontier_creation_transform import (
    CreationTransformPatchError,
    inspect_member,
    patched_member,
    rewrite_archive,
)
from patch_3712181_reflex_creation import TARGET_BUILD, legacy_ship_publication_type_ids


BUILD = 3712181
MEMBER = "frontier/creation/client/management/view.pyc"
SUPPORT_SOURCES = (
    Path(__file__).with_name("creation_preset_view_adapter.py"),
    Path(__file__).with_name("creation_preset_scene_3712181_adapter.py"),
)
MODULE = (
    "32fe460a4807809b4709fa4f66685052c2cf063f8fa29e8cbc8622bdcf68635e",
    Path(__file__).with_name("creation_preset_view_3712181_adapter.py"),
    "_evejs_install_3712181_creation_preset_view",
    b"EVEJS_3712181_CREATION_PRESETS_ORIGINAL_V1",
    b"EVEJS_3712181_CREATION_PRESETS_ADAPTER_V1",
)
TYPE_MEMBER = "evetypes/__init__.pyc"
HEAVY_ADAPTER = Path(__file__).with_name("heavy_creation_modules_3712181_adapter.py")
HEAVY_CATALOG = (Path(__file__).resolve().parents[2]
                 / "server/src/services/frontier/data/heavyCreationModules3712181.json")
EXOTRONIC_PROCESSOR_CATALOG = HEAVY_CATALOG.with_name("exotronicProcessor3712181.json")
OPTIONAL_INPUT_MODULE_CATALOG = HEAVY_CATALOG.with_name("optionalInputUpgrade3712181.json")
OVERCLOCKER_CATALOG = HEAVY_CATALOG.with_name("creationOverclocker3712181.json")
TARGET_PUBLICATION_CATALOG = HEAVY_CATALOG.with_name("legacyShipPublication3767371.json")
OVERCLOCKER_INVENTORY_FIELDS = (
    "typeID", "groupID", "categoryID", "iconID", "mass", "volume", "capacity",
    "radius", "portionSize", "published", "name", "description",
)
TYPE_MODULE = (
    "85d91886b286c4d13759f20c97b6436ab9dc666b434d4fa903fa013dd243ec85",
    HEAVY_ADAPTER,
    "_evejs_install_3712181_overclocker_inventory",
    b"EVEJS_3712181_CYCLE_CONTROLLER_TYPE_ORIGINAL_V1",
    b"EVEJS_3712181_CYCLE_CONTROLLER_TYPE_ADAPTER_V1",
)
TYPE_SUPPORT_SOURCES = (
    Path(__file__).with_name("cycle_controller_type_3712181_adapter.py"),
    Path(__file__).with_name("legacy_ship_publication_3712181_adapter.py"),
    Path(__file__).with_name("overclocker_type_3712181_adapter.py"),
)
DOGMA_MEMBER = "dogma/data.pyc"
DOGMA_MODULE = (
    "98f989185fbc27839d75cead4a819d6a5dae75c557bbb5c1a1543c7bd55f7b25",
    HEAVY_ADAPTER,
    "_evejs_install_3712181_creation_dogma",
    b"EVEJS_3712181_HEAVY_CREATION_DOGMA_ORIGINAL_V1",
    b"EVEJS_3712181_HEAVY_CREATION_DOGMA_ADAPTER_V1",
)
DOGMA_SUPPORT_SOURCES = (Path(__file__).with_name("exotronic_processor_3712181_adapter.py"),)
MEMBERS = {
    MEMBER: (MODULE, SUPPORT_SOURCES),
    TYPE_MEMBER: (TYPE_MODULE, TYPE_SUPPORT_SOURCES),
    DOGMA_MEMBER: (DOGMA_MODULE, DOGMA_SUPPORT_SOURCES),
}
# The target's Python payloads match 3712181, but its bytecode headers differ.
TARGET_MEMBERS = {
    MEMBER: (("37c5e4f214ea3de366095f0a528162012410a2d2247ba945396492213d213868", *MODULE[1:]), SUPPORT_SOURCES),
    TYPE_MEMBER: (("472b7089275609004314e59e71a23e2e96f948427728fd219d2bffda7d3f12ac", *TYPE_MODULE[1:]), TYPE_SUPPORT_SOURCES),
    DOGMA_MEMBER: (("30ad25218d997a42d7ca5e70b6b1750b381113876a33164f2c3bb5d78485712b", *DOGMA_MODULE[1:]), DOGMA_SUPPORT_SOURCES),
}
BUILD_MEMBERS = {BUILD: MEMBERS, TARGET_BUILD: TARGET_MEMBERS}
# Exact target wrappers for earlier publication lists.
PREVIOUS_TARGET_TYPE_SHA256 = (
    "113f2fd971697147c552948f4e5299d24889a6d9639269d327f1909be7715f96",
    "cc8ccf02559075e933099ca470c99d943495432a58773c324c89e65e6fddec4b",
    "a95b6bc063dc1b76aa703e787ce02d844d0f333e6dea61c152dffd33b7931867",
)


def _published_ship_type_ids(build):
    legacy_ids = legacy_ship_publication_type_ids()
    if build == BUILD:
        return legacy_ids

    try:
        type_ids = json.loads(TARGET_PUBLICATION_CATALOG.read_text(encoding="utf-8"))["publishedShipTypeIDs"]
        if (not isinstance(type_ids, list) or any(type(type_id) is not int for type_id in type_ids)
                or len(set(type_ids)) != len(type_ids) or not set(type_ids).issubset(legacy_ids)):
            raise ValueError("Expected unique legacy ship type IDs")
    except (ValueError, TypeError, KeyError) as error:
        raise CreationTransformPatchError(f"Invalid build {build} legacy ship publication policy") from error
    return tuple(type_ids)


def _module_data(build=BUILD):
    heavy_modules = json.loads(HEAVY_CATALOG.read_text(encoding="utf-8"))
    processor = json.loads(EXOTRONIC_PROCESSOR_CATALOG.read_text(encoding="utf-8"))
    optional_input = json.loads(OPTIONAL_INPUT_MODULE_CATALOG.read_text(encoding="utf-8"))
    overclocker = json.loads(OVERCLOCKER_CATALOG.read_text(encoding="utf-8"))
    return {
        TYPE_MEMBER: {
            "creation_modules": [*heavy_modules, processor, optional_input],
            "published_ship_type_ids": _published_ship_type_ids(build),
            "overclocker": {field: overclocker[field] for field in OVERCLOCKER_INVENTORY_FIELDS},
        },
        DOGMA_MEMBER: {"heavy_modules": heavy_modules, "exotronic_processor": processor,
                       "optional_input_module": optional_input},
    }


def inspect_archive(archive, build=BUILD):
    found = {}
    data = _module_data(build)
    with ZipFile(archive) as source:
        for name, (module, support_sources) in BUILD_MEMBERS[build].items():
            entries = [entry for entry in source.infolist() if entry.filename == name]
            if len(entries) != 1:
                raise CreationTransformPatchError(f"Expected exactly one {name}")
            previous_hashes = PREVIOUS_TARGET_TYPE_SHA256 if build == TARGET_BUILD and name == TYPE_MEMBER else ()
            found[name] = inspect_member(source.read(entries[0]), module,
                                         support_sources=support_sources, adapter_data=data.get(name),
                                         previous_hashes=previous_hashes)
    states = {state for state, _ in found.values()}
    return (next(iter(states)) if len(states) == 1 else "outdated"), found


def _updated_member(name, original, data, build):
    module, support_sources = BUILD_MEMBERS[build][name]
    return patched_member(original, *module[1:], support_sources=support_sources, adapter_data=data.get(name))


def expected_member_hashes(archive, build=BUILD):
    _, members = inspect_archive(archive, build)
    data = _module_data(build)
    return {
        name: hashlib.sha256(_updated_member(name, original, data, build)).hexdigest()
        for name, (_, original) in members.items()
    }


def patch_archive(archive, build=BUILD):
    state, members = inspect_archive(archive, build)
    if state in {"source", "outdated"}:
        data = _module_data(build)
        replacements = {
            name: _updated_member(name, original, data, build)
            for name, (member_state, original) in members.items()
            if member_state != "patched"
        }
        rewrite_archive(archive, replacements)
    if inspect_archive(archive, build)[0] != "patched":
        raise CreationTransformPatchError("Creation Presets patch verification failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=BUILD_MEMBERS, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        raise CreationTransformPatchError("Python 3.12 exactly is required for client bytecode")
    if args.check:
        print(inspect_archive(args.archive, args.build)[0])
    else:
        patch_archive(args.archive, args.build)
        print("patched")


if __name__ == "__main__":
    try:
        main()
    except (CreationTransformPatchError, OSError, BadZipFile, ValueError) as error:
        print(f"[evejs-frontier] {error}", file=sys.stderr)
        raise SystemExit(1)
