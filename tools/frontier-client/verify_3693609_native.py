#!/usr/bin/env python3
"""Verify exact Stillness PE profiles and patch/check/restore disposable copies.

No installed files are modified. Native launch, complete staging and external
Authenticode/TLS trust remain separate acceptance gates.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import struct
import sys
import tempfile


HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
BUILD = 3693609
SUPPORTED_BUILDS = (3693609, 3767371)
EVIDENCE = REPO / "docs/client-builds/E6C7mc-Stillness-3693609/native-pe-evidence.json"


def load_local(name):
    existing = sys.modules.get(name)
    if existing is not None:
        if Path(existing.__file__).resolve() != (HERE / f"{name}.py").resolve():
            raise ImportError(f"Refusing a non-repository module named {name}.")
        return existing
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    value = importlib.util.module_from_spec(spec)
    sys.modules[name] = value
    spec.loader.exec_module(value)
    return value


windows = load_local("frontier_windows_client")
cache_patch = load_local("patch_frontier_blue_cache")


def require(condition, message):
    if not condition:
        raise windows.FrontierWindowsError(message)


def inspect_control_flow(data: bytes, profile: dict) -> dict:
    build = profile["build"]
    require(build in SUPPORTED_BUILDS, f"Unsupported exact native verification build: {build}.")
    require(windows.inspect_blue_bytes(data, profile) == "source", f"Native input is not the exact {build} source.")
    evidence_path = EVIDENCE if build == BUILD else REPO / f"docs/client-builds/E6C7mc-Stillness-{build}/native-pe-evidence.json"
    evidence = windows.read_json(evidence_path)
    require(evidence.get("build") == build and evidence.get("source", {}).get("sha256") == profile["source"]["sha256"],
            "Native evidence does not match the exact profile build and source.")
    pe = windows.read_u32(data, 0x3c)
    optional = pe + 24
    sections = []
    table = optional + windows.read_u16(data, pe + 20)
    for index in range(windows.read_u16(data, pe + 6)):
        virtual_size, rva, raw_size, raw = struct.unpack_from("<IIII", data, table + index * 40 + 8)
        sections.append((rva, raw, raw_size))

    def offset(rva):
        matches = [raw + rva - start for start, raw, size in sections if start <= rva < start + size]
        require(len(matches) == 1, f"Evidence RVA is not uniquely file-backed: {rva:#x}.")
        return matches[0]

    for record in evidence["instructions"]:
        rva = int(record["rvaHex"], 16)
        position = offset(rva)
        expected = bytes.fromhex(record["bytesHex"])
        require(data[position:position + len(expected)] == expected, f"Instruction differs at {rva:#x}.")
        if "relativeTargetRvaHex" in record:
            displacement_start = position + record["displacementOffset"]
            displacement = int.from_bytes(data[displacement_start:displacement_start + record["displacementSize"]], "little", signed=True)
            require(rva + len(expected) + displacement == int(record["relativeTargetRvaHex"], 16),
                    f"Control-flow/reference target differs at {rva:#x}.")
    exception_rva, exception_size = struct.unpack_from("<II", data, optional + 112 + 3 * 8)
    exception_offset = offset(exception_rva)
    bounds = {struct.unpack_from("<III", data, position)
              for position in range(exception_offset, exception_offset + exception_size, 12)}
    for function in evidence["functions"]:
        start, end, unwind = (int(function[key], 16) for key in ("startRvaHex", "endRvaHex", "unwindRvaHex"))
        require((start, end, unwind) in bounds, f"Unwind bounds differ for {function['name']}.")
        content = data[offset(start):offset(start) + end - start]
        require(windows.sha256_bytes(content) == function["sha256"], f"Function hash differs for {function['name']}.")
    sequence = bytes.fromhex(profile["verifierEvidence"]["uniquePatchedInstructionSequence"])
    require(data.count(sequence) == 1 and data.index(sequence) == profile["patches"][0]["fileOffset"],
            "Normalization is not the unique recorded source sequence.")
    failure = evidence["invalidSignatureString"]
    needle = failure["text"].encode("ascii") + b"\0"
    require(data[offset(int(failure["rvaHex"], 16)):][:len(needle)] == needle, "Manifest failure string differs.")
    return {"instructionReferencesVerified": len(evidence["instructions"]),
            "functionBoundsAndHashesVerified": len(evidence["functions"]),
            "negativeErrorPathPreserved": True, "errorStringAndResultByteConsumerVerified": True}


def verify(client_root: Path, build: int = BUILD) -> dict:
    require(build in SUPPORTED_BUILDS, f"Unsupported exact native verification build: {build}.")
    client_root = client_root.resolve()
    _, profile = windows.resolve_profile(build, "blue.pyd")
    require(client_root.name == profile["sourceChannel"], "Client channel does not match the exact profile.")
    blue = client_root / "bin64/blue.pyd"
    index = client_root.parent / f"index_{client_root.name}.txt"
    cache = client_root.parent / "ResFiles" / profile["resourceCache"]["cachePath"]
    originals = [client_root / relative for relative in profile["sourceFiles"]] + [index, cache]
    before = {str(file): windows.sha256_file(file) for file in originals}
    for relative, expected in profile["sourceFiles"].items():
        file = client_root / relative
        require(file.stat().st_size == expected["size"] and before[str(file)] == expected["sha256"],
                f"Source receipt differs: {relative}.")
    source = blue.read_bytes()
    control_flow = inspect_control_flow(source, profile)
    require(cache.read_bytes() == source, "Retail native/cache source pair differs.")
    require(hashlib.md5(source).hexdigest() == profile["resourceCache"]["sourceMd5"], "Native launcher cache MD5 differs.")
    require(windows.manifest_hashes_match(client_root / "manifest.dat", client_root, profile), "Source manifest targets differ.")

    with tempfile.TemporaryDirectory(prefix=f"evejs-{build}-native-copy-") as temporary:
        root = Path(temporary)
        copy_root = root / client_root.name
        copied_blue = copy_root / "bin64/blue.pyd"
        copied_cache = root / "ResFiles" / profile["resourceCache"]["cachePath"]
        for original, destination in [(blue, copied_blue), (cache, copied_cache),
                                      (index, root / index.name), (client_root / "start.ini", copy_root / "start.ini")]:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(original, destination)
        require(cache_patch.process_pair("check", copy_root, build)["state"] == "source", "Copied native source check failed.")
        patched = cache_patch.process_pair("patch", copy_root, build)
        require(patched["state"] == "target", "Copied native pair patch failed.")
        require(cache_patch.process_pair("check", copy_root, build)["state"] == "target", "Copied target check failed.")
        require(cache_patch.process_pair("patch", copy_root, build).get("alreadyPatched") is True, "Native patch is not idempotent.")
        target = copied_blue.read_bytes()
        require(target == copied_cache.read_bytes(), "Copied patched native/cache pair differs.")
        layout = windows.parse_pe_layout(target)
        require(layout["securityFileOffset"] == layout["securitySize"] == 0, "Target retained an invalid Authenticode directory.")
        patch = profile["patches"][0]
        original_layout = windows.parse_pe_layout(source)
        allowed = set(range(patch["fileOffset"], patch["fileOffset"] + 3))
        allowed.update(range(layout["checksumOffset"], layout["checksumOffset"] + 4))
        allowed.update(range(layout["securityDirectoryOffset"], layout["securityDirectoryOffset"] + 8))
        require(len(target) == original_layout["securityFileOffset"], "Target stripped unexpected content.")
        require(all(index in allowed for index, (old, new) in enumerate(zip(source, target)) if old != new),
                "Target changes bytes beyond normalization, checksum and signature directory.")
        partial = bytearray(source)
        partial[patch["fileOffset"]:patch["fileOffset"] + 3] = bytes.fromhex(patch["afterHex"])
        require(windows.inspect_blue_bytes(bytes(partial), profile) == "partial", "Partial target was accepted.")
        for candidate in (source, target):
            altered = bytearray(candidate)
            altered[0x500] ^= 1
            require(windows.inspect_blue_bytes(bytes(altered), profile) not in {"source", "target"}, "Altered PE was accepted.")
            try:
                windows.build_blue_target(bytes(altered), profile)
            except windows.FrontierWindowsError:
                pass
            else:
                raise windows.FrontierWindowsError("Altered PE was eligible for mutation.")
        restored = cache_patch.process_pair("restore", copy_root, build, backup=Path(patched["backup"]))
        require(restored["state"] == "source" and copied_blue.read_bytes() == copied_cache.read_bytes() == source,
                "Copied pair did not restore exact source bytes.")
        require((root / index.name).read_bytes() == index.read_bytes(), "Copied launcher index changed.")
    after = {str(file): windows.sha256_file(file) for file in originals}
    require(before == after, "Installed source files changed during copy verification.")
    return {"format": "evejs-frontier-native-profile-verification-v1", "build": build,
            "sourceSha256": profile["source"]["sha256"], "targetSha256": profile["target"]["sha256"],
            "controlFlow": control_flow, "copiedPairPatchCheckRestore": True, "idempotent": True,
            "tamperedSourceAndTargetRejected": True, "partialPatchRejected": True, "onlyDeclaredPeChanges": True,
            "sourceInputsUnchanged": True, "sourceManifestTargetsMatch": True,
            "sourceFilesVerified": len(profile["sourceFiles"]),
            "sourceAuthenticodeTrustValidated": False, "fullClientStageValidated": False, "nativeLaunchValidated": False,
            "scope": "Offline exact-build PE/native-cache copies only; stage, TLS and gameplay acceptance remain separate."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-root", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=SUPPORTED_BUILDS, default=BUILD)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    require(not args.report.resolve().is_relative_to(args.client_root.resolve().parent), "Report cannot be inside the retail/cache installation.")
    report = verify(args.client_root, args.build)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
