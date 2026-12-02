"""Serenity fitting rules, installed as a removable EveJS layer.

Importing Serenity's Colossus hulls brings the data across; it does not make a
turret fit. That needs one rule in EveJS's own dogma pass, which upstream does
not have and which this module splices in beside the rest of the bundle. The
rule, the measurements behind it and the fixture that holds it are documented in
``docs/SERENITY-SPRINGBOARD.md`` in the Living Universe tree — read that before
changing the payload below.

In one paragraph: a Colossus hull carries ``ColossusRoleBonus1Springboard``
(attribute 5550) at -99 and pre-assigns it, through a
``LocationRequiredSkillModifier`` keyed on a named capital turret skill, onto
every fitted item requiring that skill. Effect 11933 on the turret then
post-percents the turret's own ``power`` by whatever 5550 holds: 137,500 MW
becomes 1,375, against the Crescent's 14,755. Stage one already works on stock
EveJS. Stage two does not, because
``applySelfAdditiveModifiersFromLocationSources`` admitted a self-modifier row
only at ModAdd, and Serenity's is the same shape at PostPercent.

The patch replaces that operation test with the property the operation was
standing in for — *the source attribute no longer reads the value the module's
own type declares, so a location pass must have written it* — and widens to
PostPercent and no further.

This lives here rather than in ``elysian_item_forge.server_runtime`` because
only a Serenity import needs it. On stock data the widened gate admits no
additional row anywhere, but Item Forge has no reason to carry the rule and no
test asserting that, so it does not install it.

The same fitting snapshot also used to discard the Stellian's ``charID``
``maxActiveDrones`` modifiers. The second rule below materializes EveJS's
existing five-drone fallback and admits only character-domain item modifiers
whose destination is that one attribute. This covers the hull and its online
Drone Link Augmentor without projecting unrelated character effects onto a
ship.

A third rule is not about fitting at all, and lives here because this is the
one adapter that splices EveJS server source: ``structureState.js`` seeds its
``structureTypes`` catalogue once, from the category-65 static rows, and never
looks at the static table again. A server that booted before the import has a
catalogue frozen at that moment, so every Serenity citadel and engineering
complex is refused at deployment with "That structure type is not supported by
the current deployment service." The patch reconciles the catalogue against the
static table on every cold cache.

A fourth rule is about fitting again, and it is one number. EveJS reads a
module's ship-type restriction out of ``canFitShipType1..12``, which is the
whole of Tranquility's table; Serenity's runs to 20 and its Upwell service
modules use it. ``Standup Market Hub I`` names seventeen structures, eleven of
them Tranquility's own, so on the target the readable range is full before the
imported citadels are reached and the module refuses them. Raising the count to
20 -- and importing the ``canFitShipType13..20`` definitions, which is the data
half in ``data.fit_slot_attributes`` -- is what gives them somewhere to go. On a
tree with no Serenity import the widened range admits no additional value,
because an attribute name the dogma table does not define reads as absent.

Unlike the Item Forge adapter, a moved hook site does not refuse the import.
Everything else in a Serenity bundle is still valid. The adapter returns a
warning beside any payloads it could safely build, and every caller surfaces
those warnings.
"""

from __future__ import annotations

from pathlib import Path

# The end-of-line-agnostic splicing kit, shared with the Item Forge adapter
# rather than reimplemented. EveJS source is mixed CRLF/LF and its own eol-guard
# rejects a re-encoded file, so an inserted line has to take the ending of the
# line it follows — there must be exactly one implementation of that, and it is
# the one Item Forge's release-compatibility lane already exercises.
from elysian_item_forge.server_runtime import (
    ServerRuntimeAdapterError,
    _local_newline,
    _matches,
    _prepend_block,
    _replace_once,
    _verify_symbols,
    is_public_evejs_server,
)


# The dogma pass this rule belongs to, relative to the EveJS ``server``
# directory.
FITTING_RELATIVE_PARTS = ("src", "services", "fitting", "liveFittingState.js")
DRONE_DOGMA_RELATIVE_PARTS = ("src", "services", "drone", "droneDogma.js")
STRUCTURE_STATE_RELATIVE_PARTS = (
    "src",
    "services",
    "structure",
    "structureState.js",
)

# Releases whose ``liveFittingState.js`` was checked against the anchors below.
# 0.12.3.1 and 0.12.6 are deliberately absent: the anchors were only read
# against 0.12.7, and claiming otherwise would put a version number behind a
# check nobody ran. 0.12.7.1 ships both this file and ``structureState.js``
# byte-identical to 0.12.7, so it inherits that reading rather than claiming a
# separate one.
VERIFIED_EVEJS_RELEASES = ("v0.12.7", "v0.12.7.1")

# The sentinel a patched file carries, so a re-apply over an already-patched
# tree is a no-op rather than a second splice.
SENTINEL = "ELYSIAN_SERENITY_SPRINGBOARD_V1"
DRONE_CAP_SENTINEL = "ELYSIAN_SERENITY_DRONE_CAP_V1"
DRONE_CONSUMER_SENTINEL = "ELYSIAN_SERENITY_DRONE_CAP_CONSUMER_V1"
STRUCTURE_CATALOGUE_SENTINEL = "ELYSIAN_SERENITY_STRUCTURE_CATALOGUE_V1"

