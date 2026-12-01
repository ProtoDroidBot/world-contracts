#!/usr/bin/env python3
"""Derive an exact Stillness PE profile from string references and unwind bounds.

Only reads the installed client. The patched PE is calculated in memory; --write
writes repository profile/evidence files, never retail files or resource caches.
Requires the pinned pefile and capstone analysis dependencies.
"""

from __future__ import annotations

import argparse
import configparser
import csv
import hashlib
import importlib.util
import importlib.metadata
import json
from pathlib import Path
import struct
import sys

import capstone
from capstone import x86
import pefile


HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
BUILD = 3693609
SUPPORTED_BUILDS = (3693609, 3712181, 3767371)
IDENTITY = {"appname": "FRONTIER", "version": "20.04",
            "codename": "cycle-7", "branch": "//frontier/cycle-7", "region": "ccp"}


def local_windows_module():
    spec = importlib.util.spec_from_file_location("frontier_windows_client", HERE / "frontier_windows_client.py")
    value = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(HERE))
    try:
        spec.loader.exec_module(value)
    finally:
        sys.path.pop(0)
    return value


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def instruction_record(instruction, meaning):
    record = {"rvaHex": hex(instruction.address), "bytesHex": instruction.bytes.hex(),
              "mnemonic": instruction.mnemonic, "operands": instruction.op_str, "meaning": meaning}
    if instruction.mnemonic.startswith("j") or instruction.mnemonic == "call":
        if instruction.operands[0].type == x86.X86_OP_IMM:
            record.update(relativeTargetRvaHex=hex(instruction.operands[0].imm),
                          displacementOffset=instruction.imm_offset, displacementSize=instruction.imm_size)
    for operand in instruction.operands:
        if operand.type == x86.X86_OP_MEM and operand.mem.base == x86.X86_REG_RIP:
            record.update(relativeTargetRvaHex=hex(instruction.address + instruction.size + operand.mem.disp),
                          displacementOffset=instruction.disp_offset, displacementSize=instruction.disp_size)
    return record


