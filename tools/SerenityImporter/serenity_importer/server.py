from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from elysian_fsd.evejs import server_data_root
from elysian_fsd.resource_index import ResourceIndex

from .data import DataMigrationPlan, ExportTables, localization_texts
from .fighter_abilities import (
    DOCUMENT_NAME as FIGHTER_DOCUMENT,
    fighter_ability_parity,
    imported_fighter_type_ids,
    install_fighter_slots,
    read_fighter_slots,
)
from .models import ImportAudit
from .skins import (
    DOCUMENT_NAME as SKIN_DOCUMENT,
    install_skin_catalog,
    read_skin_tables,
)


SERVER_DOCUMENTS = (
    "itemTypes",
    "shipTypes",
    "movementAttributes",
    "skillTypes",
    "shipDogmaAttributes",
    "typeDogma",
    "elysianItems",
)
SUPPORTED_MODIFIER_FUNCTIONS = frozenset(
    {
        "ItemModifier",
        "LocationRequiredSkillModifier",
        "LocationGroupModifier",
        "LocationModifier",
        "OwnerRequiredSkillModifier",
    }
)
SUPPORTED_MODIFIER_DOMAINS = frozenset(
    {"itemID", "shipID", "otherID"}
)
SUPPORTED_CHAR_MODIFIER_FUNCTIONS = frozenset(
    {
        "LocationRequiredSkillModifier",
        "LocationGroupModifier",
        "LocationModifier",
        "OwnerRequiredSkillModifier",
    }
)
MAX_ACTIVE_DRONES_ATTRIBUTE_ID = 352
DRONE_CONTROL_DISTANCE_ATTRIBUTE_ID = 458
SHIP_CATEGORY_ID = 6
NON_SHIP_GRANT_QUANTITY = 30
SUPPORTED_CHAR_ITEM_MODIFIER_ATTRIBUTES = frozenset(
    {
        MAX_ACTIVE_DRONES_ATTRIBUTE_ID,
        DRONE_CONTROL_DISTANCE_ATTRIBUTE_ID,
    }
)


@dataclass(frozen=True, slots=True)
class ServerCompileResult:
    documents: dict[str, dict[str, Any]]
    market_plan: dict[str, Any]
    report: dict[str, Any]


def _server_data_root(repository_root: Path) -> Path:
    return server_data_root(Path(repository_root))


def _read_server_documents(
    repository_root: Path,
    extra_documents: Iterable[str] = (),
) -> dict[str, dict[str, Any]]:
    root = _server_data_root(repository_root)
    result: dict[str, dict[str, Any]] = {}
    # `fighterAbilities` arrives through `extra_documents` rather than
    # `SERVER_DOCUMENTS` because only a bundle carrying a fighter should write
    # it. A ships-only import that staged it would put an unchanged file in
    # every bundle, and take ownership of a document it has no reason to own.
    for name in (*SERVER_DOCUMENTS, *extra_documents):
        path = root / name / "data.json"
        if path.is_file():
            result[name] = json.loads(path.read_text("utf-8"))
        elif name == "elysianItems":
            result[name] = {
                "schemaVersion": 1,
                "build": 0,
                "projectId": "serenity-import",
                "packName": "Serenity Imports",
                "items": [],
            }
        else:
            raise FileNotFoundError(path)
    return result


def _english_text(value: Any) -> str | None:
    if isinstance(value, str):
        return value or None
    if isinstance(value, dict):
        english = value.get("en")
        if isinstance(english, str) and english:
            return english
        return next(
            (
                item
                for item in value.values()
                if isinstance(item, str) and item
            ),
            None,
        )
    return None


def _localized_text(
    row: dict[str, Any],
    messages: dict[int, str] | None,
    direct_field: str,
    *message_fields: str,
) -> str | None:
    direct = _english_text(row.get(direct_field))
    if direct:
        return direct
    for field in message_fields:
        message_id = row.get(field)
        if isinstance(message_id, int) and not isinstance(message_id, bool):
            value = (messages or {}).get(message_id)
            if value:
                return value
    return None


def _number(value: Any) -> int | float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        return value
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(result):
        return None
    return int(result) if result.is_integer() else result


def _build_type_record(
    type_id: int,
    type_row: dict[str, Any],
    group_row: dict[str, Any] | None,
    messages: dict[int, str] | None = None,
) -> dict[str, Any]:
    group = group_row or {}
    return {
        "typeID": type_id,
        "groupID": _number(type_row.get("groupID")),
        "categoryID": _number(group.get("categoryID")),
        "groupName": _localized_text(
            group, messages, "name", "groupNameID", "nameID"
        ),
        "name": _localized_text(
            type_row, messages, "name", "typeNameID", "nameID"
        ),
        "mass": _number(type_row.get("mass")),
        "volume": _number(type_row.get("volume")),
        "capacity": _number(type_row.get("capacity")),
        "portionSize": _number(type_row.get("portionSize")),
        "raceID": _number(type_row.get("raceID")),
        "basePrice": _number(type_row.get("basePrice")),
        "marketGroupID": _number(type_row.get("marketGroupID")),
        "iconID": _number(type_row.get("iconID")),
        "soundID": _number(type_row.get("soundID")),
        "graphicID": _number(type_row.get("graphicID")),
        "radius": _number(type_row.get("radius")),
        "published": bool(type_row.get("published")),
    }


def _build_skill_record(
    type_id: int,
    type_row: dict[str, Any],
    group_row: dict[str, Any] | None,
    messages: dict[int, str] | None = None,
) -> dict[str, Any]:
    group = group_row or {}
    return {
        "typeID": type_id,
        "groupID": _number(type_row.get("groupID")),
        "categoryID": _number(group.get("categoryID")) or 16,
        "groupName": _localized_text(
            group, messages, "name", "groupNameID", "nameID"
        ),
        "name": _localized_text(
            type_row, messages, "name", "typeNameID", "nameID"
        ),
        "published": bool(type_row.get("published")),
        "raceID": _number(type_row.get("raceID")),
        "basePrice": _number(type_row.get("basePrice")),
        "marketGroupID": _number(type_row.get("marketGroupID")),
        "iconID": _number(type_row.get("iconID")),
        "soundID": _number(type_row.get("soundID")),
        "graphicID": _number(type_row.get("graphicID")),
    }


