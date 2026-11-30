import hashlib
import importlib.util
import marshal
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import nebula_items_3712181_adapter as adapter
import nebula_chemistry_3712181_adapter as chemistry_adapter
import patch_3712181_nebula_items as patcher
from legacy_chemistry_3712181_adapter import _evejs_chemistry_table, _evejs_install_legacy_chemistry


class NebulaItemsTests(unittest.TestCase):
    def test_added_rows_never_shadow_stock_and_follow_reload(self):
        class Loader:
            stock = {356: object()}

            @classmethod
            def GetData(cls):
                return cls.stock

        stock_group = Loader.stock[356]
        adapter._evejs_install_nebula_rows(Loader, {27039: {"typeID": 27039}, 356: {"groupID": 356}})
        rows = Loader.GetData()
        self.assertIs(rows[356], stock_group)
        self.assertEqual(rows[27039].typeID, 27039)
        self.assertEqual(set(rows), {356, 27039})
        self.assertEqual(len(rows), 2)
        Loader.stock = {356: stock_group, 27039: object()}
        self.assertIs(Loader.GetData(), Loader.stock)
        self.assertIs(Loader.GetData()[27039], Loader.stock[27039])

    def test_bad_optional_row_leaves_other_item_and_native_rows_available(self):
        original = {1: object()}

        class Loader:
            @staticmethod
            def GetData():
                return original

        with self.assertLogs(adapter._nebula_log, level="ERROR"):
            adapter._evejs_install_nebula_rows(Loader, {2: None, 3: {"typeID": 3}})
            rows = Loader.GetData()
        self.assertIs(rows.get(1), original[1])
        self.assertNotIn(2, rows)
        self.assertEqual(rows[3].typeID, 3)

    def test_only_new_localization_keys_are_resolved_by_adapter(self):
        namespace = {"GetLocalizedTypeName": lambda *args, **kwargs: (args, kwargs)}
        adapter._evejs_install_nebula_labels(namespace, {"GetLocalizedTypeName": {-108156: "Clay Pigeon Blueprint"}})
        name = namespace["GetLocalizedTypeName"]
        self.assertEqual(name(-108156), "Clay Pigeon Blueprint")
        self.assertEqual(name(100323, languageID="en-us"), ((100323,), {"languageID": "en-us"}))

    def test_existing_icon_resolution_does_not_create_or_replace_files(self):
        data = b"example icon contents"
        path = "res:/ui/texture/icons/30_64_1.png"
        cache = "aa/aabbcc"
        md5 = hashlib.md5(data).hexdigest()
        digest = hashlib.sha256(data).hexdigest()
        definition = {"_key": 1641, "iconFile": path}
        proof = {"path": path, "md5": md5, "sha256": digest, "bytes": len(data)}
        target = {"icons": {1641: definition}}
        binding = {"iconID": 1641, "kind": "icon", "disposition": "reuse",
                   "sourceDefinition": definition, "targetDefinition": definition,
                   "sourceResource": proof, "targetResource": proof}
        with tempfile.TemporaryDirectory() as folder:
            stage_root = Path(folder)
            file = stage_root / "ResFiles" / cache
            file.parent.mkdir(parents=True)
            file.write_bytes(data)
            index = {path.casefold(): (cache, md5, len(data))}
            self.assertEqual(patcher.verified_icon(binding, target, stage_root, index)["sha256"], digest)
            with self.assertRaisesRegex(ValueError, "Only verified in-place icon reuse"):
                patcher.verified_icon(dict(binding, disposition="add"), target, stage_root, index)
            with self.assertRaisesRegex(ValueError, "icon proofs differ"):
                patcher.verified_icon(dict(binding, sourceResource=dict(proof, sha256="0" * 64)),
                                      target, stage_root, index)
            self.assertEqual(file.read_bytes(), data)
            self.assertEqual(list(file.parent.iterdir()), [file])

    def test_candidate_recipe_joins_the_existing_facility(self):
        def loader(stock):
            return SimpleNamespace(GetData=lambda: stock)

        existing = SimpleNamespace(recipeID=121, maxMultiplier=2)
        header = SimpleNamespace(duration=40)
        data = SimpleNamespace(
            RecipeData=loader({121: header}), RecipeInputData=loader({}), RecipeOutputData=loader({}),
            RecipeOutputTransformData=loader({}), RecipeFacilitiesData=loader({87119: SimpleNamespace(recipes=[existing])}),
            _evejs_install_legacy_chemistry=_evejs_install_legacy_chemistry,
        )
        package = ModuleType("neotype")
        package.data = data
        source = {87119: {27039: {"duration": 120, "nameID": 100323, "recipeType": "manufacturing",
                                 "inputs": [{"typeID": 27029, "quantity": 1111}],
                                 "outputs": [{"typeID": 27038, "quantity": 1}],
                                 "transforms": [], "maxMultiplier": 1}}}
        with patch.dict(sys.modules, {"neotype": package}):
            adapter._evejs_install_nebula_recipes({}, source)
        self.assertIs(data.RecipeData.GetData()[121], header)
        recipes = data.RecipeFacilitiesData.GetData()[87119].recipes
        self.assertIs(recipes[0], existing)
        self.assertEqual([row.recipeID for row in recipes], [121, 27039])
        self.assertEqual(data.RecipeInputData.GetData()[27039].inputs[0].quantity, 1111)
        self.assertEqual(data.RecipeOutputData.GetData()[27039].outputs[0].typeID, 27038)

    def test_stage1_native_traits_and_fixed_transforms_preserve_other_recipes(self):
        def loader(stock):
            return SimpleNamespace(GetData=lambda: stock)

        stock_trait = SimpleNamespace(traits=[SimpleNamespace(inputIndex=0, traitID=100)])
        data = SimpleNamespace(
            RecipeData=loader({}), RecipeInputData=loader({}), RecipeOutputData=loader({}),
            RecipeInputTraitData=loader({121: stock_trait}), RecipeOutputTransformData=loader({}),
            RecipeFacilitiesData=loader({}), _evejs_chemistry_table=_evejs_chemistry_table,
            _evejs_install_legacy_chemistry=_evejs_install_legacy_chemistry,
        )
        package = ModuleType("neotype")
        package.data = data
        plain = {"duration": 30, "nameID": 722564, "recipeType": "manufacturing",
                 "inputs": [{"typeID": 83891, "quantity": 1}], "outputs": [{"typeID": 83899, "quantity": 40}],
                 "transforms": [], "maxMultiplier": 15}
        transform = {"outputIndex": 0, "propertyID": 4, "op": "fixed", "fixedValue": 2000}
        catalysis = dict(plain, inputTraits=[{"inputIndex": 0, "traitID": 171}], transforms=[transform])
        malformed = dict(plain, inputTraits=[{"inputIndex": 0}])
        facilities = {88063: {10083899: catalysis, 1: malformed, 2: plain},
                      97518: {10083899: catalysis}, 88064: {10083899: catalysis}}
        with patch.dict(sys.modules, {"neotype": package}), self.assertLogs(chemistry_adapter._logger, "ERROR"):
            chemistry_adapter._evejs_install_nebula_recipes({}, facilities)
        traits = data.RecipeInputTraitData.GetData()
        self.assertIs(traits[121], stock_trait)
        self.assertEqual(vars(traits[10083899].traits[0]), {"inputIndex": 0, "traitID": 171})
        projected = data.RecipeOutputTransformData.GetData()[10083899].transforms[0]
        self.assertEqual(vars(projected), {**transform, "linearConstant": None})
        self.assertEqual(set(data.RecipeData.GetData()), {10083899, 2})
        assignments = data.RecipeFacilitiesData.GetData()
        self.assertEqual([row.recipeID for row in assignments[88063].recipes], [10083899, 2])
        self.assertEqual([(row.recipeID, row.maxMultiplier) for row in assignments[97518].recipes], [(10083899, 15)])
        self.assertEqual([(row.recipeID, row.maxMultiplier) for row in assignments[88064].recipes], [(10083899, 15)])
        self.assertNotIn(87120, assignments)

    def test_v1_recipe_receipt_can_verify_equivalent_marshal_encodings(self):
        header = importlib.util.MAGIC_NUMBER + bytes(12)
        source = header + marshal.dumps(compile("pass", "fixture.py", "exec"))
        before = patcher.patched_member(source, "recipes", {1: {"x": 2, "y": 3}})
        reordered = patcher.patched_member(source, "recipes", {1: {"y": 3, "x": 2}})
        changed = patcher.patched_member(source, "recipes", {1: {"x": 2, "y": 4}})
        self.assertNotEqual(before, reordered)
        self.assertTrue(patcher.matches_v1_recipe_member(before, reordered))
        self.assertFalse(patcher.matches_v1_recipe_member(before, changed))

    def test_v2_heavy_printer_predecessor_is_frozen(self):
        approval = patcher.stage.read_json(patcher.stage.REPO_ROOT /
                                          "server/src/services/frontier/data/nebulaStage1Recipes3712181.json")["recipes"]
        predecessor = patcher.heavy_printer_profile(approval)
        dust = next(row for row in predecessor if row["recipeID"] == 10083899)
        self.assertEqual(dust["facilityTypeID"], 87120)
        self.assertNotIn("facilityTypeIDs", dust)
        dust["maxMultiplier"] += 1
        with self.assertRaisesRegex(ValueError, "predecessor differs"):
            patcher.heavy_printer_profile(predecessor)

    def test_published_mineral_view_preserves_clay_and_original_type_fields(self):
        osmium = SimpleNamespace(typeID=78424, groupID=18, iconID=25765, published=False, mass=0, uniqueField="original")
        thorium = SimpleNamespace(typeID=78425, groupID=18, iconID=25766, published=False, mass=1172)
        other = object()
        stock = {78424: osmium, 10: other}
        loader = SimpleNamespace(GetData=lambda: stock)
        injected = {"Types": loader}
        header = importlib.util.MAGIC_NUMBER + bytes(12)
        source = header + marshal.dumps(compile("pass", "fixture.py", "exec"))
        wrapper = patcher.patched_member(
            source, "published_types", {"types": {"Types": {27039: {"typeID": 27039}}}, "mineralIcons": patcher.MINERAL_ICONS},
            patcher.MINERAL_PUBLICATION_ADAPTER,
        )
        exec(marshal.loads(wrapper[16:]), injected)
        with self.assertLogs(injected["_nebula_log"], "ERROR"):
            first = loader.GetData()
        self.assertTrue(first[78424].published)
        self.assertFalse(osmium.published)
        self.assertEqual(first[78424].uniqueField, "original")
        self.assertEqual(first[27039].typeID, 27039)
        self.assertIs(first[10], other)
        stock = {**stock, 78425: thorium}
        refreshed = loader.GetData()
        self.assertTrue(refreshed[78425].published)
        self.assertFalse(thorium.published)
        self.assertEqual(refreshed[78425].mass, 1172)


if __name__ == "__main__":
    unittest.main()
