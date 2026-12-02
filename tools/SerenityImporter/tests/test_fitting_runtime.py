from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from serenity_importer import fitting_runtime


# A line no anchor covers, used to prove an untouched line keeps its ending.
UNTOUCHED = "// a line the adapter must not touch"

# The shape of stock 0.12.7's self-modifier pass, cut down to the hook site and
# the symbols the spliced rule calls. The gate block is byte-for-byte the one in
# the real file; a divergence here would let a test pass against source the
# adapter cannot actually patch, which is what the release-compatibility lane in
# Item Forge exists to catch on the real tree.
STOCK_SOURCE = (
    "const DOGMA_OP_MOD_ADD = 2;\n"
    "const DOGMA_OP_POST_PERCENT = 6;\n"
    "function toInt(value, fallback) { return fallback; }\n"
    "function toFiniteNumber(value, fallback) { return fallback; }\n"
    "function getAttributeIDByNames() { return null; }\n"
    "function getNormalizedTypeAttributeMap(typeID) { return {}; }\n"
    "function getDynamicItemSourceTypeID(item) { return 0; }\n"
    "function getDynamicItemAttributeOverrides(item) { return {}; }\n"
    + UNTOUCHED
    + "\n"
    "function applySelfAdditiveModifiersFromLocationSources("
    "attributes, moduleItem) {\n"
    "  const selfAdditiveEntries = [];\n"
    "  for (const effectRecord of "
    "getPassiveModifierEffectRecords(moduleItem.typeID)) {\n"
    "    for (const modifierInfo of effectRecord.modifierInfo || []) {\n"
    '      if (\n'
    '        !modifierInfo ||\n'
    '        String(modifierInfo.func || "") !== "ItemModifier" ||\n'
    '        String(modifierInfo.domain || "") !== "itemID" ||\n'
    "        toInt(modifierInfo.operation, -1) !== DOGMA_OP_MOD_ADD\n"
    "      ) {\n"
    "        continue;\n"
    "      }\n"
    "      const value = toFiniteNumber(\n"
    "        attributes[toInt(modifierInfo.modifyingAttributeID, 0)],\n"
    "        NaN,\n"
    "      );\n"
    "      if (!Number.isFinite(value) || value === 0) {\n"
    "        continue;\n"
    "      }\n"
    "      selfAdditiveEntries.push({});\n"
    "    }\n"
    "  }\n"
    "  return attributes;\n"
    "}\n"
    "function collectShipTypeSelfModifiers(attributes, shipTypeID) {\n"
    "  const modifierEntries = [];\n"
    "  appendDirectModifierEntries(\n"
    "    modifierEntries,\n"
    "    attributes,\n"
    "    getTypeEffectRecords(shipTypeID),\n"
    '    "ship",\n'
    "    {\n"
    '      allowedDomains: new Set(["shipID", "itemID"]),\n'
    '      allowedFuncs: new Set(["ItemModifier"]),\n'
    "      stackingPenalized: false,\n"
    "    },\n"
    "  );\n"
    "  return modifierEntries;\n"
    "}\n"
    "function collectPassiveShipAttributeModifiers(fittedItems = [], options = {}) {\n"
    "  const modifiers = [];\n"
    "  for (const item of fittedItems) {\n"
    "    const sourceAttributes = {};\n"
    "    const passiveSourceEffects = [];\n"
    "    const activeSelfModifierEffectsByItemID = null;\n"
    "    appendDirectModifierEntries(\n"
    "      modifiers,\n"
    "      activeSelfModifierEffectsByItemID\n"
    "        ? applyActiveSelfModifiersToSourceAttributes(\n"
    "          sourceAttributes,\n"
    "          activeSelfModifierEffectsByItemID.get(toInt(item && item.itemID, 0)),\n"
    "        )\n"
    "        : sourceAttributes,\n"
    "      passiveSourceEffects,\n"
    '      "fittedModule",\n'
    "    );\n"
    "  }\n"
    "  return modifiers;\n"
    "}\n"
    "function buildShipResourceState() {\n"
    "  const derivedAttributes = {};\n"
    "  const baseAttributeOverrides = {};\n"
    "  for (const [attributeID, value] of Object.entries(baseAttributeOverrides)) {\n"
    "    derivedAttributes[attributeID] = value;\n"
    "  }\n"
    "  const passiveAttributeModifierEntries =\n"
    "    [];\n"
    "  return { attributes: derivedAttributes, passiveAttributeModifierEntries };\n"
    "}\n"
    "function getShipRestrictionValues(typeID, prefix, maxCount, padWidth = 0) {\n"
    "  return [];\n"
    "}\n"
    "function validateShipTypeOrGroupRestriction(moduleTypeID, shipItem) {\n"
    "  const allowedShipTypes = getShipRestrictionValues(\n"
    "    moduleTypeID,\n"
    '    "canFitShipType",\n'
    "    12,\n"
    "  );\n"
    "  const allowedShipGroups = getShipRestrictionValues(\n"
    "    moduleTypeID,\n"
    '    "canFitShipGroup",\n'
    "    20,\n"
    "    2,\n"
    "  );\n"
    "  return { allowedShipTypes, allowedShipGroups };\n"
    "}\n"
).encode("utf-8")

