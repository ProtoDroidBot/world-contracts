"""Verify local publication through the exact native type lookup functions."""

from collections import defaultdict
import marshal
from pathlib import Path
import sys
from types import CodeType, FunctionType, SimpleNamespace
import unittest
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from legacy_ship_publication_3712181_adapter import _evejs_install_legacy_ship_publication
from patch_3712181_reflex_creation import UNPUBLISHED_LEGACY_TYPE_IDS, legacy_ship_publication_type_ids


RETAIL = (Path(__file__).resolve().parents[3]
          / "clientbuilds/EF-3712181/EVE Frontier/stillness/code.ccp")
ALREADY_PUBLISHED = 87847
NATIVE_CREATION = 97233


def loader_for(rows):
    class Loader:
        @staticmethod
        def GetData():
            return rows

    return Loader


class LegacyShipPublicationTests(unittest.TestCase):
    def setUp(self):
        self.published_ids = frozenset(legacy_ship_publication_type_ids())
        self.excluded_ids = UNPUBLISHED_LEGACY_TYPE_IDS - self.published_ids
        self.stock = {
            type_id: SimpleNamespace(typeID=type_id, published=type_id == ALREADY_PUBLISHED,
                                     marketGroupID=48 if type_id % 2 else None, groupID=25, graphicID=22)
            for type_id in UNPUBLISHED_LEGACY_TYPE_IDS | {ALREADY_PUBLISHED, NATIVE_CREATION}
        }
        self.loader = loader_for(self.stock)

    def test_only_58_catalog_candidates_change_publication_and_keep_native_fields(self):
        self.assertEqual(len(self.published_ids), 58)
        self.assertEqual(self.excluded_ids, {670, 72512, 82429, 86368, 95748})
        _evejs_install_legacy_ship_publication({"Types": self.loader}, self.published_ids)
        rows = self.loader.GetData()
        self.assertIs(rows, self.loader.GetData())
        self.assertCountEqual(rows, self.stock)
        self.assertEqual({i for i, row in rows.items() if row.published},
                         self.published_ids | {ALREADY_PUBLISHED})
        for type_id in self.published_ids:
            row, source = rows[type_id], self.stock[type_id]
            self.assertFalse(source.published)
            for field in ("typeID", "marketGroupID", "groupID", "graphicID"):
                self.assertEqual(getattr(row, field), getattr(source, field))
        for type_id in self.excluded_ids | {ALREADY_PUBLISHED, NATIVE_CREATION}:
            self.assertIs(rows[type_id], self.stock[type_id])

    def test_one_missing_candidate_leaves_other_rows_available(self):
        missing = min(self.published_ids)
        self.stock.pop(missing)
        _evejs_install_legacy_ship_publication({"Types": self.loader}, self.published_ids)
        with self.assertLogs("legacy_ship_publication_3712181_adapter", "ERROR"):
            rows = self.loader.GetData()
        self.assertNotIn(missing, rows)
        self.assertEqual({i for i, row in rows.items() if row.published},
                         (self.published_ids - {missing}) | {ALREADY_PUBLISHED})

    @unittest.skipUnless(sys.version_info[:2] == (3, 12) and RETAIL.is_file(),
                         "Requires CPython 3.12 and the retail 3712181 archive")
    def test_exact_native_publication_type_listing_and_lookup_apis(self):
        with ZipFile(RETAIL) as archive:
            code = marshal.loads(archive.read("evetypes/__init__.pyc")[16:])
        namespace = {
            "Types": self.loader,
            "Groups": loader_for({25: SimpleNamespace(categoryID=6, published=True)}),
            "Categories": loader_for({6: SimpleNamespace(published=True)}),
            "defaultdict": defaultdict,
            "TypeNotFoundException": KeyError,
            "TypeAttributeNotFoundException": AttributeError,
        }
        required = {
            "GetType", "Exists", "GetTypes", "GetGroupID", "_GetTypeIDsByGroupID", "GetTypeIDsByGroup",
            "_GetAttributeForType", "GetMarketGroupID", "IsPublished",
            "GetGroups", "GetGroup", "_GetAttributeForGroup", "IsGroupPublished", "IsGroupPublishedByGroup",
            "GetCategories", "GetCategory", "GetCategoryID", "GetCategoryIDByGroup", "_GetAttributeForCategory",
            "IsCategoryPublished", "IsCategoryPublishedByGroup", "IsCategoryPublishedByCategory",
        }
        for member in code.co_consts:
            if isinstance(member, CodeType) and member.co_name in required:
                namespace[member.co_name] = FunctionType(member, namespace)
        self.assertTrue(required.issubset(namespace))
        _evejs_install_legacy_ship_publication(namespace, self.published_ids)
        self.assertEqual(namespace["GetTypeIDsByGroup"](25), set(self.stock))
        self.assertTrue(namespace["IsGroupPublishedByGroup"](25))
        self.assertTrue(namespace["IsCategoryPublishedByGroup"](25))
        self.assertTrue(namespace["IsCategoryPublishedByCategory"](6))
        all_rows = namespace["GetTypes"]()
        for type_id in self.stock:
            with self.subTest(type_id=type_id):
                published = type_id in self.published_ids or type_id == ALREADY_PUBLISHED
                self.assertTrue(namespace["Exists"](str(type_id)))
                self.assertIs(namespace["GetType"](type_id), all_rows[type_id])
                self.assertIs(namespace["GetType"](str(type_id)).published, published)
                self.assertIs(namespace["IsPublished"](type_id), published)
                self.assertEqual(namespace["GetGroupID"](type_id), 25)
                self.assertTrue(namespace["IsGroupPublished"](type_id))
                self.assertTrue(namespace["IsCategoryPublished"](type_id))
                self.assertEqual(namespace["GetMarketGroupID"](type_id), self.stock[type_id].marketGroupID)