# The project ID of the patch-only layer in ``server_patches.py``. It lives
# here, beside the rules it installs, so that a reader of an ownership record
# and the GUI's status line can name it without importing the deployment stack.
SERVER_PATCH_PROJECT_ID = "serenity-server-fitting-rules"

SERVER_PATCH_LABELS = {
    "turret-fitting": "Colossus turret fitting",
    "stellian-drone-cap": "Stellian active-drone cap",
    "off-grid-drone-cap": "Off-grid mining-drone cap",
    "structure-catalogue": "Structure deployment catalogue",
    "fit-slot-range": "Structure service module fitting slots",
}


# The operation test being replaced, verbatim from stock 0.12.7. Anchoring on
# the whole block rather than the one `DOGMA_OP_MOD_ADD` line is deliberate: the
# line alone appears elsewhere in the file, and a partial match here would write
# a broken conditional into a server that boots.
_SELF_MODIFIER_FILTER = '''      if (
        !modifierInfo ||
        String(modifierInfo.func || "") !== "ItemModifier" ||
        String(modifierInfo.domain || "") !== "itemID" ||
        toInt(modifierInfo.operation, -1) !== DOGMA_OP_MOD_ADD
      ) {
        continue;
      }
      const value = toFiniteNumber(
        attributes[toInt(modifierInfo.modifyingAttributeID, 0)],
        NaN,
      );
      if (!Number.isFinite(value) || value === 0) {
        continue;
      }
'''

_SELF_MODIFIER_FILTER_PATCHED = '''      if (
        !modifierInfo ||
        String(modifierInfo.func || "") !== "ItemModifier" ||
        String(modifierInfo.domain || "") !== "itemID"
      ) {
        continue;
      }
      const modifyingAttributeID = toInt(modifierInfo.modifyingAttributeID, 0);
      const value = toFiniteNumber(attributes[modifyingAttributeID], NaN);
      if (!Number.isFinite(value) || value === 0) {
        continue;
      }
      // ELYSIAN_SERENITY_SPRINGBOARD_V1
      const operation = toInt(modifierInfo.operation, -1);
      if (
        operation !== DOGMA_OP_MOD_ADD &&
        !(
          operation === DOGMA_OP_POST_PERCENT &&
          locationPassRewroteItemAttribute(moduleItem, modifyingAttributeID, value)
        )
      ) {
        continue;
      }
'''

_SELF_MODIFIER_FUNCTION = (
    "\nfunction applySelfAdditiveModifiersFromLocationSources("
    "attributes, moduleItem) {"
)

_HELPER = r'''// ELYSIAN_SERENITY_SPRINGBOARD_V1
// Did something outside this module put `attributeID` where it now stands?
//
// The map handed to `applySelfAdditiveModifiersFromLocationSources` starts as a
// clone of the module's own declared attributes, so an attribute reading
// anything other than its declared value was written by one of the passes that
// ran in between — the hull, skill, subsystem and fitted-module location passes.
// That is the whole safety argument for re-running a self-modifier off it, so
// the comparison is against the item's own baseline including its mutaplasmid
// overrides, not against the bare type: an abyssal module's rolled attribute is
// shipped data too, and reading it as "something changed this" would fire a
// self-modifier the SDE has already baked in.
//
// An attribute the type never declares at all counts as changed once it holds a
// finite value, since only a pass can have put one there.
//
// The widening this gates is to PostPercent and no further, because that is the
// operation the risk was measured on. 53 self `itemID` PostPercent rows exist in
// the SDE; 49 are overload (effectCategoryID 5) and never reach here, being
// non-passive. The four passive ones are 253 and 254 — the Barrage damage and
// falloff mutators, reading attributes 324 and 325 — plus 4984 (1821) and 5874
// (807). Nothing in the SDE writes 324 or 325 at all, so neither ever holds a
// value to apply; 807 is written only by effect 1282 at domain `shipID` and 1821
// only by 4985 on a skill, and neither is a location pass writing onto a fitted
// module. All four stay skipped. Admitting every operation would not be safe:
// effect 253's *other* row pre-assigns the turret's live `damageMultiplier` onto
// attribute 326, and a hull that bonuses damage multiplier is exactly a location
// pass changing it. That row has never run here.
function locationPassRewroteItemAttribute(moduleItem, attributeID, liveValue) {
  if (attributeID <= 0) {
    return false;
  }

  const overrides = getDynamicItemAttributeOverrides(moduleItem);
  const declaredValue = Object.prototype.hasOwnProperty.call(overrides, attributeID)
    ? toFiniteNumber(overrides[attributeID], NaN)
    : toFiniteNumber(
      getNormalizedTypeAttributeMap(
        getDynamicItemSourceTypeID(moduleItem) || toInt(moduleItem.typeID, 0),
      )[attributeID],
      NaN,
    );

  return !Number.isFinite(declaredValue) || declaredValue !== liveValue;
}

'''

_SHIP_SELF_MODIFIER_FUNCTION = (
    "\nfunction collectShipTypeSelfModifiers(attributes, shipTypeID) {"
)

