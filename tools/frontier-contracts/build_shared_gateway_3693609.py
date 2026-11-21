"""Derive the narrow 3693609 shared gateway profile from verified exported descriptors.

This selects wire envelopes and identifier dependencies, not domain services.
Run with the isolated external Python used by the contract exporter.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

BUILD = 3693609
ARCHIVE_SHA256 = "8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512"
DESCRIPTOR_SHA256 = "821a04e124fa60605a1216a8390a9b47b588ea8492114b4b5aa89b9d76ca46ac"
SELECTED_TYPES = (
    "eve_public.Request", "eve_public.AuthoritativeContext", "eve_public.IPAddress",
    "eve_public.user.Identifier", "eve_public.character.Identifier", "eve_public.ActiveIdentity",
    "eve_public.corporation.Identifier", "eve_public.corporation.role.Collection",
    "eve_public.tracecontext.TraceContext", "eve_public.tracecontext.TraceFlags", "eve_public.tracecontext.TraceState",
    "eve_public.Response", "eve_public.Notice", "eve_public.Notice.TargetGroup", "eve_public.Event",
    "eve_public.inventory.genericitemtype.Identifier", "eve_public.skilltype.Identifier",
    "eve_public.faction.Identifier", "eve_public.solarsystem.Identifier",
    "google.protobuf.Timestamp", "google.protobuf.Any",
)


def derive(contracts: Path) -> dict:
    manifest = json.loads((contracts / "frontier-contract-manifest.json").read_text(encoding="utf-8"))
    if manifest.get("format") != "evejs-frontier-contracts-v1" or manifest["source"]["build"] != BUILD:
        raise ValueError("Expected the exact 3693609 contract export")
    if manifest["source"]["codeArchive"]["sha256"] != ARCHIVE_SHA256 or not manifest["summary"]["dependencyClosureVerified"]:
        raise ValueError("Contract source identity or dependency closure differs")
    raw = (contracts / "frontier-public-protos.json").read_bytes()
    receipt = manifest["outputs"]["frontier-public-protos.json"]
    if len(raw) != receipt["bytes"] or hashlib.sha256(raw).hexdigest() != receipt["sha256"] or receipt["sha256"] != DESCRIPTOR_SHA256:
        raise ValueError("Exact public descriptor digest differs")
    descriptors = {}

    def collect(messages: list, prefix: str) -> None:
        for message in messages:
            name = prefix + "." + message["name"]
            if name in descriptors:
                raise ValueError("Ambiguous descriptor: " + name)
            descriptors[name] = message
            collect(message.get("nested_type", []), name)

    for file in json.loads(raw)["file"]:
        collect(file.get("message_type", []), file["package"])
    types = {}
    for name in SELECTED_TYPES:
        source = descriptors[name]
        if source.get("extension") or source.get("extension_range") or source.get("enum_type"):
            raise ValueError("Unexpected selected descriptor shape: " + name)
        fields = {}
        for field in source.get("field", []):
            field_type = field["type"]
            if field_type == "TYPE_MESSAGE":
                type_name = field["type_name"].lstrip(".")
                if type_name not in SELECTED_TYPES:
                    raise ValueError("Unselected dependency: " + type_name)
            elif field_type == "TYPE_ENUM" or field_type == "TYPE_GROUP":
                raise ValueError("Unexpected enum/group dependency")
            else:
                type_name = field_type.removeprefix("TYPE_").lower()
            target = {"type": type_name, "id": field["number"]}
            if field.get("label") == "LABEL_REPEATED":
                target["rule"] = "repeated"
            elif field.get("label") != "LABEL_OPTIONAL":
                raise ValueError("Unexpected field cardinality")
            if field.get("proto3_optional"):
                raise ValueError("Unexpected synthetic oneof")
            fields[field["name"]] = target
        descriptor = {"fields": fields}
        if source.get("oneof_decl"):
            descriptor["oneofs"] = {
                oneof["name"]: {"oneof": [field["name"] for field in source["field"] if field.get("oneof_index") == index]}
                for index, oneof in enumerate(source["oneof_decl"])
            }
        types[name] = descriptor
    return {
        "profile": "3693609-shared-gateway-v1",
        "sourceBuild": BUILD,
        "sourceCodeSha256": ARCHIVE_SHA256,
        "sourcePublicDescriptorsSha256": DESCRIPTOR_SHA256,
        "scope": "Shared gateway envelopes and identifier dependencies only; domain capabilities remain separate.",
        "types": types,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contracts", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = derive(args.contracts)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"profile": result["profile"], "types": len(result["types"]), "output": str(args.out)}))


if __name__ == "__main__":
    main()
