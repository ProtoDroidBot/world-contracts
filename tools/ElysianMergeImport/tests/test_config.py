from __future__ import annotations

import json
from pathlib import Path

from elysian_merge_import.config import DEFAULT_OPTIONS, MergeImportConfig


def test_config_round_trips_options_and_per_merge_table_selections(
    tmp_path: Path,
) -> None:
    path = tmp_path / "merge-import-config.json"
    config = MergeImportConfig(path)
    config.update_options(
        {
            "targetClient": "D:/clients/target",
            "sourceClient": "D:/clients/source-a",
            "targetPython": "D:/python312/python.exe",
            "sourcePython": "D:/python27/python.exe",
            "legacyCodeModules": "legacy/**",
            "migrateConflictingIds": True,
            "specificIdMappings": "types:10:900000",
            "convertGeometry": False,
            "compareMatchingValues": True,
        }
    )
    config.set_selected_tables(
        "D:/clients/target", "D:/clients/source-a", ["types", "groups", "types"]
    )
    config.set_selected_tables(
        "D:/clients/target", "D:/clients/source-b", []
    )

    assert config.save() == path

    restored = MergeImportConfig(path)
    assert restored.options == {
        "targetClient": "D:/clients/target",
        "sourceClient": "D:/clients/source-a",
        "targetPython": "D:/python312/python.exe",
        "sourcePython": "D:/python27/python.exe",
        "legacyCodeModules": "legacy/**",
        "migrateConflictingIds": True,
        "specificIdMappings": "types:10:900000",
        "convertGeometry": False,
        "compareMatchingValues": True,
    }
    assert restored.selected_tables(
        "D:/clients/target", "D:/clients/source-a"
    ) == ("types", "groups")
    assert restored.selected_tables(
        "D:/clients/target", "D:/clients/source-b"
    ) == ()
    assert restored.selected_tables(
        "D:/clients/target", "D:/clients/not-seen"
    ) is None

    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["version"] == 1
    assert len(document["merges"]) == 2


def test_invalid_config_uses_safe_defaults(tmp_path: Path) -> None:
    path = tmp_path / "merge-import-config.json"
    path.write_text("not json", encoding="utf-8")

    config = MergeImportConfig(path)

    assert config.options == DEFAULT_OPTIONS
    assert config.load_error is not None
    assert config.selected_tables("D:/target", "D:/source") is None