def _dogma_attributes(
    dogma_row: dict[str, Any] | None,
) -> dict[str, int | float]:
    result: dict[str, int | float] = {}
    for entry in (dogma_row or {}).get("dogmaAttributes", []):
        attribute_id = _number(entry.get("attributeID"))
        value = _number(entry.get("value"))
        if isinstance(attribute_id, int) and value is not None:
            result[str(attribute_id)] = value
    return dict(sorted(result.items(), key=lambda item: int(item[0])))


def _dogma_effects(
    dogma_row: dict[str, Any] | None,
) -> list[int]:
    values: set[int] = set()
    for entry in (dogma_row or {}).get("dogmaEffects", []):
        raw = entry.get("effectID") if isinstance(entry, dict) else entry
        effect_id = _number(raw)
        if isinstance(effect_id, int) and effect_id > 0:
            values.add(effect_id)
    return sorted(values)


def _build_type_dogma_record(
    type_id: int,
    type_row: dict[str, Any],
    dogma_row: dict[str, Any] | None,
    messages: dict[int, str] | None = None,
) -> dict[str, Any]:
    attributes = _dogma_attributes(dogma_row)
    effects = _dogma_effects(dogma_row)
    return {
        "typeID": type_id,
        "typeName": _localized_text(
            type_row, messages, "name", "typeNameID", "nameID"
        ),
        "attributeCount": len(attributes),
        "effectCount": len(effects),
        "attributes": attributes,
        "effects": effects,
    }


def _build_ship_dogma_record(
    type_id: int,
    type_row: dict[str, Any],
    dogma_row: dict[str, Any] | None,
    messages: dict[int, str] | None = None,
) -> dict[str, Any]:
    attributes = _dogma_attributes(dogma_row)
    return {
        "typeID": type_id,
        "typeName": _localized_text(
            type_row, messages, "name", "typeNameID", "nameID"
        ),
        "attributeCount": len(attributes),
        "attributes": attributes,
    }


def _build_movement_record(
    type_id: int,
    type_row: dict[str, Any],
    dogma_row: dict[str, Any] | None,
    group_row: dict[str, Any] | None,
    messages: dict[int, str] | None = None,
) -> dict[str, Any]:
    attributes = {
        int(key): value
        for key, value in _dogma_attributes(dogma_row).items()
    }
    category_id = _number((group_row or {}).get("categoryID"))
    radius = (
        attributes.get(162)
        if attributes.get(162) is not None
        else _number(type_row.get("radius"))
    )
    if radius is None:
        radius = attributes.get(552)
    if radius is None and category_id == 6:
        radius = 50
    mass = _number(type_row.get("mass"))
    inertia = attributes.get(70)
    align_time = None
    max_acceleration_time = None
    if mass and inertia:
        align_time = round(
            -math.log(0.25) * ((float(mass) / 1_000_000) * inertia),
            6,
        )
        max_acceleration_time = round(
            -math.log(0.0001) * ((float(mass) / 1_000_000) * inertia),
            6,
        )
    return {
        "typeID": type_id,
        "typeName": _localized_text(
            type_row, messages, "name", "typeNameID", "nameID"
        ),
        "mass": mass,
        "maxVelocity": attributes.get(37),
        "inertia": inertia,
        "radius": radius,
        "signatureRadius": attributes.get(552),
        "warpSpeedMultiplier": attributes.get(600),
        "alignTime": align_time,
        "maxAccelerationTime": max_acceleration_time,
    }


def _build_attribute_definition(
    attribute_id: int,
    row: dict[str, Any],
) -> dict[str, Any]:
    display_name = _english_text(row.get("displayName"))
    return {
        "attributeID": attribute_id,
        "attributeName": display_name or row.get("name") or "",
        "description": _english_text(row.get("description"))
        or row.get("description")
        or "",
        "iconID": _number(row.get("iconID")),
        "defaultValue": _number(row.get("defaultValue")) or 0,
        "published": bool(row.get("published")),
        "displayName": display_name or "",
        "unitID": _number(row.get("unitID")),
        "stackable": bool(row.get("stackable")),
        "highIsGood": bool(row.get("highIsGood")),
        "categoryID": _number(row.get("attributeCategoryID")),
        "name": row.get("name") or "",
        "dataType": _number(row.get("dataType")),
        "displayWhenZero": bool(row.get("displayWhenZero")),
    }


def _build_effect_definition(
    effect_id: int,
    row: dict[str, Any],
) -> dict[str, Any]:
    # Native-export rows use the client FSD names. EveJS's server document
    # uses its own aliases. Reading only the destination names silently
    # turned every imported effect into an unnamed category-0 effect; active
    # modules such as Sacribis Bastion then resolved to NO_ACTIVATABLE_EFFECT.
    effect_name = row.get("effectName") or row.get("name") or ""
    effect_category = _number(row.get("effectCategory"))
    if effect_category is None:
        effect_category = _number(row.get("effectCategoryID"))
    return {
        "effectID": effect_id,
        "name": effect_name,
        "displayName": _english_text(row.get("displayName")) or "",
        "description": _english_text(row.get("description")) or "",
        "guid": row.get("guid") or "",
        "effectCategoryID": effect_category or 0,
        "iconID": _number(row.get("iconID")),
        "dischargeAttributeID": _number(
            row.get("dischargeAttributeID")
        ),
        "durationAttributeID": _number(row.get("durationAttributeID")),
        "distribution": _number(row.get("distribution")),
        "rangeAttributeID": _number(row.get("rangeAttributeID")),
        "falloffAttributeID": _number(row.get("falloffAttributeID")),
        "trackingSpeedAttributeID": _number(
            row.get("trackingSpeedAttributeID")
        ),
        "resistanceAttributeID": _number(
            row.get("resistanceAttributeID")
        ),
        "fittingUsageChanceAttributeID": _number(
            row.get("fittingUsageChanceAttributeID")
        ),
        "npcUsageChanceAttributeID": _number(
            row.get("npcUsageChanceAttributeID")
        ),
        "npcActivationChanceAttributeID": _number(
            row.get("npcActivationChanceAttributeID")
        ),
        "published": bool(row.get("published")),
        "isOffensive": bool(row.get("isOffensive")),
        "isAssistance": bool(row.get("isAssistance")),
        "isWarpSafe": bool(row.get("isWarpSafe")),
        "disallowAutoRepeat": bool(row.get("disallowAutoRepeat")),
        "electronicChance": bool(row.get("electronicChance")),
        "propulsionChance": bool(row.get("propulsionChance")),
        "rangeChance": bool(row.get("rangeChance")),
        "modifierInfo": (
            copy.deepcopy(row.get("modifierInfo"))
            if isinstance(row.get("modifierInfo"), list)
            else []
        ),
    }


