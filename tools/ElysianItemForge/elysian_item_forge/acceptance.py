from __future__ import annotations

import copy
import io
import json
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image

from elysian_fsd.discovery import discover_build_profile
from elysian_fsd.documents import DocumentLoader
from elysian_fsd.hashing import sha256_file
from elysian_fsd.native_loader import NativeLoaderHost
from elysian_fsd.ownership import active_owner, target_key
from elysian_fsd.resource_index import ResourceIndex

from .localization import (
    localization_pickle_globals,
    localization_records,
    read_language_payload,
)
from elysian_fsd.evejs import server_data_root
from .allocation import CLIENT_DUST_TYPE_MIN
from .compiler import _extend_type_membership
from .market_adapter import default_market_database, verify_market_plan
from .models import CustomItem, ItemPack
from .project import load_item_pack


@dataclass(slots=True)
class InstalledItemAcceptance:
    success: bool = False
    assertions: dict[str, bool] = field(default_factory=dict)
    native_tables: dict[str, bool] = field(default_factory=dict)
    details: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def _probe(report: Any, key: Any) -> dict[str, Any]:
    for value in report.probes:
        if value.get("key") == key:
            return value
    return {}


def _contains_integer(value: Any, expected: int) -> bool:
    if isinstance(value, dict):
        return any(
            _contains_integer(key, expected)
            or _contains_integer(item, expected)
            for key, item in value.items()
        )
    if isinstance(value, list):
        return any(_contains_integer(item, expected) for item in value)
    return value == expected


def _server_runtime_probe(
    server_root: Path,
    source_type_id: int,
    target_type_id: int,
    expected_name: str,
) -> dict[str, Any]:
    repository = server_root.resolve().parent
    script = f"""
const path = require("path");
const repo = {json.dumps(str(repository))};
const registry = require(path.join(repo, "server/src/services/inventory/itemTypeRegistry"));
const elysian = require(path.join(repo, "server/src/_secondary/elysianItems/elysianItemManifest"));
const fitting = require(path.join(repo, "server/src/services/fitting/liveFittingState"));
const chatCommandsSource = require("fs").readFileSync(
  path.join(repo, "server/src/services/chat/chatCommands.js"),
  "utf8",
);
const targetID = {target_type_id};
const sourceID = {source_type_id};
const item = registry.resolveItemByTypeID(targetID);
const byName =
  typeof registry.resolveItemByNameExact === "function"
    ? registry.resolveItemByNameExact({json.dumps(expected_name)})
    : registry.resolveItemByName({json.dumps(expected_name)});
const dogma = fitting.getTypeDogmaRecord(targetID);
const sourceDogma = fitting.getTypeDogmaRecord(sourceID);
const result = {{
  item,
  byNameSuccess: Boolean(byName && byName.success),
  dogma,
  effects: [...fitting.getTypeDogmaEffects(targetID)].sort((a, b) => a - b),
  sourceEffects: [...fitting.getTypeDogmaEffects(sourceID)].sort((a, b) => a - b),
  skills: fitting.getRequiredSkillRequirements(targetID),
  sourceSkills: fitting.getRequiredSkillRequirements(sourceID),
  slotFamily: fitting.getRequiredSlotFamily(targetID),
  sourceSlotFamily: fitting.getRequiredSlotFamily(sourceID),
  presentationTypeID: elysian.resolveElysianPresentationTypeID(targetID),
  elysianItemsCommandInstalled:
    chatCommandsSource.includes('command === "elysianitems"') &&
    chatCommandsSource.includes("handleElysianItemsCommand"),
}};
console.log(JSON.stringify(result));
"""
    process = subprocess.run(
        ["node", "-e", script],
        cwd=repository,
        capture_output=True,
        text=True,
        check=False,
    )
    if process.returncode:
        raise RuntimeError(process.stderr.strip() or "Server runtime probe failed")
    return json.loads(process.stdout)


