"""A skin's material set names files, and two of them were never staged.

The docstring on `skins.py` said a `graphicmaterialsets` row was four colours,
a `sofFactionName` and a `sofRaceHint`, "with no file behind it". That is true
of the sets a hull's stock livery uses and false of most of the ones a SKIN
uses. Serenity's set 3562, worn by Crescent Bloody Moon, is:

    sofFactionName  = 'bloodmoon'      -- the target already had this one
    sofPatternName  = 'bloodmoon'      -- the target did not
    custommaterial1 = 'bloodmoon_cherryred_brushed'   -- nor this
    custommaterial2 = 'bloodmoon_red_emissive'        -- nor this

The row itself crossed regardless: it is client FSD and rides the ordinary
transplant. So the client was handed a livery pointing at three files that had
never been staged, which is what "this crescent skin crashes the game" was.
Across the 188 skins in scope on build 3416949, 119 named at least one
unreachable resource and 140 of the 144 distinct files were sitting in the
source client unstaged.

The type path had walked all eight fields since it was written. Only the skin
path was short, so the fix is one function both call.

The second half of the same report is the name: `[no messageID: 1018132]` is
material 3159's `displayNameID`, present in Serenity and absent from the
target, because the three cosmetics caches are neither client FSD nor one of
the plan's SQLite tables and nothing was telling `compile_localization` about
them. 181 of the 188 shipped unnamed.
"""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from serenity_importer.models import SkinAudit
from serenity_importer.skins import skin_message_ids
from serenity_importer.sof import (
    SOF_PREFIX,
    _type_resource_roots,
    material_set_roots,
    skin_livery_roots,
)

BLOODMOON_SET = 3562
CRESCENT = 89107
BLOODY_MOON = 12561
BLOODY_MOON_MATERIAL = 3159
BLOODY_MOON_NAME = 1018132

# Serenity's 3562 to the field, colours dropped -- nothing here reads them.
BLOODMOON = {
    "custommaterial1": "bloodmoon_cherryred_brushed",
    "custommaterial2": "bloodmoon_red_emissive",
    "description": "Crescent Bloody Moon Skin ",
    "sofFactionName": "bloodmoon",
    "sofPatternName": "bloodmoon",
    "sofRaceHint": "amarr",
}


def _skin(**overrides) -> SkinAudit:
    fields = {
        "skin_id": BLOODY_MOON,
        "internal_name": "Crescent Bloody Moon",
        "skin_material_id": BLOODY_MOON_MATERIAL,
        "material_set_id": BLOODMOON_SET,
        "ship_type_ids": [CRESCENT],
        "sof_faction_name": "bloodmoon",
        "sof_race_hint": "amarr",
    }
    fields.update(overrides)
    return SkinAudit(**fields)


class MaterialSetRootsTests(unittest.TestCase):
    def test_a_livery_is_four_files_and_not_one(self) -> None:
        # The faction alone was what shipped, and it is the one of the four
        # the target already had -- which is why the gap read as "the skin
        # appears and then everything dies" rather than as a missing skin.
        self.assertEqual(
            material_set_roots(BLOODMOON),
            {
                f"{SOF_PREFIX}factions/bloodmoon.black",
                f"{SOF_PREFIX}patterns/bloodmoon.black",
                f"{SOF_PREFIX}materials/bloodmoon_cherryred_brushed.black",
                f"{SOF_PREFIX}materials/bloodmoon_red_emissive.black",
            },
        )

    def test_an_absent_field_names_nothing(self) -> None:
        # Most sets fill neither the four stock material slots nor the two
        # custom ones, and a set with no pattern is ordinary.
        self.assertEqual(
            material_set_roots({"sofFactionName": "khanid"}),
            {f"{SOF_PREFIX}factions/khanid.black"},
        )

    def test_the_string_none_is_not_a_material(self) -> None:
        self.assertEqual(
            material_set_roots({"material1": "None", "material2": ""}), set()
        )

    def test_a_name_is_not_tidied_up(self) -> None:
        # Serenity's set 5088 says `'rock_magma_dirt '` with a trailing space,
        # and `rock_magma_dirt.black` -- which both builds carry -- is almost
        # certainly what was meant. Trimming it would stage a file under a
        # name the client will not ask for and report nothing; leaving it puts
        # the typo in the closure's `missing` list where a human can see it.
        self.assertEqual(
            material_set_roots({"material1": "rock_magma_dirt "}),
            {f"{SOF_PREFIX}materials/rock_magma_dirt .black"},
        )

    def test_nothing_at_all_is_not_a_crash(self) -> None:
        self.assertEqual(material_set_roots(None), set())


