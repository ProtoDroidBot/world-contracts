#!/usr/bin/env python3
"""Independently verify an isolated Stillness Windows stage without launching it.

The retail installation and completed stage are read-only inputs. Optional patch
probes operate only on separate disposable native/archive copies. TLS signatures
are checked with Node's native X509 implementation, independently of node-forge.
"""

import argparse
import base64
import configparser
import csv
import dis
import hashlib
import importlib.util
import json
import marshal
import os
from pathlib import Path
import re
import shutil
import ssl
import stat
import struct
import subprocess
import sys
import tempfile
import types
import zipfile


HERE = Path(__file__).resolve().parent
REPOSITORY = HERE.parents[1]
BUILD = 3693609
EXPECTED_MEMBERS = frozenset(("menucheckers/celestialCheckers.pyc", "frontier/beta.pyc",
                              "frontier/shell/common/const.pyc"))
EXPECTED_PATCHED_MEMBER_SHA256 = {
    "menucheckers/celestialCheckers.pyc": "1a55f9a9a935d6b6908a1ea4f8761c8f0b4014a95341a3a30b0d2737e197fd64",
    "frontier/beta.pyc": "2a14b5de8ad749b14336e276a859338cf3d43ae7c923c660c140be04b1dcef00",
    "frontier/shell/common/const.pyc": "4c14687cc93afeaf333909efd24859a075e4111e3aa8b76b949ac268a6108785",
}
EXPECTED_PATCHED_MEMBERS = {
    3693609: EXPECTED_PATCHED_MEMBER_SHA256,
    3712181: {
        "eve/client/script/ui/services/menusvc.pyc": "bcabf8868aa75daa259cfc6f4554896ed5091eb949ff9d41d3c7607d26ca7ed2",
        "menucheckers/celestialCheckers.pyc": "f89df6b07aa62fed629dbc5f6885db37a551a57b926b26b9e61657d0faab7c75",
        "frontier/beta.pyc": "a14e82c5335a19406752d4bdf50831af491702763c6ccd935aabd33094b9c379",
        "frontier/shell/common/const.pyc": "8f6716d828aa3bbb8787610ad919ed3bcfbfb74cd3a05819c3af893b27d65499",
        "eve/common/script/sys/eveCfg.pyc": "1a6e1815cc0a0c58805949e116698ed1c852e23636ce4cbd1ba64a50ad37b255",
        "frontier/smart_assemblies/client/smart_assembly_svc.pyc": "6aa6d1711ffea2bd1f4f2ce57d1fc7e5723f5d1fe99e00e30220e6747dfebcf1",
        "frontier/smart_assemblies/client/proto_messenger.pyc": "1348cca571302cfef9556ee522418cafbef2b9b739d0f31259732efc0eea4b2a",
        "frontier/smart_assemblies/client/storage/smart_storage_inventory.pyc": "f48782f8cf4621c8b42e63e37794b1f51f76a4be98c339706574329a16875b96",
        "eveProto/generated/eve_public/assembly/container_pb2.pyc": "84968ff769841c481032ef3a30b187bd0ffcdf7a2a44d51fa8fcf83615d2735c",
        "eveProto/generated/eve_public/assembly/storageunit/api/requests_pb2.pyc": "71a1679179887cd9780f2e776a0b605830e790d8ba08e5b84e60c0a69c07ca54",
        "frontier/digitalchemistry/client/facility.pyc": "772cebadc80b6c89e2096bb530b7d049f3b373e7827f569acccc43c0ed0bd26b",
        "frontier/digitalchemistry/client/controller.pyc": "63f641d9c5561e24fcd2991dfe07419a5aed8c80a3e410930d63f84f6b46aaa2",
        "frontier/digitalchemistry/client/ui/active_recipe_panel.pyc": "efbd613a496e39b9d0d9d41f52bbd1b15345a174fec968419304fd4db5fd0cfb",
        "frontier/digitalchemistry/client/ui/page.pyc": "699661afab5358566c63b2136e7beb4dc981d6324c63a23d1e4013c4b553c5ca",
        "frontier/base_building/client/build/browse_mode/view_mode.pyc": "f3b45f085e8c11368f8df09905828a403813230ab196f2ece35eec8658632450",
        "frontier/industry/common/data_loader.pyc": "ece616fe8b6645b713ae21ec211e93e21397e3cd0504c568f929d3de29973ea8",
        "eve/client/script/environment/spaceObject/spaceObject.pyc": "64103b5493b07119dccf998077f3e2f49f45e9e217b4da7a37f490ae45427038",
        "frontier/base_building/client/construction_site/controllers.pyc": "0d117ffcbb1185a45713c51f30fae77d242d8a675a3c4bfd1ff80d3ccd3a9262",
        "frontier/smart_assemblies/client/storage/controller.pyc": "385722fd5c7fde3c7f4414f51919b6d2e6273159275d75c0809f472554d290e9",
        "frontier/smart_assemblies/client/window/window.pyc": "f41fc3c962da4c0b7f021fd3681a19afc4ac804a352b8020d4e54fa206b90c49",
    },
}
MUTATED_FILES = frozenset(("code.ccp", "manifest.dat", "bin64/blue.pyd",
                           "bin64/cacert.pem", "bin64/packages/certifi/cacert.pem"))


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(path, algorithm="sha256"):
    value = hashlib.new(algorithm)
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def no_reparse(path):
    value = path.lstat()
    require(not stat.S_ISLNK(value.st_mode)
            and not getattr(value, "st_file_attributes", 0) & 0x400,
            f"Unexpected reparse point: {path}")


def no_reparse_ancestors(path):
    for candidate in (path, *path.parents):
        no_reparse(candidate)