_SHIP_SELF_MODIFIER_APPEND = '''  appendDirectModifierEntries(
    modifierEntries,
    attributes,
    getTypeEffectRecords(shipTypeID),
    "ship",
    {
      allowedDomains: new Set(["shipID", "itemID"]),
      allowedFuncs: new Set(["ItemModifier"]),
      stackingPenalized: false,
    },
  );
  return modifierEntries;
'''

_SHIP_SELF_MODIFIER_APPEND_PATCHED = '''  const shipEffectRecords = getTypeEffectRecords(shipTypeID);
  appendDirectModifierEntries(
    modifierEntries,
    attributes,
    shipEffectRecords,
    "ship",
    {
      allowedDomains: new Set(["shipID", "itemID"]),
      allowedFuncs: new Set(["ItemModifier"]),
      stackingPenalized: false,
    },
  );
  appendMaxActiveDroneModifierEntries(
    modifierEntries,
    attributes,
    shipEffectRecords,
    "ship",
  );
  return modifierEntries;
'''

_PASSIVE_MODIFIER_APPEND = '''    appendDirectModifierEntries(
      modifiers,
      activeSelfModifierEffectsByItemID
        ? applyActiveSelfModifiersToSourceAttributes(
          sourceAttributes,
          activeSelfModifierEffectsByItemID.get(toInt(item && item.itemID, 0)),
        )
        : sourceAttributes,
      passiveSourceEffects,
      "fittedModule",
    );
'''

_PASSIVE_MODIFIER_APPEND_PATCHED = '''    const projectedSourceAttributes = activeSelfModifierEffectsByItemID
      ? applyActiveSelfModifiersToSourceAttributes(
        sourceAttributes,
        activeSelfModifierEffectsByItemID.get(toInt(item && item.itemID, 0)),
      )
      : sourceAttributes;
    appendDirectModifierEntries(
      modifiers,
      projectedSourceAttributes,
      passiveSourceEffects,
      "fittedModule",
    );
    appendMaxActiveDroneModifierEntries(
      modifiers,
      projectedSourceAttributes,
      passiveSourceEffects,
      "fittedModule",
    );
'''

_DRONE_CAP_BASE = '''  for (const [attributeID, value] of Object.entries(baseAttributeOverrides)) {
    derivedAttributes[attributeID] = value;
  }
  const passiveAttributeModifierEntries =
'''

_DRONE_CAP_BASE_PATCHED = '''  for (const [attributeID, value] of Object.entries(baseAttributeOverrides)) {
    derivedAttributes[attributeID] = value;
  }
  ensurePilotDroneCapBase(derivedAttributes);
  const passiveAttributeModifierEntries =
'''

_DRONE_CAP_HELPER = r'''// ELYSIAN_SERENITY_DRONE_CAP_V1
// EveJS's drone consumers already use five when the fitting snapshot omits the
// pilot-owned cap. Put that same base into the snapshot before modifiers run so
// hull and fitted-module bonuses have a value to add to.
function ensurePilotDroneCapBase(attributes) {
  const maxActiveDronesAttributeID =
    getAttributeIDByNames("maxActiveDrones") || 352;
  if (!Number.isFinite(
    toFiniteNumber(attributes[maxActiveDronesAttributeID], NaN)
  )) {
    attributes[maxActiveDronesAttributeID] = 5;
  }
}

// `charID` is broad. Only this attribute is known to belong in a ship fitting
// snapshot, so filter by the destination before handing the rows to the normal
// modifier collector.
function appendMaxActiveDroneModifierEntries(
  destination,
  sourceAttributes,
  sourceEffects,
  sourceKind,
) {
  const maxActiveDronesAttributeID =
    getAttributeIDByNames("maxActiveDrones") || 352;
  const matchingEffects = [];
  for (const effectRecord of Array.isArray(sourceEffects) ? sourceEffects : []) {
    const modifierInfo = (effectRecord.modifierInfo || []).filter((modifier) => (
      modifier &&
      String(modifier.func || "") === "ItemModifier" &&
      String(modifier.domain || "") === "charID" &&
      toInt(modifier.modifiedAttributeID, 0) === maxActiveDronesAttributeID
    ));
    if (modifierInfo.length > 0) {
      matchingEffects.push({ ...effectRecord, modifierInfo });
    }
  }
  appendDirectModifierEntries(
    destination,
    sourceAttributes,
    matchingEffects,
    sourceKind,
    {
      allowedDomains: new Set(["charID"]),
      allowedFuncs: new Set(["ItemModifier"]),
      stackingPenalized: false,
    },
  );
}

'''

_DRONE_DOGMA_IMPORT = "  getAttributeIDByNames,\n"
_OFF_GRID_DRONE_ATTRIBUTES = (
    "  const shipModifierAttributes = "
    "collectShipModifierAttributes(shipItem, skillMap, []);\n"
)
_OFF_GRID_DRONE_ATTRIBUTES_PATCHED = '''  // ELYSIAN_SERENITY_DRONE_CAP_CONSUMER_V1
  // Use the fitting snapshot here too, so off-grid mining observes the same
  // hull, online-module and five-drone baseline as launch and reconnect.
  const shipModifierAttributes = buildShipResourceState(0, shipItem, {
    fittedItems,
    skillMap,
  }).attributes;
'''

