from __future__ import annotations

import json
import pickle
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from elysian_fsd.exports import table_export_path
from elysian_fsd.jsonlines import load_jsonl_table
from elysian_fsd.models import BuildProfile
from elysian_fsd.resource_index import ResourceIndex

from .models import FIT_RESTRICTION_HULL_CATEGORIES, ImportAudit
from .skins import read_skin_tables, skin_message_ids


# EveJS resolves a fitting restriction by attribute NAME, and reads only these
# slots -- `liveFittingState.js::validateShipTypeOrGroupRestriction`. Serenity
# widened the range with attribute IDs Tranquility does not define (5293-5295,
# 5400-5405) and named two different attributes `canFitShipType12`, so a value
# left where Serenity parked it can be a restriction the target can neither
# name nor read. `_server_dogma_repairs` re-homes such a value into a slot from
# these lists instead of copying it in place.
#
# The type list runs to 20 rather than to Tranquility's 12 because a slot only
# counts once the target DEFINES the attribute -- `_readable_slot_ids` reads the
# target's own table, so a name it does not carry is not a slot. Tranquility
# stops at `canFitShipType12` (5948), which is not enough room for the Upwell
# service modules: `Standup Market Hub I` already fills 11 of its 12 and needs
# six more to accept the imported citadels. `fit_slot_attributes` below imports
# Serenity's `canFitShipType13..20` definitions so those names exist, and
# `fitting_runtime.py`'s fit-slot-range patch is what makes EveJS read them.
# Without both halves the extra names resolve to nothing and nothing changes.
FIT_TYPE_SLOT_PREFIX = "canfitshiptype"
FIT_GROUP_SLOT_PREFIX = "canfitshipgroup"
EVEJS_FIT_TYPE_SLOTS = tuple(
    f"{FIT_TYPE_SLOT_PREFIX}{index}" for index in range(1, 21)
)
EVEJS_FIT_GROUP_SLOTS = tuple(
    f"{FIT_GROUP_SLOT_PREFIX}{index:02d}" for index in range(1, 21)
)

# Shared modules whose Serenity row names no imported hull, and the sibling
# whose row does. On build 3416949 every command burst -- Tech I, Tech II,
# 'Vigilant', 'Tyrannos', Sisters -- names the Xolotl, Stellian and Physeter in
# its `canFitShipType` slots, and the three Presidential bursts, added after the
# Physeter, name none of them. Serenity's own data refuses them on a Colossus.
#
# This is a decision to depart from that data, taken 2026-09-05 after a live
# report, and it is the second authored value in the plan beside the re-homed
# slot. It stays as narrow as it can be: the value is still Serenity's, read
# off the named peer's row and filtered to the hulls the selection installs,
# so a partial import that leaves the Physeter out authors nothing for it. A
# type is added here because someone argued for it, not because the shape of
# its group suggests it.
AUTHORED_FIT_RESTRICTION_PEERS: dict[int, int] = {
    92455: 43554,  # Presidential Information Command Burst <- Information Command Burst II
    92456: 43551,  # Presidential Mining Foreman Burst <- Mining Foreman Burst II
    92458: 43556,  # Presidential Skirmish Command Burst <- Skirmish Command Burst II
}


class FactionClosureError(RuntimeError):
    """A faction an imported type names cannot be carried intact.

    Raised rather than reported. A faction row the plan drops leaves the hulls
    that name it crashing the hangar list, and a faction row the plan inserts
    with a dangling reference trades that crash for a quieter one, so neither
    half-measure is better than refusing.
    """


class IconClosureError(RuntimeError):
    """An `iconids` row the plan inserts points at a file nothing can supply.

    Same shape as the faction refusal and for the same reason: the row installs
    fine, and every list that renders the type then asks the client for art
    that is not there.
    """


@dataclass(slots=True)
class IconPayload:
    """One `iconids` row this plan inserts, and where its art comes from.

    `staged` is the whole point of the record. An icon row is two things -- an
    FSD row and a file on disk -- and until now only the row was carried.
    Groups, effects and attributes have had their `iconids` rows copied since
    the first import with nothing staging the file behind them; the module
    path's blanket icon refusal is what has been masking it. Resolving both
    halves here is what lets that refusal narrow to the case that actually
    warrants one.
    """

    icon_id: int
    icon_file: str
    logical_path: str | None
    staged: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "iconID": self.icon_id,
            "iconFile": self.icon_file,
            "logicalPath": self.logical_path,
            "staged": self.staged,
        }


def resolve_icon_payloads(
    icon_ids: Iterable[int],
    source_icons: dict[Any, Any],
    source_lookup: Callable[[str], str | None],
    target_lookup: Callable[[str], str | None],
) -> list[IconPayload]:
    """Follow each inserted `iconids` row to the file it names.

    Three outcomes, and only one of them is a refusal:

    * the target already has the file -- the row is all that crosses, and
      `staged` is False. This is most of them; a Serenity icon row the target
      lacks usually points at art both builds ship.
    * only the source has it -- the file is staged content-addressed beside the
      compiled tables, exactly as a hull's SOF resources are.
    * neither has it -- refused. The alternative is a row installed against art
      nothing can supply.

    A row with no `iconFile` names no art and is carried as metadata, which is
    what it is; it is reported with a null path rather than refused, because
    refusing it would block rows the target's own build also carries.
    """

    payloads: list[IconPayload] = []
    unresolved: list[str] = []
    for icon_id in sorted({int(value) for value in icon_ids}):
        row = source_icons.get(icon_id)
        icon_file = str((row or {}).get("iconFile") or "").strip()
        if not icon_file:
            payloads.append(IconPayload(icon_id, "", None, False))
            continue
        target_path = target_lookup(icon_file)
        if target_path is not None:
            payloads.append(IconPayload(icon_id, icon_file, target_path, False))
            continue
        source_path = source_lookup(icon_file)
        if source_path is None:
            unresolved.append(f"iconID {icon_id} -> {icon_file}")
            continue
        payloads.append(IconPayload(icon_id, icon_file, source_path, True))
    if unresolved:
        raise IconClosureError(
            "the plan inserts icon rows whose art neither client carries: "
            + ", ".join(unresolved)
        )
    return payloads


@dataclass(slots=True)
class MembershipPatch:
    table: str
    key: int | str
    field: str
    values: list[int]


