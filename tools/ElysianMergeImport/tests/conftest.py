from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolate_merge_import_config(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv(
        "ELYSIAN_MERGE_IMPORT_CONFIG",
        str(tmp_path / "merge-import-config.json"),
    )