_STRUCTURE_TYPES_FUNCTION = "\nfunction ensureStructureTypes() {"

# The reconciliation pass EveJS already runs, verbatim. Anchoring on the whole
# loop rather than its `for` line is what makes the insertion point
# unambiguous: the added sweep has to see `rows` and `typeIDs` after the
# required-ID backfill has populated them, and before the `rowsChanged` write.
# The block is byte-identical in stock 0.12.7 and in the Living Universe fork,
# which diverge a dozen lines above it over how the table gets created.
_STRUCTURE_TYPES_BACKFILL = '''  let rowsChanged = false;
  const typeIDs = new Set(rows.map((entry) => entry.typeID));
  for (const typeID of REQUIRED_NON_CATEGORY_STRUCTURE_TYPE_IDS) {
    if (typeIDs.has(typeID)) {
      continue;
    }
    rows.push(normalizeStructureTypeRecord({ typeID }));
    typeIDs.add(typeID);
    rowsChanged = true;
  }
'''

_STRUCTURE_TYPES_BACKFILL_PATCHED = '''  let rowsChanged = false;
  const typeIDs = new Set(rows.map((entry) => entry.typeID));
  for (const typeID of REQUIRED_NON_CATEGORY_STRUCTURE_TYPE_IDS) {
    if (typeIDs.has(typeID)) {
      continue;
    }
    rows.push(normalizeStructureTypeRecord({ typeID }));
    typeIDs.add(typeID);
    rowsChanged = true;
  }
  // ELYSIAN_SERENITY_STRUCTURE_CATALOGUE_V1
  if (appendMissingStructureCategoryTypes(rows, typeIDs)) {
    rowsChanged = true;
  }
'''

_STRUCTURE_CATALOGUE_HELPER = r'''// ELYSIAN_SERENITY_STRUCTURE_CATALOGUE_V1
// `structureTypes` is a persisted catalogue, seeded once from the category-65
// static rows the first time a server boots with the table empty. Nothing reads
// the static table again afterwards -- the `seedVersion: 2` pass below backfills
// six hardcoded IDs and no more -- so a structure type added to the FSD after
// that first boot never enters the catalogue, and `getStructureTypeByID` returns
// null for it forever. Deployment reads exactly that lookup, which is why an
// imported citadel that exists in the client, in the market and in the player's
// hangar is refused with "That structure type is not supported by the current
// deployment service."
//
// So reconcile the catalogue against the static table on every cold cache, in
// the pass that is already reconciling it, and persist through the write that
// pass already performs.
//
// This only ever adds. A row the catalogue already carries is left exactly as
// it stands, so an operator's edited row and a preset-derived one both survive;
// and a row whose type the static table no longer carries is not pruned. Both
// restraints are the same argument: this patch did not write that data and
// removing it is a second decision, not this bug's fix. An orphaned row is
// inert -- deployment starts from an item in a hangar, and a type the FSD has
// dropped is a type nobody holds.
function appendMissingStructureCategoryTypes(rows, typeIDs) {
  let added = false;
  for (const entry of readStaticRows(TABLE.ITEM_TYPES)) {
    if (toPositiveInt(entry && entry.categoryID, 0) !== 65) {
      continue;
    }
    const record = normalizeStructureTypeRecord(entry);
    if (record.typeID <= 0 || typeIDs.has(record.typeID)) {
      continue;
    }
    rows.push(record);
    typeIDs.add(record.typeID);
    added = true;
  }
  return added;
}

'''

_STRUCTURE_CATALOGUE_ANCHORS: tuple[tuple[str, int, str], ...] = (
    (_STRUCTURE_TYPES_FUNCTION, 1, "structure type catalogue pass"),
    (_STRUCTURE_TYPES_BACKFILL, 1, "structure type catalogue backfill"),
)

# What the spliced sweep calls. `writeTable` is not in the list: the patch adds
# no write of its own, it rides the one the backfill already does.
_STRUCTURE_CATALOGUE_REQUIRED_SYMBOLS = (
    "REQUIRED_NON_CATEGORY_STRUCTURE_TYPE_IDS",
    "TABLE",
    "normalizeStructureTypeRecord",
    "readStaticRows",
    "toPositiveInt",
)

STRUCTURE_STATE_SOURCE_LABEL = "server/src/services/structure/structureState.js"

# Serenity's own table runs to `canFitShipType20`, and its Upwell service
# modules use every slot of it: `Standup Market Hub I` names 17 structures,
# eleven of which Tranquility also has. Tranquility's table stops at
# `canFitShipType12` (5948), so eleven of those eleven fill the readable range
# and the six imported citadels have nowhere to go -- the re-homing allocator
# reports them unreachable and the module refuses the structure.
#
# `getShipRestrictionValues` already takes the count as an argument and reads
# each slot by name, so the whole rule is that one number. It is raised to 20,
# matching the group range beside it, and the importer supplies the missing
# `canFitShipType13..20` definitions (`data.fit_slot_attributes`). A name the
# dogma table does not define reads as absent, which is what the loop already
# does with `canFitShipGroup13` on a module that uses four of them -- so on a
# tree with no Serenity import this patch admits not one additional value.
_FIT_SLOT_RANGE = '''function validateShipTypeOrGroupRestriction(moduleTypeID, shipItem) {
  const allowedShipTypes = getShipRestrictionValues(
    moduleTypeID,
    "canFitShipType",
    12,
  );
'''