def derive(client_root: Path, build: int = BUILD):
    client_root = client_root.resolve()
    receipt = json.loads((REPO / f"docs/client-builds/E6C7mc-Stillness-{build}/source-manifest.json").read_text(encoding="utf-8"))
    identity = {**IDENTITY, "build": build, "sync": build}
    windows = local_windows_module()
    ini = configparser.ConfigParser(interpolation=None)
    ini.read_string((client_root / "start.ini").read_text(encoding="utf-8-sig"))
    require(all(ini["main"].get(key) == str(value) for key, value in identity.items()),
            f"Installed client identity is not the exact Stillness {build} source.")
    data = (client_root / "bin64/blue.pyd").read_bytes()
    require(sha256(data) == receipt["files"]["bin64/blue.pyd"]["sha256"], f"PE is not the supplied exact {build} source.")
    pe = pefile.PE(data=data)
    require(pe.FILE_HEADER.Machine == 0x8664 and pe.OPTIONAL_HEADER.Magic == 0x20b,
            "Expected an AMD64 PE32+ image.")
    layout = windows.parse_pe_layout(data)
    certificates = windows.validate_certificate_overlay(data, layout)

    # The discovery anchor is a unique string in this binary, never another
    # build's offsets or its setne instruction location.
    failure_text = "UnpackManifest: Invalid manifest signature"
    needle = failure_text.encode("ascii") + b"\0"
    require(data.count(needle) == 1, "Manifest failure string is ambiguous or absent.")
    string_rva = pe.get_rva_from_offset(data.index(needle))
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    md.detail = True
    md.skipdata = True
    references = []
    for section in pe.sections:
        if not section.Characteristics & 0x20000000:
            continue
        for instruction in md.disasm(section.get_data(), section.VirtualAddress):
            if not instruction.id:
                continue
            if any(operand.type == x86.X86_OP_MEM and operand.mem.base == x86.X86_REG_RIP
                   and instruction.address + instruction.size + operand.mem.disp == string_rva
                   for operand in instruction.operands):
                references.append(instruction)
    require(len(references) == 1, "Manifest failure string has no unique executable RIP-relative reference.")
    reference = references[0]
    bounds = [entry.struct for entry in pe.DIRECTORY_ENTRY_EXCEPTION]

    def function_at(rva):
        matches = [entry for entry in bounds if entry.BeginAddress <= rva < entry.EndAddress]
        require(len(matches) == 1, f"No unique PE exception/unwind function at RVA {rva:#x}.")
        return matches[0]

    def disassemble(function):
        contents = pe.get_data(function.BeginAddress, function.EndAddress - function.BeginAddress)
        instructions = list(md.disasm(contents, function.BeginAddress))
        require(all(instruction.id for instruction in instructions)
                and sum(instruction.size for instruction in instructions) == len(contents),
                "A selected unwind function could not be completely disassembled.")
        return instructions

    caller = function_at(reference.address)
    caller_instructions = disassemble(caller)
    candidates = []
    for caller_instruction in caller_instructions:
        if caller_instruction.address >= reference.address or caller_instruction.mnemonic != "call":
            continue
        if caller_instruction.operands[0].type != x86.X86_OP_IMM:
            continue
        target = caller_instruction.operands[0].imm
        possible = [entry for entry in bounds if entry.BeginAddress == target]
        if len(possible) != 1:
            continue
        wrapper = possible[0]
        if wrapper.EndAddress - wrapper.BeginAddress > 65536:
            continue
        instructions = disassemble(wrapper)
        lookup = {entry.address: index for index, entry in enumerate(instructions)}
        for index, instruction in enumerate(instructions[:-2]):
            test, branch = instructions[index + 1:index + 3]
            if instruction.mnemonic != "call" or test.mnemonic != "test" or test.op_str != "eax, eax" or branch.mnemonic != "jns":
                continue
            if branch.operands[0].type != x86.X86_OP_IMM or branch.operands[0].imm not in lookup:
                continue
            normalization_index = lookup[branch.operands[0].imm]
            normalization, store = instructions[normalization_index:normalization_index + 2]
            if normalization.mnemonic == "setne" and normalization.op_str == "al" and store.mnemonic == "mov" and store.op_str == "byte ptr [r12], al":
                candidates.append((caller_instruction, wrapper, instructions, index, normalization_index))
    require(len(candidates) == 1, "Caller does not select one call/test/jns/result-store signature wrapper.")
    caller_call, wrapper, wrapper_instructions, verify_index, normalization_index = candidates[0]
    verify_call, verify_test, verify_branch = wrapper_instructions[verify_index:verify_index + 3]
    normalization, result_store = wrapper_instructions[normalization_index:normalization_index + 2]
    negative_exit = wrapper_instructions[normalization_index - 1]
    require(negative_exit.mnemonic == "jmp" and negative_exit.operands[0].type == x86.X86_OP_IMM
            and result_store.address + result_store.size < negative_exit.operands[0].imm < wrapper.EndAddress,
            "Negative verifier path does not bypass normalization to existing cleanup.")
    initial_zero = [entry for entry in wrapper_instructions[:verify_index]
                    if entry.mnemonic == "xor" and entry.op_str == "r13d, r13d"]
    initial_store = [entry for entry in wrapper_instructions[:verify_index]
                     if entry.mnemonic == "mov" and entry.op_str == "byte ptr [r12], r13b"]
    require(len(initial_zero) == len(initial_store) == 1 and initial_zero[0].address < initial_store[0].address,
            "Signature wrapper does not initialize the output byte to false.")
    negative_region = wrapper_instructions[verify_index + 3:normalization_index]
    require(any(entry.mnemonic == "mov" and entry.op_str == "rcx, rsi" for entry in negative_region)
            and any(entry.mnemonic == "mov" and entry.op_str == "rax, rsi" for entry in wrapper_instructions[normalization_index:]),
            "Negative error-string receiver/return path is not the expected wrapper shape.")

    call_index = caller_instructions.index(caller_call)
    consumer = caller_instructions[call_index + 1:call_index + 8]
    require([entry.mnemonic for entry in consumer] == ["cmp", "jne", "cmp", "je", "xor", "jmp", "mov"]
            and consumer[0].op_str == "qword ptr [rax + 0x10], 0"
            and consumer[2].op_str == "byte ptr [rsp + 0x30], 0"
            and consumer[4].op_str == "bl, bl" and consumer[6].op_str == "bl, 1"
            and consumer[1].operands[0].imm == consumer[3].operands[0].imm == consumer[6].address
            and consumer[5].operands[0].imm == consumer[6].address + consumer[6].size,
            "UnpackManifest does not consume both the returned error string and result byte.")
    failure_checks = [(entry, caller_instructions[index + 1]) for index, entry in enumerate(caller_instructions[:-1])
                      if consumer[-1].address < entry.address < reference.address
                      and entry.mnemonic == "test" and entry.op_str == "bl, bl"
                      and caller_instructions[index + 1].mnemonic == "je"
                      and caller_instructions[index + 1].operands[0].imm > reference.address]
    require(len(failure_checks) == 1, "UnpackManifest failure flag does not control the invalid-signature message.")
    sequence = bytes(normalization.bytes) + bytes(result_store.bytes)
    offset = pe.get_offset_from_rva(normalization.address)
    require(bytes(normalization.bytes) == bytes.fromhex("0f95c0") and data.count(sequence) == 1
            and data.index(sequence) == offset, "Normalization sequence is not unique at its derived file offset.")

    rows = list(csv.reader((client_root.parent / f"index_{client_root.name}.txt").read_text(encoding="utf-8-sig").splitlines()))
    cache_rows = [row for row in rows if row and row[0].replace("\\", "/").lower() == "app:/bin64/blue.pyd"]
    require(len(cache_rows) == 1 and len(cache_rows[0]) == 6, "No exact six-field native launcher index entry.")
    row = cache_rows[0]
    cache_path = (client_root.parent / "ResFiles" / row[1]).resolve()
    require(cache_path.is_relative_to((client_root.parent / "ResFiles").resolve()), "Native cache path escapes ResFiles.")
    require(int(row[3]) == len(data) and row[2] == hashlib.md5(data).hexdigest()
            and cache_path.read_bytes() == data, "Indexed native/cache source mapping differs.")

    # Calculate only the derived instruction change plus mandatory checksum and
    # signature-directory cleanup. The original signed source remains on disk.
    target = bytearray(data[:layout["securityFileOffset"]])
    target[offset:offset + 3] = bytes.fromhex("b00190")
    struct.pack_into("<II", target, layout["securityDirectoryOffset"], 0, 0)
    checksum = windows.calculate_pe_checksum(target, layout["checksumOffset"])
    struct.pack_into("<I", target, layout["checksumOffset"], checksum)
    require(pefile.PE(data=bytes(target)).generate_checksum() == checksum, "Independent pefile target checksum differs.")

    source_files = {}
    selected_files = ["start.ini", "code.ccp", "manifest.dat", "resfileindex.txt", "bin64/blue.pyd", "bin64/exefile.exe",
                      "bin64/cacert.pem", "bin64/packages/certifi/cacert.pem"]
    if build in (3712181, 3767371):
        selected_files += ["bin64/_destiny.pyd", "bin64/bundle.collision", "bin64/python312.dll",
                           "resfileindex_Windows.txt", "resfileindex_prefetch.txt"]
    for relative in selected_files:
        content = (client_root / relative).read_bytes()
        require(receipt["files"][relative]["sha256"] == sha256(content)
                and receipt["files"][relative]["bytes"] == len(content), f"Pinned source receipt differs: {relative}.")
        source_files[relative] = {"size": len(content), "sha256": sha256(content)}
    manifest = windows.parse_manifest((client_root / "manifest.dat").read_bytes())
    wanted = {"root:/code.ccp", "root:/bin64/packages/certifi/cacert.pem", "root:/bin64/blue.pyd",
              "root:/bin64/cacert.pem", "root:/bin64/exefile.exe"}
    manifest_names = [entry["name"] for entry in manifest["ordered"] if entry["normalized"] in wanted]
    require(len(manifest_names) == len(wanted), "Source manifest lacks exact native/code/trust targets.")
    source_auth = {"state": "present-not-trust-validated",
                   "securityDirectoryOffsetHex": hex(layout["securityFileOffset"]),
                   "securityDirectorySizeHex": hex(layout["securitySize"]),
                   "certificateRevisionHex": hex(certificates[0]["revision"]),
                   "certificateTypeHex": hex(certificates[0]["type"]), "certificateOverlayEndsAtEof": True}
    profile = {
        "format": "evejs-frontier-windows-pe-patch-v1", "name": "blue.pyd", "build": build, "platform": "windows",
        "description": f"Exact {build} manifest result normalization derived from its unique failure-string reference, PE unwind bounds, call/test/jns and caller result/error consumers. Negative verifier errors retain their original path.",
        "architecture": {"machine": "AMD64", "machineHex": "0x8664", "peFormat": "PE32+", "imageBaseHex": hex(pe.OPTIONAL_HEADER.ImageBase)},
        "clientIdentity": {key: identity[key] for key in ("appname", "build", "sync", "version", "codename", "branch", "region")},
        "sourceChannel": "stillness", "sourceFiles": source_files, "isolation": {"requireCopiedResources": True},
        "source": {"size": len(data), "sha256": sha256(data), "authenticode": source_auth},
        "target": {"size": len(target), "sha256": sha256(target), "peChecksumHex": hex(checksum),
                   "authenticode": {"state": "stripped-after-content-mutation", "securityDirectoryOffset": 0, "securityDirectorySize": 0}},
        "patches": [{"fileOffset": offset, "fileOffsetHex": hex(offset), "rvaHex": hex(normalization.address),
                     "description": "Normalize only nonnegative verifier results to true; preserve the negative-result error path and result-byte store.",
                     "beforeHex": normalization.bytes.hex(), "afterHex": "b00190",
                     "contextBeforeHex": data[offset - 32:offset].hex(), "contextAfterHex": data[offset + 3:offset + 35].hex()}],
        "verifierEvidence": {"verifySignatureFunctionRva": f"{wrapper.BeginAddress:#x}-{wrapper.EndAddress:#x}",
                             "unpackManifestFunctionRva": f"{caller.BeginAddress:#x}-{caller.EndAddress:#x}",
                             "unpackManifestCallRva": hex(caller_call.address), "invalidSignatureStringRva": hex(string_rva),
                             "uniquePatchedInstructionSequence": sequence.hex(), "uniquePatchedInstructionSequenceOccurrences": 1,
                             "semantics": "The source-derived wrapper tests the signature-verification callee's eax and branches jns directly to setne al. The negative path constructs its original error string and jumps past normalization. UnpackManifest rejects either a nonempty returned error string or false output byte before constructing its invalid-signature error."},
        "resourceCache": {"logicalPath": row[0], "cachePath": row[1], "sourceMd5": row[2]},
        "manifestTargets": manifest_names,
    }
    require(windows.build_blue_target(data, profile) == bytes(target), "Production patcher differs from independently calculated target.")
    records = [instruction_record(initial_zero[0], "Clear r13d before initializing the output byte."),
               instruction_record(initial_store[0], "Initialize the output byte to false."),
               instruction_record(verify_call, "Invoke the signature-verification callee."),
               instruction_record(verify_test, "Set sign and zero flags from verifier eax."),
               instruction_record(verify_branch, "Only nonnegative verifier results branch to normalization."),
               instruction_record(negative_exit, "Negative verifier errors bypass normalization and enter existing cleanup."),
               instruction_record(normalization, "Source result normalization; the only code instruction changed."),
               instruction_record(result_store, "Store al through the output pointer; this store is preserved."),
               instruction_record(caller_call, "UnpackManifest invokes this independently bounded wrapper.")]
    records += [instruction_record(entry, "Consume returned error-string length and output byte, preserving the failure flag.") for entry in consumer]
    records += [instruction_record(entry, "The combined failure flag controls construction of the invalid-signature error.") for entry in failure_checks[0]]
    records.append(instruction_record(reference, "Copy the unique invalid-signature string through a RIP-relative load."))
    functions = [{"name": name, "startRvaHex": hex(function.BeginAddress), "endRvaHex": hex(function.EndAddress),
                  "unwindRvaHex": hex(function.UnwindData),
                  "sha256": sha256(pe.get_data(function.BeginAddress, function.EndAddress - function.BeginAddress))}
                 for name, function in [("VerifySignature wrapper", wrapper), ("UnpackManifest", caller)]]
    evidence = {"format": "evejs-frontier-native-verifier-evidence-v1", "build": build,
                "source": {"relativeClientPath": "stillness/bin64/blue.pyd", "size": len(data), "sha256": sha256(data), "md5": row[2]},
                "derivation": "Locate this PE's unique UnpackManifest invalid-signature string and executable RIP-relative reference. Bound the caller using PE exception/unwind entries. Among its direct callees, select the unique bounded call/test eax/jns/setne/result-byte-store wrapper. Verify output initialization, negative-path bypass, caller error-string and result-byte consumers. No offsets or function bounds are copied from another build.",
                "tool": "tools/frontier-client/derive_3693609_native.py", "analysisDependencies": {"capstoneDistribution": importlib.metadata.version("capstone"), "capstoneBindings": capstone.__version__, "pefile": pefile.__version__},
                "functions": functions, "instructions": records,
                "invalidSignatureString": {"rvaHex": hex(string_rva), "text": failure_text},
                "negativeErrorPathPreserved": True, "resultByteConsumerVerified": True,
                "target": profile["target"], "resourceCache": profile["resourceCache"],
                "sourceManifestTargetsMatch": windows.manifest_hashes_match(client_root / "manifest.dat", client_root, profile),
                "acceptance": {"sourceAuthenticodeTrustValidated": False, "fullClientStageValidated": False,
                               "nativeLaunchValidated": False, "gameplayValidated": False}}
    require(evidence["sourceManifestTargetsMatch"], "Source manifest hashes do not match selected original files.")
    disassembly = []
    for name, function, instructions in [("VerifySignature wrapper", wrapper, wrapper_instructions), ("UnpackManifest", caller, caller_instructions)]:
        disassembly.append(f"{name}: RVA {function.BeginAddress:#x}-{function.EndAddress:#x}; PE unwind {function.UnwindData:#x}")
        disassembly.extend(f"{entry.address:08x}  {entry.bytes.hex():<32} {entry.mnemonic:<8} {entry.op_str}" for entry in instructions)
        disassembly.append("")
    require((client_root / "bin64/blue.pyd").read_bytes() == data, "Source PE changed during derivation.")
    return profile, evidence, "\n".join(disassembly) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-root", type=Path, required=True, help="Exact Stillness build directory")
    parser.add_argument("--build", type=int, choices=SUPPORTED_BUILDS, default=BUILD)
    parser.add_argument("--write", action="store_true", help="Write the derived repository profile and evidence; default compares them")
    args = parser.parse_args()
    profile, evidence, disassembly = derive(args.client_root, args.build)
    if args.build in (BUILD, 3767371):
        evidence_root = REPO / f"docs/client-builds/E6C7mc-Stillness-{args.build}"
        disassembly_path = HERE / f"evidence/blue-pyd.{args.build}.disassembly.txt"
    else:
        evidence_root = REPO / f"_local/frontier-evidence/{args.build}"
        disassembly_path = evidence_root / "blue-pyd.disassembly.txt"
    outputs = {HERE / f"blue-pyd.{args.build}.patch.json": json.dumps(profile, indent=2) + "\n",
               evidence_root / "native-pe-evidence.json": json.dumps(evidence, indent=2) + "\n", disassembly_path: disassembly}
    retail_root = args.client_root.resolve().parent
    for destination, contents in outputs.items():
        require(not destination.resolve().is_relative_to(retail_root), "Evidence output cannot be inside the supplied retail/cache installation.")
        if args.write:
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(contents, encoding="utf-8", newline="\n")
        else:
            require(destination.read_text(encoding="utf-8") == contents, f"Saved derivation differs: {destination}.")
    print(json.dumps({"build": args.build, "sourceSha256": profile["source"]["sha256"],
                      "targetSha256": profile["target"]["sha256"], "patchRva": profile["patches"][0]["rvaHex"],
                      "negativeErrorPathPreserved": True, "retailUnchanged": True, "wroteEvidence": args.write}))


if __name__ == "__main__":
    main()