def _replace_keyed_rows(
    document: dict[str, Any],
    field: str,
    additions: Iterable[dict[str, Any]],
) -> None:
    existing = list(document.get(field, []))
    by_id = {int(row["typeID"]): row for row in existing}
    for addition in additions:
        type_id = int(addition["typeID"])
        current = by_id.get(type_id)
        if current is not None and current != addition:
            raise ValueError(
                f"Server authority collision for typeID {type_id} in {field}"
            )
        by_id[type_id] = addition
    document[field] = [by_id[key] for key in sorted(by_id)]
    document["count"] = len(document[field])


def install_server_dogma_overlays(
    document: dict[str, Any],
    source_types: dict[Any, Any],
    source_dogma: dict[Any, Any],
    messages: dict[int, str],
    type_ids: Iterable[int],
) -> list[int]:
    """Replace declared EveJS typeDogma rows with source-built records."""

    installed: list[int] = []
    for type_id in sorted({int(value) for value in type_ids}):
        key = str(type_id)
        if key not in document["typesByTypeID"]:
            raise ValueError(
                f"Dogma overlay for typeID {key} has no target record to replace"
            )
        type_row = source_types.get(type_id)
        if not isinstance(type_row, dict):
            raise ValueError(f"Public Serenity type {type_id} is missing")
        document["typesByTypeID"][key] = _build_type_dogma_record(
            type_id,
            type_row,
            source_dogma.get(type_id),
            messages,
        )
        installed.append(type_id)
    return installed


def install_server_dogma_attribute_overlays(
    document: dict[str, Any],
    overlays: dict[int, dict[int, int]],
) -> list[int]:
    """Write re-homed fitting restrictions into existing EveJS dogma rows.

    The values are authored by the plan, not read back out of Serenity's row,
    because the slot Serenity used is not always one the target can name. What
    the plan guarantees is the slot: every destination here is an attribute the
    target defines and `validateShipTypeOrGroupRestriction` reads, and one the
    target's own row was not already using -- so nothing it owns is evicted.
    """

    installed: list[int] = []
    for type_id, values in sorted(overlays.items()):
        key = str(type_id)
        current = document["typesByTypeID"].get(key)
        if not isinstance(current, dict):
            raise ValueError(
                f"Dogma overlay for typeID {key} has no target record to replace"
            )
        attributes = copy.deepcopy(current.get("attributes", {}))
        for attribute_id, value in sorted(values.items()):
            attribute_key = str(attribute_id)
            if attribute_key in attributes:
                raise ValueError(
                    f"Fitting restriction for typeID {key} would evict the "
                    f"target's own attribute {attribute_key}"
                )
            attributes[attribute_key] = value
        current["attributes"] = dict(
            sorted(attributes.items(), key=lambda item: int(item[0]))
        )
        current["attributeCount"] = len(current["attributes"])
        installed.append(int(type_id))
    return installed


def _metadata(
    audit: ImportAudit,
    plan: DataMigrationPlan,
) -> dict[str, Any]:
    return {
        "tool": "Elysian Serenity Importer",
        "sourceBuild": audit.source.build,
        "targetBuild": audit.target.build,
        "shipTypeIDs": plan.ship_type_ids,
        "moduleTypeIDs": plan.module_type_ids,
        "dependentTypeIDs": plan.dependent_type_ids,
    }


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")


def _add_manifest_items(
    document: dict[str, Any],
    granted_rows: Iterable[dict[str, Any]],
    build: int,
) -> None:
    by_id = {
        int(row["typeID"]): row
        for row in document.get("items", [])
    }
    for ship in granted_rows:
        type_id = int(ship["typeID"])
        price = max(100.0, float(ship.get("basePrice") or 0))
        addition = {
            "itemId": f"serenity-{_slug(str(ship['name']))}-{type_id}",
            "typeID": type_id,
            "sourceTypeID": type_id,
            "presentationTypeID": type_id,
            "name": ship["name"],
            "published": bool(ship["published"]),
            "grantQuantity": (
                1
                if int(ship["categoryID"]) == SHIP_CATEGORY_ID
                else NON_SHIP_GRANT_QUANTITY
            ),
            "marketSeed": {
                "stationID": 60_003_760,
                "price": price,
                "quantity": 100,
            },
            "pack": "Serenity Ship Collection",
        }
        current = by_id.get(type_id)
        if current is not None and current != addition:
            raise ValueError(
                f"Elysian manifest collision for Serenity typeID {type_id}"
            )
        by_id[type_id] = addition
    document["schemaVersion"] = max(
        1, int(document.get("schemaVersion", 1))
    )
    document["build"] = build
    document["items"] = [by_id[key] for key in sorted(by_id)]
    document["installedPacks"] = sorted(
        set(document.get("installedPacks", []))
        | {"Serenity Ship Collection"}
    )


def is_market_seedable(row: dict[str, Any]) -> bool:
    """Can this granted type be seeded to market at all?

    Every type the import inserts gets a grant; only some of them get a market
    row. A structure has no market group, and neither do ten of Serenity's
    twenty-eight charges, so the two sets are not the same set. The rule lives
    here so `_build_market_plan` and `market_parity` cannot drift apart on it.
    """

    return bool(row.get("published")) and row.get("marketGroupID") is not None