def validate_report_path(report, client_root, stage):
    """Keep receipt publication outside both read-only inputs, including aliases."""
    source = client_root / "stillness" if (client_root / "stillness/start.ini").is_file() else client_root
    retail_container, staged_container = source.resolve().parent, stage.resolve()
    output = report.absolute()
    resolved = output.resolve()
    require(not resolved.is_relative_to(retail_container)
            and not resolved.is_relative_to(staged_container),
            "Verification report must be outside the retail installation/cache and completed stage")
    for candidate in (output, *output.parents):
        try:
            candidate.lstat()
        except FileNotFoundError:
            continue
        no_reparse(candidate)
    if output.exists():
        require(output.is_file() and output.stat().st_nlink == 1,
                "Verification report destination must be a regular, unshared file")
    return output


def compare_file(source, staged, expected_md5=None):
    no_reparse(source)
    no_reparse(staged)
    require(not os.path.samefile(source, staged), f"Stage shares a source file/hardlink: {staged}")
    require(source.stat().st_size == staged.stat().st_size, f"Copied file size differs: {staged}")
    original_hash = hashlib.sha256()
    original_md5 = hashlib.md5()
    with source.open("rb") as left, staged.open("rb") as right:
        while True:
            before, after = left.read(1024 * 1024), right.read(1024 * 1024)
            require(before == after, f"Copied file contents differ: {staged}")
            if not before:
                break
            original_hash.update(before)
            original_md5.update(before)
    if expected_md5 is not None:
        require(original_md5.hexdigest() == expected_md5, f"Indexed cache MD5 differs: {source}")
    return original_hash.hexdigest()


def compare_cache(source, staged, index_paths=(), progress=False):
    no_reparse_ancestors(source)
    no_reparse_ancestors(staged)
    aggregate, count, total = hashlib.sha256(), 0, 0
    indexed = {}
    for index_path in index_paths:
        with index_path.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.reader(handle):
                if not row:
                    continue
                relative, expected = row[1], (row[2], int(row[3]))
                path = Path(relative)
                require(not path.is_absolute() and ".." not in path.parts, "Unsafe indexed cache path")
                require(relative not in indexed or indexed[relative] == expected, "Conflicting indexed cache receipt")
                indexed[relative] = expected
    source_names = set()
    for directory, folders, files in os.walk(source, followlinks=False):
        folders.sort()
        for name in folders:
            no_reparse(Path(directory) / name)
        for name in sorted(files):
            original = Path(directory) / name
            relative = original.relative_to(source)
            source_names.add(relative.as_posix())
            target = staged / relative
            require(target.is_file(), f"Copied cache file missing: {relative}")
            no_reparse_ancestors(target.parent)
            expected = indexed.get(relative.as_posix())
            if expected is not None:
                require(original.stat().st_size == expected[1], f"Indexed cache size differs: {relative}")
            receipt = compare_file(original, target, expected[0] if expected else None)
            aggregate.update(relative.as_posix().encode() + b"\0" + receipt.encode() + b"\n")
            count += 1
            total += original.stat().st_size
            if progress and count % 10000 == 0:
                print(f"[verify-stage] Compared {count} isolated cache files ({total} source bytes)", file=sys.stderr, flush=True)
    staged_names = set()
    for directory, folders, files in os.walk(staged, followlinks=False):
        for name in folders:
            no_reparse(Path(directory) / name)
        for name in files:
            no_reparse(Path(directory) / name)
            staged_names.add((Path(directory) / name).relative_to(staged).as_posix())
    require(source_names == staged_names, "Copied cache file inventory differs from its source")
    require(set(indexed).issubset(source_names), "Required indexed resource is absent from cache")
    return {"mode": "copy", "files": count, "bytes": total, "allBytesCompared": True,
            "allFileIdentitiesDistinct": True, "indexedMd5AndSizeVerified": len(indexed),
            "aggregateSha256": aggregate.hexdigest()}


def compare_archive_occurrences(source_path, staged_path, expected_members=EXPECTED_MEMBERS):
    changed = []
    with zipfile.ZipFile(source_path) as source, zipfile.ZipFile(staged_path) as staged:
        original, target = source.infolist(), staged.infolist()
        require(source.comment == staged.comment, "Archive comment changed")
        require(len(original) == len(target), "Archive occurrence count changed")
        expected_counts = {name: 0 for name in expected_members}
        for ordinal, (before, after) in enumerate(zip(original, target)):
            require(before.filename == after.filename, f"Archive occurrence reordered: {ordinal}")
            for attribute in ("date_time", "compress_type", "comment", "extra", "create_system",
                              "external_attr", "internal_attr", "flag_bits", "create_version", "extract_version"):
                require(getattr(before, attribute) == getattr(after, attribute),
                        f"Archive metadata changed: {ordinal}:{before.filename}:{attribute}")
            left, right = source.read(before), staged.read(after)
            if before.filename in expected_counts:
                expected_counts[before.filename] += 1
            if left != right:
                require(before.filename in expected_members,
                        f"Unrelated archive occurrence changed: {ordinal}:{before.filename}")
                changed.append({"member": before.filename, "ordinal": ordinal,
                                "sourceSha256": hashlib.sha256(left).hexdigest(),
                                "targetSha256": hashlib.sha256(right).hexdigest()})
        require(all(count == 1 for count in expected_counts.values()),
                "Selected patch member is absent or duplicated")
        require({row["member"] for row in changed} == set(expected_members),
                "Archive changed-member set differs from the scoped target plan")
        return {"occurrences": len(original), "changed": changed,
                "unchangedOccurrences": len(original) - len(changed),
                "duplicateOccurrencesPreserved": True}


def verify_archive(source, stage, expected_hashes, build):
    report = compare_archive_occurrences(source, stage, expected_hashes)
    require({row["member"]: row["targetSha256"] for row in report["changed"]}
            == expected_hashes, f"Patched archive member bytes differ from audited {build} outputs")
    return report


