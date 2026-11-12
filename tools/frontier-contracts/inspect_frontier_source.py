#!/usr/bin/env python3
"""Record source receipts without importing or executing client modules.

Run with CPython 3.12 for its marshal/dis format. ZIP entries are read by their
ZipInfo occurrence, never by a name whose duplicate selection is ambiguous.
Only unique (or byte-identical duplicate) members may supply bytecode evidence.
"""

import argparse
import collections
import configparser
import csv
import dis
import hashlib
import importlib.util
import json
from pathlib import Path
import marshal
import sys
import types
import zipfile


FORMAT = "evejs-frontier-source-evidence-v1"
MACHO_MEMBER = "eve/common/script/net/eveMachoNetVersion.pyc"
GPS_MEMBER = "carbon/common/script/net/GPS.pyc"
WALLET_MEMBERS = (
    "frontier/web3/client/sui_wallet_service.pyc",
    "frontier/web3/client/sui_wallet_provider.pyc",
    "frontier/web3/client/signer/client.pyc",
    "frontier/web3/client/signer/proto_messenger.pyc",
)


def fingerprint_bytes(data):
    return {"bytes": len(data), "md5": hashlib.md5(data).hexdigest(),
            "sha256": hashlib.sha256(data).hexdigest()}


def fingerprint(path):
    return fingerprint_bytes(path.read_bytes())


def unique_member(archive, name):
    entries = [entry for entry in archive.infolist() if entry.filename == name]
    if not entries:
        raise ValueError(f"Required archive member missing: {name}")
    payloads = [archive.read(entry) for entry in entries]
    if any(payload != payloads[0] for payload in payloads[1:]):
        raise ValueError(f"Ambiguous differing duplicate archive member: {name}")
    return payloads[0]


def read_code(archive, name):
    data = unique_member(archive, name)
    if data[:4] != importlib.util.MAGIC_NUMBER:
        raise ValueError(f"Bytecode magic does not match CPython 3.12: {name}")
    code = marshal.loads(data[16:])
    if not isinstance(code, types.CodeType):
        raise ValueError(f"Archive member is not a code object: {name}")
    return code


def walk_code(code):
    yield code
    for value in code.co_consts:
        if isinstance(value, types.CodeType):
            yield from walk_code(value)


def literal_assignment(code, scope, name):
    matches = []
    for child in walk_code(code):
        if child.co_name != scope:
            continue
        instructions = list(dis.get_instructions(child))
        for index, instruction in enumerate(instructions[1:], 1):
            previous = instructions[index - 1]
            if (instruction.opname == "STORE_NAME" and instruction.argval == name
                    and previous.opname == "LOAD_CONST"):
                matches.append({"value": previous.argval,
                                "scope": scope, "name": name,
                                "loadOffset": previous.offset,
                                "storeOffset": instruction.offset})
    if len(matches) != 1:
        raise ValueError(f"Expected one literal assignment for {scope}.{name}")
    return matches[0]


def frozenset_assignment(code, name):
    instructions = list(dis.get_instructions(code))
    matches = []
    for index, instruction in enumerate(instructions):
        if instruction.opname != "STORE_NAME" or instruction.argval != name or index < 6:
            continue
        sequence = instructions[index - 6:index]
        if ([entry.opname for entry in sequence]
                == ["PUSH_NULL", "LOAD_NAME", "BUILD_SET", "LOAD_CONST", "SET_UPDATE", "CALL"]
                and sequence[1].argval == "frozenset" and sequence[2].argval == 0
                and isinstance(sequence[3].argval, frozenset)
                and sequence[4].argval == 1 and sequence[5].argval == 1):
            matches.append(sorted(sequence[3].argval))
    if len(matches) != 1:
        raise ValueError(f"Expected one literal frozenset assignment for {name}")
    return matches[0]


