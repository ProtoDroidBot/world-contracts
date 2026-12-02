import unittest

from serenity_importer.models import (
    ImportAudit,
    ModelledTypeAudit,
    SkinAudit,
    SourceProfile,
    TargetProfile,
)
from serenity_importer.skins import audit_skins


HULL_A = 80983   # Dziewanna
HULL_B = 91901   # Physeter
TQ_HULL = 638    # Raven -- in the target, never in scope


def _profile(cls):
    return cls(
        repository_root="",
        client_root="",
        export_root="",
        public_export_root="",
        version="",
        build=0,
        region="",
        index_sha256="",
        **({"resfiles_root": ""} if cls is SourceProfile else {}),
    )


class AuditSkinsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source = {
            "skins": {
                10: {
                    "internalName": "Dziewanna Midnight",
                    "skinMaterialID": 3052,
                    "types": [HULL_A],
                },
                11: {
                    "internalName": "Physeter Gold",
                    "skinMaterialID": 3049,
                    "types": [HULL_B, TQ_HULL],
                },
                12: {
                    "internalName": "Raven Something",
                    "skinMaterialID": 3052,
                    "types": [TQ_HULL],
                },
            },
            "skinMaterials": {
                3052: {"materialSetID": 900},
                3049: {"materialSetID": 901},
            },
            "skinLicenses": {
                50: {"skinID": 10, "licenseTypeID": 4001, "duration": -1},
                51: {"skinID": 10, "licenseTypeID": 4002, "duration": 7},
                52: {"skinID": 11, "licenseTypeID": 4003, "duration": 365},
            },
        }
        self.target = {"skins": {}, "skinMaterials": {}, "skinLicenses": {}}
        self.material_sets = {
            900: {"sofFactionName": "zhongchuan", "sofRaceHint": "concord"},
            901: {"sofFactionName": "mordubase", "sofRaceHint": None},
        }

    def _run(self, **kwargs):
        options = {
            "source_tables": self.source,
            "target_tables": self.target,
            "hull_type_ids": {HULL_A, HULL_B},
            "target_material_set_ids": {901},
            "source_material_sets": self.material_sets,
            "sof_faction_resolves": lambda name: name == "mordubase",
        }
        options.update(kwargs)
        return audit_skins(**options)

    def test_a_skin_reaches_the_plan_only_through_a_hull_in_scope(self) -> None:
        # Skin 12 dresses a Tranquility hull the import never touches. Nothing
        # else can put a skin in the plan, so it is simply absent.
        self.assertEqual([skin.skin_id for skin in self._run()], [10, 11])

    def test_a_skins_hull_list_is_narrowed_to_what_is_in_scope(self) -> None:
        # Skin 11 also names a hull the target already owns. Carrying that
        # entry across would index a Serenity skin against a Tranquility ship.
        physeter = next(s for s in self._run() if s.skin_id == 11)
        self.assertEqual(physeter.ship_type_ids, [HULL_B])

    def test_licences_group_by_skin_and_prefer_the_named_type_id(self) -> None:
        dziewanna = next(s for s in self._run() if s.skin_id == 10)
        self.assertEqual(dziewanna.license_type_ids, [4001, 4002])

    def test_a_material_set_the_target_has_is_not_reinserted(self) -> None:
        by_id = {skin.skin_id: skin for skin in self._run()}
        self.assertTrue(by_id[10].material_set_is_new)   # set 900 is new
        self.assertFalse(by_id[11].material_set_is_new)  # set 901 is present

    def test_an_unresolved_sof_faction_warns_rather_than_refusing(self) -> None:
        # The target knows `mordubase` and not `zhongchuan`. A hull whose paint
        # job is unknown still flies -- refusing it would trade a working ship
        # for a cosmetic.
        dziewanna = next(s for s in self._run() if s.skin_id == 10)
        self.assertFalse(dziewanna.sof_faction_resolved)
        self.assertTrue(dziewanna.compatible)
        self.assertTrue(
            any("zhongchuan" in warning for warning in dziewanna.warnings)
        )

    def test_a_missing_material_is_a_blocker(self) -> None:
        del self.source["skinMaterials"][3052]
        dziewanna = next(s for s in self._run() if s.skin_id == 10)
        self.assertFalse(dziewanna.compatible)

    def test_a_shared_skin_row_is_only_reported_when_it_disagrees(self) -> None:
        # Skin 11, whose `mordubase` faction resolves, so the only warning it
        # can carry is the one under test.
        self.target["skins"][11] = dict(self.source["skins"][11])
        self.assertEqual(next(s for s in self._run() if s.skin_id == 11).warnings, [])
        self.target["skins"][11] = {"internalName": "Something else"}
        self.assertTrue(next(s for s in self._run() if s.skin_id == 11).warnings)