def expected_core_members(build, source_archive, staged_archive, marker):
    hashes = dict(EXPECTED_PATCHED_MEMBERS[build])
    if build != 3712181:
        return hashes

    import patch_3712181_local_shipyard as shipyard
    import patch_3712181_optional_production as production
    import patch_3712181_legacy_chemistry as legacy_chemistry
    import patch_3712181_chemistry_storage as chemistry_storage
    import patch_3712181_creation_presets as creation_presets
    import patch_stillness_map_channels as map_channels

    _, preset_members = creation_presets.inspect_archive(staged_archive)
    require(preset_members[creation_presets.MEMBER][0] != "source", "Creation Presets adapter is absent")
    current_preset_hashes = creation_presets.expected_member_hashes(source_archive)
    with zipfile.ZipFile(staged_archive) as archive:
        for member, (state, _) in preset_members.items():
            if state == "patched":
                hashes[member] = current_preset_hashes[member]
            elif state == "outdated":
                hashes[member] = hashlib.sha256(archive.read(member)).hexdigest()

    shipyard_state = shipyard.inspect_archive(staged_archive)
    require(shipyard_state != "source", "Smart Assembly build adapter is absent")
    if shipyard_state == "outdated":
        with zipfile.ZipFile(staged_archive) as archive:
            for member, (kind, source_hash) in shipyard.MEMBERS.items():
                member_hash = hashlib.sha256(archive.read(member)).hexdigest()
                if kind in shipyard.CONSTRUCTION_ROLES:
                    require(member_hash in (source_hash, hashes[member]), "Unknown previous construction site fingerprint")
                    if member_hash == source_hash:
                        hashes.pop(member)
                else:
                    require(member_hash in shipyard.PREVIOUS_SHA256[kind], "Unknown previous shipyard fingerprint")
                    hashes[member] = member_hash
    else:
        require(shipyard_state == "patched", "Unknown local shipyard adapter state")

    production_state = production.inspect_archive(staged_archive)
    if production_state == "source":
        require(marker.get("optionalProductionUpgrade") is None, "Optional production receipt has no staged patch")
    elif production_state == "patched":
        hashes.update(production.expected_member_hashes(source_archive))
    else:
        with zipfile.ZipFile(staged_archive) as archive:
            for member in production.MEMBERS:
                hashes[member] = hashlib.sha256(archive.read(member)).hexdigest()

    chemistry_state = legacy_chemistry.inspect_archive(staged_archive)
    if chemistry_state == "patched":
        hashes.update(legacy_chemistry.expected_member_hashes(source_archive))
    elif chemistry_state == "outdated":
        with zipfile.ZipFile(staged_archive) as archive:
            hashes[legacy_chemistry.MEMBER] = hashlib.sha256(archive.read(legacy_chemistry.MEMBER)).hexdigest()
            recipe_hash = hashlib.sha256(archive.read(legacy_chemistry.RECIPE_MEMBER)).hexdigest()
        if recipe_hash != legacy_chemistry.RECIPE_SOURCE_SHA256:
            hashes[legacy_chemistry.RECIPE_MEMBER] = recipe_hash
    else:
        require(marker.get("legacyChemistryUpgrade") is None,
                "Legacy Chemistry upgrade receipt has no staged patch")

    storage_state = chemistry_storage.inspect_archive(staged_archive)
    if storage_state == "outdated":
        with zipfile.ZipFile(staged_archive) as archive:
            for member, (kind, _source_hash) in chemistry_storage.MEMBERS.items():
                member_hash = hashlib.sha256(archive.read(member)).hexdigest()
                require(member_hash in chemistry_storage.PREVIOUS_SHA256[kind], "Unknown previous Chemistry storage fingerprint")
                hashes[member] = member_hash
    else:
        require(storage_state == "patched", "Chemistry storage adapter is absent")
    _, map_members = map_channels.inspect_archive(staged_archive, build)
    current_map_hashes = None
    with zipfile.ZipFile(staged_archive) as archive:
        for member, (state, _) in map_members.items():
            if state == "patched":
                if current_map_hashes is None:
                    current_map_hashes = map_channels.expected_member_hashes(source_archive, build)
                hashes[member] = current_map_hashes[member]
            elif state == "outdated":
                hashes[member] = hashlib.sha256(archive.read(member)).hexdigest()
    if marker.get("mapChannelsUpgrade") is not None:
        require(all(state != "source" for state, _ in map_members.values()),
                "Map channels upgrade receipt has a missing archive patch")
    return hashes


def expected_legacy_ship_creation_members(source_archive, stage, marker):
    current = marker.get("legacyShipCreationFitting")
    previous_fitting = marker.get("reflexCreationFitting")
    previous_preview = marker.get("reflexCreationPreview")
    receipts = [receipt for receipt in (current, previous_fitting, previous_preview) if receipt is not None]
    if not receipts:
        return {}
    require(marker.get("build") == 3712181 and len(receipts) == 1 and isinstance(receipts[0], dict),
            "Invalid legacy ship Creation receipt")
    receipt = receipts[0]
    from patch_3712181_reflex_creation import (
        PREVIOUS_MEMBER_HASHES, catalog_identity, expected_member_hashes, is_previous_receipt,
        previous_roster_fitting_state,
    )

    previous_state = previous_roster_fitting_state(current)
    if previous_state is not None:
        expected_hashes = PREVIOUS_MEMBER_HASHES[previous_state]
    elif current is not None:
        require(all(receipt.get(key) == value for key, value in catalog_identity().items()),
                "Staged legacy ship Creation catalogs differ")
        expected_hashes = expected_member_hashes(source_archive)
    else:
        if previous_preview is not None:
            state = "previous-preview"
        elif receipt.get("format") == "evejs-frontier-reflex-creation-fitting-v2":
            state = "previous-box-fitting"
        else:
            state = "previous-fitting"
        require(is_previous_receipt(state, receipt), "Previous Reflex Creation receipt differs")
        expected_hashes = PREVIOUS_MEMBER_HASHES[state]
    backup = Path(str(receipt.get("clientPatchBackup", ""))).absolute()
    require(backup.parent == stage / ".evejs-backups", "Legacy ship fitting backup escapes the stage")
    hashes = receipt.get("prePatchHashes")
    require(isinstance(hashes, dict) and set(hashes) == {"code.ccp", "manifest.dat", ".evejs-frontier-stage.json"},
            "Legacy ship fitting backup receipt is incomplete")
    for relative, expected_hash in hashes.items():
        file = backup / relative
        no_reparse_ancestors(file)
        require(digest(file) == expected_hash, "Legacy ship fitting backup differs: " + relative)
    return expected_hashes