class SkinLiveryRootsTests(unittest.TestCase):
    def test_a_skin_reaches_its_whole_material_set(self) -> None:
        roots = skin_livery_roots([_skin()], {BLOODMOON_SET: BLOODMOON})
        self.assertIn(f"{SOF_PREFIX}patterns/bloodmoon.black", roots)
        self.assertIn(
            f"{SOF_PREFIX}materials/bloodmoon_cherryred_brushed.black", roots
        )

    def test_a_skin_whose_set_is_missing_still_stages_its_faction(self) -> None:
        # `sof_faction_name` is the audit's copy of one field of the same row,
        # so it adds nothing when the row is there. It is the only answer when
        # the row is not.
        self.assertEqual(
            skin_livery_roots([_skin()], {}),
            {f"{SOF_PREFIX}factions/bloodmoon.black"},
        )

    def test_a_skin_with_no_set_and_no_faction_asks_for_nothing(self) -> None:
        self.assertEqual(
            skin_livery_roots(
                [_skin(material_set_id=None, sof_faction_name=None)], {}
            ),
            set(),
        )


class TypeRootsStillWalkTheSameFieldsTests(unittest.TestCase):
    """The type path was already right, and refactoring it must not change it."""

    def test_a_hull_gets_its_own_livery_and_its_graphic_faction(self) -> None:
        roots = _type_resource_roots(
            CRESCENT,
            {CRESCENT: {"graphicID": 40000}},
            {
                40000: {
                    "sofHullName": "af1_t1",
                    "sofRaceName": "amarr",
                    "sofFactionName": "amarrempire",
                    "sofMaterialSetID": BLOODMOON_SET,
                }
            },
            {BLOODMOON_SET: BLOODMOON},
            SimpleNamespace(
                directory=lambda _path: set(), source_records={}
            ),
            SimpleNamespace(read=lambda _record: b""),
        )
        self.assertEqual(
            roots,
            {
                f"{SOF_PREFIX}hulls/af1_t1.black",
                f"{SOF_PREFIX}races/amarr.black",
                f"{SOF_PREFIX}factions/amarrempire.black",
                f"{SOF_PREFIX}factions/bloodmoon.black",
                f"{SOF_PREFIX}patterns/bloodmoon.black",
                f"{SOF_PREFIX}materials/bloodmoon_cherryred_brushed.black",
                f"{SOF_PREFIX}materials/bloodmoon_red_emissive.black",
            },
        )


class SkinMessageIdTests(unittest.TestCase):
    def _tables(self, **overrides) -> dict[str, dict[int, dict]]:
        tables = {
            "skins": {
                BLOODY_MOON: {
                    "skinID": BLOODY_MOON,
                    "internalName": "Crescent Bloody Moon",
                    "skinMaterialID": BLOODY_MOON_MATERIAL,
                    "types": [CRESCENT],
                }
            },
            "skinLicenses": {
                89686: {
                    "duration": -1,
                    "skinID": BLOODY_MOON,
                    "licenseTypeID": 89686,
                    "isSingleUse": False,
                }
            },
            "skinMaterials": {
                BLOODY_MOON_MATERIAL: {
                    "materialSetID": BLOODMOON_SET,
                    "displayNameID": BLOODY_MOON_NAME,
                    "skinMaterialID": BLOODY_MOON_MATERIAL,
                }
            },
        }
        tables.update(overrides)
        return tables

    def test_the_name_is_the_materials_and_not_the_skins(self) -> None:
        # The skin row has no name field at all -- `internalName` is an
        # English slug the client does not display. This is why reading the
        # skin row alone would have carried nothing.
        self.assertEqual(
            skin_message_ids([_skin()], self._tables()), {BLOODY_MOON_NAME}
        )

    def test_a_blurb_travels_even_though_its_field_is_not_named_id(self) -> None:
        # `skinDescription` holds a message ID and does not end in `ID`, so
        # the plan's generic walk would drop it. That is why this is a table
        # of field names rather than a heuristic.
        tables = self._tables()
        tables["skins"][BLOODY_MOON]["skinDescription"] = 639779
        self.assertEqual(
            skin_message_ids([_skin()], tables),
            {BLOODY_MOON_NAME, 639779},
        )

    def test_a_licence_carries_no_text(self) -> None:
        # A licence row is a duration and two IDs. Its item name is on the
        # server's `itemTypes` row, already resolved by the compiler.
        tables = self._tables()
        tables["skinMaterials"] = {}
        tables["skins"][BLOODY_MOON].pop("skinDescription", None)
        self.assertEqual(skin_message_ids([_skin()], tables), set())

    def test_a_skin_with_no_material_is_not_a_crash(self) -> None:
        self.assertEqual(
            skin_message_ids(
                [_skin(skin_material_id=None)], self._tables()
            ),
            set(),
        )


if __name__ == "__main__":
    unittest.main()
