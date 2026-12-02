from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Mapping

from elysian_fsd.paths import REPO_ROOT


CONFIG_VERSION = 1
DEFAULT_CONFIG_PATH = (
    REPO_ROOT / "tools" / ".elysian-suite" / "merge-import-config.json"
)

DEFAULT_OPTIONS: dict[str, str | bool] = {
    "targetClient": "",
    "sourceClient": "",
    "targetPython": "",
    "sourcePython": "",
    "legacyCodeModules": "",
    "migrateConflictingIds": False,
    "specificIdMappings": "",
    "convertGeometry": True,
    "compareMatchingValues": False,
}

_STRING_OPTIONS = {
    "targetClient",
    "sourceClient",
    "targetPython",
    "sourcePython",
    "legacyCodeModules",
    "specificIdMappings",
}
_BOOLEAN_OPTIONS = {
    "migrateConflictingIds",
    "convertGeometry",
    "compareMatchingValues",
}


def _normalized_client_path(value: str | Path) -> str:
    text = str(value).strip()
    if not text:
        return ""
    try:
        text = str(Path(text).expanduser().resolve(strict=False))
    except (OSError, RuntimeError, ValueError):
        pass
    return os.path.normcase(os.path.normpath(text))


class MergeImportConfig:
    """Local, versioned preferences for the Merge & Import window."""

    def __init__(self, path: Path | None = None) -> None:
        configured_path = os.environ.get("ELYSIAN_MERGE_IMPORT_CONFIG")
        self.path = (
            Path(path)
            if path is not None
            else Path(configured_path)
            if configured_path
            else DEFAULT_CONFIG_PATH
        )
        self.load_error: str | None = None
        self._document: dict[str, Any] = {
            "version": CONFIG_VERSION,
            "options": dict(DEFAULT_OPTIONS),
            "merges": [],
        }
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("the document root must be a JSON object")
        except (OSError, TypeError, ValueError) as exc:
            self.load_error = str(exc)
            return

        options = dict(DEFAULT_OPTIONS)
        raw_options = raw.get("options")
        if isinstance(raw_options, dict):
            for key in _STRING_OPTIONS:
                value = raw_options.get(key)
                if isinstance(value, str):
                    options[key] = value
            for key in _BOOLEAN_OPTIONS:
                value = raw_options.get(key)
                if isinstance(value, bool):
                    options[key] = value

        merges: list[dict[str, Any]] = []
        raw_merges = raw.get("merges")
        if isinstance(raw_merges, list):
            for value in raw_merges:
                if not isinstance(value, dict):
                    continue
                target = value.get("targetClient")
                source = value.get("sourceClient")
                selected = value.get("selectedTables")
                if (
                    not isinstance(target, str)
                    or not target.strip()
                    or not isinstance(source, str)
                    or not source.strip()
                    or not isinstance(selected, list)
                ):
                    continue
                tables = self._clean_table_names(selected)
                merges.append(
                    {
                        "targetClient": target,
                        "sourceClient": source,
                        "selectedTables": list(tables),
                    }
                )

        self._document = {
            "version": CONFIG_VERSION,
            "options": options,
            "merges": merges,
        }

    @staticmethod
    def _clean_table_names(values: object) -> tuple[str, ...]:
        if not isinstance(values, (list, tuple)):
            return ()
        result: list[str] = []
        seen: set[str] = set()
        for value in values:
            if not isinstance(value, str):
                continue
            name = value.strip()
            folded = name.casefold()
            if not name or folded in seen:
                continue
            seen.add(folded)
            result.append(name)
        return tuple(result)

    @property
    def options(self) -> dict[str, str | bool]:
        return dict(self._document["options"])

    def update_options(self, values: Mapping[str, object]) -> None:
        options = self._document["options"]
        for key in _STRING_OPTIONS:
            value = values.get(key)
            if isinstance(value, str):
                options[key] = value
        for key in _BOOLEAN_OPTIONS:
            value = values.get(key)
            if isinstance(value, bool):
                options[key] = value

    def selected_tables(
        self,
        target_client: str | Path,
        source_client: str | Path,
    ) -> tuple[str, ...] | None:
        target_key = _normalized_client_path(target_client)
        source_key = _normalized_client_path(source_client)
        if not target_key or not source_key:
            return None
        for value in self._document["merges"]:
            if (
                _normalized_client_path(value["targetClient"]) == target_key
                and _normalized_client_path(value["sourceClient"]) == source_key
            ):
                return tuple(value["selectedTables"])
        return None

    def set_selected_tables(
        self,
        target_client: str | Path,
        source_client: str | Path,
        table_names: tuple[str, ...] | list[str],
    ) -> None:
        target = str(target_client).strip()
        source = str(source_client).strip()
        target_key = _normalized_client_path(target)
        source_key = _normalized_client_path(source)
        if not target_key or not source_key:
            return
        selected = list(self._clean_table_names(table_names))
        for value in self._document["merges"]:
            if (
                _normalized_client_path(value["targetClient"]) == target_key
                and _normalized_client_path(value["sourceClient"]) == source_key
            ):
                value.update(
                    {
                        "targetClient": target,
                        "sourceClient": source,
                        "selectedTables": selected,
                    }
                )
                return
        self._document["merges"].append(
            {
                "targetClient": target,
                "sourceClient": source,
                "selectedTables": selected,
            }
        )

    def save(self) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f"{self.path.name}.tmp")
        temporary.write_text(
            json.dumps(self._document, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, self.path)
        return self.path