def verify_optional_xmpp_port(source_path, staged_path, stage, marker):
    """Independently derive the only additional permitted member bytes."""
    receipt = marker.get("xmppPortAdapter")
    if receipt is None:
        return None
    require(isinstance(receipt, dict) and receipt.get("format") == "evejs-frontier-xmpp-port-stage-v1",
            "Invalid optional XMPP port receipt")
    port, name = receipt.get("port"), "xmpp/xmppConnection.pyc"
    require(type(port) is int and 1 <= port <= 65535, "Invalid optional XMPP port")
    with zipfile.ZipFile(source_path) as original, zipfile.ZipFile(staged_path) as updated:
        left = [item for item in original.infolist() if item.filename == name]
        right = [item for item in updated.infolist() if item.filename == name]
        require(len(left) == len(right) == 1, "Ambiguous optional XMPP member")
        before, after = original.read(left[0]), updated.read(right[0])
    source_sha = hashlib.sha256(before).hexdigest()
    require(source_sha == receipt.get("sourceMemberSha256") ==
            "43f906a815b896c54421f2908a9a6167f49a3ca31ccc70cacbfe3913b1f61562",
            "Optional XMPP source fingerprint differs")
    require(sys.version_info[:2] == (3, 12) and before[:4] == importlib.util.MAGIC_NUMBER,
            "Optional XMPP verification requires CPython3.12")
    changes = []
    def derive(code):
        if code.co_qualname == "XmppConnection.__init__":
            instructions = list(dis.get_instructions(code))
            loads = [item for item in instructions if item.offset == 116]
            require(len(loads) == 1 and loads[0].opname == "LOAD_CONST" and loads[0].argval == 5222,
                    "Optional XMPP source constructor differs")
            require(any(item.offset == 120 and item.opname == "STORE_ATTR" and item.argval == "port"
                        for item in instructions), "Optional XMPP source assignment differs")
            changes.append(code.co_qualname)
            return code
        constants = tuple(derive(value) if isinstance(value, types.CodeType) else value for value in code.co_consts)
        return code.replace(co_consts=constants) if any(a is not b for a, b in zip(constants, code.co_consts)) else code
    derive(marshal.loads(before[16:]))
    require(changes == ["XmppConnection.__init__"], "Optional XMPP constructor is ambiguous")
    integer = b"i" + struct.pack("<i", 5222)
    require(before.count(integer) == 1 and before[2278:2283] == integer,
            "Optional XMPP integer span differs from the pinned source")
    expected = before[:2279] + struct.pack("<i", port) + before[2283:]
    require(after == expected and hashlib.sha256(after).hexdigest() == receipt.get("memberSha256"),
            "Optional XMPP bytes differ from the one audited constant rewrite")
    backup = Path(str(receipt.get("backup", ""))).absolute()
    require(backup.parent == stage / ".evejs-backups", "Optional XMPP backup escapes the stage")
    no_reparse_ancestors(backup)
    hashes = receipt.get("preHashes")
    require(isinstance(hashes, dict) and set(hashes) == {"code.ccp", "manifest.dat", ".evejs-frontier-stage.json"},
            "Optional XMPP backup receipt is incomplete")
    for relative, expected_hash in hashes.items():
        file = backup / relative
        no_reparse_ancestors(file)
        require(digest(file) == expected_hash, "Optional XMPP backup differs: " + relative)
    return {"port": port, "member": name, "sha256": hashlib.sha256(after).hexdigest(),
            "singleConstantRewriteVerified": True, "backupFilesVerified": 3}


