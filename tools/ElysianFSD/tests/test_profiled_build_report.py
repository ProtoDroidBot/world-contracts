"""Which profile mismatches may block a write, and which are only drift.

A client that has had a Serenity import applied has different FSD table
*content* than the pristine baseline the profile was captured from, while its
schemas, loaders and resource paths are untouched. That used to mark the build
INCOMPLETE, which made Item Forge refuse every pack with "Build N does not
match an exact writable profile".
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from elysian_fsd import discovery
from elysian_fsd.models import FsdTableProfile


def _table(name: str, **overrides) -> FsdTableProfile:
    values = {
        "name": name,
        "logical_path": f"res:/staticdata/{name}.fsdbinary",
        "hashed_path": f"hash/{name}",
        "resource_md5": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "uncompressed_size": 1024,
        "compressed_size": 512,
        "loader_module": f"{name}Loader",
        "loader_path": Path(f"C:/bin64/{name}Loader.pyd"),
        "resource_path": Path(f"C:/ResFiles/{name}.fsdbinary"),
        "schema_fingerprint": "f" * 32,
        "data_hash": "d" * 16,
    }
    values.update(overrides)
    return FsdTableProfile(**values)


TABLES = {"types": _table("types"), "typedogma": _table("typedogma")}


def _manifest(**table_overrides) -> dict:
    tables = {}
    for name, table in TABLES.items():
        entry = {
            "logicalPath": table.logical_path,
            "loaderModule": table.loader_module,
            "schemaFingerprint": table.schema_fingerprint,
            "resourceMd5": table.resource_md5,
        }
        entry.update(table_overrides.get(name, {}))
        tables[name] = entry
    return {
        "format": "elysian-fsd-build-profile",
        "build": 3_396_210,
        "expectedTableCount": len(TABLES),
        "tables": tables,
    }


class ProfiledBuildReportTests(unittest.TestCase):
    def _report(self, manifest):
        with mock.patch.object(
            discovery, "_profile_manifest", return_value=manifest
        ):
            return discovery.profiled_build_report(3_396_210, TABLES)

    def test_pristine_client_has_nothing_to_report(self) -> None:
        blocking, advisory = self._report(_manifest())
        self.assertEqual(blocking, [])
        self.assertEqual(advisory, [])

    def test_changed_table_content_is_advisory_not_blocking(self) -> None:
        # What a Serenity import does: same layout, different bytes.
        blocking, advisory = self._report(
            _manifest(types={"resourceMd5": "b" * 32})
        )
        self.assertEqual(blocking, [])
        self.assertEqual(advisory, ["types: baseline resource content changed"])

    def test_changed_schema_still_blocks(self) -> None:
        blocking, _advisory = self._report(
            _manifest(types={"schemaFingerprint": "0" * 32})
        )
        self.assertIn("types: schema fingerprint changed", blocking)

    def test_changed_loader_still_blocks(self) -> None:
        blocking, _advisory = self._report(
            _manifest(types={"loaderModule": "somethingElseLoader"})
        )
        self.assertIn("types: generated loader changed", blocking)

    def test_changed_logical_path_still_blocks(self) -> None:
        blocking, _advisory = self._report(
            _manifest(types={"logicalPath": "res:/staticdata/moved.fsdbinary"})
        )
        self.assertIn("types: logical resource path changed", blocking)

    def test_missing_profile_blocks(self) -> None:
        blocking, advisory = self._report(None)
        self.assertEqual(len(blocking), 1)
        self.assertIn("No exact writable profile", blocking[0])
        self.assertEqual(advisory, [])

    def test_legacy_issue_list_still_reports_everything(self) -> None:
        with mock.patch.object(
            discovery,
            "_profile_manifest",
            return_value=_manifest(types={"resourceMd5": "b" * 32}),
        ):
            issues = discovery.profiled_build_issues(3_396_210, TABLES)
        self.assertEqual(issues, ["types: baseline resource content changed"])


class ProfileManifestTests(unittest.TestCase):
    def test_manifest_is_rejected_when_the_build_disagrees(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "build-3396210"
            folder.mkdir()
            document = _manifest()
            document["build"] = 1
            (folder / "profile.json").write_text(
                json.dumps(document), encoding="utf-8"
            )
            with mock.patch.object(discovery, "PROFILES_ROOT", root):
                self.assertIsNone(discovery._profile_manifest(3_396_210))

    def test_manifest_loads_when_it_agrees(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "build-3396210"
            folder.mkdir()
            (folder / "profile.json").write_text(
                json.dumps(_manifest()), encoding="utf-8"
            )
            with mock.patch.object(discovery, "PROFILES_ROOT", root):
                manifest = discovery._profile_manifest(3_396_210)
        self.assertIsNotNone(manifest)
        self.assertEqual(int(manifest["build"]), 3_396_210)


if __name__ == "__main__":
    unittest.main()