def read_index(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return [row for row in csv.reader(handle) if row]


def indexed_receipt(row, root):
    resource, relative, expected_md5, expected_size = row[:4]
    destination = (root / relative).resolve()
    if not destination.is_relative_to(root.resolve()):
        raise ValueError(f"Index cache path escapes resource root: {relative}")
    result = {"resource": resource, "cachePath": relative,
              "expectedMd5": expected_md5, "expectedBytes": int(expected_size),
              "present": destination.is_file()}
    if result["present"]:
        result["actual"] = fingerprint(destination)
        result["verified"] = (result["actual"]["md5"] == expected_md5
                              and result["actual"]["bytes"] == int(expected_size))
    else:
        result["verified"] = False
    return result


def saved_module_hashes(value):
    """Read explicit member receipts only, excluding server source fingerprints."""
    receipts = collections.defaultdict(set)

    def walk(item):
        if isinstance(item, dict):
            member, digest = item.get("member"), item.get("sha256")
            if isinstance(member, str) and member.endswith(".pyc") and isinstance(digest, str):
                receipts[member].add(digest)
            digest_map = item.get("memberSha256", {})
            for member, digest in (digest_map.items() if isinstance(digest_map, dict) else []):
                if member.endswith(".pyc") and isinstance(digest, str):
                    receipts[member].add(digest)
            for child in item.values():
                walk(child)
        elif isinstance(item, list):
            for child in item:
                walk(child)

    walk(value)
    return receipts


def inspect_source(client_root, baseline=None, module_baselines=()):
    if sys.version_info[:2] != (3, 12):
        raise ValueError("CPython 3.12 exactly is required for bytecode evidence")
    root = client_root.resolve()
    build_root = root / "stillness" if (root / "stillness/start.ini").is_file() else root
    cache_root = build_root.parent / "ResFiles"
    parser = configparser.ConfigParser()
    parser.read(build_root / "start.ini", encoding="utf-8-sig")
    identity = dict(parser["main"])
    if identity.get("appname") != "FRONTIER":
        raise ValueError("Source identity must be appname=FRONTIER")
    selected_paths = ["start.ini", "code.ccp", "manifest.dat", "resfileindex.txt",
                      "resfileindex_Windows.txt", "resfileindex_prefetch.txt", "carbon.json",
                      "bin64/exefile.exe", "bin64/blue.pyd", "bin64/_destiny.pyd",
                      "bin64/_pyfsd.pyd", "bin64/python312.dll", "bin64/bundle.collision",
                      "bin64/cacert.pem", "bin64/packages/certifi/cacert.pem"]
    files = {name: fingerprint(build_root / name) for name in selected_paths
             if (build_root / name).is_file()}
    app_index = build_root.parent / "index_stillness.txt"
    files["../index_stillness.txt"] = fingerprint(app_index)
    members = []
    groups = collections.defaultdict(list)
    with zipfile.ZipFile(build_root / "code.ccp") as archive:
        for ordinal, entry in enumerate(archive.infolist()):
            # read(ZipInfo) also verifies each occurrence's CRC.
            receipt = {"name": entry.filename, "ordinal": ordinal,
                       "headerOffset": entry.header_offset,
                       **fingerprint_bytes(archive.read(entry))}
            groups[entry.filename].append(receipt)
            members.append(receipt)
        duplicate_members = [
            {"name": name, "identical": len({item["sha256"] for item in entries}) == 1,
             "occurrences": entries}
            for name, entries in sorted(groups.items()) if len(entries) > 1]
        handshake = {
            "machoVersion": {"member": MACHO_MEMBER,
                             **literal_assignment(read_code(archive, MACHO_MEMBER),
                                                  "<module>", "machoVersion")},
            "birthday": {"member": GPS_MEMBER,
                         **literal_assignment(read_code(archive, GPS_MEMBER),
                                              "GPSTransport", "_GPSTransport__HANDSHAKE_SECRET_KEY")},
        }
        evidence = {}
        for name in (MACHO_MEMBER, GPS_MEMBER, *WALLET_MEMBERS):
            code = read_code(archive, name)
            evidence[name] = {**fingerprint_bytes(unique_member(archive, name)),
                              "imports": sorted({instruction.argval
                                                 for child in walk_code(code)
                                                 for instruction in dis.get_instructions(child)
                                                 if instruction.opname == "IMPORT_NAME"}),
                              "codeObjects": [child.co_name for child in walk_code(code)]}
        allowed = frozenset_assignment(read_code(archive, WALLET_MEMBERS[1]),
                                       "ALLOWED_DAPP_METHODS")
    resource_index = read_index(build_root / "resfileindex.txt")
    static = [indexed_receipt(row, cache_root) for row in resource_index
              if row[0].startswith("res:/staticdata/")]
    native = {name: {"bytes": file.stat().st_size} for file in sorted((build_root / "bin64").glob("*"))
              if file.is_file() for name in [file.name]}
    repository = Path(__file__).resolve().parents[2]
    source_location = (root.relative_to(repository).as_posix()
                       if root.is_relative_to(repository) else str(root))
    report = {
        "format": FORMAT,
        "source": {"rootRelativeToRepository": source_location, "channel": build_root.name,
                   "resourceCache": "../ResFiles", "identity": identity},
        "inspector": {"python": sys.version, "pointerBits": 64 if sys.maxsize > 2**32 else 32},
        "method": "Read-only files, SHA-256/MD5, per-occurrence ZIP CRC/hash, CPython 3.12 marshal/dis inspection; no client module imports or execution.",
        "files": files, "missingReceiptFiles": sorted(set(selected_paths) - set(files)),
        "nativeFileSizes": native,
        "archive": {"entries": len(members), "uniqueNames": len(groups),
                    "bytecodeMagic": importlib.util.MAGIC_NUMBER.hex(),
                    "protoMembers": sum(name.endswith("_pb2.pyc") for name in groups),
                    "protoFamilies": dict(sorted(collections.Counter(
                        name.split("/")[2] for name in groups
                        if name.startswith("eveProto/generated/") and name.endswith("_pb2.pyc")
                    ).items())),
                    "crcVerifiedOccurrences": len(members),
                    "duplicatePolicy": "Inventory every occurrence; reject differing duplicates when requested for decoding. Client loader selection remains unresolved.",
                    "duplicates": duplicate_members},
        "handshake": handshake, "memberEvidence": evidence,
        "wallet": {"protocol": "sui", "scope": "Packaged consuming client implementation; runtime identity/signing compatibility not accepted.",
                   "allowedDappMethods": allowed},
        "resources": {"indexed": len(resource_index), "staticPayloads": len(static),
                      "verifiedStaticPayloads": sum(row["verified"] for row in static),
                      "static": static,
                      "mapObjectsDatabasePresent": (build_root / "bin64/staticdata/mapObjects.db").is_file(),
                      "geographyStaticResources": [row[0] for row in resource_index
                                                   if row[0].startswith("res:/staticdata/")
                                                   and any(key in row[0].lower() for key in ("region", "constellation", "solarsystem", "stargate", "landscape"))]},
        "acceptance": {"nativeLaunch": False, "gameplay": False, "worldComposition": False},
    }
    if baseline:
        old = json.loads(baseline.read_text(encoding="utf-8"))["inventory"]
        old_static = old["static"]
        current = {row["resource"]: row for row in static}
        report["baselineComparison"] = {
            "build": int(old["identity"]["build"]), "evidenceSha256": fingerprint(baseline)["sha256"],
            "scope": "Saved source/static receipts only; exact baseline archive and module/contract semantic comparison unavailable here.",
            "staticAdded": sorted(set(current) - set(old_static)),
            "staticRemoved": sorted(set(old_static) - set(current)),
            "staticContentChanged": sorted(name for name in current.keys() & old_static.keys()
                                           if current[name]["expectedMd5"] != old_static[name]["md5"]),
            "staticContentUnchanged": sorted(name for name in current.keys() & old_static.keys()
                                             if current[name]["expectedMd5"] == old_static[name]["md5"]),
        }
    if module_baselines:
        module_hashes = collections.defaultdict(set)
        sources = []
        for baseline_path in module_baselines:
            data = json.loads(baseline_path.read_text(encoding="utf-8"))
            if str(data.get("targetBuild", data.get("target_build"))) != "3640684":
                raise ValueError(f"Module receipt source must attest target 3640684: {baseline_path}")
            hashes = saved_module_hashes(data)
            for member, digests in hashes.items():
                module_hashes[member].update(digests)
            sources.append({"path": baseline_path.name, **fingerprint(baseline_path),
                            "memberReceiptCount": len(hashes)})
        comparisons = []
        for member, digests in sorted(module_hashes.items()):
            target = groups.get(member, [])
            target_hashes = sorted({receipt["sha256"] for receipt in target})
            state = ("baseline-conflicting-receipts" if len(digests) != 1 else
                     "target-member-missing" if not target else
                     "target-ambiguous-duplicates" if len(target_hashes) != 1 else
                     "identical-bytes" if target_hashes[0] in digests else "changed-bytes")
            comparisons.append({"member": member, "baselineSha256": sorted(digests),
                                "targetSha256": target_hashes, "state": state})
        report["moduleReceiptComparison"] = {
            "baselineBuild": 3640684, "sources": sources,
            "scope": "Subset of explicit member SHA-256 receipts saved in baseline audit documents. Byte differences include headers/filenames and do not establish behavioral changes. Missing full baseline archive/inventory prevents a complete module add/remove or semantic comparison.",
            "counts": dict(sorted(collections.Counter(row["state"] for row in comparisons).items())),
            "members": comparisons,
        }
    return report, members


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--inventory-out", type=Path, required=True)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--module-baseline", type=Path, action="append", default=[])
    args = parser.parse_args()
    report, members = inspect_source(args.client_root, args.baseline, args.module_baseline)
    write_json(args.inventory_out, {"format": "evejs-frontier-archive-inventory-v1", "members": members})
    report["archive"]["fullInventory"] = fingerprint(args.inventory_out)
    write_json(args.out, report)
    print(json.dumps({"build": report["source"]["identity"]["build"],
                      "entries": report["archive"]["entries"],
                      "verifiedStatic": report["resources"]["verifiedStaticPayloads"],
                      "machoVersion": report["handshake"]["machoVersion"]["value"],
                      "birthday": report["handshake"]["birthday"]["value"]}, sort_keys=True))


if __name__ == "__main__":
    main()