@dataclass(slots=True)
class DataMigrationPlan:
    source_build: int
    target_build: int
    # STRICTLY category 6. EveJS reads `shipTypes`, `shipDogmaAttributes` and
    # `movementAttributes` for hulls alone -- all three are 100% category 6 in
    # stock 0.12.7, only four call sites read `shipTypes`, and
    # `liveFittingState.js` falls back to `typeDogma` when the ship cache
    # misses. Drone and fighter movement reads `typeDogma` directly. So putting
    # a drone in these documents would be writing a row nothing reads, into the
    # three tables a database rebuild regenerates.
    ship_type_ids: list[int]
    dependent_type_ids: list[int]
    records: dict[str, list[int | str]]
    sqlite_records: dict[str, list[int]]
    # Serenity-only modules no hull outside this import can fit. Seeded into
    # the closure walk beside the hulls -- they are roots, not dependents,
    # because nothing the walk follows points at them.
    module_type_ids: list[int] = field(default_factory=list)
    # Every type with a SOF model: hulls plus drones, fighters, structures and
    # MTUs. This is what the art path is keyed on -- closure, ResFile staging,
    # SOF merge and the native render proof -- and it is a superset of
    # `ship_type_ids`, which the three ship-only documents keep to themselves.
    modelled_type_ids: list[int] = field(default_factory=list)
    memberships: list[MembershipPatch] = field(default_factory=list)
    message_ids: list[int] = field(default_factory=list)
    # A table the target does not have at all. Nothing could read what it
    # carries, so nothing is lost by leaving it behind.
    unsupported_source_tables: list[str] = field(default_factory=list)
    # A table both builds have whose schema fingerprints differ. This is a
    # different loss, and kept apart from the one above for that reason: the
    # target has the table and its own content uses it, but the transplanter
    # copies records byte for byte between schema-identical tables and cannot
    # express one schema in the other. Named so a reader can see what the
    # import is not carrying rather than infer it from a crash.
    schema_divergent_source_tables: list[str] = field(default_factory=list)
    # Records the target ALREADY has, whose Serenity version must replace the
    # target's own, keyed by table. Everything else this plan carries is an
    # insert; these are the only deliberate overwrites, so they are kept apart
    # from `records` rather than mixed into it.
    #
    #   typedogma     a type whose Serenity record declares an effect the
    #                 target's copy of the same type does not
    #   dogmaeffects  an effect ID both builds have, whose Serenity record
    #                 carries a modifier the target's does not -- always
    #                 because that modifier names an attribute only Serenity
    #                 has, which is to say one this plan is importing
    overlays: dict[str, list[int]] = field(default_factory=dict)
    # Shared client records that must replace incomplete EveJS typeDogma rows.
    # Both clients already agree on these, so there is nothing for the client
    # FSD compiler to do and they never enter it. A row the client is also
    # short on goes into `overlays["typedogma"]` instead, which patches both.
    server_dogma_overlays: list[int] = field(default_factory=list)
    # Shared rows the client compiler cannot transplant -- see
    # `_client_overlay_is_safe`. The allowed hull is re-homed into a slot EveJS
    # reads: attribute ID -> value, authored rather than copied, because the
    # slot Serenity used may be one the target cannot name. Both halves take
    # it: EveJS's row gains the attribute, and the client's record grows by
    # the same one through `append_type_dogma_attributes`, so the fitting
    # window and the server agree. Nothing the target's row already carries is
    # touched by either.
    dogma_attribute_overlays: dict[int, dict[int, int]] = field(
        default_factory=dict
    )
    # The subset of those values Serenity's own row for the type never had --
    # copied from a sibling module named in `AUTHORED_FIT_RESTRICTION_PEERS`.
    # Listed apart because they are the one thing in the plan that is not
    # Serenity's data about that type, and a report should say so.
    authored_fit_restrictions: list[dict[str, Any]] = field(
        default_factory=list
    )
    # Restrictions that reached neither half, with the reason. A hull that
    # cannot be spelled in a slot the target reads is a fit that will not work,
    # and saying so beats a silent no-op.
    unreachable_fit_restrictions: list[dict[str, Any]] = field(
        default_factory=list
    )
    # Serenity-only types that carry an overlay effect. Importing them is a
    # module import with all of its unsolved gates, so they are reported
    # rather than silently dropped.
    overlay_blocked_type_ids: list[int] = field(default_factory=list)
    # Every `iconids` row in `records`, resolved to the art it names. See
    # `resolve_icon_payloads`.
    icon_payloads: list[IconPayload] = field(default_factory=list)

    @property
    def staged_icon_paths(self) -> list[str]:
        """The icon art this plan has to put on disk, deduplicated.

        Several icon rows can name one file -- all twenty-one precursor rigs
        and the four market groups above them share `68_64_17.png` -- so the
        payload list is by path, not by row.
        """

        return sorted(
            {
                payload.logical_path
                for payload in self.icon_payloads
                if payload.staged and payload.logical_path
            },
            key=str.casefold,
        )

    @property
    def all_type_ids(self) -> list[int]:
        return sorted(
            set(self.modelled_type_ids)
            | set(self.ship_type_ids)
            | set(self.module_type_ids)
            | set(self.dependent_type_ids)
        )

    @property
    def granted_type_ids(self) -> list[int]:
        """Types the import puts in the grant manifest.

        Every seeded type, modelled or not, plus the companion modules. Not
        every grant reaches the market -- see `server.is_market_seedable`.
        """

        return sorted(set(self.modelled_type_ids) | set(self.module_type_ids))

    @property
    def dogma_overlays(self) -> list[int]:
        return self.overlays.get("typedogma", [])

    @property
    def effect_overlays(self) -> list[int]:
        return self.overlays.get("dogmaeffects", [])

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": "elysian-serenity-data-migration-plan",
            "version": 8,
            "sourceBuild": self.source_build,
            "targetBuild": self.target_build,
            "shipTypeIDs": self.ship_type_ids,
            "modelledTypeIDs": self.modelled_type_ids,
            "moduleTypeIDs": self.module_type_ids,
            "dependentTypeIDs": self.dependent_type_ids,
            "allTypeIDs": self.all_type_ids,
            "records": self.records,
            "sqliteRecords": self.sqlite_records,
            "memberships": [
                asdict(value) for value in self.memberships
            ],
            "messageIDs": self.message_ids,
            "unsupportedSourceTables": self.unsupported_source_tables,
            "schemaDivergentSourceTables": (
                self.schema_divergent_source_tables
            ),
            "overlays": self.overlays,
            "serverDogmaOverlayTypeIDs": self.server_dogma_overlays,
            "dogmaAttributeOverlays": self.dogma_attribute_overlays,
            "authoredFitRestrictions": self.authored_fit_restrictions,
            "unreachableFitRestrictions": self.unreachable_fit_restrictions,
            "overlayBlockedTypeIDs": self.overlay_blocked_type_ids,
            "iconPayloads": [
                value.to_dict() for value in self.icon_payloads
            ],
            "stagedIconPaths": self.staged_icon_paths,
        }


class ExportTables:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.cache: dict[str, dict[Any, Any]] = {}

    def load(self, name: str) -> dict[Any, Any]:
        normalized = name.casefold()
        if normalized not in self.cache:
            path = table_export_path(self.root, name)
            if path is None:
                self.cache[normalized] = {}
            else:
                value = load_jsonl_table(path)
                self.cache[normalized] = (
                    value if isinstance(value, dict) else {}
                )
        return self.cache[normalized]


def localization_message_ids(index: ResourceIndex) -> set[int]:
    return set(localization_texts(index))


def localization_texts(
    index: ResourceIndex, language: str = "en-us"
) -> dict[int, str]:
    """Return one of the source client's FSD localization tables, by ID.

    `en-us` is the default and stays the one every compiler reads: the records
    this tool writes into the target's server documents are English, and a
    language chosen for the window must never reach them. Another language is
    read only to show a Serenity type under the name its own client gives it --
    the Chinese text a Serenity build already carries, rather than a
    translation of the English.

    A language the client does not ship answers with an empty table, so a
    caller falls back to English instead of failing.
    """

    suffix = f"localization_fsd_{language.casefold()}.pickle"
    record = next(
        (
            value
            for value in index.records
            if value.logical_path.casefold().endswith(suffix)
        ),
        None,
    )
    if record is None:
        return {}
    _language, messages = pickle.loads(
        index.read(record), encoding="bytes"
    )
    result: dict[int, str] = {}
    for key, value in messages.items():
        if not isinstance(key, int) or isinstance(key, bool):
            continue
        candidate = value[0] if isinstance(value, tuple) and value else value
        if isinstance(candidate, bytes):
            candidate = candidate.decode("utf-8", "replace")
        if isinstance(candidate, str) and candidate.strip():
            result[int(key)] = candidate
    return result


