from pathlib import Path
import pickle
from types import SimpleNamespace

import pytest

from eve_online_importer import catalog, data


@pytest.fixture
def source_catalog(monkeypatch):
    source = SimpleNamespace(tq_root=Path("source"))
    target = SimpleNamespace(tq_root=Path("target"))
    reads = []
    record = object()
    messages = {10: (b"Zephyr", None, {}), 11: ("Rifter", None, {}),
                12: ("Omen \u2014 Navy Issue", None, {}), 20: (b"Prototype Exploration Ship",),
                21: ("Frigate",), 22: ("Blueprint",), 30: ("Ship",), 31: ("Blueprint",)}
    def read(actual, verify=False):
        assert actual is record and verify
        reads.append(actual)
        return pickle.dumps(("en-us", messages), protocol=4)
    class Planner:
        def __init__(self, src, dst, destination):
            assert src == source.tq_root and dst == target.tq_root
            self.source_index = SimpleNamespace(get=lambda path: record if path.endswith("_en-us.pickle") else None,
                                                read=read)
        def table(self, name, *, source):
            if not source:
                assert name == "types"
                return {587: {"typeNameID": 999}}
            return {
                "types": {2078: {"typeNameID": 10, "groupID": 1022, "published": 1},
                          587: {"typeNameID": 11, "groupID": 25, "published": 1},
                          17709: {"typeNameID": 12, "groupID": 25, "published": 0},
                          99999: {"groupID": 105, "published": 0}},
                "groups": {1022: {"groupNameID": 20, "categoryID": 6},
                           25: {"groupNameID": 21, "categoryID": 6},
                           105: {"groupNameID": 22, "categoryID": 9}},
                "categories": {6: {"categoryNameID": 30}, 9: {"categoryNameID": 31}},
            }[name]
        def _messages(self):
            raise AssertionError("Catalog must not read all source/target language dictionaries")
    monkeypatch.setattr(catalog, "load_clients", lambda *_: (source, target))
    monkeypatch.setattr(catalog, "client_info", lambda index: {"path": str(index.tq_root)})
    monkeypatch.setattr(data, "_Planner", Planner)
    return reads, messages


def test_catalog_displays_source_only_legacy_names_and_published_state(source_catalog):
    reads, _ = source_catalog
    report = catalog.scan_types(Path("source"), Path("target"))
    rows = {row["typeID"]: row for row in report["types"]}
    assert rows[2078] == {"typeID": 2078, "name": "Zephyr", "groupID": 1022,
        "groupName": "Prototype Exploration Ship", "categoryID": 6, "categoryName": "Ship",
        "published": True, "alreadyInFrontier": False, "status": "source-only"}
    assert rows[587]["alreadyInFrontier"] and rows[587]["status"] == "already-in-frontier"
    assert rows[17709]["name"] == "Omen \u2014 Navy Issue" and not rows[17709]["published"]
    assert rows[99999]["name"] == "99999"
    assert report["counts"] == {"total": 4, "sourceOnly": 3, "published": 2, "publishedSourceOnly": 1}
    assert len(reads) == 1


@pytest.mark.parametrize("query,category,expected", [
    (" zEPHyR ", None, [2078]), ("2078", 6, [2078]), ("2078", 9, []),
    ("", 9, [99999]), ("navy", 6, [17709]),
])
def test_catalog_query_and_category_use_source_identity(source_catalog, query, category, expected):
    report = catalog.scan_types(Path("source"), Path("target"), query=query, category_id=category)
    assert [row["typeID"] for row in report["types"]] == expected


def test_protocol2_byte_strings_decode_as_source_names(source_catalog, monkeypatch):
    # CPython 2 SHORT_BINSTRING has a different representation from a Python 3
    # bytes object serialized with protocol 2 (which introduces a codec GLOBAL).
    payload = b"\x80\x02U\x05en-us}q\x00KdU\x06Zephyr\x85s\x86."
    language, messages = data._primitive_pickle(payload)
    assert language == b"en-us"
    assert messages == {100: (b"Zephyr",)}
    monkeypatch.setattr(data, "_primitive_pickle", lambda _: (language, {10: messages[100]}))
    report = catalog.scan_types(Path("source"), Path("target"), query="Zephyr")
    assert [row["typeID"] for row in report["types"]] == [2078]