_FIT_SLOT_RANGE_PATCHED = '''function validateShipTypeOrGroupRestriction(moduleTypeID, shipItem) {
  // ELYSIAN_SERENITY_FIT_SLOT_RANGE_V1
  // Tranquility's dogma table defines canFitShipType1..12; Serenity's runs to
  // 20 and its Upwell service modules use the whole of it. Reading 20 costs
  // nothing on a tree that defines only 12 -- an undefined attribute name
  // resolves to nothing and is skipped, exactly as canFitShipGroup13 already
  // is on a module that names four groups.
  const allowedShipTypes = getShipRestrictionValues(
    moduleTypeID,
    "canFitShipType",
    20,
  );
'''

FIT_SLOT_RANGE_SENTINEL = "ELYSIAN_SERENITY_FIT_SLOT_RANGE_V1"

_FIT_SLOT_RANGE_ANCHORS: tuple[tuple[str, int, str], ...] = (
    (_FIT_SLOT_RANGE, 1, "ship type restriction slot range"),
)

_FITTING_ANCHORS: tuple[tuple[str, int, str], ...] = (
    (_SELF_MODIFIER_FILTER, 1, "self-modifier operation gate"),
    (_SELF_MODIFIER_FUNCTION, 1, "self-modifier pass"),
)

_DRONE_CAP_ANCHORS: tuple[tuple[str, int, str], ...] = (
    (_SHIP_SELF_MODIFIER_FUNCTION, 1, "ship self-modifier pass"),
    (_SHIP_SELF_MODIFIER_APPEND, 1, "ship self-modifier result"),
    (_PASSIVE_MODIFIER_APPEND, 1, "passive fitted-module modifier pass"),
    (_DRONE_CAP_BASE, 1, "ship attribute base"),
)

# Helpers the spliced rule calls. A surviving anchor says the hook site is still
# there; it does not say the functions around it still exist.
_FITTING_REQUIRED_SYMBOLS = (
    "DOGMA_OP_MOD_ADD",
    "DOGMA_OP_POST_PERCENT",
    "getAttributeIDByNames",
    "getDynamicItemAttributeOverrides",
    "getDynamicItemSourceTypeID",
    "getNormalizedTypeAttributeMap",
    "getTypeEffectRecords",
    "toFiniteNumber",
    "toInt",
)

FITTING_SOURCE_LABEL = "server/src/services/fitting/liveFittingState.js"


def fitting_module_path(server_root: Path) -> Path:
    return Path(server_root).resolve().joinpath(*FITTING_RELATIVE_PARTS)


def drone_dogma_path(server_root: Path) -> Path:
    return Path(server_root).resolve().joinpath(*DRONE_DOGMA_RELATIVE_PARTS)


def structure_state_path(server_root: Path) -> Path:
    return (
        Path(server_root).resolve().joinpath(*STRUCTURE_STATE_RELATIVE_PARTS)
    )


def _patch_state(
    text: str,
    required: tuple[str, ...],
    partial_markers: tuple[str, ...],
) -> str:
    if all(marker in text for marker in required):
        return "Applied"
    if any(marker in text for marker in partial_markers):
        return "Incomplete"
    return "Not applied yet"