def verify_optional_strafe_input(source_path, staged_path, stage, marker):
    """Derive the exact two-byte entry guard independently of the patcher."""
    receipt = marker.get("strafeInputAdapter")
    if receipt is None:
        return None
    require(marker.get("build") == BUILD and isinstance(receipt, dict)
            and receipt.get("format") == "evejs-frontier-strafe-input-stage-v1"
            and type(receipt.get("disabled")) is bool, "Invalid optional strafe input receipt")
    name = "frontier/navigation/client/integration.pyc"
    with zipfile.ZipFile(source_path) as original, zipfile.ZipFile(staged_path) as updated:
        left = [item for item in original.infolist() if item.filename == name]
        right = [item for item in updated.infolist() if item.filename == name]
        require(len(left) == len(right) == 1, "Ambiguous optional strafe input member")
        before, after = original.read(left[0]), updated.read(right[0])
    source_sha = hashlib.sha256(before).hexdigest()
    require(source_sha == receipt.get("sourceMemberSha256") ==
            "6dde4923e7fc207fc1d472767463befaf0eb86d3ac1d580a6c4acf41fa3440ee",
            "Optional strafe input source fingerprint differs")
    require(sys.version_info[:2] == (3, 12) and before[:4] == importlib.util.MAGIC_NUMBER,
            "Optional strafe input verification requires CPython3.12")
    def walk(code):
        yield code
        for value in code.co_consts:
            if isinstance(value, types.CodeType):
                yield from walk(value)
    matches = [code for code in walk(marshal.loads(before[16:]))
               if code.co_qualname == "ShipNavigationIntegration._handle_strafe_request"]
    require(len(matches) == 1, "Optional strafe handler is ambiguous")
    code = matches[0]
    operations = list(dis.get_instructions(code))
    require(hashlib.sha256(code.co_code).hexdigest() ==
            "6546cd007aa12c2ee1482cbec1e9f2dee3ed9e4d2d628d6e6c76106ab53bb386"
            and code.co_consts == (None,) and code.co_flags == 16777219
            and [(item.offset, item.opname, item.argval) for item in operations[:2]] ==
                [(0, "RESUME", 0), (2, "LOAD_GLOBAL", "raise_if_throttled")]
            and before.count(code.co_code) == 1 and before[32858:33244] == code.co_code,
            "Optional strafe source entry span differs")
    expected = before[:32860] + bytes((dis.opmap["RETURN_CONST"], 0)) + before[32862:] if receipt["disabled"] else before
    require(after == expected and hashlib.sha256(after).hexdigest() == receipt.get("memberSha256"),
            "Optional strafe bytes differ from the one audited entry guard")
    backup = Path(str(receipt.get("backup", ""))).absolute()
    require(backup.parent == stage / ".evejs-backups", "Optional strafe input backup escapes the stage")
    no_reparse_ancestors(backup)
    hashes = receipt.get("preHashes")
    require(isinstance(hashes, dict) and set(hashes) == {"code.ccp", "manifest.dat", ".evejs-frontier-stage.json"},
            "Optional strafe input backup receipt is incomplete")
    for relative, expected_hash in hashes.items():
        file = backup / relative
        no_reparse_ancestors(file)
        require(digest(file) == expected_hash, "Optional strafe input backup differs: " + relative)
    return {"disabled": receipt["disabled"], "member": name, "sha256": hashlib.sha256(after).hexdigest(),
            "singleEntryGuardVerified": True, "originalBodyRetained": True, "backupFilesVerified": 3}


def manifest_entries(data):
    require(len(data) >= 8, "Manifest is truncated")
    version, count = struct.unpack_from("<II", data)
    require(version == 4 and 0 < count < 100000, "Unexpected manifest header")
    cursor, entries, names = 8, [], set()
    for _ in range(count):
        flags, length = struct.unpack_from("<II", data, cursor)
        cursor += 8
        require(flags in (0, 1) and 0 < length <= 4096, "Unexpected manifest entry")
        name = data[cursor:cursor + length].decode("utf-8")
        cursor += length
        require(name not in names, "Duplicate manifest entry")
        names.add(name)
        offset = None
        if flags == 0:
            size, = struct.unpack_from("<I", data, cursor)
            cursor += 4
            require(size == 32 and cursor + size <= len(data), "Unexpected manifest digest")
            offset = cursor
            cursor += size
        entries.append({"name": name, "flags": flags, "offset": offset})
    return entries, cursor


def verify_manifest(source_path, staged_path, stage, targets):
    original, updated = source_path.read_bytes(), staged_path.read_bytes()
    left, trailer = manifest_entries(original)
    right, target_trailer = manifest_entries(updated)
    require(left == right and trailer == target_trailer and len(original) == len(updated),
            "Manifest layout changed")
    require(original[trailer:] == updated[trailer:], "Manifest signature trailer changed")
    allowed, selected = set(), set()
    for entry in left:
        if entry["name"] not in targets:
            continue
        require(entry["flags"] == 0, "Selected manifest entry is not a file digest")
        normalized = entry["name"].replace("\\", "/")
        require(normalized.startswith("root:/"), "Selected manifest path is not rooted")
        relative = Path(normalized[len("root:/"):])
        require(not relative.is_absolute() and ".." not in relative.parts, "Unsafe manifest path")
        offset = entry["offset"]
        expected = bytes.fromhex(digest(stage / relative))
        require(updated[offset:offset + 32] == expected, f"Stale manifest digest: {relative}")
        selected.add(entry["name"])
        allowed.update(range(offset, offset + 32))
    require(selected == set(targets), "Required manifest target missing")
    require(all(index in allowed for index, (before, after) in enumerate(zip(original, updated))
                if before != after), "Manifest changed outside selected digest spans")
    return {"targets": sorted(selected), "onlyTargetDigestSpansChanged": True,
            "trailerSha256": hashlib.sha256(original[trailer:]).hexdigest()}


def pe_offsets(data):
    require(data[:2] == b"MZ", "Missing MZ header")
    pe, = struct.unpack_from("<I", data, 0x3c)
    require(data[pe:pe + 4] == b"PE\0\0", "Missing PE signature")
    require(struct.unpack_from("<H", data, pe + 4)[0] == 0x8664, "Expected AMD64 PE")
    optional = pe + 24
    require(struct.unpack_from("<H", data, optional)[0] == 0x20b, "Expected PE32+")
    return optional + 64, optional + 112 + 4 * 8


def pe_checksum(data, checksum_offset):
    normalized = bytearray(data)
    normalized[checksum_offset:checksum_offset + 4] = bytes(4)
    if len(normalized) % 2:
        normalized.append(0)
    total = sum(struct.unpack(f"<{len(normalized) // 2}H", normalized))
    while total >> 16:
        total = (total & 0xffff) + (total >> 16)
    return total + len(data)


