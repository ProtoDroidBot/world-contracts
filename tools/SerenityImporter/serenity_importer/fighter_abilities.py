"""What a fighter needs that no other imported type does, in two stores.

Everything else in this import reaches EveJS through `itemTypes` and
`typeDogma`. A fighter needs a third: `fighterAbilities`. Its class and slot
count are attribute-driven and already flow with typeDogma, but
`buildAbilitySlotMeta` (`services/fighter/fighterAbilities.js:186`) returns
null without an authority record, so a fighter with no
`fighterTypesByID[typeID].abilitySlots` entry launches with no abilities at
all -- no refusal, no warning, just an inert squadron.

That document is the server's half, and it is not the half the player sees.
EveJS transmits only two dicts keyed by slot ID -- remaining charges and
cooldown end times (`fighterRuntime.js::buildFighterAbilitySlotStatesPayload`)
-- and never tells the client *which* abilities a squadron has. The buttons
come from the client's own `fighterabilitiesbytype.static`, keyed by typeID.
A fighter with the server record and no client row launches, obeys movement
commands and shows an empty ability bar; the reverse is a button the server
refuses. So both halves are compiled, by two different compilers -- the server
document here and in `server.py`, the client cache in `auxiliary.py` -- and
`acceptance_gate_failures` cross-checks that they agree on which types are
fighters.

The authority for both is two client caches, `fighterabilities.static` and
`fighterabilitiesbytype.static`. Neither is an `.fsdbinary`, so neither is in
the JSONL export; both are SQLite `cache(key, value)` tables read through
`elysian_fsd.native_export.read_static_cache`, the same reader the Info Bubble
export uses.

Ability *definitions* are deliberately not imported. All 36 come from a CCP
client code snapshot rather than from build data, and on build 3416949 every
one Serenity's three fighters name is already in the target and byte-identical
to Serenity's. An ability the target lacks, or one the two builds disagree
about, is refused -- importing definitions is a wider path with its own
localization and icon questions, and nothing in scope needs it. That refusal
is what lets the client cache carry rows alone: an imported row names ability
IDs the target already defines, with the target's own names, icons and
tooltips behind them.
"""
from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from elysian_fsd.native_export import read_static_cache
from elysian_fsd.resource_index import ResourceIndex

from .audit import shared_record_blocker


FIGHTER_CATEGORY_ID = 87
DOCUMENT_NAME = "fighterAbilities"
BY_TYPE_LOGICAL_PATH = "res:/staticdata/fighterabilitiesbytype.static"
ABILITY_LOGICAL_PATH = "res:/staticdata/fighterabilities.static"
SLOT_FIELD = re.compile(r"^abilitySlot(\d+)$")


class FighterAbilityError(RuntimeError):
    """A fighter this import carries cannot be given its abilities."""


def _scalar(value: Any) -> Any:
    """A cache scalar as EveJS's generator writes it into the document.

    The client stores whole numbers as floats -- a 60-second cooldown reads
    back as `60.0`, a rearm time as `4.0` -- and the document a database
    rebuild produces has them as integers. Collapsing them here is what keeps
    an imported row indistinguishable from a regenerated one.

    Deliberately not `server._number`, which leaves a float alone and only
    converts strings. Both are right for their own document.
    """

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    if not math.isfinite(float(value)):
        return value
    return int(value) if float(value).is_integer() else value


def _int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return int(result) if math.isfinite(result) else None


def imported_fighter_type_ids(
    type_ids: Iterable[int],
    types: Mapping[Any, Any],
    groups: Mapping[Any, Any],
) -> list[int]:
    """Which of a plan's types are fighters, decided once.

    Two compilers ask this -- the server document and the client cache -- and
    a fighter is only whole when both answer the same. One function rather
    than one derivation each is what makes that structural instead of a
    coincidence the acceptance gate has to catch.
    """

    resolved: list[int] = []
    for type_id in sorted({int(value) for value in type_ids}):
        type_row = types.get(type_id) or {}
        group_row = groups.get(_int(type_row.get("groupID"))) or {}
        if _int(group_row.get("categoryID")) == FIGHTER_CATEGORY_ID:
            resolved.append(type_id)
    return resolved


def ability_slots(row: dict[str, Any]) -> list[dict[str, Any]]:
    """One cache row, as the document's `abilitySlots` array.

    The cache stores a sparse `abilitySlot0..N` mapping and omits a field it
    has no value for; the document stores a slot-ordered array with every
    field present and null where the cache was silent. `charges` keeps its
    nested shape.
    """

    slots: list[dict[str, Any]] = []
    for field_name, slot in sorted((row or {}).items()):
        match = SLOT_FIELD.match(str(field_name))
        if not match or not isinstance(slot, dict):
            continue
        charges = slot.get("charges")
        slots.append(
            {
                "slotID": int(match.group(1)),
                "abilityID": _scalar(slot.get("abilityID")),
                "cooldownSeconds": _scalar(slot.get("cooldownSeconds")),
                "charges": (
                    {
                        "chargeCount": _scalar(charges.get("chargeCount")),
                        "rearmTimeSeconds": _scalar(
                            charges.get("rearmTimeSeconds")
                        ),
                    }
                    if isinstance(charges, dict)
                    else None
                ),
            }
        )
    return sorted(slots, key=lambda value: value["slotID"])