def fitting_runtime_status(server_root: Path) -> list[dict[str, str]]:
    """Report each importer-managed EveJS patch without changing the target."""

    server_root = Path(server_root).resolve()
    fitting_target = fitting_module_path(server_root)
    fitting_label = "/".join(FITTING_RELATIVE_PARTS)
    try:
        fitting_text = fitting_target.read_text(encoding="utf-8")
    except FileNotFoundError:
        fitting_text = None
        fitting_unavailable = "Target file missing"
    except (OSError, UnicodeError):
        fitting_text = None
        fitting_unavailable = "Could not inspect target file"

    if fitting_text is None:
        turret_state = fitting_unavailable
        drone_cap_state = fitting_unavailable
        fit_slot_range_state = fitting_unavailable
    else:
        fit_slot_range_state = (
            "Applied"
            if FIT_SLOT_RANGE_SENTINEL in fitting_text
            else "Not applied yet"
        )
        turret_helper = "function locationPassRewroteItemAttribute"
        if (
            turret_helper in fitting_text
            and fitting_text.count(
                "locationPassRewroteItemAttribute("
            ) >= 2
        ):
            turret_state = "Applied"
        elif SENTINEL in fitting_text or turret_helper in fitting_text:
            turret_state = "Incomplete"
        else:
            turret_state = "Not applied yet"
        drone_cap_state = _patch_state(
            fitting_text,
            (
                "function appendMaxActiveDroneModifierEntries",
                "ensurePilotDroneCapBase(derivedAttributes);",
            ),
            (
                DRONE_CAP_SENTINEL,
                "function appendMaxActiveDroneModifierEntries",
                "ensurePilotDroneCapBase(derivedAttributes);",
            ),
        )
        if (
            drone_cap_state == "Applied"
            and fitting_text.count(
                "appendMaxActiveDroneModifierEntries("
            ) < 3
        ):
            drone_cap_state = "Incomplete"

    drone_target = drone_dogma_path(server_root)
    drone_label = "/".join(DRONE_DOGMA_RELATIVE_PARTS)
    try:
        drone_text = drone_target.read_text(encoding="utf-8")
    except FileNotFoundError:
        drone_state = "Not needed by this EveJS version"
    except (OSError, UnicodeError):
        drone_state = "Could not inspect target file"
    else:
        if "function buildOffGridDroneMiningSnapshots" not in drone_text:
            drone_state = "Not needed by this EveJS version"
        else:
            drone_state = _patch_state(
                drone_text,
                ("buildShipResourceState(0, shipItem",),
                (
                    DRONE_CONSUMER_SENTINEL,
                    "buildShipResourceState(0, shipItem",
                ),
            )

    structure_target = structure_state_path(server_root)
    structure_label = "/".join(STRUCTURE_STATE_RELATIVE_PARTS)
    try:
        structure_text = structure_target.read_text(encoding="utf-8")
    except FileNotFoundError:
        structure_state = "Target file missing"
    except (OSError, UnicodeError):
        structure_state = "Could not inspect target file"
    else:
        structure_state = _patch_state(
            structure_text,
            ("function appendMissingStructureCategoryTypes",),
            (
                STRUCTURE_CATALOGUE_SENTINEL,
                "function appendMissingStructureCategoryTypes",
                "appendMissingStructureCategoryTypes(rows, typeIDs)",
            ),
        )
        if (
            structure_state == "Applied"
            and structure_text.count(
                "appendMissingStructureCategoryTypes(rows, typeIDs)"
            ) < 2
        ):
            structure_state = "Incomplete"

    return [
        {
            "key": "turret-fitting",
            "name": SERVER_PATCH_LABELS["turret-fitting"],
            "file": fitting_label,
            "status": turret_state,
        },
        {
            "key": "stellian-drone-cap",
            "name": SERVER_PATCH_LABELS["stellian-drone-cap"],
            "file": fitting_label,
            "status": drone_cap_state,
        },
        {
            "key": "off-grid-drone-cap",
            "name": SERVER_PATCH_LABELS["off-grid-drone-cap"],
            "file": drone_label,
            "status": drone_state,
        },
        {
            "key": "structure-catalogue",
            "name": SERVER_PATCH_LABELS["structure-catalogue"],
            "file": structure_label,
            "status": structure_state,
        },
        {
            "key": "fit-slot-range",
            "name": SERVER_PATCH_LABELS["fit-slot-range"],
            "file": fitting_label,
            "status": fit_slot_range_state,
        },
    ]


def _verify_fitting_anchors(text: str) -> None:
    """Anchor check with this adapter's own verified-release list.

    Not ``server_runtime._verify_anchors``: that one names Item Forge's
    ``VERIFIED_EVEJS_RELEASES``, which is three releases wide. These anchors
    were read against 0.12.7 alone, and an error message claiming otherwise
    sends the reader looking for a regression in a release nobody checked. The
    eol-sensitive matching is still the shared one; only the sentence is local.
    """
    problems = [
        f"{label} (expected {expected}, found {len(_matches(text, literal))})"
        for literal, expected, label in _FITTING_ANCHORS
        if len(_matches(text, literal)) != expected
    ]
    if problems:
        raise ServerRuntimeAdapterError(
            f"{FITTING_SOURCE_LABEL} does not match the Serenity springboard "
            "adapter's hook-site layout, verified against EveJS "
            + " and ".join(VERIFIED_EVEJS_RELEASES)
            + ": "
            + "; ".join(problems)
        )


def _verify_drone_cap_anchors(text: str) -> None:
    problems = [
        f"{label} (expected {expected}, found {len(_matches(text, literal))})"
        for literal, expected, label in _DRONE_CAP_ANCHORS
        if len(_matches(text, literal)) != expected
    ]
    if problems:
        raise ServerRuntimeAdapterError(
            f"{FITTING_SOURCE_LABEL} does not match the Serenity drone-cap "
            "adapter's hook-site layout, verified against EveJS "
            + " and ".join(VERIFIED_EVEJS_RELEASES)
            + ": "
            + "; ".join(problems)
        )


def _patch_springboard(text: str) -> str:
    if "function locationPassRewroteItemAttribute" in text:
        return text
    _verify_fitting_anchors(text)
    _verify_symbols(text, _FITTING_REQUIRED_SYMBOLS, FITTING_SOURCE_LABEL)
    text = _replace_once(
        text,
        _SELF_MODIFIER_FILTER,
        lambda matched: _SELF_MODIFIER_FILTER_PATCHED.replace(
            "\n", _local_newline(matched)
        ),
        "self-modifier operation gate",
    )
    return _replace_once(
        text,
        _SELF_MODIFIER_FUNCTION,
        lambda matched: _prepend_block(matched, _HELPER),
        "self-modifier pass",
    )