def verify_native(source_path, staged_path, profile):
    original, updated = source_path.read_bytes(), staged_path.read_bytes()
    require(len(original) == profile["source"]["size"]
            and hashlib.sha256(original).hexdigest() == profile["source"]["sha256"], "Native source fingerprint differs")
    require(len(updated) == profile["target"]["size"]
            and hashlib.sha256(updated).hexdigest() == profile["target"]["sha256"], "Native target fingerprint differs")
    checksum, security = pe_offsets(original)
    require(pe_offsets(updated) == (checksum, security), "Native PE header moved")
    offset, size = struct.unpack_from("<II", original, security)
    require(offset + size == len(original) and len(updated) == offset,
            "Native target did not strip exactly the certificate overlay")
    require(updated[security:security + 8] == bytes(8), "Native target retains security directory")
    actual_checksum, = struct.unpack_from("<I", updated, checksum)
    require(actual_checksum == pe_checksum(updated, checksum)
            and actual_checksum == int(profile["target"]["peChecksumHex"], 16), "Native PE checksum does not independently verify")
    allowed = set(range(checksum, checksum + 4)) | set(range(security, security + 8))
    for patch in profile["patches"]:
        start, before, after = patch["fileOffset"], bytes.fromhex(patch["beforeHex"]), bytes.fromhex(patch["afterHex"])
        require(len(before) == len(after), "Native instruction length changed")
        require(original[start:start + len(before)] == before and updated[start:start + len(after)] == after,
                "Native instruction bytes differ from exact plan")
        allowed.update(range(start, start + len(before)))
    require(all(index in allowed for index, (before, after) in enumerate(zip(original, updated))
                if before != after), "Native changed outside approved spans")
    return {"sourceSha256": digest(source_path), "targetSha256": digest(staged_path),
            "certificateOverlayStripped": True, "onlyApprovedSpansChanged": True,
            "independentPeChecksumVerified": True}


def pem_ders(data):
    return [base64.b64decode(re.sub(rb"\s+", b"", match), validate=True)
            for match in re.findall(rb"-----BEGIN CERTIFICATE-----(.*?)-----END CERTIFICATE-----", data, re.S)]


def verify_tls(node, ca_path, xmpp_path, gateway_path, source, stage):
    roots = pem_ders(ca_path.read_bytes())
    require(len(roots) == 1, "Expected exactly one local root certificate")
    for relative in ("bin64/cacert.pem", "bin64/packages/certifi/cacert.pem"):
        original, updated = (source / relative).read_bytes(), (stage / relative).read_bytes()
        require(updated.startswith(original), "Retail bundle contents were replaced")
        before, after = pem_ders(original), pem_ders(updated)
        require(after == [*before, roots[0]], "Staged bundle does not append exactly one local root")
        # OpenSSL parses the complete staged RSA/EC bundle independently of the patcher.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=str(stage / relative))
        require(any(bytes(certificate) == roots[0] for certificate in context.get_ca_certs(binary_form=True)),
                "OpenSSL did not load the local root from the staged bundle")
    program = r"""
const fs=require('node:fs'),crypto=require('node:crypto');
const read=p=>new crypto.X509Certificate(fs.readFileSync(p));
const [caPath,xmppPath,gatewayPath]=process.argv.slice(1),ca=read(caPath),xmpp=read(xmppPath),gateway=read(gatewayPath);
const requireValid=(value,message)=>{if(!value)throw Error(message)};
const now=Date.now(),valid=c=>now>=Date.parse(c.validFrom)&&now<=Date.parse(c.validTo);
requireValid(ca.ca&&ca.subject===ca.issuer&&ca.checkIssued(ca)&&ca.verify(ca.publicKey)&&valid(ca),'Invalid CA');
const hostnames={xmpp:['localhost'],gateway:['app.launchdarkly.com','clientstream.launchdarkly.com','clientsdk.launchdarkly.com','dev-public-gateway.evetech.net','events.launchdarkly.com','public-gateway.evetech.net','stream.launchdarkly.com','localhost']};
const ipAddresses={xmpp:['127.0.0.1'],gateway:['127.0.0.1']};
for(const [label,leaf] of [['xmpp',xmpp],['gateway',gateway]]){
 requireValid(!leaf.ca&&leaf.issuer===ca.subject&&leaf.checkIssued(ca)&&leaf.verify(ca.publicKey)&&valid(leaf),`Invalid ${label} chain`);
 requireValid(leaf.keyUsage?.includes('1.3.6.1.5.5.7.3.1'),`Missing ${label} serverAuth`);
 for(const host of hostnames[label])requireValid(leaf.checkHost(host)!==undefined,`Missing ${label} hostname ${host}`);
 for(const ip of ipAddresses[label])requireValid(leaf.checkIP(ip)!==undefined,`Missing ${label} IP address ${ip}`);
}
console.log(JSON.stringify({valid:true,method:'Node native X509 issuer checks, signatures, dates, serverAuth, required DNS names and IP addresses; Python OpenSSL bundle loading',hostnames,ipAddresses,liveTlsConnectionValidated:false,caSha256:crypto.createHash('sha256').update(ca.raw).digest('hex'),xmppSha256:crypto.createHash('sha256').update(xmpp.raw).digest('hex'),gatewaySha256:crypto.createHash('sha256').update(gateway.raw).digest('hex')}));
"""
    result = subprocess.run([str(node), "-e", program, str(ca_path), str(xmpp_path), str(gateway_path)],
                            text=True, capture_output=True, check=True)
    return json.loads(result.stdout)


def verifier_module():
    spec = importlib.util.spec_from_file_location("stage_patch_implementation", HERE / "frontier_windows_client.py")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(HERE))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    return module


def verify_exefile_signature(exefile):
    environment = {**os.environ, "FRONTIER_3693609_VERIFY_EXEFILE": str(exefile)}
    result = subprocess.run(["pwsh", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
                             "$ErrorActionPreference='Stop'; $signature=Get-AuthenticodeSignature -LiteralPath $env:FRONTIER_3693609_VERIFY_EXEFILE; "
                             "if($signature.Status -ne 'Valid'){throw ('Invalid exefile signature: '+$signature.Status)}; "
                             "[ordered]@{status=[string]$signature.Status;signerSubject=$signature.SignerCertificate.Subject;signerThumbprint=$signature.SignerCertificate.Thumbprint}|ConvertTo-Json -Compress"],
                            env=environment, text=True, capture_output=True, check=True)
    return json.loads(result.stdout)