def _hull(type_id: int) -> ModelledTypeAudit:
    return ModelledTypeAudit(
        source_type_id=type_id,
        category_id=6,
        name=f"Hull {type_id}",
        group_id=900,
        group_name="Battleship",
        market_group_id=None,
        graphic_id=type_id,
        sof_hull_name="",
        sof_faction_name="",
        sof_race_name="",
        sof_material_set_id=None,
        published=True,
    )


class RestrictToTests(unittest.TestCase):
    def _audit(self) -> ImportAudit:
        return ImportAudit(
            format="serenity-import-audit",
            version=1,
            source=_profile(SourceProfile),
            target=_profile(TargetProfile),
            modelled=[_hull(HULL_A), _hull(HULL_B)],
            unpublished_ship_ids=[],
            shared_ship_changes=[],
            skins=[
                SkinAudit(
                    skin_id=10,
                    internal_name="Two hulls",
                    skin_material_id=1,
                    material_set_id=900,
                    ship_type_ids=[HULL_A, HULL_B],
                ),
                SkinAudit(
                    skin_id=11,
                    internal_name="One hull",
                    skin_material_id=2,
                    material_set_id=901,
                    ship_type_ids=[HULL_B],
                ),
            ],
        )

    def test_a_skin_whose_every_hull_left_is_dropped(self) -> None:
        narrowed = self._audit().restrict_to([HULL_A])
        self.assertEqual([skin.skin_id for skin in narrowed.skins], [10])

    def test_a_surviving_skin_stops_naming_the_hull_that_left(self) -> None:
        # The catalogue indexes hulls by skin, so a stale entry here would put
        # a type ID nobody carries into `shipTypesByTypeID`.
        narrowed = self._audit().restrict_to([HULL_A])
        self.assertEqual(narrowed.skins[0].ship_type_ids, [HULL_A])

    def test_narrowing_does_not_mutate_the_audit_it_came_from(self) -> None:
        audit = self._audit()
        audit.restrict_to([HULL_A])
        self.assertEqual(audit.skins[0].ship_type_ids, [HULL_A, HULL_B])

    def test_a_skin_is_not_a_root_a_selection_may_name(self) -> None:
        with self.assertRaises(ValueError):
            self._audit().restrict_to([10])


class InstallSkinCatalogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tables = {
            "skins": {
                10: {
                    "internalName": "Dziewanna Midnight",
                    "skinMaterialID": 3052,
                    "types": [HULL_A],
                    "allowCCPDevs": True,
                    "skinDescription": 700,
                    "visibleSerenity": True,
                    "visibleTranquility": False,
                },
            },
            "skinMaterials": {3052: {"materialSetID": 900, "displayNameID": 701}},
            "skinLicenses": {
                50: {"skinID": 10, "licenseTypeID": 4001, "duration": -1},
                51: {"skinID": 10, "licenseTypeID": 4002, "duration": 7},
            },
        }
        self.types = {
            4001: {"typeNameID": 800, "groupID": 1950, "published": 1},
            4002: {"typeNameID": 801, "groupID": 1952, "published": 1},
        }
        self.groups = {
            1950: {"groupNameID": 900, "published": 1},
            1952: {"groupNameID": 901, "published": 1},
        }
        self.messages = {
            700: "A midnight livery.",
            701: "Midnight",
            800: "Dziewanna Midnight SKIN",
            801: "Dziewanna Midnight SKIN (7 Days)",
            900: "Permanent SKIN",
            901: "7-Day SKIN",
        }
        self.skin = SkinAudit(
            skin_id=10,
            internal_name="Dziewanna Midnight",
            skin_material_id=3052,
            material_set_id=900,
            ship_type_ids=[HULL_A],
            license_type_ids=[4001, 4002],
        )
        # A catalogue that already knows one unrelated skin, one hull and one
        # material -- what the target actually looks like, in miniature.
        self.document = {
            "counts": {
                "skins": 1,
                "shipTypes": 1,
                "materials": 1,
                "licenseTypes": 1,
            },
            "skinsBySkinID": {"1": {"skinID": 1, "internalName": "Existing"}},
            "shipTypesByTypeID": {
                str(HULL_A): {
                    "typeID": HULL_A,
                    "skinIDs": [1],
                    "materialIDs": [7],
                    "licenseTypeIDs": [999],
                }
            },
            "materialsByMaterialID": {
                "7": {
                    "skinMaterialID": 7,
                    "materialSetID": 7,
                    "skinIDs": [1],
                    "shipTypeIDs": [HULL_A],
                    "licenseTypeIDs": [999],
                }
            },
            "licenseTypesByTypeID": {"999": {"licenseTypeID": 999}},
        }

    def _install(self):
        from serenity_importer.skins import install_skin_catalog

        return install_skin_catalog(
            self.document,
            [self.skin],
            self.tables,
            self.types,
            self.groups,
            self.messages,
        )

    def test_the_catalogue_is_merged_rather_than_rebuilt(self) -> None:
        # The document indexes the target's own skins -- on a real target,
        # 6955 of them including 667 Serenity-exclusive ones the Tranquility
        # SDE ships anyway. Regenerating it from what this import carries
        # would drop every one.
        self._install()
        self.assertIn("1", self.document["skinsBySkinID"])
        self.assertIn("10", self.document["skinsBySkinID"])

    def test_an_existing_hull_index_gains_entries_without_losing_them(self) -> None:
        self._install()
        entry = self.document["shipTypesByTypeID"][str(HULL_A)]
        self.assertEqual(entry["skinIDs"], [1, 10])
        self.assertEqual(entry["materialIDs"], [7, 3052])
        self.assertEqual(entry["licenseTypeIDs"], [999, 4001, 4002])

    def test_counts_are_recomputed_from_the_merged_indexes(self) -> None:
        self._install()
        self.assertEqual(
            self.document["counts"],
            {"skins": 2, "shipTypes": 1, "materials": 2, "licenseTypes": 3},
        )

    def test_a_licence_entry_matches_the_generator_shape(self) -> None:
        self._install()
        licence = self.document["licenseTypesByTypeID"]["4002"]
        self.assertEqual(
            licence,
            {
                "licenseTypeID": 4002,
                "skinID": 10,
                "skinMaterialID": 3052,
                "internalName": "Dziewanna Midnight",
                "shipTypeIDs": [HULL_A],
                "duration": 7,
                "typeName": "Dziewanna Midnight SKIN (7 Days)",
                "published": True,
                "groupID": 1952,
                "groupName": "7-Day SKIN",
                "groupPublished": True,
                "isSingleUse": False,
                "missingSkinDefinition": False,
            },
        )

    def test_published_reads_the_clients_integer_not_a_boolean(self) -> None:
        # The client writes 0/1 where the SDE writes true/false. An identity
        # check against `True` would report every licence unpublished.
        self.types[4001]["published"] = 0
        self._install()
        self.assertFalse(
            self.document["licenseTypesByTypeID"]["4001"]["published"]
        )

    def test_message_ids_are_resolved_the_way_a_rebuild_would_write_them(self) -> None:
        self._install()
        skin = self.document["skinsBySkinID"]["10"]
        self.assertEqual(skin["skinDescription"], {"en": "A midnight livery."})
        self.assertEqual(skin["material"]["displayName"], {"en": "Midnight"})

    def test_the_skins_hull_list_is_the_narrowed_one(self) -> None:
        # The source row may name hulls a partial import dropped; the audit's
        # list is the one that survived `restrict_to`.
        self.tables["skins"][10]["types"] = [HULL_A, HULL_B]
        self._install()
        self.assertEqual(
            self.document["skinsBySkinID"]["10"]["shipTypeIDs"], [HULL_A]
        )


if __name__ == "__main__":
    unittest.main()