def _verify_fit_slot_range_anchors(text: str) -> None:
    problems = [
        f"{label} (expected {expected}, found {len(_matches(text, literal))})"
        for literal, expected, label in _FIT_SLOT_RANGE_ANCHORS
        if len(_matches(text, literal)) != expected
    ]
    if problems:
        raise ServerRuntimeAdapterError(
            f"{FITTING_SOURCE_LABEL} does not match the Serenity fit-slot "
            "range adapter's hook-site layout, verified against EveJS "
            + " and ".join(VERIFIED_EVEJS_RELEASES)
            + ": "
            + "; ".join(problems)
        )


def _patch_fit_slot_range(text: str) -> str:
    """Widen the ship-type restriction range from Tranquility's 12 to 20.

    One splice of one number, so there is no partial state to refuse: either
    the sentinel is there or the stock anchor is. A fork that already raised
    the count some other way keeps it -- the anchor names the literal 12, and
    a file that does not carry it is not patched.
    """

    if FIT_SLOT_RANGE_SENTINEL in text:
        return text
    _verify_fit_slot_range_anchors(text)
    return _replace_once(
        text,
        _FIT_SLOT_RANGE,
        lambda matched: _FIT_SLOT_RANGE_PATCHED.replace(
            "\n", _local_newline(matched)
        ),
        "ship type restriction slot range",
    )


def _patch_drone_cap(text: str) -> str:
    helper = "function appendMaxActiveDroneModifierEntries"
    base_call = "ensurePilotDroneCapBase(derivedAttributes);"
    append_call = "appendMaxActiveDroneModifierEntries("
    if (
        helper in text
        and base_call in text
        and text.count(append_call) >= 3
    ):
        return text
    if any(
        marker in text
        for marker in (DRONE_CAP_SENTINEL, helper, base_call, append_call)
    ):
        raise ServerRuntimeAdapterError(
            f"{FITTING_SOURCE_LABEL} carries only part of the Serenity "
            "drone-cap rule; refusing to guess at a mixed hook state"
        )
    _verify_drone_cap_anchors(text)
    _verify_symbols(text, _FITTING_REQUIRED_SYMBOLS, FITTING_SOURCE_LABEL)
    text = _replace_once(
        text,
        _SHIP_SELF_MODIFIER_FUNCTION,
        lambda matched: _prepend_block(matched, _DRONE_CAP_HELPER),
        "ship self-modifier pass",
    )
    text = _replace_once(
        text,
        _SHIP_SELF_MODIFIER_APPEND,
        lambda matched: _SHIP_SELF_MODIFIER_APPEND_PATCHED.replace(
            "\n", _local_newline(matched)
        ),
        "ship self-modifier result",
    )
    text = _replace_once(
        text,
        _PASSIVE_MODIFIER_APPEND,
        lambda matched: _PASSIVE_MODIFIER_APPEND_PATCHED.replace(
            "\n", _local_newline(matched)
        ),
        "passive fitted-module modifier pass",
    )
    return _replace_once(
        text,
        _DRONE_CAP_BASE,
        lambda matched: _DRONE_CAP_BASE_PATCHED.replace(
            "\n", _local_newline(matched)
        ),
        "ship attribute base",
    )


def _verify_structure_catalogue_anchors(text: str) -> None:
    problems = [
        f"{label} (expected {expected}, found {len(_matches(text, literal))})"
        for literal, expected, label in _STRUCTURE_CATALOGUE_ANCHORS
        if len(_matches(text, literal)) != expected
    ]
    if problems:
        raise ServerRuntimeAdapterError(
            f"{STRUCTURE_STATE_SOURCE_LABEL} does not match the Serenity "
            "structure-catalogue adapter's hook-site layout, verified against "
            "EveJS "
            + " and ".join(VERIFIED_EVEJS_RELEASES)
            + ": "
            + "; ".join(problems)
        )


def _patch_structure_catalogue(payload: bytes) -> bytes:
    text = payload.decode("utf-8")
    helper = "function appendMissingStructureCategoryTypes"
    call = "appendMissingStructureCategoryTypes(rows, typeIDs)"
    if helper in text and text.count(call) >= 2:
        return payload
    if any(
        marker in text
        for marker in (STRUCTURE_CATALOGUE_SENTINEL, helper, call)
    ):
        raise ServerRuntimeAdapterError(
            f"{STRUCTURE_STATE_SOURCE_LABEL} carries only part of the Serenity "
            "structure-catalogue rule; refusing to guess at a mixed hook state"
        )
    _verify_structure_catalogue_anchors(text)
    _verify_symbols(
        text,
        _STRUCTURE_CATALOGUE_REQUIRED_SYMBOLS,
        STRUCTURE_STATE_SOURCE_LABEL,
    )
    text = _replace_once(
        text,
        _STRUCTURE_TYPES_FUNCTION,
        lambda matched: _prepend_block(matched, _STRUCTURE_CATALOGUE_HELPER),
        "structure type catalogue pass",
    )
    text = _replace_once(
        text,
        _STRUCTURE_TYPES_BACKFILL,
        lambda matched: _STRUCTURE_TYPES_BACKFILL_PATCHED.replace(
            "\n", _local_newline(matched)
        ),
        "structure type catalogue backfill",
    )
    return text.encode("utf-8")