def exercise_disposable_copies(source, profile, workspace):
    windows = verifier_module()
    build = profile["build"]
    workspace.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"stage-{build}-probe-", dir=workspace) as temporary:
        root = Path(temporary)
        blue, archive = root / "blue.pyd", root / "code.ccp"
        shutil.copy2(source / "bin64/blue.pyd", blue)
        shutil.copy2(source / "code.ccp", archive)
        original = {"blue": digest(blue), "archive": digest(archive)}
        windows.patch_blue_atomic(blue, profile)
        windows.patch_code_archive(archive, build)
        first = {"blue": digest(blue), "archive": digest(archive)}
        windows.patch_blue_atomic(blue, profile)
        windows.patch_code_archive(archive, build)
        require(first == {"blue": digest(blue), "archive": digest(archive)}, "Repeated patch changed disposable files")
        verify_archive(source / "code.ccp", archive,
                       expected_core_members(build, source / "code.ccp", archive, {}), build)
        verify_native(source / "bin64/blue.pyd", blue, profile)
        altered = bytearray((source / "bin64/blue.pyd").read_bytes())
        altered[-100] ^= 1
        require(windows.inspect_blue_bytes(bytes(altered), profile) not in ("source", "target"),
                "Altered native source was accepted")
        try:
            windows._resolve_code_patch_plan(0)
        except windows.FrontierWindowsError:
            pass
        else:
            raise RuntimeError("Unsupported build accepted a code patch plan")
        shutil.copy2(source / "bin64/blue.pyd", blue)
        shutil.copy2(source / "code.ccp", archive)
        require(original == {"blue": digest(blue), "archive": digest(archive)}, "Disposable restoration failed")
    return {"idempotent": True, "restoredOriginalBytes": True,
            "alteredNativeRejected": True, "unsupportedBuildRejected": True,
            "scope": "Disposable native/archive copies only; completed stage read-only"}