def ability_blockers(
    slots_by_type: dict[int, list[dict[str, Any]]],
    source_abilities: dict[str, Any],
    target_abilities: dict[str, Any],
) -> list[str]:
    """Refuse an ability the target does not already define, or defines
    differently.

    Same species as the graphic check, and refused the same way: an ability ID
    both builds carry but disagree about would mis-fire silently, because the
    fighter names the ID and the target's own record decides what it does.
    """

    blockers: list[str] = []
    for type_id, slots in sorted(slots_by_type.items()):
        for slot in slots:
            key = str(slot["abilityID"])
            target_record = target_abilities.get(key)
            if target_record is None:
                blockers.append(
                    f"fighter {type_id} slot {slot['slotID']} names ability "
                    f"{key}, which the target does not define; this import "
                    "does not carry ability definitions"
                )
                continue
            blocker = shared_record_blocker(
                "fighter ability",
                int(slot["abilityID"]),
                source_abilities.get(key, {}),
                target_record,
            )
            if blocker:
                blockers.append(f"fighter {type_id}: {blocker}")
    return blockers


def read_fighter_slots(
    source_client_root: Path,
    target_client_root: Path,
    fighter_type_ids: list[int],
) -> dict[int, list[dict[str, Any]]]:
    """Ability slots for each imported fighter, refusing anything unsound."""

    if not fighter_type_ids:
        return {}
    source_index = ResourceIndex.load(Path(source_client_root))
    target_index = ResourceIndex.load(Path(target_client_root))
    by_type = read_static_cache(source_index, BY_TYPE_LOGICAL_PATH)
    source_abilities = read_static_cache(source_index, ABILITY_LOGICAL_PATH)
    target_abilities = read_static_cache(target_index, ABILITY_LOGICAL_PATH)

    slots_by_type: dict[int, list[dict[str, Any]]] = {}
    missing: list[int] = []
    for type_id in sorted(fighter_type_ids):
        row = by_type.get(str(type_id))
        slots = ability_slots(row) if isinstance(row, dict) else []
        if not slots:
            missing.append(type_id)
            continue
        slots_by_type[type_id] = slots
    if missing:
        raise FighterAbilityError(
            "Serenity carries no ability slots for fighter type "
            + ", ".join(str(value) for value in missing)
            + f" in {BY_TYPE_LOGICAL_PATH}; importing it would install a "
            "fighter that launches with no abilities"
        )
    blockers = ability_blockers(
        slots_by_type, source_abilities, target_abilities
    )
    if blockers:
        raise FighterAbilityError(
            "Serenity fighter abilities cannot be installed: "
            + "; ".join(blockers)
        )
    return slots_by_type


def install_fighter_slots(
    document: dict[str, Any],
    slots_by_type: dict[int, list[dict[str, Any]]],
) -> None:
    """Add each fighter's record to both shapes the document carries.

    The server reads `fighterTypesByID`; `types` is the same data as an array
    and is what a database rebuild writes, so leaving it behind would make the
    imported document differ from a regenerated one for no reason.
    """

    by_id = dict(document.get("fighterTypesByID") or {})
    for type_id, slots in sorted(slots_by_type.items()):
        record = {"typeID": type_id, "abilitySlots": slots}
        current = by_id.get(str(type_id))
        if current is not None and current != record:
            raise FighterAbilityError(
                f"Fighter ability collision for typeID {type_id}"
            )
        by_id[str(type_id)] = record
    document["fighterTypesByID"] = {
        key: by_id[key] for key in sorted(by_id, key=lambda value: int(value))
    }
    document["types"] = list(document["fighterTypesByID"].values())
    document["counts"] = {
        **(document.get("counts") or {}),
        "fighterTypeCount": len(document["fighterTypesByID"]),
    }


def fighter_ability_parity(
    document: dict[str, Any],
    slots_by_type: dict[int, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Every imported fighter got its slots, in both shapes.

    A fighter with no abilities is the failure this whole module exists to
    prevent, and EveJS reports it as nothing at all, so it is checked here
    rather than left to the live target.
    """

    by_id = document.get("fighterTypesByID") or {}
    array_ids = {
        int(row["typeID"])
        for row in document.get("types") or []
        if isinstance(row, dict) and row.get("typeID") is not None
    }
    entries = []
    for type_id, slots in sorted(slots_by_type.items()):
        record = by_id.get(str(type_id))
        checks = {
            "record": isinstance(record, dict)
            and record.get("abilitySlots") == slots,
            "slots": bool(slots),
            "inTypesArray": type_id in array_ids,
        }
        entries.append(
            {
                "typeID": type_id,
                "slotCount": len(slots),
                "abilityIDs": [slot["abilityID"] for slot in slots],
                "checks": checks,
                "passed": all(checks.values()),
            }
        )
    return {
        "fighterTypeIDs": sorted(slots_by_type),
        "fighters": entries,
        "passed": all(entry["passed"] for entry in entries),
    }