def skill_parity(
    skill_type_ids: Iterable[int],
    skill_rows: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    """Every category-16 type in the closure got a `skillTypes` row.

    This stands where `len(skill_type_ids) == 4` used to. The literal said the
    import still carried exactly the four skills it carried the day it was
    written, which describes the scope rather than the installation, and it was
    blind to the failure that matters: a skill in the dependent closure that
    `_build_skill_record` dropped.
    """

    expected = sorted({int(value) for value in skill_type_ids})
    actual = sorted({int(row["typeID"]) for row in skill_rows})
    missing = sorted(set(expected) - set(actual))
    unexpected = sorted(set(actual) - set(expected))
    return {
        "skillTypeIDs": expected,
        "rowTypeIDs": actual,
        "missing": missing,
        "unexpected": unexpected,
        "passed": not missing and not unexpected,
    }


def market_parity(
    granted_rows: Iterable[dict[str, Any]],
    market_items: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    """The market plan is exactly the seedable subset of the grants.

    This stands where `len(market_plan) == len(plan.granted_type_ids)` used to.
    That equality held only because every ship has a market group; it was never
    the invariant, just a coincidence of the ships-only scope. What it was
    guarding -- a seedable grant that never reached the market plan, or a market
    row for a type nothing granted -- both still fail here.
    """

    granted = {int(row["typeID"]): row for row in granted_rows}
    seedable = {
        type_id for type_id, row in granted.items() if is_market_seedable(row)
    }
    seeded = {int(row["typeID"]) for row in market_items}
    missing = sorted(seedable - seeded)
    unexpected = sorted(seeded - seedable)
    return {
        "grantedTypeCount": len(granted),
        "seededTypeCount": len(seeded),
        "unseedableTypeIDs": sorted(set(granted) - seedable),
        "missing": missing,
        "unexpected": unexpected,
        "passed": not missing and not unexpected,
    }


def _build_market_plan(
    granted_rows: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    items = []
    for ship in granted_rows:
        if not is_market_seedable(ship):
            continue
        price = max(100.0, float(ship.get("basePrice") or 0))
        items.append(
            {
                "typeID": int(ship["typeID"]),
                "groupID": int(ship["groupID"]),
                "categoryID": int(ship["categoryID"]),
                "marketGroupID": int(ship["marketGroupID"]),
                "name": str(ship["name"]),
                "groupName": str(ship.get("groupName") or "Ships"),
                "basePrice": (
                    float(ship["basePrice"])
                    if ship.get("basePrice") is not None
                    else None
                ),
                "volume": (
                    float(ship["volume"])
                    if ship.get("volume") is not None
                    else None
                ),
                "portionSize": max(
                    1, int(ship.get("portionSize") or 1)
                ),
                "published": True,
                "stationID": 60_003_760,
                "price": price,
                "quantity": 100,
            }
        )
    return {
        "schemaVersion": 1,
        "pack": "Serenity Ship Collection",
        "items": sorted(items, key=lambda item: item["typeID"]),
    }


def modifier_report(
    effect_definitions: Iterable[dict[str, Any]],
    written_effect_ids: Iterable[int] = (),
) -> dict[str, Any]:
    """Which of an import's modifiers EveJS would actually apply.

    EveJS's dogma engine matches `func` and `domain` against fixed sets and
    silently skips anything else (`liveFittingState.js`,
    `appendDirectModifierEntries`). Character-domain modifiers need a more
    precise capability check: location/owner skill modifiers are handled by
    EveJS character dogma, while direct item modifiers are limited to the
    drone attributes EveJS already models plus the importer-installed active
    drone cap rule. This prevents an unrelated future `charID` item modifier
    from passing merely because its domain name is recognized.

    A modifier outside those capabilities is a bonus that does not happen,
    which is worth refusing -- but only for the effect definitions this
    import *writes*.

    The distinction matters from category 65 on. Serenity's Astrahus variants
    ride effects the target already has, unchanged: 6568, 7008, 7030, 7039 and
    the rest are stock EveJS records whose modifiers use the `structureID`
    domain. So does the target's own Astrahus. Measured on build 3396210 the
    target carries 177 `structureID` modifiers, 47 `targetID` and 10
    `EffectStopper`, across 115 effects that 1,543 of its own types use. The
    engine ignores all of them for stock content exactly as it would for
    imported content.

    Refusing there would hold the import to a standard the target itself does
    not meet, and no import can fix it -- the record is the target's, and this
    tool does not rewrite it. What the import owns is what it inserts or
    overlays, so that is what `runtimeCompatible` is about. The rest is
    reported, because the bonus really is dead, but it is dead either way.
    """

    written = {int(value) for value in written_effect_ids}
    pairs: dict[tuple[str, str], int] = {}
    unsupported: list[dict[str, Any]] = []
    modifier_count = 0
    for effect in effect_definitions:
        for modifier in effect.get("modifierInfo", []):
            modifier_count += 1
            function = str(modifier.get("func") or "")
            domain = str(modifier.get("domain") or "")
            pairs[(function, domain)] = pairs.get(
                (function, domain), 0
            ) + 1
            supported = (
                function in SUPPORTED_MODIFIER_FUNCTIONS
                and domain in SUPPORTED_MODIFIER_DOMAINS
            ) or (
                domain == "charID"
                and (
                    function in SUPPORTED_CHAR_MODIFIER_FUNCTIONS
                    or (
                        function == "ItemModifier"
                        and _number(
                            modifier.get("modifiedAttributeID")
                        ) in SUPPORTED_CHAR_ITEM_MODIFIER_ATTRIBUTES
                    )
                )
            )
            if not supported:
                unsupported.append(
                    {
                        "effectID": effect["effectID"],
                        "function": function,
                        "domain": domain,
                        "written": int(effect["effectID"]) in written,
                    }
                )
    unsupported_written = [
        entry for entry in unsupported if entry["written"]
    ]
    return {
        "modifierCount": modifier_count,
        "pairs": [
            {
                "function": function,
                "domain": domain,
                "count": count,
            }
            for (function, domain), count in sorted(pairs.items())
        ],
        "unsupported": unsupported,
        "unsupportedWritten": unsupported_written,
        "unsupportedPreexisting": [
            entry for entry in unsupported if not entry["written"]
        ],
        "runtimeCompatible": not unsupported_written,
    }


def _hash_json(value: Any) -> str:
    payload = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _preservation_report(
    baseline: dict[str, dict[str, Any]],
    compiled: dict[str, dict[str, Any]],
    imported_type_ids: set[int],
    added_attribute_ids: set[int],
    added_effect_ids: set[int],
    overlay_type_ids: set[int] | None = None,
    overlay_effect_ids: set[int] | None = None,
) -> dict[str, Any]:
    # This proves the import touched nothing it did not declare. Dogma overlays
    # are declared changes to rows the target already had, so they are excluded
    # from the typeDogma record check -- and ONLY from that one. An overlay
    # type's itemTypes, shipTypes and market rows must still be untouched, so
    # leaving `imported_type_ids` alone is what keeps that guarantee real.
    overlay_type_ids = overlay_type_ids or set()
    overlay_effect_ids = overlay_effect_ids or set()
    checks: list[dict[str, Any]] = []

    def compare_array(
        document_name: str,
        field: str,
        imported_ids: set[int],
    ) -> None:
        original = {
            int(row["typeID"]): row
            for row in baseline[document_name].get(field, [])
        }
        current = {
            int(row["typeID"]): row
            for row in compiled[document_name].get(field, [])
        }
        preserved = {
            key: value
            for key, value in original.items()
            if key not in imported_ids
        }
        compiled_preserved = {
            key: current.get(key) for key in preserved
        }
        checks.append(
            {
                "document": document_name,
                "field": field,
                "recordCount": len(preserved),
                "passed": preserved == compiled_preserved,
                "originalDigest": _hash_json(preserved),
                "compiledDigest": _hash_json(compiled_preserved),
            }
        )

    def compare_map(
        document_name: str,
        field: str,
        imported_ids: set[int],
    ) -> None:
        original_map = baseline[document_name].get(field, {})
        current_map = compiled[document_name].get(field, {})
        preserved = {
            key: value
            for key, value in original_map.items()
            if int(key) not in imported_ids
        }
        compiled_preserved = {
            key: current_map.get(key) for key in preserved
        }
        checks.append(
            {
                "document": document_name,
                "field": field,
                "recordCount": len(preserved),
                "passed": preserved == compiled_preserved,
                "originalDigest": _hash_json(preserved),
                "compiledDigest": _hash_json(compiled_preserved),
            }
        )

    compare_array("itemTypes", "types", imported_type_ids)
    compare_array("shipTypes", "ships", imported_type_ids)
    compare_array(
        "movementAttributes", "attributes", imported_type_ids
    )
    compare_array("skillTypes", "skills", imported_type_ids)
    compare_map(
        "shipDogmaAttributes",
        "attributeTypesByID",
        added_attribute_ids,
    )
    compare_map(
        "shipDogmaAttributes",
        "shipAttributesByTypeID",
        imported_type_ids,
    )
    compare_map(
        "typeDogma", "attributeTypesByID", added_attribute_ids
    )
    compare_map(
        "typeDogma", "effectTypesByID", added_effect_ids | overlay_effect_ids
    )
    compare_map(
        "typeDogma", "typesByTypeID", imported_type_ids | overlay_type_ids
    )
    compare_array("elysianItems", "items", imported_type_ids)
    # Only when the bundle carries a fighter, because only then is the
    # document read, compiled and staged at all.
    if FIGHTER_DOCUMENT in baseline and FIGHTER_DOCUMENT in compiled:
        compare_map(
            FIGHTER_DOCUMENT, "fighterTypesByID", imported_type_ids
        )
    return {
        "checks": checks,
        "passed": all(check["passed"] for check in checks),
    }


def compile_server_documents(
    plan: DataMigrationPlan,
    audit: ImportAudit,
    repository_root: Path,
) -> ServerCompileResult:
    if (audit.target.app_name.casefold() == "frontier"
            or "frontier" in audit.target.branch.casefold()):
        raise ValueError(
            "Serenity's EveJS server authority adapter targets EVE Online. "
            "A Frontier server adapter is required to compile server documents; "
            "client discovery, audit, FSD and SOF inspection remain available."
        )
    source = ExportTables(Path(audit.source.public_export_root))
    types = source.load("types")
    groups = source.load("groups")
    dogma = source.load("typedogma")
    attributes = source.load("dogmaattributes")
    effects = source.load("dogmaeffects")
    messages = localization_texts(
        ResourceIndex.load(Path(audit.source.client_root))
    )
    metadata = _metadata(audit, plan)

    def _category_id(type_id: int) -> int | None:
        group_row = groups.get(_number(types[type_id].get("groupID")))
        return _number((group_row or {}).get("categoryID"))

    # Shared with the auxiliary compiler, which owns this fighter's other
    # half -- the client's `fighterabilitiesbytype.static` row.
    fighter_type_ids = imported_fighter_type_ids(
        plan.all_type_ids, types, groups
    )
    fighter_slots = read_fighter_slots(
        Path(audit.source.client_root),
        Path(audit.target.client_root),
        fighter_type_ids,
    )
    # Same rule as `fighterAbilities`, for the same reason: only a bundle that
    # carries a skin should own the cosmetics catalogue. A ships-only import
    # that staged it would put an unchanged 15 MB document in every bundle.
    skins = audit.skins_in_scope
    skin_tables = (
        read_skin_tables(ResourceIndex.load(Path(audit.source.client_root)))
        if skins
        else None
    )
    extra_documents = [
        *((FIGHTER_DOCUMENT,) if fighter_slots else ()),
        *((SKIN_DOCUMENT,) if skins else ()),
    ]
    baseline_documents = _read_server_documents(
        repository_root,
        extra_documents,
    )
    documents = copy.deepcopy(baseline_documents)
    if fighter_slots:
        install_fighter_slots(documents[FIGHTER_DOCUMENT], fighter_slots)
    skin_counts: dict[str, int] = {}
    if skins and skin_tables is not None:
        skin_counts = install_skin_catalog(
            documents[SKIN_DOCUMENT],
            skins,
            skin_tables,
            types,
            groups,
            messages,
        )

    type_rows: list[dict[str, Any]] = []
    for type_id in plan.all_type_ids:
        type_row = types.get(type_id)
        if not isinstance(type_row, dict):
            raise ValueError(
                f"Public Serenity type {type_id} is missing"
            )
        group_id = _number(type_row.get("groupID"))
        group_row = (
            groups.get(group_id)
            if isinstance(group_id, int)
            else None
        )
        type_rows.append(
            _build_type_record(
                type_id,
                type_row,
                group_row if isinstance(group_row, dict) else None,
                messages,
            )
        )
    type_rows_by_id = {
        int(row["typeID"]): row for row in type_rows
    }
    ship_rows = [
        type_rows_by_id[type_id] for type_id in plan.ship_type_ids
    ]
    # Modules get an itemTypes row, dogma, a market row and a grant, and
    # nothing else: no shipTypes entry, no movement attributes, no ship dogma.
    # Those three documents stay keyed strictly on `plan.ship_type_ids`.
    module_rows = [
        type_rows_by_id[type_id] for type_id in plan.module_type_ids
    ]
    # Every modelled type plus the companion modules, not hulls plus modules.
    # This was `[*ship_rows, *module_rows]` while the plan seeded from category
    # 6 alone, where the two were the same list. A drone left out of it gets an
    # `itemTypes` row and dogma and then cannot be granted or bought, which is
    # what `non_hull_parity` reports as a failed `grantManifest`.
    granted_rows = [
        type_rows_by_id[type_id] for type_id in plan.granted_type_ids
    ]
    skill_type_ids = [
        type_id
        for type_id in plan.dependent_type_ids
        if _category_id(type_id) == 16
    ]

    # A SKIN licence needs an `itemTypes` row and nothing else. It is the
    # thinnest thing this import installs: no dogma (a licence has none), no
    # `shipTypes` entry, no movement attributes, and no market row -- every
    # one of the 38 has a null `marketGroupID`, because a licence reaches a
    # player through redemption rather than the market. It is deliberately
    # kept out of `type_rows_by_id`, so nothing downstream can mistake it for
    # a hull or a module and try to grant it as one.
    #
    # Without this row `Handle_ActivateSkinLicense` has an entitlement path
    # and no item to consume, which is the half of the gap the catalogue
    # cannot close on its own.
    licence_rows = [
        _build_type_record(
            licence_type_id,
            types[licence_type_id],
            groups.get(_number(types[licence_type_id].get("groupID"))),
            messages,
        )
        for licence_type_id in sorted(
            {
                licence
                for skin in skins
                for licence in skin.license_type_ids
                if licence in types
            }
        )
    ]
    _replace_keyed_rows(
        documents["itemTypes"], "types", [*type_rows, *licence_rows]
    )
    _replace_keyed_rows(documents["shipTypes"], "ships", ship_rows)
    _replace_keyed_rows(
        documents["movementAttributes"],
        "attributes",
        [
            _build_movement_record(
                type_id,
                types[type_id],
                dogma.get(type_id),
                groups.get(
                    _number(types[type_id].get("groupID"))
                ),
                messages,
            )
            for type_id in plan.ship_type_ids
        ],
    )
    skill_rows = [
        _build_skill_record(
            type_id,
            types[type_id],
            groups.get(
                _number(types[type_id].get("groupID"))
            ),
            messages,
        )
        for type_id in skill_type_ids
    ]
    _replace_keyed_rows(documents["skillTypes"], "skills", skill_rows)

    attribute_definitions = [
        _build_attribute_definition(
            int(attribute_id), attributes[int(attribute_id)]
        )
        for attribute_id in plan.records.get(
            "dogmaattributes", []
        )
    ]
    effect_definitions = [
        _build_effect_definition(
            int(effect_id), effects[int(effect_id)]
        )
        for effect_id in plan.records.get("dogmaeffects", [])
    ]
    type_dogma_rows = {
        str(type_id): _build_type_dogma_record(
            type_id, types[type_id], dogma.get(type_id), messages
        )
        for type_id in plan.all_type_ids
    }
    type_dogma = documents["typeDogma"]
    for definition in attribute_definitions:
        key = str(definition["attributeID"])
        current = type_dogma["attributeTypesByID"].get(key)
        if current is not None and current != definition:
            raise ValueError(
                f"Server dogma attribute collision for {key}"
            )
        type_dogma["attributeTypesByID"][key] = definition
    for definition in effect_definitions:
        key = str(definition["effectID"])
        current = type_dogma["effectTypesByID"].get(key)
        if current is not None and current != definition:
            raise ValueError(
                f"Server dogma effect collision for {key}"
            )
        type_dogma["effectTypesByID"][key] = definition
    # Effect IDs both builds have, whose Serenity record gained a modifier
    # naming an attribute only this import brings in. Replacing the definition
    # is the whole point, so the collision guard above does not apply.
    effect_overlay_definitions = [
        _build_effect_definition(int(effect_id), effects[int(effect_id)])
        for effect_id in plan.effect_overlays
    ]
    for definition in effect_overlay_definitions:
        key = str(definition["effectID"])
        if key not in type_dogma["effectTypesByID"]:
            raise ValueError(
                f"Effect overlay for {key} has no target definition to replace"
            )
        type_dogma["effectTypesByID"][key] = definition
    for key, row in type_dogma_rows.items():
        current = type_dogma["typesByTypeID"].get(key)
        if current is not None and current != row:
            raise ValueError(
                f"Server type dogma collision for typeID {key}"
            )
        type_dogma["typesByTypeID"][key] = row
    # These are declared changes to types the target already owns. Full rows
    # carry client dogma overlays or repair an incomplete EveJS projection when
    # both clients agree. Attribute overlays add only fitting restrictions
    # when the client records differ; the client compiler grows the same
    # records by the same attributes. The rollback baseline archives the whole
    # server document, so removal restores every original row byte-for-byte.
    overlay_type_ids = sorted(
        set(plan.dogma_overlays) | set(plan.server_dogma_overlays)
    )
    install_server_dogma_overlays(
        type_dogma,
        types,
        dogma,
        messages,
        overlay_type_ids,
    )
    overlay_rows = {
        str(type_id): type_dogma["typesByTypeID"][str(type_id)]
        for type_id in overlay_type_ids
    }
    install_server_dogma_attribute_overlays(
        type_dogma,
        plan.dogma_attribute_overlays,
    )
    type_dogma["counts"] = {
        "types": len(type_dogma["typesByTypeID"]),
        "attributeTypes": len(type_dogma["attributeTypesByID"]),
        "effectTypes": len(type_dogma["effectTypesByID"]),
        "totalAttributes": sum(
            len(row.get("attributes", {}))
            for row in type_dogma["typesByTypeID"].values()
        ),
        "totalEffects": sum(
            len(row.get("effects", []))
            for row in type_dogma["typesByTypeID"].values()
        ),
    }

    ship_dogma = documents["shipDogmaAttributes"]
    for definition in attribute_definitions:
        key = str(definition["attributeID"])
        current = ship_dogma["attributeTypesByID"].get(key)
        if current is not None and current != definition:
            raise ValueError(
                f"Ship dogma attribute collision for {key}"
            )
        ship_dogma["attributeTypesByID"][key] = copy.deepcopy(
            definition
        )
    for type_id in plan.ship_type_ids:
        key = str(type_id)
        row = _build_ship_dogma_record(
            type_id, types[type_id], dogma.get(type_id), messages
        )
        current = ship_dogma["shipAttributesByTypeID"].get(key)
        if current is not None and current != row:
            raise ValueError(
                f"Ship dogma collision for typeID {type_id}"
            )
        ship_dogma["shipAttributesByTypeID"][key] = row
    ship_dogma["counts"] = {
        "shipTypes": len(ship_dogma["shipAttributesByTypeID"]),
        "attributeTypes": len(ship_dogma["attributeTypesByID"]),
        "totalAttributes": sum(
            len(row.get("attributes", {}))
            for row in ship_dogma[
                "shipAttributesByTypeID"
            ].values()
        ),
    }

    _add_manifest_items(
        documents["elysianItems"],
        granted_rows,
        audit.target.build,
    )
    for name, document in documents.items():
        if name != "elysianItems":
            document["serenityImport"] = copy.deepcopy(metadata)

    active_effect_ids = sorted(
        {
            effect_id
            for row in (*type_dogma_rows.values(), *overlay_rows.values())
            for effect_id in row["effects"]
        }
    )
    active_effect_definitions = [
        type_dogma["effectTypesByID"][str(effect_id)]
        for effect_id in active_effect_ids
        if str(effect_id) in type_dogma["effectTypesByID"]
    ]
    missing_effect_definitions = sorted(
        set(active_effect_ids)
        - {
            int(effect["effectID"])
            for effect in active_effect_definitions
        }
    )
    written_effect_ids = {
        int(value) for value in plan.records.get("dogmaeffects", [])
    } | {int(value) for value in plan.effect_overlays}
    modifier_compatibility = modifier_report(
        active_effect_definitions, written_effect_ids
    )
    modifier_compatibility["activeEffectCount"] = len(active_effect_ids)
    modifier_compatibility["missingEffectDefinitions"] = (
        missing_effect_definitions
    )
    modifier_compatibility["runtimeCompatible"] = bool(
        modifier_compatibility["runtimeCompatible"]
        and not missing_effect_definitions
    )
    if not modifier_compatibility["runtimeCompatible"]:
        raise ValueError(
            "Serenity dogma contains unsupported runtime modifiers: "
            + json.dumps(modifier_compatibility["unsupportedWritten"])
        )
    market_plan = _build_market_plan(granted_rows)
    ship_parity: list[dict[str, Any]] = []
    for type_id in plan.ship_type_ids:
        source_dogma = _build_type_dogma_record(
            type_id, types[type_id], dogma.get(type_id), messages
        )
        compiled_dogma = type_dogma["typesByTypeID"][str(type_id)]
        compiled_ship_dogma = ship_dogma[
            "shipAttributesByTypeID"
        ][str(type_id)]
        checks = {
            "itemType": type_rows_by_id[type_id]
            == next(
                row
                for row in documents["itemTypes"]["types"]
                if int(row["typeID"]) == type_id
            ),
            "shipType": type_rows_by_id[type_id]
            == next(
                row
                for row in documents["shipTypes"]["ships"]
                if int(row["typeID"]) == type_id
            ),
            "attributes": (
                source_dogma["attributes"]
                == compiled_dogma["attributes"]
                == compiled_ship_dogma["attributes"]
            ),
            "effects": source_dogma["effects"]
            == compiled_dogma["effects"],
            "movement": any(
                int(row["typeID"]) == type_id
                for row in documents["movementAttributes"][
                    "attributes"
                ]
            ),
            "market": any(
                int(row["typeID"]) == type_id
                for row in market_plan["items"]
            ),
            "grantManifest": any(
                int(row["typeID"]) == type_id
                for row in documents["elysianItems"]["items"]
            ),
        }
        ship_parity.append(
            {
                "typeID": type_id,
                "name": type_rows_by_id[type_id]["name"],
                "attributeCount": len(source_dogma["attributes"]),
                "effectCount": len(source_dogma["effects"]),
                "checks": checks,
                "passed": all(checks.values()),
            }
        )

    # Everything granted that is not a hull: the companion modules, and the
    # drones, fighters, structures and MTUs. They are checked together because
    # what makes them the same is what they must NOT have -- EveJS reads
    # `shipTypes` and `movementAttributes` for category 6 alone, so a row there
    # for any of these would be a row nothing reads, in a document a database
    # rebuild regenerates.
    non_hull_parity: list[dict[str, Any]] = []
    hull_ids = set(plan.ship_type_ids)
    for type_id in sorted(set(plan.granted_type_ids) - hull_ids):
        source_dogma = _build_type_dogma_record(
            type_id, types[type_id], dogma.get(type_id), messages
        )
        compiled_dogma = type_dogma["typesByTypeID"][str(type_id)]
        row = type_rows_by_id[type_id]
        checks = {
            "itemType": row
            == next(
                candidate
                for candidate in documents["itemTypes"]["types"]
                if int(candidate["typeID"]) == type_id
            ),
            "attributes": source_dogma["attributes"]
            == compiled_dogma["attributes"],
            "effects": source_dogma["effects"] == compiled_dogma["effects"],
            "notAShipType": not any(
                int(candidate["typeID"]) == type_id
                for candidate in documents["shipTypes"]["ships"]
            ),
            "notAMovementRow": not any(
                int(candidate["typeID"]) == type_id
                for candidate in documents["movementAttributes"]["attributes"]
            ),
            # Seeded only if it can be. A structure has no market group.
            "market": (
                any(
                    int(candidate["typeID"]) == type_id
                    for candidate in market_plan["items"]
                )
                is is_market_seedable(row)
            ),
            "grantManifest": any(
                int(candidate["typeID"]) == type_id
                for candidate in documents["elysianItems"]["items"]
            ),
        }
        non_hull_parity.append(
            {
                "typeID": type_id,
                "categoryID": row.get("categoryID"),
                "name": row["name"],
                "attributeCount": len(source_dogma["attributes"]),
                "effectCount": len(source_dogma["effects"]),
                "checks": checks,
                "passed": all(checks.values()),
            }
        )

    preservation = _preservation_report(
        baseline_documents,
        documents,
        set(plan.all_type_ids),
        {
            int(value)
            for value in plan.records.get("dogmaattributes", [])
        },
        {
            int(value)
            for value in plan.records.get("dogmaeffects", [])
        },
        set(plan.dogma_overlays)
        | set(plan.server_dogma_overlays)
        | set(plan.dogma_attribute_overlays),
        set(plan.effect_overlays),
    )
    skill_report = skill_parity(skill_type_ids, skill_rows)
    market_report = market_parity(granted_rows, market_plan["items"])
    fighter_report = fighter_ability_parity(
        documents.get(FIGHTER_DOCUMENT, {}), fighter_slots
    )
    report = {
        "format": "elysian-serenity-server-compile-report",
        "version": 1,
        "sourceBuild": audit.source.build,
        "targetBuild": audit.target.build,
        "shipTypeIDs": plan.ship_type_ids,
        "moduleTypeIDs": plan.module_type_ids,
        "dependentTypeIDs": plan.dependent_type_ids,
        "skillTypeIDs": skill_type_ids,
        "dogmaOverlayTypeIDs": plan.dogma_overlays,
        "serverDogmaOverlayTypeIDs": plan.server_dogma_overlays,
        "dogmaAttributeOverlayTypeIDs": sorted(plan.dogma_attribute_overlays),
        "dogmaAttributeOverlays": {
            str(type_id): {
                str(attribute_id): value
                for attribute_id, value in sorted(values.items())
            }
            for type_id, values in sorted(plan.dogma_attribute_overlays.items())
        },
        "authoredFitRestrictions": plan.authored_fit_restrictions,
        "unreachableFitRestrictions": plan.unreachable_fit_restrictions,
        "skinIDs": [skin.skin_id for skin in skins],
        "skinMaterialSetIDs": sorted(
            {
                skin.material_set_id
                for skin in skins
                if skin.material_set_is_new and skin.material_set_id
            }
        ),
        "effectOverlayIDs": plan.effect_overlays,
        "overlayBlockedTypeIDs": plan.overlay_blocked_type_ids,
        "counts": {
            "ships": len(ship_rows),
            "modules": len(module_rows),
            "dependentTypes": len(plan.dependent_type_ids),
            "dogmaAttributesAdded": len(attribute_definitions),
            "dogmaEffectsAdded": len(effect_definitions),
            "dogmaOverlays": len(plan.dogma_overlays),
            "serverDogmaOverlays": len(plan.server_dogma_overlays),
            "dogmaAttributeOverlays": len(plan.dogma_attribute_overlays),
            "authoredFitRestrictions": len(plan.authored_fit_restrictions),
            "effectOverlays": len(effect_overlay_definitions),
            "marketSeeds": len(market_plan["items"]),
            "fighters": len(fighter_slots),
            "skins": len(skins),
            # Counted apart because they are not the same claim. A ship
            # livery is content a player can wear; a structure one installs
            # identically and nothing in EveJS 0.12.7.1 is known to apply it,
            # so folding the two together would report 150 working skins where
            # 118 is the honest number.
            "shipSkins": sum(not skin.is_structure_skin for skin in skins),
            "structureSkins": sum(skin.is_structure_skin for skin in skins),
            "skinLicenceTypes": len(licence_rows),
        },
        "skinCatalog": skin_counts,
        "modifierCompatibility": modifier_compatibility,
        "preservation": preservation,
        "shipParity": ship_parity,
        "nonHullParity": non_hull_parity,
        "skillParity": skill_report,
        "marketParity": market_report,
        "fighterAbilityParity": fighter_report,
        "documentSemanticHashes": {
            name: _hash_json(document)
            for name, document in sorted(documents.items())
        },
        "existingElysianTypeIDsPreserved": sorted(
            int(row["typeID"])
            for row in documents["elysianItems"]["items"]
            if int(row["typeID"]) not in set(plan.granted_type_ids)
        ),
    }
    report["passed"] = (
        all(row["passed"] for row in ship_parity)
        and all(row["passed"] for row in non_hull_parity)
        and modifier_compatibility["runtimeCompatible"]
        and preservation["passed"]
        and skill_report["passed"]
        and market_report["passed"]
        and fighter_report["passed"]
    )
    if not report["passed"]:
        # Name the half that failed, and for the per-type halves the types and
        # the checks. A bare "verification failed" made a dropped skill row and
        # an unseedable structure look identical; "non-hull parity" alone still
        # left 51 types to search by hand.
        reasons = [
            name
            for name, ok in (
                ("ship parity", all(row["passed"] for row in ship_parity)),
                ("non-hull parity", all(row["passed"] for row in non_hull_parity)),
                ("modifier compatibility", modifier_compatibility["runtimeCompatible"]),
                ("preservation", preservation["passed"]),
                ("skill parity", skill_report["passed"]),
                ("market parity", market_report["passed"]),
                ("fighter ability parity", fighter_report["passed"]),
            )
            if not ok
        ]
        raise ValueError(
            "Serenity server parity verification failed: "
            + ", ".join(reasons)
            + "; "
            + json.dumps(
                [
                    {
                        "typeID": row["typeID"],
                        "name": row["name"],
                        "failed": sorted(
                            key
                            for key, ok in row["checks"].items()
                            if not ok
                        ),
                    }
                    for row in (*ship_parity, *non_hull_parity)
                    if not row["passed"]
                ]
            )
        )
    return ServerCompileResult(documents, market_plan, report)


def write_server_compile(
    result: ServerCompileResult,
    destination: Path,
) -> dict[str, Any]:
    destination = Path(destination)
    resources = destination / "resources"
    resources.mkdir(parents=True, exist_ok=True)
    output_files: dict[str, str] = {}
    output_hashes: dict[str, str] = {}
    for name, document in sorted(result.documents.items()):
        relative = Path("resources") / name / "data.json"
        path = destination / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = (
            json.dumps(document, indent=2, ensure_ascii=False)
            + "\n"
        ).encode("utf-8")
        path.write_bytes(payload)
        output_files[name] = relative.as_posix()
        output_hashes[name] = hashlib.sha256(payload).hexdigest()
    market_path = destination / "market-plan.json"
    market_payload = (
        json.dumps(
            result.market_plan,
            indent=2,
            ensure_ascii=False,
        )
        + "\n"
    ).encode("utf-8")
    market_path.write_bytes(market_payload)
    report = copy.deepcopy(result.report)
    report["outputFiles"] = output_files
    report["outputHashes"] = output_hashes
    report["marketPlan"] = "market-plan.json"
    report["marketPlanHash"] = hashlib.sha256(
        market_payload
    ).hexdigest()
    report_path = destination / "compiled-server-report.json"
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        "utf-8",
    )
    return report
