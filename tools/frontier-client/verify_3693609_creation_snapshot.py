#!/usr/bin/env python3
"""Decode server snapshot fixtures with two exact, unmodified pure data models.

Only the reviewed model/access_control modules execute. Their imports are the
standard library and each other; no client engine, native modules or services
are initialized. Input JSON has already completed the server marshal roundtrip.
"""
import argparse
import hashlib
import importlib.util
import json
import marshal
from pathlib import Path
import sys
import types
import zipfile

ARCHIVE = "8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512"
MODELS = {
    "frontier.creation.common.access_control": "38502da79fdf4ed23283eec2d995d55ffaedebb047116c90d51327a61ca34535",
    "frontier.creation.common.model": "ded66c9eecd8779d363571592e460f326ee3e758b82e88c734943ed899602f52",
}


def verify(archive, raw, templates_path):
    assert sys.version_info[:2] == (3, 12)
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == ARCHIVE
    for name in ["frontier", "frontier.creation", "frontier.creation.common"]:
        module = types.ModuleType(name); module.__path__ = []; sys.modules[name] = module
    with zipfile.ZipFile(archive) as source:
        for name, expected in MODELS.items():
            entries = [item for item in source.infolist() if item.filename == name.replace(".", "/") + ".pyc"]
            assert len(entries) == 1
            data = source.read(entries[0])
            assert hashlib.sha256(data).hexdigest() == expected and data[:4] == importlib.util.MAGIC_NUMBER
            module = types.ModuleType(name); module.__file__ = entries[0].filename; sys.modules[name] = module
            exec(marshal.loads(data[16:]), module.__dict__)
    creation_type = sys.modules["frontier.creation.common.model"].Creation
    templates_raw = templates_path.read_bytes()
    template_data = json.loads(templates_raw)
    assert template_data["source"]["buildNumber"] == 3693609 and template_data["source"]["profile"] == "frontier"
    templates_sha = hashlib.sha256(templates_raw).hexdigest()
    generated_manifest = json.loads((templates_path.parents[2] / "manifest.json").read_text(encoding="utf-8"))
    assert generated_manifest["dataFiles"]["creationTemplates/data.json"]["sha256"] == templates_sha
    templates = {row["_key"]: row for row in template_data["templates"]}
    snapshots = json.loads(raw)
    rows, results = [], []
    for snapshot in snapshots:
        creation = creation_type.from_dict(snapshot)
        # JSON object keys are strings; model module/placement dictionaries use
        # integer keys internally. Normalize only that transport representation.
        result = json.loads(json.dumps(creation.to_dict()))
        assert result["layout"]["parts"] == snapshot["layout"]["parts"]
        assert result["modules"] == snapshot["modules"]
        assert result["interior_placements"] == snapshot["interior_placements"]
        assert result["hardpoints"] == snapshot["hardpoints"]
        assert result["access_control"]["default"] == snapshot["access_control"]["default"]
        assert 0 in creation.layout.parts, "Authored root part0 was dropped"
        template = templates[creation.type_id]
        assert len(creation.layout.parts) == len(template["parts"])
        for part_id, authored in template["parts"].items():
            actual = creation.layout.parts[int(part_id)]
            assert actual.type_id == authored["type_id"]
            assert actual.position.as_tuple() == tuple(authored["position"])
            assert [actual.rotation.x, actual.rotation.y, actual.rotation.z, actual.rotation.w] == authored["rotation"]
            assert type(authored.get("mirrored", False)) is bool
            assert actual.mirrored == authored.get("mirrored", False)
        rows.append({"typeID": creation.type_id, "parts": len(creation.layout.parts),
                     "modules": len(creation.modules), "interiors": len(creation.interior_placements),
                     "hardpoints": len(creation.hardpoints), "rootPartZeroPreserved": True})
        results.append(result)
    return {"format": "evejs-3693609-creation-snapshot-model-verification-v1", "build": 3693609,
            "archiveSha256": ARCHIVE, "modelMemberSha256": MODELS,
            "fixtureSha256": hashlib.sha256(raw).hexdigest(), "snapshots": rows,
            "templateDataSha256": templates_sha, "allAuthoredLayoutTypesGeometryAndMirrorFlagsCompared": True,
            "fixtureQualification": "All authored template layout parts and interior module types/placements supplied; module item IDs and one hardpoint vector per hull are synthetic schema fixtures, not live inventory/ownership evidence",
            "status": "pass", "scope": "Server marshal encode/decode roundtrip followed by exact target Creation.from_dict/to_dict; native client marshal engine and gameplay are not exercised",
            "nativeClientLaunched": False, "engineServicesInitialized": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--fixture", type=Path)
    parser.add_argument("--templates", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    raw = args.fixture.read_bytes() if args.fixture else sys.stdin.buffer.read()
    report = verify(args.archive, raw, args.templates)
    if args.report:
        args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
