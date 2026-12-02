from __future__ import annotations

from pathlib import Path

from .exports import discover_export_root, table_export_path
from .hashing import sha256_file
from .jsonlines import load_jsonl_table
from .models import BuildProfile, FsdChangeSet, FsdDocument
from .schema import infer_table_schema
from .schema_registry import load_schema, save_schema


class DocumentLoader:
    def __init__(self, profile: BuildProfile, export_root: Path | None = None) -> None:
        self.profile = profile
        self.export_root = export_root or discover_export_root(profile.build)
        self.overrides = self._load_overrides()

    def _load_overrides(self) -> dict[str, dict]:
        # Use the same fingerprint-gated fallback as native export. Otherwise
        # an unprofiled source build can be exported with a root projection and
        # then read back here without that projection being reversed.
        from .native_export import _profile_overrides

        return _profile_overrides(self.profile)

    def _apply_root_projection(self, table_name: str, records):
        settings = self.overrides.get(table_name.casefold(), {})
        if settings.get("emptyMappingRoot") and records == []:
            # JSONL carries no key marker when a native mapping has no rows.
            # Preserve its root kind without inventing any record schema.
            records = {}
        if settings.get("singletonObjectRoot"):
            if not isinstance(records, list) or len(records) != 1:
                raise ValueError(
                    f"{table_name}: singletonObjectRoot no longer matches the JSONL export"
                )
            return records[0], False, True
        if not settings.get("rootValueProjection"):
            return records, False, False
        if not isinstance(records, dict) or not all(
            isinstance(value, dict) and set(value) == {"value"}
            for value in records.values()
        ):
            raise ValueError(
                f"{table_name}: rootValueProjection no longer matches the JSONL export"
            )
        return (
            {key: value["value"] for key, value in records.items()},
            True,
            False,
        )

    def load(self, table_name: str) -> FsdDocument:
        table = self.profile.table(table_name)
        if self.export_root is None:
            raise FileNotFoundError(
                f"No ClientSDE JSONL export was found for build {self.profile.build}."
            )
        export_path = table_export_path(self.export_root, table.name)
        if export_path is None:
            raise FileNotFoundError(f"No JSONL export for {table.name}")
        records, projected, singleton_object = self._apply_root_projection(
            table.name, load_jsonl_table(export_path)
        )
        values = (
            [records]
            if singleton_object
            else (records.values() if isinstance(records, dict) else records)
        )
        schema = load_schema(self.profile, table.name)
        if schema is None or bool(
            schema.metadata.get("rootValueProjection")
        ) != projected or bool(
            schema.metadata.get("singletonObjectRoot")
        ) != singleton_object:
            schema = infer_table_schema(values, table.name)
            schema.metadata.update(
                {
                    "logicalPath": table.logical_path,
                    "schemaFingerprint": table.schema_fingerprint,
                    "loaderModule": table.loader_module,
                    "exportPath": str(export_path),
                    "rootValueProjection": projected,
                    "singletonObjectRoot": singleton_object,
                }
            )
            save_schema(self.profile, table.name, schema)
        source_sha = sha256_file(table.resource_path)
        return FsdDocument(
            table_name=table.name,
            logical_path=table.logical_path,
            source_sha256=source_sha,
            schema=schema,
            records=records,
            change_set=FsdChangeSet(table.name, source_sha),
        )