def verify(client_root, stage, evidence_path, node, ca, xmpp, gateway, exercise=False, *, build=BUILD):
    require(sys.version_info[:2] == (3, 12), "CPython 3.12 exactly is required")
    source = client_root / "stillness" if (client_root / "stillness/start.ini").is_file() else client_root
    source, stage = source.absolute(), stage.absolute()
    no_reparse_ancestors(source)
    no_reparse_ancestors(stage)
    for directory, folders, files in os.walk(stage, followlinks=False):
        for name in [*folders, *files]:
            no_reparse(Path(directory) / name)
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    require(evidence["source"]["identity"]["build"] == str(build), "Wrong source evidence build")
    before = {}
    for relative, receipt in evidence["files"].items():
        original = source / relative
        require(digest(original) == receipt["sha256"] and original.stat().st_size == receipt["bytes"],
                f"Retail file differs from pinned evidence: {relative}")
        before[relative] = digest(original)
    from frontier_stage_paths import resolve_marker_paths

    marker = resolve_marker_paths(
        stage, json.loads((stage / ".evejs-frontier-stage.json").read_text(encoding="utf-8"))
    )
    stage_names = {str(build), f"EF-Staging-{build}"} if build == 3712181 else {str(build)}
    require(marker["format"] == "evejs-frontier-stage-v2" and marker["platform"] == "windows"
            and int(marker["build"]) == build and stage.name in stage_names, "Wrong stage identity")
    require(Path(marker["stagePath"]).absolute() == stage and Path(marker["stagingBase"]).absolute() == stage.parent,
            "Stage ownership paths differ")
    require(Path(marker["sourceRoot"]).absolute() == source and marker.get("sourceSync") is None,
            "Stage is not bound to unchanged retail source")
    require(marker.get("sourceChannel") == "stillness" and marker.get("nativeBlue") == "blue.pyd",
            "Stage channel or native-module identity differs")
    require(marker.get("patchState") == "complete", "Stage patch transaction is incomplete")
    require(marker["resFiles"]["mode"] == "copy", "Stage resource cache is shared instead of copied")
    require(Path(marker["resFiles"]["path"]).absolute() == stage / "ResFiles"
            and Path(marker["resFiles"]["sourceTarget"]).absolute() == source.parent / "ResFiles",
            "Stage cache provenance differs")
    installed_count, installed_bytes = 0, 0
    app_receipts = {}
    with (source.parent / "index_stillness.txt").open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.reader(handle):
            if not row:
                continue
            require(row[0].startswith("app:/"), "Unexpected launcher-index resource prefix")
            relative = row[0][len("app:/"):]
            path = Path(relative)
            require(not path.is_absolute() and ".." not in path.parts and relative not in app_receipts,
                    "Unsafe or duplicate launcher-index installed path")
            app_receipts[relative] = (row[2], int(row[3]))
    installed_names = set()
    for directory, folders, files in os.walk(source, followlinks=False):
        for name in folders:
            no_reparse(Path(directory) / name)
        for name in files:
            original = Path(directory) / name
            relative = original.relative_to(source)
            target = stage / relative
            installed_names.add(relative.as_posix())
            expected = app_receipts.get(relative.as_posix())
            require(expected is not None and original.stat().st_size == expected[1],
                    f"Installed source lacks a matching launcher-index size receipt: {relative}")
            require(target.is_file(), f"Staged installed file missing: {relative}")
            no_reparse_ancestors(target.parent)
            no_reparse(target)
            require(not os.path.samefile(original, target), f"Stage shares installed source file: {relative}")
            if relative.as_posix() not in MUTATED_FILES:
                compare_file(original, target, expected[0])
            else:
                require(digest(original, "md5") == expected[0], f"Indexed retail source MD5 differs: {relative}")
            installed_count += 1
            installed_bytes += original.stat().st_size
    require(installed_names == set(app_receipts), "Installed source inventory differs from pinned launcher index")
    profile_path = HERE / f"blue-pyd.{build}.patch.json"
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    require(profile["build"] == build, "Wrong native profile")
    native = verify_native(source / "bin64/blue.pyd", stage / "bin64/blue.pyd", profile)
    xmpp_port = verify_optional_xmpp_port(source / "code.ccp", stage / "code.ccp", stage, marker)
    strafe_input = verify_optional_strafe_input(source / "code.ccp", stage / "code.ccp", stage, marker)
    expected_hashes = expected_core_members(build, source / "code.ccp", stage / "code.ccp", marker)
    if xmpp_port and xmpp_port["port"] != 5222:
        expected_hashes[xmpp_port["member"]] = xmpp_port["sha256"]
    if strafe_input and strafe_input["disabled"]:
        expected_hashes[strafe_input["member"]] = strafe_input["sha256"]
    legacy_ship_members = expected_legacy_ship_creation_members(source / "code.ccp", stage, marker)
    require(not expected_hashes.keys() & legacy_ship_members.keys(), "Legacy ship Creation overlaps a core archive patch")
    expected_hashes.update(legacy_ship_members)
    archive = verify_archive(source / "code.ccp", stage / "code.ccp", expected_hashes, build)
    manifest = verify_manifest(source / "manifest.dat", stage / "manifest.dat", stage, profile["manifestTargets"])
    boot = configparser.ConfigParser()
    boot.read(stage / "common.ini")
    require(boot.get("main", "cryptoPack") == "Placebo", "Stage boot overlay does not select Placebo")
    tls = verify_tls(node, ca, xmpp, gateway, source, stage)
    require(marker.get("caFingerprintSha256") == tls["caSha256"], "Stage marker CA fingerprint is stale")
    current_hashes = marker.get("currentHashes")
    require(isinstance(current_hashes, dict)
            and MUTATED_FILES.union(("start.ini", "common.ini", "bin64/exefile.exe")).issubset(current_hashes),
            "Stage marker current-hash receipts are incomplete")
    for relative, expected in current_hashes.items():
        path = Path(relative)
        require(not path.is_absolute() and ".." not in path.parts, "Unsafe stage marker hash path")
        require(digest(stage / path) == expected, f"Stage marker hash is stale: {relative}")
    signature = verify_exefile_signature(stage / "bin64/exefile.exe")
    cache_indexes = [source / "resfileindex.txt", source.parent / "index_stillness.txt"]
    if build == 3712181:
        cache_indexes += [source / "resfileindex_Windows.txt", source / "resfileindex_prefetch.txt"]
    cache = compare_cache(source.parent / "ResFiles", stage / "ResFiles", cache_indexes, progress=True)
    probes = exercise_disposable_copies(source, profile, REPOSITORY / f"_local/frontier-stage-verification/{build}") if exercise else None
    require(before == {relative: digest(source / relative) for relative in before}, "Retail source changed during verification")
    creation_member_field = "legacyShipCreationMembers" if "legacyShipCreationFitting" in marker else "reflexCreationMembers"
    return {"format": "evejs-frontier-stage-verification-v1", "build": build,
            "stage": str(stage), "source": str(source), "sourceManifestSha256": digest(evidence_path),
            "retailUnchanged": True, "sourceFilesPinned": len(before),
            "retailUnchangedScope": "All source-manifest file receipts verified before/after; every installed source file and indexed cache payload matches the pinned launcher/resource indexes.",
            "installedIndexedMd5AndSizeVerified": len(app_receipts),
            "installedFiles": installed_count, "installedBytes": installed_bytes,
            "installedFileIdentitiesDistinct": True, "cache": cache,
            "nativeBlue": native, "archive": archive, "manifest": manifest, "xmppPortAdapter": xmpp_port,
            "strafeInputAdapter": strafe_input, creation_member_field: legacy_ship_members,
            "independentTls": tls, "exefileAuthenticode": signature, "disposableCopyProbe": probes,
            "nativeLaunchValidated": False, "gameplayValidated": False,
            "platformScope": "Windows stage files and TLS offline; no client launch", "valid": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-root", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=EXPECTED_PATCHED_MEMBERS, default=BUILD)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--source-manifest", type=Path)
    parser.add_argument("--node", type=Path, default=Path(shutil.which("node") or "node"))
    parser.add_argument("--ca", type=Path, default=REPOSITORY / "server/certs/xmpp-ca-cert.pem")
    parser.add_argument("--xmpp-leaf", type=Path, default=REPOSITORY / "server/certs/xmpp-dev-cert.pem")
    parser.add_argument("--gateway-leaf", type=Path, default=REPOSITORY / "server/src/_secondary/express/certs/gateway-dev-cert.pem")
    parser.add_argument("--exercise-copy-patches", action="store_true")
    args = parser.parse_args()
    report_path = validate_report_path(args.report, args.client_root, args.stage)
    source_manifest = args.source_manifest or REPOSITORY / f"docs/client-builds/E6C7mc-Stillness-{args.build}/source-manifest.json"
    report = verify(args.client_root, args.stage, source_manifest, args.node,
                    args.ca, args.xmpp_leaf, args.gateway_leaf, args.exercise_copy_patches, build=args.build)
    # Repeat the path/alias checks when publishing: verification may take time
    # while a complete copied resource cache is compared.
    report_path = validate_report_path(report_path, args.client_root, args.stage)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    validate_report_path(report_path, args.client_root, args.stage)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                     prefix=".stage-verification-report-", suffix=".tmp",
                                     dir=report_path.parent, delete=False) as handle:
        temporary_report = Path(handle.name)
        try:
            handle.write(json.dumps(report, indent=2, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        except Exception:
            handle.close()
            temporary_report.unlink(missing_ok=True)
            raise
    try:
        validate_report_path(report_path, args.client_root, args.stage)
        os.replace(temporary_report, report_path)
    finally:
        temporary_report.unlink(missing_ok=True)
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