def _walk_named_ids(
    value: Any,
    suffix: str,
) -> Iterable[int]:
    if isinstance(value, dict):
        for key, child in value.items():
            if (
                str(key).casefold().endswith(suffix.casefold())
                and isinstance(child, int)
                and not isinstance(child, bool)
            ):
                yield int(child)
            yield from _walk_named_ids(child, suffix)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_named_ids(child, suffix)


def _message_ids(value: Any, source_messages: set[int]) -> set[int]:
    result: set[int] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = str(key).casefold()
            if (
                normalized.endswith("id")
                and any(
                    token in normalized
                    for token in (
                        "name",
                        "description",
                        "tooltip",
                        "quote",
                        "message",
                        "label",
                        "text",
                    )
                )
                and isinstance(child, int)
                and child in source_messages
            ):
                result.add(int(child))
            result.update(_message_ids(child, source_messages))
    elif isinstance(value, list):
        for child in value:
            result.update(_message_ids(child, source_messages))
    return result


def trait_skill_ids(bonus_record: Any) -> set[int]:
    """Skill type IDs an ISIS bonus record groups its trait text under.

    A hull's trait text is grouped by the skill that grants each bonus, and
    `traits.py` asks the client for that skill's NAME. This grouping key is the
    only place the skill is named -- it is not a required skill and no dogma
    attribute holds it -- so it is a reference the rest of the walk cannot see.

    The keys arrive as strings because SQLite stores them as JSON object keys,
    which is also how the client passes them to `evetypes.GetName`. A key that
    is not a number is a malformed row rather than a reference, and is skipped.
    """

    if not isinstance(bonus_record, dict):
        return set()
    grouped = bonus_record.get("types")
    if not isinstance(grouped, dict):
        return set()
    return {
        int(key) for key in grouped if str(key).lstrip("-").isdigit()
    }


def faction_blocker(
    faction_id: int,
    source_row: Any,
    target_corporations: dict[Any, Any],
    target_icons: dict[Any, Any],
    target_races: dict[Any, Any],
) -> str | None:
    """Refuse a faction row whose outward references the target lacks.

    Checked against the tables the target's own FSD export carries, which is
    every reference a faction row makes except `solarSystemID` -- the universe
    lives in `.static` caches this planner never loads. That one is left
    unchecked rather than guessed at; it is a home system, not something the
    hangar list dereferences on the path that made this necessary.

    An absent `iconID` is refused rather than imported, unlike the group icons
    above it. This predates `resolve_icon_payloads` and is deliberately left
    alone: that path proves an icon row resolves, and a faction row is refused
    for its whole outward closure -- corporation, races, icon -- as one thing.
    Splitting one leg of it off would be a second place deciding what a faction
    needs.

    Returns the refusal, or ``None`` when there is nothing to refuse.
    """

    if not isinstance(source_row, dict):
        return f"faction {faction_id} has no record in the Serenity export"
    missing: list[str] = []
    corporation_id = source_row.get("corporationID")
    if (
        isinstance(corporation_id, int)
        and corporation_id not in target_corporations
    ):
        missing.append(f"corporationID {corporation_id}")
    icon_id = source_row.get("iconID")
    if isinstance(icon_id, int) and icon_id not in target_icons:
        missing.append(f"iconID {icon_id}")
    absent_races = sorted(
        race_id
        for race_id in source_row.get("memberRaces") or []
        if isinstance(race_id, int) and race_id not in target_races
    )
    if absent_races:
        missing.append(
            "memberRaces "
            + ", ".join(str(value) for value in absent_races)
        )
    if not missing:
        return None
    return (
        f"faction {faction_id} names {'; '.join(missing)}, which the target "
        "does not have; importing the faction would leave the hangar list "
        "dereferencing a record that is not there"
    )


def _add_record(
    records: dict[str, set[int | str]],
    table: str,
    key: int | str | None,
) -> None:
    if key is not None:
        records.setdefault(table, set()).add(key)


def _modifier_attribute_ids(effect: Any, field_name: str) -> set[int]:
    """Attribute IDs a dogma effect writes to, or reads from, via modifierInfo."""
    result: set[int] = set()
    if not isinstance(effect, dict):
        return result
    for modifier in effect.get("modifierInfo") or []:
        if not isinstance(modifier, dict):
            continue
        value = modifier.get(field_name)
        if isinstance(value, int) and not isinstance(value, bool):
            result.add(int(value))
    return result


def _references_absent_attribute(
    effect: Any, target_attributes: dict[Any, Any]
) -> bool:
    """Whether a dogma effect's modifiers name an attribute the target lacks."""
    return bool(
        (
            _modifier_attribute_ids(effect, "modifiedAttributeID")
            | _modifier_attribute_ids(effect, "modifyingAttributeID")
        )
        - set(target_attributes)
    )


def _attribute_reader_effects(
    source_effects: dict[Any, Any]
) -> dict[int, set[int]]:
    """Reverse index: attribute ID -> the effects whose modifiers read it."""
    result: dict[int, set[int]] = {}
    for effect_id, effect in source_effects.items():
        if not isinstance(effect_id, int) or isinstance(effect_id, bool):
            continue
        for attribute_id in _modifier_attribute_ids(
            effect, "modifyingAttributeID"
        ):
            result.setdefault(attribute_id, set()).add(int(effect_id))
    return result


def _effect_carrier_types(source_dogma: dict[Any, Any]) -> dict[int, set[int]]:
    """Reverse index: effect ID -> the types that declare it."""
    result: dict[int, set[int]] = {}
    for type_id, record in source_dogma.items():
        if not isinstance(type_id, int) or not isinstance(record, dict):
            continue
        for item in record.get("dogmaEffects", []):
            effect_id = item.get("effectID") if isinstance(item, dict) else None
            if isinstance(effect_id, int):
                result.setdefault(int(effect_id), set()).add(int(type_id))
    return result


def _attribute_name(attributes: dict[Any, Any], attribute_id: Any) -> str:
    row = attributes.get(attribute_id)
    value = row.get("name") if isinstance(row, dict) else None
    if isinstance(value, dict):
        value = (
            value.get("en")
            or value.get("en-us")
            or next(iter(value.values()), "")
        )
    return str(value or "").casefold()


def _fit_slot_kind(name: str) -> str | None:
    for kind in (FIT_TYPE_SLOT_PREFIX, FIT_GROUP_SLOT_PREFIX):
        if name.startswith(kind):
            return kind
    return None


def _readable_slot_ids(attributes: dict[Any, Any]) -> dict[str, list[int]]:
    """The target's attribute ID for each slot EveJS reads, in slot order.

    Serenity ships two attributes named `canFitShipType12` -- its own 5293 and
    Tranquility's 5948 -- so the lowest ID does not decide this; the target's
    table does. Only what the target defines can be read back by name.
    """

    by_name: dict[str, int] = {}
    for attribute_id in sorted(
        value for value in attributes if isinstance(value, int)
    ):
        name = _attribute_name(attributes, attribute_id)
        by_name.setdefault(name, attribute_id)
    return {
        FIT_TYPE_SLOT_PREFIX: [
            by_name[name] for name in EVEJS_FIT_TYPE_SLOTS if name in by_name
        ],
        FIT_GROUP_SLOT_PREFIX: [
            by_name[name] for name in EVEJS_FIT_GROUP_SLOTS if name in by_name
        ],
    }