DRONE_DOGMA_SOURCE = (
    'const {\n'
    '  getAttributeIDByNames,\n'
    '  getFittedModuleItems,\n'
    '  getTypeAttributeValue,\n'
    '} = require("../fitting/liveFittingState");\n'
    'function collectShipModifierAttributes() { return {}; }\n'
    'function buildOffGridDroneMiningSnapshots(options = {}) {\n'
    '  const shipItem = options.shipItem;\n'
    '  const skillMap = options.skillMap instanceof Map ? options.skillMap : new Map();\n'
    '  const fittedItems = Array.isArray(options.fittedItems) ? options.fittedItems : [];\n'
    '  const shipModifierAttributes = collectShipModifierAttributes(shipItem, skillMap, []);\n'
    '  return shipModifierAttributes;\n'
    '}\n'
).encode("utf-8")


# The shape of `structureState.js`'s catalogue pass, cut down to the hook site.
# The backfill block is byte-for-byte the one in the real file, and it is
# byte-for-byte identical in stock 0.12.7 and in the Living Universe fork, which
# diverge above it over how the table is created. The rest is a working stand-in
# for the surrounding module so the spliced sweep can be executed, not just
# matched.
STRUCTURE_STATE_SOURCE = (
    'const TABLE = { ITEM_TYPES: "itemTypes" };\n'
    "const REQUIRED_NON_CATEGORY_STRUCTURE_TYPE_IDS = Object.freeze([32226]);\n"
    "let typeCache = null;\n"
    "let STATIC_ROWS = [];\n"
    "let PERSISTED = { structureTypes: [] };\n"
    "function toPositiveInt(value, fallback) {\n"
    "  const number = Number(value);\n"
    "  return Number.isFinite(number) && number > 0\n"
    "    ? Math.trunc(number)\n"
    "    : fallback;\n"
    "}\n"
    "function readStaticRows(table) { return STATIC_ROWS; }\n"
    "function readTable() { return PERSISTED; }\n"
    "function writeTable(rows) { PERSISTED = { structureTypes: rows }; }\n"
    "function normalizeStructureTypeRecord(entry = {}) {\n"
    "  return {\n"
    "    typeID: toPositiveInt(entry.typeID, 0),\n"
    '    name: String(entry.name || `Structure ${entry.typeID}`),\n'
    "  };\n"
    "}\n"
    + UNTOUCHED
    + "\n"
    "function ensureStructureTypes() {\n"
    "  if (typeCache) {\n"
    "    return typeCache;\n"
    "  }\n"
    "  const payload = readTable();\n"
    "  let rows = Array.isArray(payload.structureTypes)\n"
    "    ? payload.structureTypes.map((entry) => "
    "normalizeStructureTypeRecord(entry))\n"
    "    : [];\n"
    "\n"
    "  let rowsChanged = false;\n"
    "  const typeIDs = new Set(rows.map((entry) => entry.typeID));\n"
    "  for (const typeID of REQUIRED_NON_CATEGORY_STRUCTURE_TYPE_IDS) {\n"
    "    if (typeIDs.has(typeID)) {\n"
    "      continue;\n"
    "    }\n"
    "    rows.push(normalizeStructureTypeRecord({ typeID }));\n"
    "    typeIDs.add(typeID);\n"
    "    rowsChanged = true;\n"
    "  }\n"
    "  if (rowsChanged) {\n"
    "    rows.sort((left, right) => left.typeID - right.typeID);\n"
    "    writeTable(rows);\n"
    "  }\n"
    "  typeCache = {\n"
    "    rows,\n"
    "    byTypeID: new Map(rows.map((entry) => [entry.typeID, entry])),\n"
    "  };\n"
    "  return typeCache;\n"
    "}\n"
    "function getStructureTypeByID(typeID) {\n"
    "  return ensureStructureTypes().byTypeID.get("
    "toPositiveInt(typeID, 0)) || null;\n"
    "}\n"
).encode("utf-8")