def _patch_fitting_state(payload: bytes) -> bytes:
    text = payload.decode("utf-8")
    text = _patch_springboard(text)
    text = _patch_drone_cap(text)
    text = _patch_fit_slot_range(text)
    return text.encode("utf-8")


def _patch_drone_dogma(payload: bytes) -> bytes:
    text = payload.decode("utf-8")
    if "function buildOffGridDroneMiningSnapshots" not in text:
        return payload
    if "buildShipResourceState(0, shipItem" in text:
        return payload
    if DRONE_CONSUMER_SENTINEL in text:
        raise ServerRuntimeAdapterError(
            "server/src/services/drone/droneDogma.js carries only part of "
            "the Serenity drone-cap consumer rule"
        )
    anchors = (
        (_DRONE_DOGMA_IMPORT, 1, "fitting import"),
        (_OFF_GRID_DRONE_ATTRIBUTES, 1, "off-grid drone attribute source"),
    )
    problems = [
        f"{label} (expected {expected}, found {len(_matches(text, literal))})"
        for literal, expected, label in anchors
        if len(_matches(text, literal)) != expected
    ]
    if problems:
        raise ServerRuntimeAdapterError(
            "server/src/services/drone/droneDogma.js does not match the "
            "Serenity drone-cap adapter's optional off-grid hook: "
            + "; ".join(problems)
        )
    text = _replace_once(
        text,
        _DRONE_DOGMA_IMPORT,
        lambda matched: (
            matched
            + "  buildShipResourceState,"
            + _local_newline(matched)
        ),
        "fitting import",
    )
    text = _replace_once(
        text,
        _OFF_GRID_DRONE_ATTRIBUTES,
        lambda matched: _OFF_GRID_DRONE_ATTRIBUTES_PATCHED.replace(
            "\n", _local_newline(matched)
        ),
        "off-grid drone attribute source",
    )
    return text.encode("utf-8")


def build_fitting_runtime_payloads(
    server_root: Path,
) -> tuple[dict[Path, bytes], list[str]]:
    """The patched dogma passes, or the reasons one could not be built.

    Returns ``(payloads, skipped)``. ``skipped`` being non-empty is not an
    error and does not stop a bundle — it is the caller's job to say so out
    loud, because the import will otherwise look entirely successful while a
    fitting rule is missing.
    """
    server_root = Path(server_root).resolve()
    if not is_public_evejs_server(server_root):
        # A non-public layout is not a server this adapter knows how to read;
        # the item-manifest adapter takes the same view.
        return {}, [
            "This server layout is not a public EveJS tree, so the Serenity "
            "fitting rules were not installed. XL turrets will ask for their "
            "full powergrid and Stellian drone bonuses will stay at five."
        ]

    target = fitting_module_path(server_root)
    if not target.is_file():
        return {}, [
            f"{FITTING_SOURCE_LABEL} is missing, so the Serenity fitting "
            "rules were not installed. XL turrets will ask for their full "
            "powergrid and Stellian drone bonuses will stay at five."
        ]

    try:
        payload = _patch_fitting_state(target.read_bytes())
    except (OSError, UnicodeError, ServerRuntimeAdapterError) as exc:
        return {}, [
            "The Serenity fitting rules were not installed: "
            f"{exc}. Everything else in this bundle is unaffected, but XL "
            "turrets will ask for their full powergrid and Stellian drone "
            "bonuses will stay at EveJS's five-drone fallback. Qualify the "
            "adapter against this EveJS release to fix it."
        ]
    payloads = {target: payload}
    warnings: list[str] = []
    drone_target = drone_dogma_path(server_root)
    if drone_target.is_file():
        try:
            drone_source = drone_target.read_bytes()
            drone_payload = _patch_drone_dogma(drone_source)
            if drone_payload != drone_source:
                payloads[drone_target] = drone_payload
        except (OSError, UnicodeError, ServerRuntimeAdapterError) as exc:
            warnings.append(
                "The optional off-grid mining-drone cap hook was not "
                f"installed: {exc}. Launch and reconnect still use the "
                "correct fitting snapshot."
            )

    # A separate file with a separate failure mode, so it warns rather than
    # withdrawing the fitting payload alongside it. Losing this one costs the
    # eight Serenity structures their deployment; losing it *and* the turret
    # rule because they share a return value would cost far more.
    structure_target = structure_state_path(server_root)
    if structure_target.is_file():
        try:
            structure_source = structure_target.read_bytes()
            structure_payload = _patch_structure_catalogue(structure_source)
            if structure_payload != structure_source:
                payloads[structure_target] = structure_payload
        except (OSError, UnicodeError, ServerRuntimeAdapterError) as exc:
            warnings.append(
                "The structure deployment catalogue patch was not installed: "
                f"{exc}. Serenity citadels and engineering complexes will "
                "import, but a server whose structureTypes catalogue was "
                "seeded before this import will refuse to deploy them."
            )
    return payloads, warnings


def fitting_runtime_issues(server_root: Path) -> list[str]:
    """The skip reasons alone, for a readiness check that installs nothing."""
    return build_fitting_runtime_payloads(server_root)[1]