def fit_slot_attributes(
    source_attributes: dict[Any, Any],
    target_attributes: dict[Any, Any],
) -> dict[Any, Any]:
    """The target's attribute table as it will read AFTER this import.

    Only fitting-slot names are added, and only ones the target does not
    already carry a definition for. On builds 3416949 and 3396210 that is
    Serenity's 5294, 5295 and 5400-5405 -- `canFitShipType13..20` -- and
    nothing else.

    5293 is pointedly not among them. Serenity named it `canFitShipType12`,
    which Tranquility already defines as 5948, so admitting it would give
    `_readable_slot_ids` two candidates for one name and the lower ID would
    win. The name the target already has is the one it can read, and the
    re-homing that collapses 5293 into 5948 is the behaviour this preserves.

    Widening the table here rather than at the call site is what lets the
    repair pass reason about the applied target instead of today's. It is the
    same reading `sof_faction_resolved` takes of a staged livery: a name this
    import supplies is a name the target will have.
    """

    wanted = set(EVEJS_FIT_TYPE_SLOTS) | set(EVEJS_FIT_GROUP_SLOTS)
    defined = {
        _attribute_name(target_attributes, attribute_id)
        for attribute_id in target_attributes
    }
    extended = dict(target_attributes)
    for attribute_id in sorted(
        value for value in source_attributes if isinstance(value, int)
    ):
        if attribute_id in target_attributes:
            continue
        name = _attribute_name(source_attributes, attribute_id)
        if name in wanted and name not in defined:
            extended[attribute_id] = source_attributes[attribute_id]
            defined.add(name)
    return extended


def _fit_slots(
    record: Any, attributes: dict[Any, Any]
) -> dict[int, tuple[str, int]]:
    """One dogma row's fitting restrictions: attribute ID -> (kind, value)."""

    result: dict[int, tuple[str, int]] = {}
    if not isinstance(record, dict):
        return result
    for item in record.get("dogmaAttributes", []):
        if not isinstance(item, dict):
            continue
        attribute_id = item.get("attributeID")
        value = item.get("value")
        kind = _fit_slot_kind(_attribute_name(attributes, attribute_id))
        if (
            isinstance(attribute_id, int)
            and kind is not None
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
            and float(value).is_integer()
            and int(value) > 0
        ):
            result[int(attribute_id)] = (kind, int(value))
    return result


def _client_overlay_is_safe(
    source_record: Any,
    target_record: Any,
    source_attributes: dict[Any, Any],
    target_attributes: dict[Any, Any],
    readable_slot_ids: dict[str, list[int]],
) -> bool:
    """Whether Serenity's whole row can replace the target's.

    The client compiler transplants a record, it cannot author one, so the only
    safe overlay is a row that differs from the target's in fitting slots and
    nothing else. Anything further -- one balance attribute, one extra effect --
    would ride in unannounced under a fix about what fits where.

    The row also has to be legible once it lands: a slot parked in an attribute
    the target does not define is a restriction neither the client nor EveJS
    can name, so such a row is left to the attribute re-homing instead.

    And it may only add. A restriction the target's row carries and Serenity's
    does not is one Tranquility wrote after Serenity's build -- group 5120 on
    every command burst, four hulls Serenity has never heard of -- and a whole
    row transplant would evict it. That row takes the attribute path too, which
    grows the target's record instead of replacing it.
    """

    if not isinstance(source_record, dict) or not isinstance(target_record, dict):
        return False
    if source_record.get("dogmaEffects") != target_record.get("dogmaEffects"):
        return False
    readable = {
        attribute_id
        for slots in readable_slot_ids.values()
        for attribute_id in slots
    }
    source_values = {
        int(item["attributeID"]): item.get("value")
        for item in source_record.get("dogmaAttributes", [])
        if isinstance(item, dict) and isinstance(item.get("attributeID"), int)
    }
    target_values = {
        int(item["attributeID"]): item.get("value")
        for item in target_record.get("dogmaAttributes", [])
        if isinstance(item, dict) and isinstance(item.get("attributeID"), int)
    }
    source_restrictions = set(_fit_slots(source_record, source_attributes).values())
    for attribute_id in set(source_values) | set(target_values):
        kind = _fit_slot_kind(_attribute_name(source_attributes, attribute_id))
        if kind is not None and attribute_id not in readable:
            return False
        if source_values.get(attribute_id) == target_values.get(attribute_id):
            continue
        if kind is None:
            return False
        if _attribute_name(target_attributes, attribute_id) != _attribute_name(
            source_attributes, attribute_id
        ):
            return False
    for restriction in _fit_slots(target_record, target_attributes).values():
        if restriction not in source_restrictions:
            return False
    return True


@dataclass(frozen=True)
class ServerDogmaRepairs:
    """What has to change before a shared module accepts an imported hull.

    Three outcomes, and which one a row gets is decided here rather than by
    whoever installs it:

    ``client_overlays``      the whole Serenity row replaces the target's, in
                             the client FSD and in EveJS both. This is the
                             ordinary case and the only one that reaches the
                             fitting window as well as the server.
    ``full_rows``            the two client records already agree, so only
                             EveJS's projection of the row can be short.
    ``attribute_values``     the row cannot be transplanted wholesale, so the
                             allowed hull is re-homed into a slot EveJS reads.
                             The target's row grows by that one attribute, in
                             the client and in EveJS both; nothing it had is
                             touched.
    ``authored``             the entries in ``attribute_values`` that Serenity's
                             own row for the type never carried. See
                             `AUTHORED_FIT_RESTRICTION_PEERS`.
    """

    full_rows: list[int]
    client_overlays: list[int]
    attribute_values: dict[int, dict[int, int]]
    unreachable: list[dict[str, Any]]
    authored: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class _WantedRestriction:
    """One hull a shared module should accept, and where Serenity put it."""

    attribute_id: int
    kind: str
    value: int
    peer_type_id: int | None = None

    @property
    def authored(self) -> bool:
        return self.peer_type_id is not None


def _wanted_restrictions(
    type_id: int,
    source_record: dict[Any, Any],
    source_dogma: dict[Any, Any],
    source_attributes: dict[Any, Any],
    allowed_by_kind: dict[str, set[int]],
    authored_peers: Mapping[int, int],
) -> list[_WantedRestriction]:
    """The imported hulls one shared module has to accept.

    Serenity's own row first. Then, for a type named in ``authored_peers``,
    whatever its peer's row names that its own does not -- the same
    (kind, value) pair already wanted is not wanted twice, whichever slot
    the peer parked it in.
    """

    wanted = [
        _WantedRestriction(int(attribute_id), kind, int(value))
        for attribute_id, (kind, value) in sorted(
            _fit_slots(source_record, source_attributes).items()
        )
        if value in allowed_by_kind[kind]
    ]
    peer = authored_peers.get(int(type_id))
    if peer is None:
        return wanted
    pairs = {(item.kind, item.value) for item in wanted}
    peer_slots = _fit_slots(source_dogma.get(peer), source_attributes)
    for attribute_id, (kind, value) in sorted(peer_slots.items()):
        if value in allowed_by_kind[kind] and (kind, value) not in pairs:
            wanted.append(
                _WantedRestriction(int(attribute_id), kind, int(value), int(peer))
            )
            pairs.add((kind, value))
    return wanted