def line_endings(payload: bytes) -> tuple[int, int]:
    """(CRLF count, bare LF count) — the only honest way to read EOL damage."""
    crlf = payload.count(b"\r\n")
    return crlf, payload.count(b"\n") - crlf


class ColossusSpringboardPatchTests(unittest.TestCase):
    def test_patch_installs_the_rule_and_is_idempotent(self) -> None:
        patched = fitting_runtime._patch_fitting_state(STOCK_SOURCE)
        text = patched.decode("utf-8")

        self.assertIn("function locationPassRewroteItemAttribute", text)
        self.assertIn(fitting_runtime.SENTINEL, text)
        self.assertIn("operation === DOGMA_OP_POST_PERCENT &&", text)
        # The old unconditional ModAdd rejection is gone; the new one admits
        # PostPercent only when a location pass wrote the source attribute.
        self.assertNotIn(
            "toInt(modifierInfo.operation, -1) !== DOGMA_OP_MOD_ADD", text
        )
        self.assertEqual(text.count("operation !== DOGMA_OP_MOD_ADD"), 1)

        # The helper lands before the pass that calls it, not inside it.
        self.assertLess(
            text.index("function locationPassRewroteItemAttribute"),
            text.index("function applySelfAdditiveModifiersFromLocationSources"),
        )

        self.assertEqual(
            fitting_runtime._patch_fitting_state(patched), patched
        )

    def test_patch_installs_the_targeted_drone_cap_rule(self) -> None:
        text = fitting_runtime._patch_fitting_state(STOCK_SOURCE).decode(
            "utf-8"
        )

        self.assertIn(fitting_runtime.DRONE_CAP_SENTINEL, text)
        self.assertIn("function appendMaxActiveDroneModifierEntries", text)
        self.assertIn('new Set(["charID"])', text)
        self.assertIn(
            "toInt(modifier.modifiedAttributeID, 0) === "
            "maxActiveDronesAttributeID",
            text,
        )
        self.assertIn("ensurePilotDroneCapBase(derivedAttributes);", text)
        self.assertEqual(
            text.count("appendMaxActiveDroneModifierEntries("), 3
        )

    @unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
    def test_injected_drone_cap_javascript_resolves_five_six_and_eight(
        self,
    ) -> None:
        script = (
            'const assert = require("node:assert/strict");\n'
            'function toInt(value, fallback = 0) {\n'
            '  const number = Number(value);\n'
            '  return Number.isFinite(number) ? Math.trunc(number) : fallback;\n'
            '}\n'
            'function toFiniteNumber(value, fallback = 0) {\n'
            '  const number = Number(value);\n'
            '  return Number.isFinite(number) ? number : fallback;\n'
            '}\n'
            'function getAttributeIDByNames() { return 352; }\n'
            'function appendDirectModifierEntries(destination, attributes, effects) {\n'
            '  for (const effect of effects) {\n'
            '    for (const modifier of effect.modifierInfo) {\n'
            '      const value = Number(attributes[modifier.modifyingAttributeID]);\n'
            '      if (Number.isFinite(value)) destination.push({\n'
            '        modifiedAttributeID: modifier.modifiedAttributeID,\n'
            '        operation: modifier.operation,\n'
            '        value,\n'
            '      });\n'
            '    }\n'
            '  }\n'
            '}\n'
            + fitting_runtime._DRONE_CAP_HELPER
            + 'const charAdd = (source, destination, modifying) => ({\n'
            '  modifierInfo: [{ domain: "charID", func: "ItemModifier",\n'
            '    modifiedAttributeID: destination, modifyingAttributeID: modifying,\n'
            '    operation: 2 }],\n'
            '});\n'
            'function cap(sources) {\n'
            '  const attributes = {};\n'
            '  ensurePilotDroneCapBase(attributes);\n'
            '  const entries = [];\n'
            '  for (const source of sources) {\n'
            '    appendMaxActiveDroneModifierEntries(\n'
            '      entries, source.attributes, source.effects, source.kind\n'
            '    );\n'
            '  }\n'
            '  for (const entry of entries) {\n'
            '    attributes[entry.modifiedAttributeID] += entry.value;\n'
            '  }\n'
            '  return attributes[352];\n'
            '}\n'
            'const hull = { kind: "ship", attributes: { 5553: 1 },\n'
            '  effects: [charAdd("hull", 352, 5553)] };\n'
            'const module = { kind: "fittedModule", attributes: { 353: 2 },\n'
            '  effects: [charAdd("module", 352, 353)] };\n'
            'const unrelated = { kind: "ship", attributes: { 999: 100 },\n'
            '  effects: [charAdd("other", 998, 999)] };\n'
            'assert.equal(cap([]), 5);\n'
            'assert.equal(cap([hull]), 6);\n'
            'assert.equal(cap([hull, module]), 8);\n'
            'assert.equal(cap([hull, unrelated]), 6);\n'
        )
        completed = subprocess.run(
            [shutil.which("node") or "node", "-e", script],
            capture_output=True,
            check=False,
            text=True,
            timeout=10,
        )
        self.assertEqual(
            completed.returncode,
            0,
            completed.stdout + completed.stderr,
        )

    def test_external_springboard_still_gets_the_drone_cap_rule(self) -> None:
        external = fitting_runtime._patch_springboard(
            STOCK_SOURCE.decode("utf-8")
        ).encode("utf-8").replace(
            fitting_runtime.SENTINEL.encode("utf-8"), b"HAND_APPLIED"
        )

        patched = fitting_runtime._patch_fitting_state(external)
        text = patched.decode("utf-8")
        self.assertIn("HAND_APPLIED", text)
        self.assertIn(fitting_runtime.DRONE_CAP_SENTINEL, text)
        self.assertIn("ensurePilotDroneCapBase(derivedAttributes);", text)

    def test_status_reports_each_patch_before_and_after_application(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            server_root = Path(temporary)
            fitting_target = fitting_runtime.fitting_module_path(server_root)
            fitting_target.parent.mkdir(parents=True, exist_ok=True)
            fitting_target.write_bytes(STOCK_SOURCE)
            drone_target = fitting_runtime.drone_dogma_path(server_root)
            drone_target.parent.mkdir(parents=True, exist_ok=True)
            drone_target.write_bytes(DRONE_DOGMA_SOURCE)
            structure_target = fitting_runtime.structure_state_path(server_root)
            structure_target.parent.mkdir(parents=True, exist_ok=True)
            structure_target.write_bytes(STRUCTURE_STATE_SOURCE)

            before = {
                patch["key"]: patch["status"]
                for patch in fitting_runtime.fitting_runtime_status(server_root)
            }
            self.assertEqual(
                before,
                {
                    "turret-fitting": "Not applied yet",
                    "stellian-drone-cap": "Not applied yet",
                    "off-grid-drone-cap": "Not applied yet",
                    "structure-catalogue": "Not applied yet",
                    "fit-slot-range": "Not applied yet",
                },
            )

            fitting_target.write_bytes(
                fitting_runtime._patch_fitting_state(
                    fitting_target.read_bytes()
                )
            )
            drone_target.write_bytes(
                fitting_runtime._patch_drone_dogma(
                    drone_target.read_bytes()
                )
            )
            structure_target.write_bytes(
                fitting_runtime._patch_structure_catalogue(
                    structure_target.read_bytes()
                )
            )

            after = {
                patch["key"]: patch["status"]
                for patch in fitting_runtime.fitting_runtime_status(server_root)
            }
            self.assertEqual(
                after,
                {
                    "turret-fitting": "Applied",
                    "stellian-drone-cap": "Applied",
                    "off-grid-drone-cap": "Applied",
                    "structure-catalogue": "Applied",
                    "fit-slot-range": "Applied",
                },
            )

    def test_untouched_lines_keep_their_own_endings(self) -> None:
        crlf_source = STOCK_SOURCE.replace(b"\n", b"\r\n")
        for source, label in ((STOCK_SOURCE, "LF"), (crlf_source, "CRLF")):
            with self.subTest(endings=label):
                patched = fitting_runtime._patch_fitting_state(source)
                before_crlf, before_lf = line_endings(source)
                after_crlf, after_lf = line_endings(patched)
                # Every line the adapter added takes the ending of the line it
                # follows, so exactly one convention grows and the other does
                # not move at all.
                if label == "LF":
                    self.assertEqual(after_crlf, before_crlf)
                    self.assertGreater(after_lf, before_lf)
                else:
                    self.assertEqual(after_lf, before_lf)
                    self.assertGreater(after_crlf, before_crlf)
                self.assertIn(
                    UNTOUCHED.encode("utf-8")
                    + (b"\r\n" if label == "CRLF" else b"\n"),
                    patched,
                )

    def test_a_moved_hook_site_is_refused_rather_than_guessed(self) -> None:
        moved = STOCK_SOURCE.replace(
            b'String(modifierInfo.domain || "") !== "itemID" ||',
            b'String(modifierInfo.domain || "") !== "shipID" ||',
        )
        with self.assertRaises(
            fitting_runtime.ServerRuntimeAdapterError
        ) as caught:
            fitting_runtime._patch_fitting_state(moved)
        message = str(caught.exception)
        self.assertIn("self-modifier operation gate", message)
        # The message must name this adapter's own verified release, not Item
        # Forge's three-release list, or it claims a check nobody ran.
        self.assertIn("v0.12.7", message)
        self.assertNotIn("v0.12.6", message)

    def test_a_tree_that_already_has_the_rule_is_told_apart(self) -> None:
        """A fork carrying the springboard in its own source is not a failure.

        The Living Universe tree does exactly this, so the distinction is real
        and not hypothetical: the anchor is legitimately absent because the
        gate has already been widened.
        """
        by_hand = fitting_runtime._patch_fitting_state(STOCK_SOURCE).replace(
            fitting_runtime.SENTINEL.encode("utf-8"), b"HAND_APPLIED"
        )
        self.assertEqual(fitting_runtime._patch_fitting_state(by_hand), by_hand)

    def test_a_missing_helper_is_refused_even_with_the_anchor_intact(
        self,
    ) -> None:
        # The hook site survives a refactor that moved the constant out; the
        # spliced rule would then reference a symbol that is not there.
        stripped = STOCK_SOURCE.replace(
            b"const DOGMA_OP_POST_PERCENT = 6;\n", b""
        )
        with self.assertRaises(
            fitting_runtime.ServerRuntimeAdapterError
        ) as caught:
            fitting_runtime._patch_fitting_state(stripped)
        self.assertIn("DOGMA_OP_POST_PERCENT", str(caught.exception))


class StructureCataloguePatchTests(unittest.TestCase):
    """The catalogue that decides whether an imported structure can deploy.

    `structureState.js` seeds `structureTypes` once and never re-reads the
    static table, so a server that booted before the import refuses every
    Serenity citadel at `deployGenericStructureFromItem`. These cover the
    splice, the sweep it installs, and the two restraints on it: it only adds,
    and it only looks at category 65.
    """

    def test_patch_installs_the_sweep_and_is_idempotent(self) -> None:
        patched = fitting_runtime._patch_structure_catalogue(
            STRUCTURE_STATE_SOURCE
        )
        text = patched.decode("utf-8")

        self.assertIn(fitting_runtime.STRUCTURE_CATALOGUE_SENTINEL, text)
        self.assertIn("function appendMissingStructureCategoryTypes", text)
        self.assertEqual(
            text.count("appendMissingStructureCategoryTypes(rows, typeIDs)"), 2
        )
        # The sweep runs after the required-ID backfill has populated `rows`
        # and `typeIDs`, and before the write that persists them.
        self.assertLess(
            text.index("if (appendMissingStructureCategoryTypes"),
            text.index("if (rowsChanged) {"),
        )
        # The helper lands before the pass that calls it, not inside it.
        self.assertLess(
            text.index("function appendMissingStructureCategoryTypes"),
            text.index("function ensureStructureTypes"),
        )

        self.assertEqual(
            fitting_runtime._patch_structure_catalogue(patched), patched
        )

    @unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
    def test_injected_javascript_admits_a_late_structure_type(self) -> None:
        driver = (
            '\nconst assert = require("node:assert/strict");\n'
            "STATIC_ROWS = [\n"
            '  { typeID: 35832, categoryID: 65, name: "Astrahus" },\n'
            "  { typeID: 75843, categoryID: 65, "
            "name: \"'Sky Realm' Astrahus\" },\n"
            '  { typeID: 12345, categoryID: 6, name: "A ship" },\n'
            "];\n"
            "// A catalogue seeded before the import: it has the stock\n"
            "// Astrahus under an operator-edited name, and nothing else.\n"
            "PERSISTED = { structureTypes: "
            '[{ typeID: 35832, name: "Renamed by hand" }] };\n'
            "\n"
            "// The bug: this was null, and deployment refused the item.\n"
            "assert.equal(getStructureTypeByID(75843).name, "
            '"\'Sky Realm\' Astrahus");\n'
            "// A row already in the catalogue is left exactly as it stands.\n"
            'assert.equal(getStructureTypeByID(35832).name, "Renamed by hand");\n'
            "// Only category 65 is swept in.\n"
            "assert.equal(getStructureTypeByID(12345), null);\n"
            "// The required-ID backfill still runs, and the sweep rides its\n"
            "// write rather than adding one of its own.\n"
            "assert.deepEqual(\n"
            "  PERSISTED.structureTypes.map((row) => row.typeID).sort("
            "(a, b) => a - b),\n"
            "  [32226, 35832, 75843],\n"
            ");\n"
            'console.log("ok");\n'
        )
        patched = fitting_runtime._patch_structure_catalogue(
            STRUCTURE_STATE_SOURCE
        ).decode("utf-8")
        with tempfile.TemporaryDirectory() as temporary:
            script = Path(temporary) / "catalogue.js"
            script.write_text(patched + driver, encoding="utf-8")
            completed = subprocess.run(
                ["node", str(script)],
                capture_output=True,
                text=True,
            )
        self.assertEqual(
            completed.returncode,
            0,
            completed.stdout + completed.stderr,
        )

    def test_untouched_lines_keep_their_own_endings(self) -> None:
        crlf_source = STRUCTURE_STATE_SOURCE.replace(b"\n", b"\r\n")
        for source, label in (
            (STRUCTURE_STATE_SOURCE, "LF"),
            (crlf_source, "CRLF"),
        ):
            with self.subTest(endings=label):
                patched = fitting_runtime._patch_structure_catalogue(source)
                before_crlf, before_lf = line_endings(source)
                after_crlf, after_lf = line_endings(patched)
                if label == "LF":
                    self.assertEqual(after_crlf, before_crlf)
                    self.assertGreater(after_lf, before_lf)
                else:
                    self.assertEqual(after_lf, before_lf)
                    self.assertGreater(after_crlf, before_crlf)
                self.assertIn(
                    UNTOUCHED.encode("utf-8")
                    + (b"\r\n" if label == "CRLF" else b"\n"),
                    patched,
                )

    def test_a_moved_hook_site_is_refused_rather_than_guessed(self) -> None:
        moved = STRUCTURE_STATE_SOURCE.replace(
            b"  for (const typeID of REQUIRED_NON_CATEGORY_STRUCTURE_TYPE_IDS) {",
            b"  for (const typeID of REQUIRED_STRUCTURE_TYPE_IDS) {",
        )
        with self.assertRaises(
            fitting_runtime.ServerRuntimeAdapterError
        ) as caught:
            fitting_runtime._patch_structure_catalogue(moved)
        message = str(caught.exception)
        self.assertIn("structure type catalogue backfill", message)
        self.assertIn("v0.12.7", message)

    def test_a_missing_helper_is_refused_even_with_the_anchor_intact(
        self,
    ) -> None:
        stripped = STRUCTURE_STATE_SOURCE.replace(
            b"function readStaticRows(table) { return STATIC_ROWS; }\n", b""
        )
        with self.assertRaises(
            fitting_runtime.ServerRuntimeAdapterError
        ) as caught:
            fitting_runtime._patch_structure_catalogue(stripped)
        self.assertIn("readStaticRows", str(caught.exception))

    def test_a_partially_patched_file_is_refused(self) -> None:
        # The helper without its call site: a mixed hook state the adapter must
        # not guess at, the same rule the drone-cap patch follows.
        half = fitting_runtime._patch_structure_catalogue(
            STRUCTURE_STATE_SOURCE
        ).replace(
            b"  // ELYSIAN_SERENITY_STRUCTURE_CATALOGUE_V1\n"
            b"  if (appendMissingStructureCategoryTypes(rows, typeIDs)) {\n"
            b"    rowsChanged = true;\n"
            b"  }\n",
            b"",
        )
        with self.assertRaises(fitting_runtime.ServerRuntimeAdapterError):
            fitting_runtime._patch_structure_catalogue(half)

    def test_a_tree_that_already_has_the_sweep_is_told_apart(self) -> None:
        by_hand = fitting_runtime._patch_structure_catalogue(
            STRUCTURE_STATE_SOURCE
        ).replace(
            fitting_runtime.STRUCTURE_CATALOGUE_SENTINEL.encode("utf-8"),
            b"HAND_APPLIED",
        )
        self.assertEqual(
            fitting_runtime._patch_structure_catalogue(by_hand), by_hand
        )


class SkipRatherThanBlockTests(unittest.TestCase):
    """An unrecognised fitting pass warns; it does not stop a Serenity import.

    Everything else in a bundle is correct without this rule. Refusing the
    whole apply would make a release the rest of the tool handles fine wholly
    un-importable, so the contract is a payload-less result carrying a reason.
    """

    def _server_root(self, contents: bytes | None) -> Path:
        temporary = Path(
            tempfile.mkdtemp(prefix="serenity-fitting-test-")
        )
        self.addCleanup(shutil.rmtree, temporary, ignore_errors=True)
        # `server_data_root` consults this first, and a developer machine with
        # a real EveJS tree has it set — which would point the public-layout
        # check away from the throwaway repository below.
        patched_environment = mock.patch.dict(
            os.environ, {}, clear=False
        )
        patched_environment.start()
        os.environ.pop("EVEJS_GAMESTORE_DATA_DIR", None)
        self.addCleanup(patched_environment.stop)

        server_root = temporary / "server"
        server_root.mkdir(parents=True)
        if contents is not None:
            target = fitting_runtime.fitting_module_path(server_root)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(contents)
        return server_root

    def _add_drone_dogma(self, server_root: Path, contents: bytes) -> Path:
        target = fitting_runtime.drone_dogma_path(server_root)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(contents)
        return target

    def _add_structure_state(self, server_root: Path, contents: bytes) -> Path:
        target = fitting_runtime.structure_state_path(server_root)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(contents)
        return target

    def test_a_public_server_gets_the_payload_and_no_warning(self) -> None:
        server_root = self._server_root(STOCK_SOURCE)
        drone_target = self._add_drone_dogma(
            server_root, DRONE_DOGMA_SOURCE
        )
        structure_target = self._add_structure_state(
            server_root, STRUCTURE_STATE_SOURCE
        )
        payloads, skipped = fitting_runtime.build_fitting_runtime_payloads(
            server_root
        )
        self.assertEqual(skipped, [])
        self.assertEqual(set(payloads), {
            fitting_runtime.fitting_module_path(server_root),
            drone_target,
            structure_target,
        })
        self.assertIn(
            fitting_runtime.STRUCTURE_CATALOGUE_SENTINEL,
            payloads[structure_target].decode("utf-8"),
        )
        drone_text = payloads[drone_target].decode("utf-8")
        self.assertIn(fitting_runtime.DRONE_CONSUMER_SENTINEL, drone_text)
        self.assertIn("buildShipResourceState(0, shipItem", drone_text)
        self.assertIn("fittedItems,", drone_text)

    def test_a_moved_hook_site_warns_and_stages_nothing(self) -> None:
        server_root = self._server_root(
            STOCK_SOURCE.replace(b"DOGMA_OP_MOD_ADD\n", b"DOGMA_OP_NOPE\n")
        )
        payloads, skipped = fitting_runtime.build_fitting_runtime_payloads(
            server_root
        )
        self.assertEqual(payloads, {})
        self.assertEqual(len(skipped), 1)
        self.assertIn("full powergrid", skipped[0])

    def test_a_missing_fitting_module_warns_and_stages_nothing(self) -> None:
        payloads, skipped = fitting_runtime.build_fitting_runtime_payloads(
            self._server_root(None)
        )
        self.assertEqual(payloads, {})
        self.assertEqual(len(skipped), 1)
        self.assertIn(
            fitting_runtime.FITTING_SOURCE_LABEL, skipped[0]
        )

    def test_a_moved_optional_off_grid_hook_keeps_the_main_patch(self) -> None:
        server_root = self._server_root(STOCK_SOURCE)
        self._add_drone_dogma(
            server_root,
            DRONE_DOGMA_SOURCE.replace(
                b"collectShipModifierAttributes(shipItem, skillMap, [])",
                b"collectSomethingElse(shipItem, skillMap, [])",
            ),
        )
        payloads, skipped = fitting_runtime.build_fitting_runtime_payloads(
            server_root
        )
        self.assertIn(fitting_runtime.fitting_module_path(server_root), payloads)
        self.assertEqual(len(skipped), 1)
        self.assertIn("off-grid", skipped[0])

    def test_a_moved_structure_hook_keeps_the_fitting_payload(self) -> None:
        """The catalogue and the fitting rules fail independently.

        They are separate files with separate hook sites, so a release that
        moved one must not withdraw the other. Losing the catalogue costs the
        eight Serenity structures their deployment; losing the turret rule with
        it, because they shared a return value, would cost far more.
        """
        server_root = self._server_root(STOCK_SOURCE)
        self._add_drone_dogma(server_root, DRONE_DOGMA_SOURCE)
        structure_target = self._add_structure_state(
            server_root,
            STRUCTURE_STATE_SOURCE.replace(
                b"REQUIRED_NON_CATEGORY_STRUCTURE_TYPE_IDS) {",
                b"REQUIRED_STRUCTURE_TYPE_IDS) {",
            ),
        )
        payloads, skipped = fitting_runtime.build_fitting_runtime_payloads(
            server_root
        )
        self.assertIn(fitting_runtime.fitting_module_path(server_root), payloads)
        self.assertNotIn(structure_target, payloads)
        self.assertEqual(len(skipped), 1)
        self.assertIn("structure deployment catalogue", skipped[0])

    def test_a_missing_structure_state_is_silent(self) -> None:
        # A tree with no `structureState.js` has no catalogue to reconcile, so
        # there is nothing to warn about — the same view the optional off-grid
        # hook takes of a fork that has no such consumer.
        server_root = self._server_root(STOCK_SOURCE)
        self._add_drone_dogma(server_root, DRONE_DOGMA_SOURCE)
        payloads, skipped = fitting_runtime.build_fitting_runtime_payloads(
            server_root
        )
        self.assertEqual(skipped, [])
        self.assertNotIn(
            fitting_runtime.structure_state_path(server_root), payloads
        )


if __name__ == "__main__":
    unittest.main()
