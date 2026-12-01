"""Verify the isolated Nebula client transaction and target recipe planner."""

import hashlib
import json
import marshal
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import test_3767371_rasp_berth_catalog as native_fixture


TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import patch_3712181_legacy_chemistry as standard_chemistry
import patch_3712181_nebula_items as nebula
from verify_3693609_stage import verify_archive


BUILD = 3767371
BLUEPRINT = 27039
ROOT = TOOLS.parents[1]
STOCK = ROOT / "clientbuilds/EF-3767371-Staging"
STORE = ROOT / "_local/nebula-content-conversion/3767371-stage1/store"
CATALOG = ROOT / "_local/frontier-catalogs/3767371"
OVERLAY = "nebula-recipe-overlay.json"
EVIDENCE = "nebula-item-evidence.json"
MANIFEST = "manifest.json"
ITEM_TYPES = "data/itemTypes/data.json"
INDEXES = ("resfileindex.txt", "resfileindex_Windows.txt", "resfileindex_prefetch.txt")
RECEIPT = "nebulaContent3767371"


def read_json(path):
    return json.loads(path.read_bytes())


def write_json(path, payload):
    path.write_text(json.dumps(payload), encoding="utf-8")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def copy_file(source, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, path)


def loader(rows):
    return SimpleNamespace(GetData=lambda: rows)


@unittest.skipUnless(sys.version_info[:2] == (3, 12) and (STOCK / "code.ccp").is_file()
                     and (STORE / OVERLAY).is_file() and (CATALOG / MANIFEST).is_file(),
                     "Requires CPython 3.12, exact target client data and generated Nebula Stage 1 store")