def _server_dogma_repairs(
    source_types: dict[Any, Any],
    target_types: dict[Any, Any],
    source_dogma: dict[Any, Any],
    target_dogma: dict[Any, Any],
    source_attributes: dict[Any, Any],
    target_attributes: dict[Any, Any],
    imported_hull_type_ids: set[int],
    imported_hull_group_ids: set[int],
    already_overlaid: set[int] = frozenset(),
    authored_peers: Mapping[int, int] | None = None,
) -> ServerDogmaRepairs:
    """Shared dogma rows whose fitting restrictions name imported hulls."""

    if authored_peers is None:
        authored_peers = AUTHORED_FIT_RESTRICTION_PEERS
    readable_slot_ids = _readable_slot_ids(target_attributes)
    allowed_by_kind = {
        FIT_TYPE_SLOT_PREFIX: imported_hull_type_ids,
        FIT_GROUP_SLOT_PREFIX: imported_hull_group_ids,
    }
    full_rows: list[int] = []
    client_overlays: list[int] = []
    attribute_values: dict[int, dict[int, int]] = {}
    unreachable: list[dict[str, Any]] = []
    authored: list[dict[str, Any]] = []
    for type_id in sorted(set(source_types) & set(target_types)):
        if type_id in already_overlaid:
            continue
        source_record = source_dogma.get(type_id)
        target_record = target_dogma.get(type_id)
        if not isinstance(source_record, dict):
            continue
        wanted = _wanted_restrictions(
            type_id,
            source_record,
            source_dogma,
            source_attributes,
            allowed_by_kind,
            authored_peers,
        )
        if not wanted:
            continue
        # Two records that agree carry every restriction Serenity wrote, so
        # only EveJS's projection can be short. A peer's restriction is one
        # neither record has; the attribute path adds it on top, after the
        # full row has gone in.
        if source_record == target_record:
            full_rows.append(int(type_id))
            if not any(item.authored for item in wanted):
                continue
        # What EveJS would already read off the target's own row. A hull it
        # allows needs no repair at all, and taking a slot for one would evict
        # a restriction the target owns.
        target_slots = _fit_slots(target_record, target_attributes)
        readable = {
            attribute_id
            for slots in readable_slot_ids.values()
            for attribute_id in slots
        }
        target_allows = {
            (kind, value)
            for attribute_id, (kind, value) in target_slots.items()
            if attribute_id in readable
        }
        missing = [
            item for item in wanted if (item.kind, item.value) not in target_allows
        ]
        if not missing:
            continue
        # A whole-row transplant carries Serenity's slots and no others, so it
        # can only stand in for the attribute path when nothing authored is
        # among what is missing.
        if not any(item.authored for item in missing) and _client_overlay_is_safe(
            source_record,
            target_record,
            source_attributes,
            target_attributes,
            readable_slot_ids,
        ):
            client_overlays.append(int(type_id))
            continue
        occupied = set(target_slots)
        assigned: dict[int, int] = {}
        for item in sorted(missing, key=lambda item: item.attribute_id):
            if item.attribute_id in readable_slot_ids[item.kind] and (
                item.attribute_id not in occupied
            ):
                destination: int | None = item.attribute_id
            else:
                destination = next(
                    (
                        slot
                        for slot in readable_slot_ids[item.kind]
                        if slot not in occupied
                    ),
                    None,
                )
            if destination is None:
                unreachable.append(
                    {
                        "typeID": int(type_id),
                        "attributeID": int(item.attribute_id),
                        "value": int(item.value),
                        "reason": (
                            f"every {item.kind} slot the target defines is "
                            "already used by its own restriction"
                        ),
                    }
                )
                continue
            assigned[destination] = item.value
            occupied.add(destination)
            if item.authored:
                authored.append(
                    {
                        "typeID": int(type_id),
                        "peerTypeID": int(item.peer_type_id or 0),
                        "attributeID": int(destination),
                        "value": int(item.value),
                    }
                )
        if assigned:
            attribute_values[int(type_id)] = dict(sorted(assigned.items()))
    return ServerDogmaRepairs(
        full_rows=full_rows,
        client_overlays=client_overlays,
        attribute_values=dict(sorted(attribute_values.items())),
        unreachable=unreachable,
        authored=authored,
    )


def schema_divergent_tables(
    table_names: Iterable[str],
    source_fingerprint: Callable[[str], bytes | None],
    target_fingerprint: Callable[[str], bytes | None],
) -> list[str]:
    """Tables both builds have but encode differently.

    `transplant_integer_records` copies a record's bytes from one payload into
    the other and refuses outright when the leading 16 bytes -- the schema
    fingerprint -- differ. Reaching that refusal from inside the compile is a
    crash halfway through a table walk; finding it while planning makes it a
    fact the plan can report.

    On builds 3416949 and 3396210 nine of the 148 shared tables diverge, and
    one of them, `spacecomponentsbytype`, is named by every drone, MTU,
    structure and fighter in scope.
    """

    divergent: list[str] = []
    for name in table_names:
        source = source_fingerprint(name)
        target = target_fingerprint(name)
        if source is None or target is None:
            continue
        if source != target:
            divergent.append(name)
    return sorted(set(divergent))