def verify_installed_pack(
    pack: ItemPack,
    client_root: Path,
    server_root: Path,
) -> InstalledItemAcceptance:
    result = InstalledItemAcceptance()
    if not pack.items:
        result.errors.append("The item pack is empty")
        return result
    if len(pack.items) > 1:
        item_reports: dict[str, Any] = {}
        for pack_item in pack.items:
            single_pack = copy.deepcopy(pack)
            single_pack.items = [copy.deepcopy(pack_item)]
            report = verify_installed_pack(
                single_pack,
                client_root,
                server_root,
            )
            key = str(pack_item.target_type_id or pack_item.item_id)
            item_reports[key] = asdict(report)
            for assertion, passed in report.assertions.items():
                result.assertions[f"{key}:{assertion}"] = passed
            for table_name, passed in report.native_tables.items():
                result.native_tables[table_name] = (
                    result.native_tables.get(table_name, True) and passed
                )
            result.errors.extend(
                f"{pack_item.name}: {error}"
                for error in report.errors
            )
        result.details["items"] = item_reports
        result.details["elysianItemsCommand"] = "/elysianitems"
        result.success = bool(
            result.assertions
            and all(result.assertions.values())
            and not result.errors
        )
        return result
    item: CustomItem = pack.items[0]
    if (
        item.target_type_id is None
        or item.effective_icon_id is None
        or item.name_message_id is None
        or item.description_message_id is None
    ):
        result.errors.append("The item pack does not contain stable allocated IDs")
        return result

    try:
        profile = discover_build_profile(client_root)
        index = ResourceIndex.load(client_root)
        native = NativeLoaderHost(profile)

        def load_table(name: str, probes: list[dict[str, Any]]):
            table = profile.table(name)
            report = native.verify_table(
                name,
                resource_path=index.physical_path(
                    index.require(table.logical_path)
                ),
                probes=probes,
                persist=False,
                semantic=False,
            )
            result.native_tables[name] = report.success
            return report

        source_id = item.source_type_id
        target_id = item.target_type_id
        types = load_table(
            "types", [{"key": source_id}, {"key": target_id}]
        )
        dogma = load_table(
            "typedogma", [{"key": source_id}, {"key": target_id}]
        )
        skills = load_table(
            "requiredskillsfortypes",
            [{"key": source_id}, {"key": target_id}],
        )
        materials = load_table(
            "typematerials", [{"key": source_id}, {"key": target_id}]
        )
        icons = load_table(
            "iconids", [{"key": item.effective_icon_id}]
        )

        source_type = _probe(types, source_id).get("value") or {}
        target_type = _probe(types, target_id).get("value") or {}
        source_dogma = _probe(dogma, source_id).get("value") or {}
        target_dogma = _probe(dogma, target_id).get("value") or {}
        target_attributes = {
            int(value["attributeID"]): value["value"]
            for value in target_dogma.get("dogmaAttributes", [])
        }
        client_icon_identity = (
            target_type.get("iconID") == item.effective_icon_id
            if source_type.get("iconID") is not None
            else (
                target_type.get("iconID") is None
                and target_type.get("graphicID")
                == source_type.get("graphicID")
            )
        )
        result.assertions["clientIdentity"] = bool(
            target_type.get("typeID") == target_id
            and target_type.get("typeNameID") == item.name_message_id
            and target_type.get("descriptionID")
            == item.description_message_id
            and client_icon_identity
            and target_type.get("published") == int(item.published)
            and target_type.get("groupID") == source_type.get("groupID")
        )
        result.assertions["clientNormalIconRoute"] = (
            target_id < CLIENT_DUST_TYPE_MIN
        )
        result.assertions["clientDogmaOverrides"] = all(
            target_attributes.get(attribute_id) == value
            for attribute_id, value in item.dogma_overrides.items()
        )
        result.assertions["clientEffectsPreserved"] = (
            target_dogma.get("dogmaEffects")
            == source_dogma.get("dogmaEffects")
        )
        target_skills = _probe(skills, target_id).get("value")
        if item.required_skills:
            expected_client_skills = {
                f"i:{int(skill_id)}": int(level)
                for skill_id, level in sorted(item.required_skills.items())
            }
            result.assertions["clientSkills"] = (
                target_skills == expected_client_skills
            )
        else:
            result.assertions["clientSkillsPreserved"] = (
                target_skills == _probe(skills, source_id).get("value")
            )
        result.assertions["clientMaterialsPreserved"] = (
            _probe(materials, target_id).get("value")
            == _probe(materials, source_id).get("value")
        )

        documents = DocumentLoader(profile)
        dynamic_document = documents.load("dynamicitemattributes")
        dynamic_keys: list[Any] = []
        for key, value in dynamic_document.records.items():
            candidate = copy.deepcopy(value)
            changed, _unsupported = _extend_type_membership(
                candidate, source_id, target_id
            )
            if changed:
                dynamic_keys.append(key)
        if dynamic_keys:
            dynamic = load_table(
                "dynamicitemattributes",
                [{"key": key} for key in dynamic_keys],
            )
            result.assertions["dynamicMemberships"] = bool(
                dynamic.success
                and all(
                    _contains_integer(probe.get("value"), target_id)
                    for probe in dynamic.probes
                )
            )
            result.details["dynamicMembershipRecords"] = dynamic_keys

        type_list_document = documents.load("typelist")
        type_list_keys: list[Any] = []
        for key, value in type_list_document.records.items():
            candidate = copy.deepcopy(value)
            changed, _unsupported = _extend_type_membership(
                candidate, source_id, target_id
            )
            if changed:
                type_list_keys.append(key)
        if type_list_keys:
            type_list = load_table(
                "typelist",
                [{"key": key} for key in type_list_keys],
            )
            result.assertions["typeListMemberships"] = bool(
                type_list.success
                and all(
                    _contains_integer(probe.get("value"), target_id)
                    for probe in type_list.probes
                )
            )
            result.details["typeListMembershipRecords"] = type_list_keys

        manufacture_document = documents.load("manufacturableitems")
        manufacture_values = manufacture_document.records.get(
            "ManufacturableItems", []
        )
        if (
            isinstance(manufacture_values, list)
            and source_id in manufacture_values
        ):
            manufacture = load_table(
                "manufacturableitems",
                [
                    {
                        "key": "ManufacturableItems",
                        "keyBytes": True,
                        "contains": target_id,
                        "includeValue": False,
                    }
                ],
            )
            result.assertions["manufacturableMembership"] = bool(
                manufacture.success
                and manufacture.probes
                and manufacture.probes[0].get("contains")
            )

        icon_value = _probe(icons, item.effective_icon_id).get("value") or {}
        if item.native_icon_id is None:
            logical_icon = (
                f"res:/ui/texture/icons/elysian/{item.target_icon_id}.png"
            )
            image = Image.open(io.BytesIO(index.read(logical_icon)))
            result.assertions["customIcon"] = bool(
                icon_value.get("iconFile") == logical_icon
                and image.size == (64, 64)
                and image.mode == "RGBA"
            )
            result.details["icon"] = {
                "logicalPath": logical_icon,
                "size": list(image.size),
                "mode": image.mode,
            }
        else:
            logical_icon = str(icon_value.get("iconFile") or "")
            result.assertions["nativeIcon"] = bool(
                logical_icon and index.get(logical_icon)
            )
            result.details["icon"] = {
                "iconID": item.effective_icon_id,
                "logicalPath": logical_icon,
                "resourcePresent": bool(
                    logical_icon and index.get(logical_icon)
                ),
                "presentation": (
                    "native icon"
                    if source_type.get("iconID") is not None
                    else "3D type renderer with native icon fallback"
                ),
            }

        languages: dict[str, dict[str, str]] = {}
        localization_globals: dict[str, list[str]] = {}
        for record in localization_records(index):
            payload = index.read(record)
            language, messages = read_language_payload(payload)
            localization_globals[language] = list(
                localization_pickle_globals(payload)
            )
            name = messages.get(item.name_message_id)
            description = messages.get(item.description_message_id)
            languages[language] = {
                "name": name[0] if name else "",
                "description": description[0] if description else "",
            }
        result.assertions["localization"] = bool(
            len(languages) == 9
            and all(
                value["name"]
                == item.translations.get(language, {}).get("name", item.name)
                and value["description"]
                == item.translations.get(language, {}).get(
                    "description", item.description
                )
                for language, value in languages.items()
            )
        )
        result.details["languages"] = languages
        result.assertions["localizationWhitelistSafe"] = bool(
            len(localization_globals) == 9
            and all(not values for values in localization_globals.values())
        )
        result.details["localizationGlobals"] = localization_globals

        data_root = server_data_root(server_root)
        item_document = json.loads(
            (data_root / "itemTypes" / "data.json").read_text("utf-8")
        )
        server_type = next(
            (
                value
                for value in item_document["types"]
                if int(value["typeID"]) == target_id
            ),
            None,
        )
        dogma_document = json.loads(
            (data_root / "typeDogma" / "data.json").read_text("utf-8")
        )
        server_dogma = dogma_document["typesByTypeID"].get(str(target_id))
        result.assertions["serverIdentity"] = bool(
            server_type
            and server_type.get("name") == item.name
            and int(server_type.get("iconID", 0)) == item.effective_icon_id
            and bool(server_type.get("published")) == item.published
        )
        result.assertions["serverDogma"] = bool(
            server_dogma
            and all(
                server_dogma.get("attributes", {}).get(str(attribute_id))
                == value
                for attribute_id, value in item.dogma_overrides.items()
            )
            and server_dogma.get("effects")
            == [
                value.get("effectID")
                for value in target_dogma.get("dogmaEffects", [])
            ]
        )

        elysian_document = json.loads(
            (data_root / "elysianItems" / "data.json").read_text("utf-8")
        )
        elysian_item = next(
            (
                value
                for value in elysian_document.get("items", [])
                if int(value.get("typeID", 0)) == target_id
            ),
            None,
        )
        result.assertions["elysianManifest"] = bool(
            elysian_item
            and int(elysian_item.get("sourceTypeID", 0)) == source_id
            and int(elysian_item.get("presentationTypeID", 0))
            == int(item.presentation_type_id or source_id)
        )
        if elysian_item:
            server_market_group = int(
                (server_type or {}).get("marketGroupID", 0)
            )
            market_seed = elysian_item.get("marketSeed") or {}
            market_plan = {
                "items": [
                    {
                        "typeID": target_id,
                        "stationID": int(
                            market_seed.get("stationID", 0)
                        ),
                        "price": float(market_seed.get("price", 0)),
                        "marketGroupID": server_market_group,
                    }
                ]
            }
            market_result = verify_market_plan(
                default_market_database(server_root),
                market_plan,
            )
            result.assertions["marketSeeded"] = bool(
                market_result.get(target_id)
            )
            result.details["marketSeed"] = market_seed

        runtime = _server_runtime_probe(
            server_root, source_id, target_id, item.name
        )
        expected_runtime_skills = (
            [
                {"skillTypeID": int(skill_id), "level": int(level)}
                for skill_id, level in sorted(item.required_skills.items())
            ]
            if item.required_skills
            else runtime.get("sourceSkills")
        )
        result.assertions["serverRuntime"] = bool(
            runtime.get("item")
            and runtime["item"].get("typeID") == target_id
            and runtime.get("byNameSuccess")
            and runtime.get("effects") == runtime.get("sourceEffects")
            and runtime.get("skills") == expected_runtime_skills
            and runtime.get("slotFamily")
            == runtime.get("sourceSlotFamily")
            and runtime.get("presentationTypeID")
            == int(item.presentation_type_id or source_id)
            and runtime.get("elysianItemsCommandInstalled")
        )
        result.details["serverRuntime"] = runtime
        result.details["gmGrantCommand"] = f"/giveitem {target_id} 1"

        owner = active_owner(target_key(server_root))
        result.assertions["installationOwned"] = bool(
            owner
            and owner.get("application") == "Elysian Item Forge"
            and owner.get("state") == "active"
        )
        if owner:
            result.assertions["artifactHashes"] = all(
                Path(value["targetPath"]).is_file()
                and sha256_file(Path(value["targetPath"]))
                == value["replacementSha256"]
                for value in owner.get("artifacts", [])
            )
            result.assertions["manifestLogicalBaselines"] = all(
                (
                    value.get("logicalOriginalSha256") is not None
                    if value.get("logicalName", "").startswith(
                        "client-resource:"
                    )
                    and not value.get("logicalName", "").startswith(
                        "client-resource:res:/ui/texture/icons/elysian/"
                    )
                    else True
                )
                for value in owner.get("artifacts", [])
            )

        result.assertions["nativeTables"] = bool(
            result.native_tables and all(result.native_tables.values())
        )
        result.success = bool(
            result.assertions and all(result.assertions.values())
        )
    except Exception as exc:
        result.errors.append(str(exc))
    return result


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Verify an installed Elysian item pack end to end"
    )
    parser.add_argument("project", type=Path)
    parser.add_argument("--client", type=Path, required=True)
    parser.add_argument("--server", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    report = verify_installed_pack(
        load_item_pack(arguments.project),
        arguments.client,
        arguments.server,
    )
    value = asdict(report)
    rendered = json.dumps(value, indent=2, ensure_ascii=False) + "\n"
    if arguments.output:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(rendered, "utf-8")
    print(rendered, end="")
    return 0 if report.success else 1


if __name__ == "__main__":
    raise SystemExit(main())
