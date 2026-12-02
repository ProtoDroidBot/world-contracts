"""SKINs for the hulls this import installs.

A skin is the one thing in scope whose four records land in three different
stores, and knowing which is which is most of the work:

- `skins` and `skinmaterials` are **not client FSD**. EveJS reads its cosmetics
  from a generated `shipCosmeticsCatalog` root under `gameStore/data/`, built
  once by DatabaseCreator from the SDE's `skins`/`skinMaterials`/`skinLicenses`
  JSONL. On the client the same three tables are `.static` caches rather than
  `.fsdbinary`, so `resource_index.fsd_records` does not see them and they are
  absent from the JSONL export. They come through
  `elysian_fsd.native_export.read_static_cache`, exactly as `fighter_abilities`
  reads its two.
- `skinlicenses` needs the same treatment, plus a category-91 `types` row per
  licence so the licence can exist as an item somebody can hold.
- `graphicmaterialsets` **is** client FSD, and rides the ordinary transplant.

The server catalogue is not the whole of it. The client keeps its *own* copy of
those first three tables and resolves a skin ID against them before it will
draw anything, so a catalogue entry with no client row is not a skin that fails
to appear -- it is `cosmeticsSvc._CreateFirstPartySkinDataFromID` raising
`KeyError: 'No Static Data'` and taking the whole Personalization panel with it.
The client's browse list is the `typeID.<hull>` bucket of `skins.static`'s index
table and nothing else, which is why an imported hull offers no SKINs even
though the server knows five. `client_cache_rows` and `static_cache_index_rows`
below are the client half; `auxiliary.py` compiles and stages it.

Why this is worth doing at all is narrower than it first looks. Against build
3396210 the Tranquility SDE already carries 667 Serenity-exclusive skins, and
`buildShipCosmeticsCatalog` does not filter on `visibleSerenity`, so those are
already in the target with their licences in `itemTypes` and their material
sets in the target client. No skin in that SDE names a type the target lacks.
The gap is exactly the skins for Serenity's own hulls, and on build 3416949
that is 38 skins across 10 hulls -- not the 7019-row table it sits inside.

A skin DOES need art, and this said it did not. A `graphicmaterialsets` row is
four colours plus up to eight names, and each of those names is a `.black`
file: `sofFactionName`, `sofPatternName`, `material1..4` and
`custommaterial1..2`. `sof.material_set_roots` walks all eight for a hull and
for a skin alike; staging only the faction is what handed the client Crescent
Bloody Moon pointing at a pattern and two materials nobody had put there.

A name that resolves in neither build is a warning rather than a blocker -- the
hull renders in its default livery -- because refusing a hull over one of its
paint jobs would trade a working ship for a cosmetic.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from typing import Any

from elysian_fsd.native_export import read_static_cache

from .models import SkinAudit


SKIN_CATEGORY_ID = 91
SKINS_LOGICAL_PATH = "res:/staticdata/skins.static"
LICENSES_LOGICAL_PATH = "res:/staticdata/skinlicenses.static"
MATERIALS_LOGICAL_PATH = "res:/staticdata/skinmaterials.static"
DOCUMENT_NAME = "shipCosmeticsCatalog"


class SkinImportError(RuntimeError):
    """A skin this import carries cannot be installed."""


def read_skin_tables(index: Any) -> dict[str, dict[int, Any]]:
    """The three cosmetics caches from one client, keyed by integer ID.

    `read_static_cache` returns string keys because that is what SQLite stores.
    Every caller here wants type IDs, so the conversion happens once, at the
    edge, rather than at each of the four places that would otherwise do it.
    """

    tables: dict[str, dict[int, Any]] = {}
    for name, logical in (
        ("skins", SKINS_LOGICAL_PATH),
        ("skinLicenses", LICENSES_LOGICAL_PATH),
        ("skinMaterials", MATERIALS_LOGICAL_PATH),
    ):
        rows = read_static_cache(index, logical)
        tables[name] = {int(key): value for key, value in rows.items()}
    return tables


def _licenses_by_skin(rows: dict[int, Any]) -> dict[int, list[int]]:
    grouped: dict[int, list[int]] = {}
    for key, row in rows.items():
        skin_id = int(row.get("skinID") or 0)
        if not skin_id:
            continue
        licence = int(row.get("licenseTypeID") or key)
        grouped.setdefault(skin_id, []).append(licence)
    return {skin: sorted(set(values)) for skin, values in grouped.items()}


def audit_skins(
    source_tables: dict[str, dict[int, Any]],
    target_tables: dict[str, dict[int, Any]],
    hull_type_ids: set[int],
    target_material_set_ids: set[int],
    source_material_sets: dict[int, Any],
    sof_faction_resolves: Callable[[str], bool],
    target_hull_type_ids: frozenset[int] | set[int] = frozenset(),
) -> list[SkinAudit]:
    """Every source skin that dresses a hull either build has.

    Reached backwards from the skin's own `types` list, because a hull's record
    never names what paints it -- the same shape as `hull_restricted_type_ids`,
    and followed no further. A skin is not a root and this is the only way in.

    Two grounds, recorded on `origins` because a skin can stand on both:

    - **`imported-hull`** -- the hull is one of `hull_type_ids`, the hulls this
      import installs. The original ground.
    - **`target-hull`** -- the hull is one the target already has AND the
      target has no row for this skin at all. That second condition is what
      keeps this to the 150 the target lacks rather than the 667
      Serenity-exclusive skins the Tranquility SDE already ships: a skin the
      target has is a skin it has, whoever else also has it.

    Both hull sets are passed rather than re-derived. Scope belongs to
    `ImportAudit`, and a second place that decided which hulls are in play
    would be a second place that could disagree with it. Whether the
    target-hull ground is actually *taken* is decided later still, by
    `ImportAudit.skins_in_scope`; measuring it costs nothing and a window that
    cannot count them cannot offer the switch.
    """

    source_skins = source_tables["skins"]
    source_materials = source_tables["skinMaterials"]
    licences = _licenses_by_skin(source_tables["skinLicenses"])
    target_skins = target_tables["skins"]

    audited: list[SkinAudit] = []
    for skin_id in sorted(source_skins):
        row = source_skins[skin_id]
        dressed = {int(value) for value in (row.get("types") or [])}
        ships = sorted(dressed & set(hull_type_ids))
        # A skin the target already carries stands on no target-hull ground,
        # however many of the target's hulls it names. The target has it.
        target_hulls = (
            []
            if skin_id in target_skins
            else sorted(dressed & set(target_hull_type_ids))
        )
        if not ships and not target_hulls:
            continue
        origins = [
            *(["imported-hull"] if ships else []),
            *(["target-hull"] if target_hulls else []),
        ]

        material_id = int(row.get("skinMaterialID") or 0) or None
        material = source_materials.get(material_id) if material_id else None
        set_id = int(material.get("materialSetID") or 0) or None if material else None
        material_set = source_material_sets.get(set_id) if set_id else None
        faction = (material_set or {}).get("sofFactionName") or None

        warnings: list[str] = []
        blockers: list[str] = []

        # A skin the target already has is not a collision and not work: the
        # two builds agreeing about a shared row is the ordinary case, and the
        # catalogue is keyed by skin ID so writing it twice would change
        # nothing. Only a disagreement is worth saying anything about.
        if skin_id in target_skins and target_skins[skin_id] != row:
            warnings.append(
                "the target already has skin "
                f"{skin_id} with a different record; the imported one wins"
            )

        if material_id and material is None:
            blockers.append(
                f"skin material {material_id} is missing from the source client"
            )
        if material and set_id is None:
            blockers.append(
                f"skin material {material_id} names no material set"
            )
        if set_id is not None and material_set is None:
            blockers.append(
                f"material set {set_id} is missing from the source client"
            )

        resolved = True
        if faction is not None and not sof_faction_resolves(faction):
            resolved = False
            warnings.append(
                f"SOF faction {faction!r} does not resolve in the target; "
                "the hull will render in its default livery"
            )

        audited.append(
            SkinAudit(
                skin_id=skin_id,
                internal_name=str(row.get("internalName") or ""),
                skin_material_id=material_id,
                material_set_id=set_id,
                ship_type_ids=ships,
                target_hull_type_ids=target_hulls,
                origins=origins,
                is_structure_skin=bool(row.get("isStructureSkin")),
                license_type_ids=licences.get(skin_id, []),
                sof_faction_name=faction,
                sof_race_hint=(material_set or {}).get("sofRaceHint") or None,
                material_set_is_new=(
                    set_id is not None and set_id not in target_material_set_ids
                ),
                sof_faction_resolved=resolved,
                warnings=warnings,
                blockers=blockers,
            )
        )
    return audited


#: How each `.static` derives its `indexes` table from its own `cache` rows.
#:
#: A bucket key is `<name>.<value>` and the row is the cache key it points at.
#: Three shapes, and the names are not always the field names -- a skin's hull
#: bucket is `typeID` off the `types` list, and its three flags are spelled
#: `CCP`/`SERENITY`/`TRANQUILITY` off `allowCCPDevs`/`visibleSerenity`/
#: `visibleTranquility`. A field the row omits contributes no bucket, which is
#: how only 987 of 6955 skins carry an `isStructureSkin` entry.
#:
#: This is read off the target's files rather than documentation, so it is
#: checked against them: `verify_static_cache_indexes` recomputes every bucket
#: from every existing row and refuses a mismatch. A client build that indexed
#: differently would fail the compile instead of shipping a skin the browse
#: list cannot find.
STATIC_CACHE_INDEX_SPECS: dict[str, tuple[tuple[str, str, bool], ...]] = {
    # (bucket name, row field, whether the field holds a list)
    "skins": (
        ("typeID", "types", True),
        ("skinMaterialID", "skinMaterialID", False),
        ("CCP", "allowCCPDevs", False),
        ("SERENITY", "visibleSerenity", False),
        ("TRANQUILITY", "visibleTranquility", False),
        ("isStructureSkin", "isStructureSkin", False),
    ),
    "skinLicenses": (("skinID", "skinID", False),),
    "skinMaterials": (("skinMaterialID", "skinMaterialID", False),),
}

#: The three caches by the logical path each is stored under.
CLIENT_CACHE_LOGICAL_PATHS: dict[str, str] = {
    "skins": SKINS_LOGICAL_PATH,
    "skinLicenses": LICENSES_LOGICAL_PATH,
    "skinMaterials": MATERIALS_LOGICAL_PATH,
}


def _bucket_value(value: Any) -> str:
    """A field value as the index table spells it.

    Booleans are `True`/`False` rather than JSON's `true`/`false`, because the
    client writes these keys from Python and `str(True)` is what it gets.
    """

    if isinstance(value, bool):
        return "True" if value else "False"
    return str(value)


def static_cache_index_rows(
    table: str, key: str, row: dict[str, Any]
) -> list[tuple[str, str]]:
    """Every `indexes` row one `cache` row is responsible for."""

    rows: list[tuple[str, str]] = []
    for bucket, field, is_list in STATIC_CACHE_INDEX_SPECS[table]:
        if field not in row or row[field] is None:
            continue
        values = row[field] if is_list else [row[field]]
        for value in values:
            rows.append((f"{bucket}.{_bucket_value(value)}", key))
    return rows


def verify_static_cache_indexes(
    table: str,
    cache_rows: dict[str, dict[str, Any]],
    index_rows: Iterable[tuple[str, str]],
) -> None:
    """Refuse a spec that does not reproduce the file it was read from."""

    expected: Counter[tuple[str, str]] = Counter()
    for key, row in cache_rows.items():
        expected.update(static_cache_index_rows(table, key, row))
    actual: Counter[tuple[str, str]] = Counter(index_rows)
    if expected != actual:
        surplus = sorted((actual - expected).elements())[:5]
        missing = sorted((expected - actual).elements())[:5]
        raise SkinImportError(
            f"{table}.static indexes are not the ones this importer knows how "
            f"to write (unexpected {surplus}, absent {missing})"
        )


def client_cache_rows(
    skins: Iterable[SkinAudit],
    source_tables: dict[str, dict[int, Any]],
) -> dict[str, dict[str, dict[str, Any]]]:
    """The rows the client's three caches are missing, keyed as SQLite has them.

    Two of the three are copied as Serenity wrote them. The skin row is not,
    and both departures are the ones the catalogue already makes:

    - **`types` is the narrowed list.** A partial import installs some of a
      skin's hulls, and this list is what the browse panel reads to decide
      which hull offers it. The catalogue writes `skin.ship_type_ids` for the
      same reason.
    - **`visibleTranquility` is forced true.** This is the one authored value
      on this path, in the same spirit as re-homing a fit restriction into a
      slot the target can read. Every Serenity skin ships
      `visibleSerenity: true, visibleTranquility: false`, and the target is a
      Tranquility client that files those rows into the `TRANQUILITY.False`
      bucket and never looks at them again. Copying the flag verbatim would
      stage all four records correctly and still show the player nothing.
      `visibleSerenity` is left alone: it is where the row came from, and
      nothing in the target reads it.
    """

    rows: dict[str, dict[str, dict[str, Any]]] = {
        "skins": {},
        "skinLicenses": {},
        "skinMaterials": {},
    }
    for skin in skins:
        source_row = source_tables["skins"].get(skin.skin_id)
        if source_row is None:
            raise SkinImportError(
                f"skin {skin.skin_id} is missing from the source client"
            )
        # Rebuilt through the source row's own key order so an imported record
        # is shaped like one the client shipped.
        rows["skins"][str(skin.skin_id)] = {
            **source_row,
            "types": list(skin.ship_type_ids),
            "visibleTranquility": True,
        }

        for licence_type_id in skin.license_type_ids:
            licence = source_tables["skinLicenses"].get(licence_type_id)
            if licence is None:
                raise SkinImportError(
                    f"skin licence {licence_type_id} is missing from the "
                    "source client"
                )
            rows["skinLicenses"][str(licence_type_id)] = dict(licence)

        if skin.skin_material_id:
            material = source_tables["skinMaterials"].get(skin.skin_material_id)
            if material is None:
                raise SkinImportError(
                    f"skin material {skin.skin_material_id} is missing from "
                    "the source client"
                )
            rows["skinMaterials"][str(skin.skin_material_id)] = dict(material)
    return rows


#: Which fields in the three cosmetics caches hold a localization message ID.
#:
#: Spelled out rather than sniffed. `data.py::_message_ids` recognises an ID by
#: its field name ending in `ID`, and `skinDescription` does not -- so the
#: generic walk would carry a material's `displayNameID` and silently drop
#: every skin blurb. A licence row carries no text at all.
CACHE_MESSAGE_ID_FIELDS: dict[str, tuple[str, ...]] = {
    "skins": ("skinDescription",),
    "skinLicenses": (),
    "skinMaterials": ("displayNameID",),
}


def skin_message_ids(
    skins: Iterable[SkinAudit],
    source_tables: dict[str, dict[int, Any]],
) -> set[int]:
    """Every localization message the imported skin rows point at.

    These caches are neither client FSD nor one of the SQLite tables the
    migration plan lists, so the plan's own message walk never reaches them
    and the first import to ship skins installed 181 of its 188 with the
    client rendering `[no messageID: N]` where the name should be. A skin's
    name is its *material's* `displayNameID`, which is why this reaches
    through `skinMaterialID` rather than reading the skin row alone.

    Returned unfiltered. Whether a message exists in the source localization
    is the caller's question, because it is the caller that knows which
    localization it is about to compile against.
    """

    wanted: set[int] = set()
    for skin in skins:
        rows = [("skins", source_tables["skins"].get(skin.skin_id))]
        if skin.skin_material_id:
            rows.append(
                (
                    "skinMaterials",
                    source_tables["skinMaterials"].get(skin.skin_material_id),
                )
            )
        for table, row in rows:
            for field_name in CACHE_MESSAGE_ID_FIELDS[table]:
                value = (row or {}).get(field_name)
                if isinstance(value, int) and not isinstance(value, bool) and value:
                    wanted.add(int(value))
    return wanted


def rows_to_write(
    table: str,
    wanted: dict[str, dict[str, Any]],
    existing_keys: Iterable[str],
) -> dict[str, dict[str, Any]]:
    """Which of the rows this import carries the target's cache should take.

    One rule per table, and they differ because the tables mean different
    things:

    - A **skin** row is replaced. The audit has already decided this and warned
      about it, and the row carries the narrowed `types` list, so the copy this
      import computed is the one that must win.
    - A **licence** or **material** the target already has is left alone. A
      material shared between a Serenity skin and a Tranquility one is reuse
      rather than a collision -- the same reading `shared_record_blocker` gives
      a shared graphic -- and rewriting it would repaint the target's own skins
      to fix ours.
    """

    if table == "skins":
        return dict(wanted)
    existing = set(existing_keys)
    return {key: row for key, row in wanted.items() if key not in existing}


def _sorted_unique(values: Iterable[int]) -> list[int]:
    return sorted({int(value) for value in values})


def _merge_into(entry: dict[str, Any], field: str, values: Iterable[int]) -> None:
    entry[field] = _sorted_unique([*entry.get(field, []), *values])


def _english(message_id: Any, messages: dict[int, str]) -> str | None:
    """A `typeNameID`/`groupNameID` as the plain string the document holds.

    The client keeps these as message IDs where the SDE keeps resolved text,
    so the resolution that DatabaseCreator never has to do happens here.
    """

    if message_id is None:
        return None
    return messages.get(int(message_id)) or None


def _localized(message_id: Any, messages: dict[int, str]) -> dict[str, str] | None:
    """A message ID as the `{"en": ...}` shape DatabaseCreator writes.

    The client stores only the ID; the SDE a database rebuild reads stores the
    resolved string. Resolving here is what keeps an imported entry
    indistinguishable from a regenerated one -- the same standard
    `fighter_abilities` holds itself to.
    """

    if message_id is None:
        return None
    text = messages.get(int(message_id))
    return {"en": text} if text else None


def install_skin_catalog(
    document: dict[str, Any],
    skins: Iterable[SkinAudit],
    source_tables: dict[str, dict[int, Any]],
    source_types: dict[int, Any],
    source_groups: dict[int, Any],
    messages: dict[int, str],
) -> dict[str, int]:
    """Merge the imported skins into an existing `shipCosmeticsCatalog`.

    **Merged, never rebuilt.** The document already indexes the target's own
    6955 skins, including the 667 Serenity-exclusive ones the Tranquility SDE
    ships anyway, and regenerating it from what this import happens to carry
    would silently drop every one of them. So this follows the same two
    restraints as the `structureState.js` catalogue sweep:

    - **It only adds.** A skin ID already present is replaced, because that is
      this import declaring authority over a record it carries; but the four
      indexes are merged into rather than reassigned, so a material or a hull
      that other skins also point at keeps their entries.
    - **It does not prune.** A rollback restores the whole document from the
      baseline anyway, so there is nothing here that needs to reverse itself.

    `counts` is recomputed from the merged indexes rather than incremented,
    because the increment would be wrong exactly when a skin was replaced.
    """

    skins = list(skins)
    licence_rows = source_tables["skinLicenses"]
    material_rows = source_tables["skinMaterials"]
    skin_rows = source_tables["skins"]
    licences_by_skin: dict[int, list[dict[str, Any]]] = {}
    for key, row in licence_rows.items():
        skin_id = int(row.get("skinID") or 0)
        if skin_id:
            licences_by_skin.setdefault(skin_id, []).append({**row, "_key": key})

    by_skin = document.setdefault("skinsBySkinID", {})
    by_ship = document.setdefault("shipTypesByTypeID", {})
    by_material = document.setdefault("materialsByMaterialID", {})
    by_licence = document.setdefault("licenseTypesByTypeID", {})

    def _licence_summary(
        row: dict[str, Any], skin_row: dict[str, Any] | None, with_skin: bool
    ) -> dict[str, Any]:
        licence_type_id = int(row.get("licenseTypeID") or row.get("_key") or 0)
        type_row = source_types.get(licence_type_id) or {}
        group_id = int(type_row.get("groupID") or 0)
        group_row = source_groups.get(group_id) or {}
        base = {
            "licenseTypeID": licence_type_id,
            "duration": int(row.get("duration", -1)),
            "isSingleUse": row.get("isSingleUse") is True,
            "typeName": _english(type_row.get("typeNameID"), messages),
            # The client writes `published` as 0/1 where the SDE writes a
            # boolean, so this is truthiness rather than an identity check --
            # `is True` against a 1 would report every licence unpublished.
            "published": bool(type_row.get("published")),
            "groupID": group_id,
            "groupName": _english(group_row.get("groupNameID"), messages),
            "groupPublished": bool(group_row.get("published")),
        }
        if not with_skin:
            return base
        return {
            "licenseTypeID": licence_type_id,
            "skinID": int(row.get("skinID") or 0),
            "skinMaterialID": (
                int(skin_row.get("skinMaterialID") or 0) or None
                if skin_row
                else None
            ),
            "internalName": (skin_row or {}).get("internalName") or "",
            "shipTypeIDs": _sorted_unique((skin_row or {}).get("types") or []),
            "duration": base["duration"],
            "typeName": base["typeName"],
            "published": base["published"],
            "groupID": base["groupID"],
            "groupName": base["groupName"],
            "groupPublished": base["groupPublished"],
            "isSingleUse": base["isSingleUse"],
            "missingSkinDefinition": skin_row is None,
        }

    for skin in skins:
        skin_row = skin_rows.get(skin.skin_id) or {}
        material_row = (
            material_rows.get(skin.skin_material_id)
            if skin.skin_material_id
            else None
        )
        material_record = (
            {
                "skinMaterialID": skin.skin_material_id,
                "displayNameID": (
                    int(material_row["displayNameID"])
                    if material_row.get("displayNameID") is not None
                    else None
                ),
                "materialSetID": skin.material_set_id or 0,
                "displayName": _localized(
                    material_row.get("displayNameID"), messages
                ),
            }
            if material_row
            else None
        )
        rows = licences_by_skin.get(skin.skin_id, [])
        rows.sort(key=lambda row: int(row.get("licenseTypeID") or row["_key"]))

        # `ship_type_ids` rather than the source row's `types`: a partial
        # import narrows it, and the catalogue is what indexes which hull
        # wears this skin.
        by_skin[str(skin.skin_id)] = {
            "skinID": skin.skin_id,
            "internalName": skin.internal_name,
            "skinMaterialID": skin.skin_material_id,
            "material": material_record,
            "shipTypeIDs": list(skin.ship_type_ids),
            "licenseTypeIDs": list(skin.license_type_ids),
            "licenseTypes": [
                _licence_summary(row, skin_row, False) for row in rows
            ],
            "allowCCPDevs": skin_row.get("allowCCPDevs") is True,
            "skinDescription": _localized(
                skin_row.get("skinDescription"), messages
            ),
            "visibleSerenity": skin_row.get("visibleSerenity") is True,
            "visibleTranquility": skin_row.get("visibleTranquility") is True,
        }

        for row in rows:
            licence_type_id = int(row.get("licenseTypeID") or row["_key"])
            by_licence[str(licence_type_id)] = _licence_summary(
                row, skin_row, True
            )

        if skin.skin_material_id:
            material_entry = by_material.setdefault(
                str(skin.skin_material_id),
                {
                    "skinMaterialID": skin.skin_material_id,
                    "displayNameID": (material_record or {}).get("displayNameID"),
                    "materialSetID": skin.material_set_id or 0,
                    "skinIDs": [],
                    "shipTypeIDs": [],
                    "licenseTypeIDs": [],
                    "displayName": (material_record or {}).get("displayName"),
                },
            )
            _merge_into(material_entry, "skinIDs", [skin.skin_id])
            _merge_into(material_entry, "shipTypeIDs", skin.ship_type_ids)
            _merge_into(material_entry, "licenseTypeIDs", skin.license_type_ids)

        for ship_type_id in skin.ship_type_ids:
            ship_entry = by_ship.setdefault(
                str(ship_type_id),
                {
                    "typeID": ship_type_id,
                    "skinIDs": [],
                    "materialIDs": [],
                    "licenseTypeIDs": [],
                },
            )
            _merge_into(ship_entry, "skinIDs", [skin.skin_id])
            if skin.skin_material_id:
                _merge_into(ship_entry, "materialIDs", [skin.skin_material_id])
            _merge_into(ship_entry, "licenseTypeIDs", skin.license_type_ids)

    document["counts"] = {
        "skins": len(by_skin),
        "shipTypes": len(by_ship),
        "materials": len(by_material),
        "licenseTypes": len(by_licence),
    }
    return {
        "skins": len(skins),
        "licenseTypes": len(
            {licence for skin in skins for licence in skin.license_type_ids}
        ),
        "shipTypes": len({hull for skin in skins for hull in skin.ship_type_ids}),
    }