def build_data_migration_plan(
    audit: ImportAudit,
    target_profile: BuildProfile,
    source_message_ids: set[int] | None = None,
    authored_fit_peers: Mapping[int, int] | None = None,
) -> DataMigrationPlan:
    source = ExportTables(Path(audit.source.export_root))
    target = ExportTables(Path(audit.target.export_root))
    source_messages = source_message_ids or set()

    source_types = source.load("types")
    target_types = target.load("types")
    source_dogma = source.load("typedogma")
    target_dogma = target.load("typedogma")
    source_skills = source.load("requiredskillsfortypes")
    source_attributes = source.load("dogmaattributes")
    target_attributes = target.load("dogmaattributes")
    source_effects = source.load("dogmaeffects")
    target_effects = target.load("dogmaeffects")
    source_graphics = source.load("graphicids")
    target_graphics = target.load("graphicids")
    source_material_sets = source.load("graphicmaterialsets")
    target_material_sets = target.load("graphicmaterialsets")
    source_groups = source.load("groups")
    target_groups = target.load("groups")
    source_market = source.load("marketgroups")
    target_market = target.load("marketgroups")
    source_icons = source.load("iconids")
    target_icons = target.load("iconids")
    source_bonuses = source.load("infobubbles__infobubbletypebonuses")
    target_bonuses = target.load("infobubbles__infobubbletypebonuses")

    modelled_ids = sorted(entry.source_type_id for entry in audit.modelled)
    ship_ids = sorted(ship.source_type_id for ship in audit.ships)
    module_ids = sorted(
        module.source_type_id for module in audit.compatible_modules
    )
    type_ids = set(modelled_ids) | set(module_ids)
    records: dict[str, set[int | str]] = {}
    attribute_ids: set[int] = set()
    effect_ids: set[int] = set()
    graphic_ids: set[int] = set()
    material_set_ids: set[int] = set()
    group_ids: set[int] = set()
    market_ids: set[int] = set()
    icon_ids: set[int] = set()
    faction_ids: set[int] = set()
    isis_group_ids: set[int] = set()
    pending = [*modelled_ids, *module_ids]
    processed: set[int] = set()

    def _queue_type(referenced: int) -> None:
        """Add a type to the closure if it is Serenity's and the target lacks it."""

        if (
            referenced in source_types
            and referenced not in target_types
            and referenced not in type_ids
        ):
            type_ids.add(referenced)
            pending.append(referenced)

    def _drain_types() -> None:
        while pending:
            type_id = pending.pop()
            if type_id in processed:
                continue
            processed.add(type_id)
            _walk_type(type_id)

    def _walk_type(type_id: int) -> None:
        type_record = source_types.get(type_id)
        if not isinstance(type_record, dict):
            raise ValueError(f"Serenity type {type_id} is missing")
        _add_record(records, "types", type_id)
        if type_id in source_dogma:
            _add_record(records, "typedogma", type_id)
        if type_id in source_skills:
            _add_record(records, "requiredskillsfortypes", type_id)
        for table_name in ("typematerials", "spacecomponentsbytype"):
            if type_id in source.load(table_name):
                _add_record(records, table_name, type_id)

        group_id = type_record.get("groupID")
        if isinstance(group_id, int) and group_id not in target_groups:
            group_ids.add(group_id)
        market_id = type_record.get("marketGroupID")
        if isinstance(market_id, int) and market_id not in target_market:
            market_ids.add(market_id)
        graphic_id = type_record.get("graphicID")
        if isinstance(graphic_id, int) and graphic_id not in target_graphics:
            graphic_ids.add(graphic_id)
        icon_id = type_record.get("iconID")
        if isinstance(icon_id, int) and icon_id not in target_icons:
            icon_ids.add(icon_id)
        faction_id = type_record.get("factionID")
        if isinstance(faction_id, int):
            faction_ids.add(faction_id)
        isis_group_id = type_record.get("isisGroupID")
        if isinstance(isis_group_id, int):
            isis_group_ids.add(isis_group_id)

        for field_name, value in type_record.items():
            if (
                str(field_name).casefold().endswith("typeid")
                and isinstance(value, int)
                and value != type_id
            ):
                _queue_type(value)

        dogma = source_dogma.get(type_id, {})
        if isinstance(dogma, dict):
            for item in dogma.get("dogmaAttributes", []):
                attribute_id = int(item["attributeID"])
                attribute_ids.add(attribute_id)
                definition = source_attributes.get(attribute_id, {})
                raw_value = item.get("value")
                if (
                    isinstance(raw_value, (int, float))
                    and float(raw_value).is_integer()
                    and (
                        int(definition.get("unitID", 0)) == 116
                        or "skill"
                        in str(definition.get("name", "")).casefold()
                        or "type"
                        in str(definition.get("name", "")).casefold()
                    )
                ):
                    _queue_type(int(raw_value))
            for item in dogma.get("dogmaEffects", []):
                effect_ids.add(int(item["effectID"]))

        skills = source_skills.get(type_id, {})
        if isinstance(skills, dict):
            for skill_id in skills:
                if str(skill_id).lstrip("-").isdigit():
                    _queue_type(int(skill_id))

        # Followed only where the plan actually inserts the ISIS bonus row.
        # Where the target already has one for this type it already has
        # whatever that row names, and following it would import a skill
        # nothing new is asking for.
        if type_id in source_bonuses and type_id not in target_bonuses:
            for referenced in sorted(
                trait_skill_ids(source_bonuses[type_id])
            ):
                _queue_type(referenced)

    _drain_types()

    # An effect modifier can name a type as well as an attribute. EveJS's
    # `OwnerRequiredSkillModifier` carries the skill it keys on inside
    # `modifierInfo`, and nothing in the carrier type's own record points at
    # that skill -- Serenity's Mech Drone damage amplifiers are the case in
    # the wild, where the amplifier reads `shieldBonustoAlphaDrone` only for a
    # character trained in a skill the amplifier never names. Under a full
    # import the drones bring that skill along; under a partial one nothing
    # would, and the modifier installs pointing at a type the target lacks.
    #
    # Run to a fixpoint and BEFORE the group, market, graphic and faction
    # closures below, so a type reached this way brings its own group and
    # market group exactly as a seeded one does.
    walked_effects: set[int] = set()
    while True:
        frontier = sorted(effect_ids - walked_effects)
        if not frontier:
            break
        walked_effects.update(frontier)
        for effect_id in frontier:
            effect = source_effects.get(effect_id, {})
            effect_ids.update(
                nested
                for nested in _walk_named_ids(effect, "effectID")
                if nested in source_effects
            )
            for referenced in _walk_named_ids(effect, "typeID"):
                _queue_type(referenced)
        _drain_types()

    for graphic_id in sorted(graphic_ids):
        _add_record(records, "graphicids", graphic_id)
        graphic = source_graphics.get(graphic_id, {})
        material_set = graphic.get("sofMaterialSetID")
        if (
            isinstance(material_set, int)
            and material_set not in target_material_sets
        ):
            material_set_ids.add(material_set)
    # A skin's material set is reached off the skin rather than off a
    # `graphicids` row, so the loop above cannot find it -- but it is the same
    # table, inserted the same way, and it has to cross or the client has no
    # colours to paint the hull with and the catalogue entry indexes nothing.
    # `material_set_is_new` already asked whether the target has it, on the
    # same "reuse is not a collision" principle as a shared graphic.
    material_set_ids.update(
        skin.material_set_id
        for skin in audit.skins_in_scope
        if skin.material_set_is_new and skin.material_set_id
    )
    for material_set_id in sorted(material_set_ids):
        _add_record(records, "graphicmaterialsets", material_set_id)
    for group_id in group_ids:
        _add_record(records, "groups", group_id)
        group = source_groups.get(group_id, {})
        icon_id = group.get("iconID")
        if isinstance(icon_id, int) and icon_id not in target_icons:
            icon_ids.add(icon_id)
    # `characterdata/factions.py` reads `res:/staticdata/factions.fsdbinary`,
    # which is not the ISIS store the faction also goes into further down. The
    # hangar list dereferences a hull's `factionID` on every render, sort and
    # scroll, so a faction only in the ISIS store is a crash on the path a
    # player is on constantly, not a missing crest.
    source_factions = source.load("factions")
    target_factions = target.load("factions")
    target_corporations = target.load("npccorporations")
    target_races = target.load("races")
    absent_factions = sorted(faction_ids - set(target_factions))
    if absent_factions and not any(
        table.name.casefold() == "factions"
        for table in target_profile.tables.values()
    ):
        # Same reasoning as `schema_divergent_tables`: the compile would reach
        # this as a KeyError halfway through a table walk, and finding it while
        # planning makes it something the refusal can name.
        raise FactionClosureError(
            "the target has no `factions` table, so factions "
            + ", ".join(str(value) for value in absent_factions)
            + " could not be carried for the hulls that name them"
        )
    for faction_id in absent_factions:
        blocker = faction_blocker(
            faction_id,
            source_factions.get(faction_id),
            target_corporations,
            target_icons,
            target_races,
        )
        if blocker:
            raise FactionClosureError(blocker)
        _add_record(records, "factions", faction_id)

    pending_market = list(market_ids)
    while pending_market:
        market_id = pending_market.pop()
        if market_id in target_market:
            continue
        _add_record(records, "marketgroups", market_id)
        parent = source_market.get(market_id, {}).get("parentGroupID")
        if (
            isinstance(parent, int)
            and parent not in target_market
            and parent not in records.get("marketgroups", set())
        ):
            pending_market.append(parent)

    # A Serenity effect that WRITES an attribute the target does not have is
    # inert unless whatever READS that attribute is imported too. Serenity's
    # Colossus hulls are built entirely on that shape: a hull effect
    # pre-assigns `ColossusRoleBonus1Springboard` onto every fitted XL turret,
    # and a second effect on the turret post-percents its own powergrid need by
    # it. Nothing in a hull's record points at the turret, so following
    # *typeID references and skill-valued attributes -- which is all the walk
    # above does -- can never reach stage two, and the hull imports as an
    # attribute nothing consumes.
    #
    # The link is followed only through attributes the target LACKS. Following
    # it through shared attributes as well is what makes the difference between
    # 27 types and 4,138: every effect reading `power` or `damageMultiplier`
    # would come too, and the target already has those readers.
    reader_effects = _attribute_reader_effects(source_effects)
    carrier_types = _effect_carrier_types(source_dogma)
    overlay_type_ids: set[int] = set()
    overlay_effect_ids: set[int] = set()
    overlay_blocked_type_ids: set[int] = set()

    def _target_declares_effect(type_id: int, effect_id: int) -> bool:
        record = target_dogma.get(type_id)
        if not isinstance(record, dict):
            return False
        return any(
            int(item["effectID"]) == effect_id
            for item in record.get("dogmaEffects", [])
            if isinstance(item, dict)
        )

    pending_effects = list(effect_ids)
    processed_effects: set[int] = set()
    while pending_effects:
        effect_id = pending_effects.pop()
        if effect_id in processed_effects:
            continue
        processed_effects.add(effect_id)
        effect = source_effects.get(effect_id, {})
        if effect_id not in target_effects:
            _add_record(records, "dogmaeffects", effect_id)
        elif (
            effect != target_effects[effect_id]
            and _references_absent_attribute(effect, target_attributes)
        ):
            # Both builds have this effect ID, but Serenity's carries a
            # modifier naming an attribute only Serenity has. Adding the
            # attribute without the modifier that reads it leaves the import
            # inert, and the insert path skips this effect entirely because
            # the ID is not missing. Serenity's HIC field-generator scripts
            # are the case in the wild: 6848/6849 gain one modifier reading
            # `eliteBonusHeavyInterdictorsFieldGenerator*Script`.
            overlay_effect_ids.add(effect_id)
        attribute_ids.update(_walk_named_ids(effect, "attributeID"))
        for nested_effect in _walk_named_ids(effect, "effectID"):
            if (
                nested_effect in source_effects
                and nested_effect not in processed_effects
            ):
                pending_effects.append(nested_effect)
        for written in _modifier_attribute_ids(effect, "modifiedAttributeID"):
            if written in target_attributes:
                continue
            for reader in reader_effects.get(written, set()):
                if reader not in processed_effects:
                    pending_effects.append(reader)
                for carrier in carrier_types.get(reader, set()):
                    if carrier in type_ids:
                        continue
                    if carrier not in target_types:
                        overlay_blocked_type_ids.add(carrier)
                    elif not _target_declares_effect(carrier, reader):
                        # Only when the target's own copy of the type is
                        # missing the reader. Where both builds already agree
                        # on the type's effect list -- Serenity's HIC scripts
                        # -- the effect DEFINITION is what diverges, and
                        # rewriting the type's record would gain nothing.
                        overlay_type_ids.add(carrier)
        icon_id = effect.get("iconID") if isinstance(effect, dict) else None
        if isinstance(icon_id, int) and icon_id not in target_icons:
            icon_ids.add(icon_id)

    # A shared module built for a Serenity hull names it in a fitting slot the
    # target's copy of that module does not have. Resolved here, before the
    # overlay closure below, so the rows this adds to `overlay_type_ids` are
    # closed over on the same terms as the effect-driven ones.
    #
    # "Hull" here is category 6 AND category 65. `ship_ids` is deliberately not
    # reused: it stays the category-6 list every ship table is keyed on, and
    # widening it would put a citadel in `shipTypes`. But a fitting restriction
    # does not know the difference -- EveJS's check is one function taking a
    # module and the item it is being fitted to -- and every Upwell service
    # module and Standup weapon names the structures it accepts by TYPE. With
    # structures out of scope those seven modules were never even looked at, so
    # the imported citadels took no Market Hub, Capital Shipyard, Guided Bomb
    # Launcher, Point Defense Battery or Arcing Vorton Projector. What did work
    # was every module restricted by GROUP, because the eight imported
    # structures sit in the target's own groups 1657 and 1404 -- which is
    # exactly the split the bug report described.
    imported_hull_type_ids = {
        entry.source_type_id
        for entry in audit.modelled
        if entry.category_id in FIT_RESTRICTION_HULL_CATEGORIES
    }
    imported_hull_group_ids = {
        int(source_types[type_id]["groupID"])
        for type_id in imported_hull_type_ids
        if isinstance(source_types.get(type_id), dict)
        and isinstance(source_types[type_id].get("groupID"), int)
    }
    readable_fit_attributes = fit_slot_attributes(
        source_attributes, target_attributes
    )
    fit_repairs = _server_dogma_repairs(
        source_types,
        target_types,
        source_dogma,
        target_dogma,
        source_attributes,
        readable_fit_attributes,
        imported_hull_type_ids,
        imported_hull_group_ids,
        already_overlaid=set(overlay_type_ids),
        authored_peers=authored_fit_peers,
    )
    overlay_type_ids.update(fit_repairs.client_overlays)
    # A slot the repair used that the target does not define yet is a row this
    # import has to carry, in the client FSD and in EveJS's own attribute table
    # both -- the server resolves the restriction by name, so a value written
    # into 5294 with no definition behind it is read by nothing.
    for values in fit_repairs.attribute_values.values():
        for attribute_id in values:
            if attribute_id not in target_attributes:
                attribute_ids.add(int(attribute_id))

    # An overlay replaces the target's dogma record with Serenity's, so every
    # attribute and effect that record names has to be defined on the target.
    for type_id in sorted(overlay_type_ids):
        overlay_dogma = source_dogma.get(type_id, {})
        if not isinstance(overlay_dogma, dict):
            continue
        for item in overlay_dogma.get("dogmaAttributes", []):
            attribute_ids.add(int(item["attributeID"]))
        for item in overlay_dogma.get("dogmaEffects", []):
            overlay_effect_id = int(item["effectID"])
            if overlay_effect_id not in target_effects:
                _add_record(records, "dogmaeffects", overlay_effect_id)
                attribute_ids.update(
                    _walk_named_ids(
                        source_effects.get(overlay_effect_id, {}), "attributeID"
                    )
                )

    server_dogma_overlays = fit_repairs.full_rows
    dogma_attribute_overlays = fit_repairs.attribute_values

    for attribute_id in sorted(attribute_ids):
        if attribute_id not in target_attributes:
            _add_record(records, "dogmaattributes", attribute_id)
        attribute = source_attributes.get(attribute_id, {})
        icon_id = (
            attribute.get("iconID")
            if isinstance(attribute, dict)
            else None
        )
        if isinstance(icon_id, int) and icon_id not in target_icons:
            icon_ids.add(icon_id)
    for icon_id in icon_ids:
        _add_record(records, "iconids", icon_id)

    # Import any additional identity-owned record whose keyed root is a type
    # ID. This keeps specialized client tables auditable without guessing.
    target_table_names = {
        table.name.casefold(): table.name
        for table in target_profile.tables.values()
    }
    unsupported: list[str] = []
    sqlite_table_names = {
        "infobubbles__infobubbletypebonuses",
        "infobubbles__infobubbletypeelements",
        "infobubbles__infobubblefactions",
        "infobubbles__infobubblegroups",
        "infobubbles__infobubbleelements",
    }
    for source_path in Path(audit.source.export_root).glob("*.jsonl"):
        table_name = source_path.stem
        normalized = table_name.casefold()
        if normalized.startswith("localization_fsd_"):
            continue
        source_table = source.load(table_name)
        owned = sorted(type_ids & {key for key in source_table if isinstance(key, int)})
        if not owned:
            continue
        if (
            normalized not in target_table_names
            and normalized not in sqlite_table_names
        ):
            unsupported.append(table_name)
            continue
        if normalized in sqlite_table_names:
            continue
        canonical = target_table_names[normalized]
        for key in owned:
            if key not in target.load(canonical):
                _add_record(records, canonical, key)

    memberships: list[MembershipPatch] = []
    source_type_list = source.load("typelist")
    target_type_list = target.load("typelist")
    for key, source_record in source_type_list.items():
        if not isinstance(source_record, dict):
            continue
        target_record = target_type_list.get(key)
        contains_required_identity = any(
            set(source_record.get(field_name, []))
            & (type_ids if "Type" in field_name else group_ids)
            for field_name in (
                "includedTypeIDs",
                "excludedTypeIDs",
                "includedGroupIDs",
                "excludedGroupIDs",
            )
        )
        if contains_required_identity and not isinstance(
            target_record, dict
        ):
            _add_record(records, "typelist", key)
            continue
        if not isinstance(target_record, dict):
            continue
        for field_name in (
            "includedTypeIDs",
            "excludedTypeIDs",
            "includedGroupIDs",
            "excludedGroupIDs",
        ):
            source_values = set(source_record.get(field_name, []))
            target_values = set(target_record.get(field_name, []))
            wanted = (
                (source_values & type_ids)
                if "Type" in field_name
                else (source_values & group_ids)
            )
            additions = sorted(wanted - target_values)
            if additions:
                memberships.append(
                    MembershipPatch(
                        "typelist", key, field_name, additions
                    )
                )
    source_manufacturable = source.load("manufacturableitems")
    target_manufacturable = target.load("manufacturableitems")
    source_manufacturable_record = source_manufacturable.get(
        "ManufacturableItems", []
    )
    target_manufacturable_record = target_manufacturable.get(
        "ManufacturableItems", []
    )
    # JSONL represents singleton values as {"value": ...}; the native root
    # still exposes the sequence directly.
    if isinstance(source_manufacturable_record, dict):
        source_manufacturable_record = (
            source_manufacturable_record.get("value", [])
        )
    if isinstance(target_manufacturable_record, dict):
        target_manufacturable_record = (
            target_manufacturable_record.get("value", [])
        )
    source_values = set(source_manufacturable_record)
    target_values = set(target_manufacturable_record)
    additions = sorted((source_values & type_ids) - target_values)
    if additions:
        memberships.append(
            MembershipPatch(
                "manufacturableitems",
                "ManufacturableItems",
                "value",
                additions,
            )
        )

    sqlite_records: dict[str, set[int]] = {}

    def add_sqlite(table_name: str, keys: Iterable[int]) -> None:
        source_table = source.load(table_name)
        target_table = target.load(table_name)
        for key in keys:
            if key in source_table and key not in target_table:
                sqlite_records.setdefault(table_name, set()).add(key)

    add_sqlite(
        "infobubbles__infobubbletypebonuses", type_ids
    )
    add_sqlite(
        "infobubbles__infobubbletypeelements", type_ids
    )
    add_sqlite(
        "infobubbles__infobubblefactions", faction_ids
    )
    add_sqlite(
        "infobubbles__infobubblegroups", isis_group_ids
    )
    element_ids: set[int] = set()
    for type_id in type_ids:
        value = source.load(
            "infobubbles__infobubbletypeelements"
        ).get(type_id, {})
        if isinstance(value, dict):
            elements = value.get("elements", {})
            if isinstance(elements, dict):
                element_ids.update(
                    int(element)
                    for element in elements.values()
                    if isinstance(element, int)
                )
    add_sqlite(
        "infobubbles__infobubbleelements", element_ids
    )

    message_ids: set[int] = set()
    for table_name, keys in records.items():
        table = source.load(table_name)
        for key in keys:
            message_ids.update(
                _message_ids(table.get(key), source_messages)
            )
    for table_name, keys in sqlite_records.items():
        table = source.load(table_name)
        for key in keys:
            message_ids.update(
                _message_ids(table.get(key), source_messages)
            )

    # Applied once, at the end, rather than at each site that adds a record:
    # a table reaches `records` by several routes and every one of them has to
    # be gated the same way.
    index_cache: dict[str, ResourceIndex | None] = {}

    def _index(client_root: Any) -> ResourceIndex | None:
        key = str(client_root or "")
        if key not in index_cache:
            index_cache[key] = (
                ResourceIndex.load(Path(client_root)) if client_root else None
            )
        return index_cache[key]

    def _reader(client_root: Any) -> Callable[[str], bytes | None]:
        # A comparison needs both clients. Discovery always resolves both on
        # the live path, so this only declines for a synthetic audit that has
        # no client at all -- and then it compares nothing rather than
        # declaring everything identical from one side.
        index = _index(client_root)
        if index is None:
            return lambda name: None

        def read(name: str) -> bytes | None:
            try:
                logical_path = target_profile.table(name).logical_path
                return index.read(index.require(logical_path))[:16]
            except (KeyError, LookupError, OSError):
                return None

        return read

    divergent = schema_divergent_tables(
        sorted(records),
        _reader(getattr(audit.source, "client_root", None)),
        _reader(getattr(audit.target, "client_root", None)),
    )
    for name in divergent:
        records.pop(name, None)

    # Resolved last, from `records` rather than from the `icon_ids` set above,
    # because an icon row reaches the plan by four routes -- a type, a group,
    # an effect, an attribute -- and every one of them owes the same proof.
    def _lookup(client_root: Any) -> Callable[[str], str | None]:
        index = _index(client_root)
        if index is None:
            return lambda path: None

        def find(path: str) -> str | None:
            record = index.get(path)
            return record.logical_path if record is not None else None

        return find

    icon_payloads = resolve_icon_payloads(
        (
            int(value)
            for value in records.get("iconids", ())
            if isinstance(value, int)
        ),
        source_icons,
        _lookup(getattr(audit.source, "client_root", None)),
        _lookup(getattr(audit.target, "client_root", None)),
    )

    # Resolved here rather than in the walk above because a skin's text lives
    # in the client's `.static` cosmetics caches, which are neither client FSD
    # nor one of `sqlite_records` -- `auxiliary.compile_skin_static_caches`
    # writes them, and nothing was telling `compile_localization` about them.
    # Filtered against the source localization on the way in: an ID the source
    # cannot resolve would make `compile_localization` raise, and a skin whose
    # blurb is missing is not a reason to refuse the import.
    skins_in_scope = audit.skins_in_scope
    if skins_in_scope:
        skin_index = _index(getattr(audit.source, "client_root", None))
        if skin_index is not None:
            message_ids.update(
                value
                for value in skin_message_ids(
                    skins_in_scope, read_skin_tables(skin_index)
                )
                if value in source_messages
            )

    return DataMigrationPlan(
        source_build=audit.source.build,
        target_build=audit.target.build,
        ship_type_ids=ship_ids,
        modelled_type_ids=modelled_ids,
        module_type_ids=module_ids,
        dependent_type_ids=sorted(
            type_ids - set(modelled_ids) - set(module_ids)
        ),
        records={
            name: sorted(values, key=lambda value: (str(type(value)), str(value)))
            for name, values in sorted(records.items())
        },
        sqlite_records={
            name: sorted(values)
            for name, values in sorted(sqlite_records.items())
        },
        memberships=memberships,
        message_ids=sorted(message_ids),
        unsupported_source_tables=sorted(set(unsupported)),
        schema_divergent_source_tables=divergent,
        overlays={
            name: values
            for name, values in (
                ("typedogma", sorted(overlay_type_ids)),
                ("dogmaeffects", sorted(overlay_effect_ids)),
            )
            if values
        },
        server_dogma_overlays=server_dogma_overlays,
        dogma_attribute_overlays=dogma_attribute_overlays,
        authored_fit_restrictions=fit_repairs.authored,
        unreachable_fit_restrictions=fit_repairs.unreachable,
        overlay_blocked_type_ids=sorted(overlay_blocked_type_ids),
        icon_payloads=icon_payloads,
    )