class NebulaStage1TargetTests(unittest.TestCase):
    def test_transaction_and_native_plans_match_stage1_receipt(self):
        approved = read_json(STORE / OVERLAY)
        evidence = read_json(STORE / EVIDENCE)
        target = nebula.read_target_tables(build=BUILD)
        short_temp = ROOT / "_local/tmp"
        short_temp.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="neb-", dir=short_temp) as scratch:
            base = Path(scratch)
            candidate = base / "candidate"
            store = candidate / "store"
            stage = candidate / "stage" / str(BUILD)
            self.copy_store(store, approved)
            assets = self.prepare_stage(stage, approved, evidence, target)
            before = {path: digest(path) for path in assets}
            official_before = digest(STOCK / "code.ccp")
            marker_path = stage / nebula.stage.STAGE_MARKER_NAME
            archive = stage / "code.ccp"
            with (patch.object(nebula, "CANDIDATE_ROOT", base),
                  patch.object(nebula.stage, "check_stage", side_effect=self.fixture_check),
                  patch.object(nebula.stage, "assert_stage_stopped")):
                apply = lambda **options: nebula.apply(
                    stage, store / EVIDENCE, [BLUEPRINT], store / OVERLAY, build=BUILD, **options)
                original_overlay = (store / OVERLAY).read_bytes()
                pristine = digest(archive)
                write_json(store / OVERLAY, {**read_json(store / OVERLAY), "targetBuild": 3712181})
                with self.assertRaises(ValueError):
                    apply()
                self.assertEqual(digest(archive), pristine)
                (store / OVERLAY).write_bytes(original_overlay)

                receipt = apply()
                self.assertEqual(receipt["build"], BUILD)
                self.assertEqual(receipt["sourceBuild"], 2703993)
                self.assertEqual(receipt["sourceTypeIDs"], [BLUEPRINT])
                self.assertEqual(receipt["recipeOverlayVersion"], 3)
                self.assertEqual(receipt["recipeOverlaySha256"], digest(store / OVERLAY))
                self.assertEqual(receipt["itemEvidenceSha256"], digest(store / EVIDENCE))
                self.assertNotIn("publishedMineralTypeIDs", receipt)
                self.assertEqual(set(receipt["members"]), set(nebula.MEMBERS))
                canonical_marker = read_json(marker_path)
                self.assertEqual(canonical_marker[RECEIPT], receipt)
                backup = Path(receipt["clientPatchBackup"])
                verify_archive(backup / "code.ccp", archive, receipt["members"], BUILD)
                self.assertEqual(standard_chemistry.inspect_archive(archive, BUILD), "patched")
                after = {path: digest(path) for path in (archive, marker_path, stage / "manifest.dat")}
                self.assertEqual(apply(check=True), receipt)
                self.assertEqual(apply(), receipt)
                self.assertEqual({path: digest(path) for path in after}, after)
                self.assertEqual(list(backup.parent.iterdir()), [backup])
                write_json(store / EVIDENCE, {**evidence, "targetBuild": 3712181})
                with self.assertRaises(ValueError):
                    apply(check=True)
                self.assertEqual({path: digest(path) for path in after}, after)

            self.assertEqual({path: digest(path) for path in assets}, before)
            self.assertEqual({path for path in (stage / "ResFiles").rglob("*") if path.is_file()}, set(assets))
            self.assertEqual(digest(STOCK / "code.ccp"), official_before)
            self.assert_item_wrappers(archive, evidence)
            self.assert_native_plans(archive, approved["recipes"])

    def copy_store(self, store, approved):
        for relative in (ITEM_TYPES, EVIDENCE):
            copy_file(STORE / relative, store / relative)
        manifest = read_json(STORE / MANIFEST)
        self.assertEqual(digest(STORE / MANIFEST), approved["storeManifestSHA256"])
        self.assertEqual(digest(store / ITEM_TYPES), approved["itemTypesSHA256"])
        self.assertEqual(digest(store / EVIDENCE), manifest["nebulaContent"]["itemEvidence"]["sha256"])
        manifest["outputDataDir"] = str(store / "data")
        write_json(store / MANIFEST, manifest)
        write_json(store / OVERLAY, {**approved, "storeManifestSHA256": digest(store / MANIFEST)})

    def prepare_stage(self, stage, approved, evidence, target):
        _, profile = nebula.stage.resolve_profile(BUILD, "blue.pyd", None)
        for relative in (*INDEXES, "manifest.dat", "code.ccp",
                         *(nebula.stage.manifest_relative_path(name) for name in profile["manifestTargets"])):
            copy_file(STOCK / relative, stage / relative)
        icon_ids = {row["iconID"] for item in evidence["items"] for row in item["assetBindings"]}
        for recipe in approved["recipes"]:
            for slot in (*recipe["inputs"], *recipe["outputs"]):
                icon = target["Types"][slot["typeID"]].get("iconID")
                if icon is not None:
                    icon_ids.add(icon)
        index = nebula.casefold_resource_index(STOCK, build=BUILD)
        assets = []
        for icon in sorted(icon_ids):
            logical_path = target["icons"][icon]["iconFile"].casefold()
            relative, _, _ = index[logical_path]
            asset = stage / "ResFiles" / relative
            copy_file(STOCK / "ResFiles" / relative, asset)
            assets.append(asset)
        archive = stage / "code.ccp"
        standard_chemistry.patch_archive(archive, BUILD)
        manifest = stage / "manifest.dat"
        nebula.stage.refresh_manifest_atomic(manifest, stage, profile)
        write_json(stage / nebula.stage.STAGE_MARKER_NAME, {
            "format": nebula.stage.STAGE_FORMAT, "platform": "windows", "nativeBlue": "blue.pyd",
            "build": BUILD, "patchState": "complete", "sourceRoot": str(STOCK),
            "stagePath": str(stage), "stagingBase": str(stage.parent), "resFiles": {"mode": "copy"},
            "currentHashes": {"code.ccp": digest(archive), "manifest.dat": digest(manifest)},
        })
        return assets

    def fixture_check(self, stage, **_):
        # The copied archive, exact manifest inputs and relevant icons are real.
        # Executable, certificate and entire-cache checks belong to full staging.
        _, profile = nebula.stage.resolve_profile(BUILD, "blue.pyd", None)
        self.assertTrue(nebula.stage.manifest_hashes_match(stage / "manifest.dat", stage, profile))
        report = {"codeCcpSha256": digest(stage / "code.ccp"), "manifestSha256": digest(stage / "manifest.dat")}
        marker = read_json(stage / nebula.stage.STAGE_MARKER_NAME)
        self.assertEqual(marker["currentHashes"],
                         {"code.ccp": report["codeCcpSha256"], "manifest.dat": report["manifestSha256"]})
        return report

    def assert_item_wrappers(self, archive, evidence):
        with ZipFile(archive) as patched, ZipFile(STOCK / "code.ccp") as stock:
            def install(member, role, namespace):
                payload = patched.read(member)
                original = stock.read(member)
                self.assertEqual(payload[:16], original[:16])
                code = marshal.loads(payload[16:])
                source, adapter, rows = (value for value in code.co_consts if isinstance(value, bytes))
                self.assertEqual(source, original)
                exec(marshal.loads(adapter), namespace)
                namespace[f"_evejs_install_nebula_{role}"](namespace, marshal.loads(rows))

            base_type = SimpleNamespace(typeID=27038, published=False)
            native_types = {27038: base_type}
            types = {"Types": loader(native_types), "Groups": loader({}), "Categories": loader({})}
            install(nebula.TYPE_MEMBER, "types", types)
            row = types["Types"].GetData()[BLUEPRINT]
            self.assertEqual((row.typeID, row.groupID, row.published), (BLUEPRINT, 356, False))
            self.assertIs(types["Types"].GetData()[27038], base_type)
            self.assertNotIn(BLUEPRINT, native_types)
            self.assertEqual(types["Groups"].GetData()[356].categoryID, 9)
            self.assertIn(9, types["Categories"].GetData())
            stock_label = lambda message_id: f"stock:{message_id}"
            names = {lookup: stock_label for _, _, lookup, _ in nebula.LABEL_FIELDS.values()}
            names["GetLocalizedTypeDescription"] = stock_label
            install("evetypes/localizationUtils.pyc", "labels", names)
            self.assertEqual(names["GetLocalizedTypeName"](row.typeNameID), "Clay Pigeon Blueprint")
            self.assertEqual(names["GetLocalizedTypeName"](100323), "stock:100323")
            expected = next(item["sourceDogma"] for item in evidence["items"] if item["typeID"] == BLUEPRINT)
            dogma = loader({})
            with patch.dict(sys.modules, {"dogma.data": SimpleNamespace(TypeDogma=dogma)}):
                install("dogma/__init__.pyc", "dogma", {})
            self.assertEqual([vars(attribute) for attribute in dogma.GetData()[BLUEPRINT].dogmaAttributes],
                             expected["dogmaAttributes"])

    def assert_native_plans(self, archive, recipes):
        runtime = native_fixture.RaspNativeCatalogTests
        stock = runtime.stock_tables()
        data_root = ROOT / "server/src/services/frontier/data"
        target = read_json(data_root / "chemistry3767371.json")
        caps = {int(key): rules for key, rules in target["facilities"].items()}
        original_recipe = stock["RecipeData"][31]
        for facility_id, assignments in caps.items():
            stock["RecipeFacilitiesData"][facility_id] = SimpleNamespace(recipes=[
                SimpleNamespace(recipeID=int(recipe_id), maxMultiplier=cap) for recipe_id, cap in assignments.items()
            ])
        kinds = {item["typeID"]: item["quantityKind"] for item in target["types"] if item["quantityKind"]}
        for recipe in recipes:
            for slot in (*recipe["inputs"], *recipe["outputs"]):
                kinds.setdefault(slot["typeID"], "discrete")
        with runtime.native_environment(archive, stock):
            from neotype import data, recipecatalog, recipeplan

            self.assertIs(data.get_recipe(31), original_recipe)
            self.assertIn(10098323, data.get_recipe_ids_for_facility(88070))
            for facility_id, assignments in caps.items():
                for recipe_id, cap in assignments.items():
                    self.assertEqual(data.get_recipe_max_multiplier(facility_id, int(recipe_id)), cap)
            for recipe in recipes:
                recipe_id = recipe["recipeID"]
                facilities = recipe.get("facilityTypeIDs", [recipe.get("facilityTypeID")])
                for facility in facilities:
                    self.assertIn(recipe_id, data.get_recipe_ids_for_facility(facility))
                    self.assertEqual(data.get_recipe_max_multiplier(facility, recipe_id), recipe["maxMultiplier"])
                rows = recipecatalog.read_recipe_rows(recipe_id)
                self.assertEqual(rows["inputs"], [(index, slot["typeID"], slot["quantity"])
                                                  for index, slot in enumerate(recipe["inputs"])])
                self.assertEqual(rows["outputs"], [(index, slot["typeID"], slot["quantity"])
                                                   for index, slot in enumerate(recipe["outputs"])])
                expected_traits = [(trait["inputIndex"], trait["traitID"])
                                   for trait in recipe.get("inputTraits", [])]
                self.assertEqual(rows["input_traits"], expected_traits)
                slots = {index: {
                    "type_id": type_id, "available_quantity": quantity * recipe["maxMultiplier"],
                    "properties": {int(key): value for key, value in
                                   target["defaultProperties"].get(str(type_id), {}).items()},
                    "trait_ids": [trait for slot, trait in expected_traits if slot == index],
                } for index, type_id, quantity in rows["inputs"]}
                ranges = {index: {int(key): (bound["min"], bound["max"]) for key, bound in
                                  target["propertyRanges"].get(str(type_id), {}).items()}
                          for index, type_id, _ in rows["outputs"]}
                duration = recipecatalog.read_recipe_duration(recipe_id)
                result = recipeplan.plan_recipe(recipe_id, rows, slots, ranges, kinds, duration,
                                                requested_multiplier=1)
                expected_properties = {row["propertyID"]: row["fixedValue"] for row in recipe.get("transforms", [])}
                output = recipe["outputs"][0]
                self.assertEqual(result["outputs"][0], {"type_id": output["typeID"], "quantity": output["quantity"],
                                                     "properties": expected_properties, "yield": 1})
                self.assertEqual(result["duration"], recipe["duration"])
