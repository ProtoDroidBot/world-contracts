from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from elysian_fsd.cross_build import transplant_integer_records
from elysian_fsd.cfsd_shadow import delete_root_record, integer_root_keys
from elysian_fsd.root_profile import infer_root_layout
from elysian_fsd.item_encoding import (
    append_manufacturable_type_ids,
    append_type_dogma_attributes,
    append_type_list_values,
)
from elysian_fsd.models import BuildProfile
from elysian_fsd.native_loader import NativeLoaderHost
from elysian_fsd.resource_index import ResourceIndex

from .data import DataMigrationPlan, ExportTables
from .models import ImportAudit


class FsdMigrationCompileError(RuntimeError):
    pass


def _digest_probe(keys: list[int]) -> dict[str, Any]:
    return {"keysDigest": keys}


def _native_digest(
    native: NativeLoaderHost,
    table_name: str,
    resource_path: Path,
    keys: list[int],
) -> tuple[str, int]:
    report = native.verify_table(
        table_name,
        resource_path=resource_path,
        probes=[_digest_probe(keys)],
        persist=False,
        semantic=False,
    )
    if not report.success or not report.probes:
        raise FsdMigrationCompileError(
            f"{table_name} native loader failed: {report.error}"
        )
    probe = report.probes[0]
    return (
        str(probe.get("keysDigestSha256") or ""),
        int(probe.get("keysDigestCount") or 0),
    )


def _native_probe_values(
    native: NativeLoaderHost,
    table_name: str,
    resource_path: Path,
    probes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    report = native.verify_table(
        table_name,
        resource_path=resource_path,
        probes=probes,
        persist=False,
        semantic=False,
    )
    if not report.success or len(report.probes) != len(probes):
        raise FsdMigrationCompileError(
            f"{table_name} native probe failed: {report.error}"
        )
    return report.probes


def _tables_to_compile(
    records: dict[str, list[int | str]],
    overlay_tables: dict[str, list[int]],
) -> dict[str, list[int | str]]:
    """Merge overlay keys into the per-table key lists the compiler walks.

    An overlay table may have no inserts at all -- a Colossus import that only
    needs the springboard effect on existing turrets adds nothing new to
    `typedogma` -- so the table has to be able to enter the loop on overlay
    keys alone.
    """
    result: dict[str, list[int | str]] = {
        name: list(keys) for name, keys in records.items()
    }
    canonical = {name.casefold(): name for name in result}
    for table_name, overlay_keys in overlay_tables.items():
        if not overlay_keys:
            continue
        name = canonical.get(table_name.casefold(), table_name)
        existing = result.setdefault(name, [])
        known = {int(key) for key in existing if isinstance(key, int)}
        existing.extend(key for key in overlay_keys if key not in known)
    return result


def _delete_records(
    payload: bytes,
    target_values: dict[Any, Any],
    keys: list[int],
) -> bytes:
    layout = infer_root_layout(payload, target_values)
    if (
        not layout.editable_mapping
        or layout.key_kind != "integer"
        or layout.stride is None
    ):
        raise FsdMigrationCompileError(
            "dogma overlay needs a profiled integer-keyed mapping"
        )
    for key in sorted(keys):
        if key not in target_values:
            raise FsdMigrationCompileError(
                f"dogma overlay target record {key} is absent"
            )
        payload = delete_root_record(payload, int(key), int(layout.stride))
    return payload


DOGMA_ATTRIBUTE_TABLE = "typedogma"


def _attribute_entries(record: Any) -> list[tuple[int, float]]:
    """A dogma record's attributes as (attributeID, value) pairs, in order."""

    if not isinstance(record, dict):
        return []
    entries: list[tuple[int, float]] = []
    for item in record.get("dogmaAttributes", []):
        if isinstance(item, dict) and isinstance(item.get("attributeID"), int):
            entries.append((int(item["attributeID"]), float(item.get("value", 0))))
    return entries


def _probed_attribute_entries(probe: dict[str, Any]) -> list[tuple[int, float]]:
    """The same pairs, read back through the target's own generated loader."""

    entries: list[tuple[int, float]] = []
    for item in probe.get("pathValue") or []:
        if isinstance(item, dict):
            entries.append((int(item["attributeID"]), float(item["value"])))
    return entries


def compile_fsd_migration(
    plan: DataMigrationPlan,
    audit: ImportAudit,
    target_profile: BuildProfile,
    destination: Path,
) -> dict[str, Any]:
    destination = Path(destination).resolve()
    resource_root = destination / "resources"
    resource_root.mkdir(parents=True, exist_ok=True)
    source_index = ResourceIndex.load(Path(audit.source.client_root))
    target_index = ResourceIndex.load(Path(audit.target.client_root))
    source_tables = ExportTables(Path(audit.source.export_root))
    target_tables = ExportTables(Path(audit.target.export_root))
    native = NativeLoaderHost(target_profile)
    compiled: dict[str, bytes] = {}
    table_reports: dict[str, Any] = {}

    overlay_tables = {
        name.casefold(): [int(key) for key in keys]
        for name, keys in plan.overlays.items()
        if keys
    }
    tables = _tables_to_compile(plan.records, overlay_tables)
    attribute_overlays = {
        int(type_id): {int(key): float(value) for key, value in values.items()}
        for type_id, values in plan.dogma_attribute_overlays.items()
    }
    if attribute_overlays and not any(
        name.casefold() == DOGMA_ATTRIBUTE_TABLE for name in tables
    ):
        # A fitting repair exists because a hull was imported, and that hull's
        # own dogma record puts the table in the loop. Reaching here means the
        # plan and the compiler disagree about what is being compiled.
        raise FsdMigrationCompileError(
            "dogma attribute overlays need the typedogma table to be compiled"
        )
    for table_name, raw_keys in sorted(tables.items()):
        keys = [int(key) for key in raw_keys]
        overlay_keys = [
            int(key)
            for key in overlay_tables.get(table_name.casefold(), [])
        ]
        table_attribute_overlays = (
            attribute_overlays
            if table_name.casefold() == DOGMA_ATTRIBUTE_TABLE
            else {}
        )
        target_table = target_profile.table(table_name)
        source_record = source_index.require(
            target_table.logical_path
        )
        target_record = target_index.require(
            target_table.logical_path
        )
        source_payload = source_index.read(source_record)
        target_payload = target_index.read(target_record)
        if source_payload[:16] != target_payload[:16]:
            raise FsdMigrationCompileError(
                f"{table_name}: source and target binary schemas differ; "
                "a record translation adapter is required before cross-build migration"
            )
        source_values = source_tables.load(table_name)
        target_values = target_tables.load(table_name)
        if overlay_keys:
            # `transplant_integer_records` refuses a key the target already
            # has, and it is right to: growing a record's nested effect or
            # modifier vector in place is not something the primitive patcher
            # can express. Deleting the target's own record first turns the
            # overwrite back into the insert the transplanter is proven on,
            # and the record that lands is Serenity's whole graph -- longer
            # vectors included.
            target_payload = _delete_records(
                target_payload, target_values, overlay_keys
            )
            target_values = {
                key: value
                for key, value in target_values.items()
                if int(key) not in set(overlay_keys)
            }
        migrated = transplant_integer_records(
            target_payload,
            source_payload,
            source_values,
            keys,
            existing_keys=target_values,
        )
        payload = migrated.payload
        for membership in plan.memberships:
            if (
                membership.table.casefold() == table_name.casefold()
                and table_name.casefold() == "typelist"
            ):
                payload = append_type_list_values(
                    payload,
                    int(membership.key),
                    membership.field,
                    membership.values,
                    profile=target_profile,
                )
        # A shared module's record grows by the slot that names the imported
        # hull. The record is the target's own -- never one transplanted or
        # deleted above -- and only grows: `append_type_dogma_attributes`
        # refuses an attribute the record already carries, which is the client
        # half of the promise `install_server_dogma_attribute_overlays` makes.
        for type_id, values in sorted(table_attribute_overlays.items()):
            if type_id in set(keys) or type_id in set(overlay_keys):
                raise FsdMigrationCompileError(
                    f"{table_name}: attribute overlay for {type_id} names a "
                    "record this compile inserts or replaces"
                )
            if type_id not in target_values:
                raise FsdMigrationCompileError(
                    f"{table_name}: attribute overlay target record {type_id} "
                    "is absent"
                )
            payload = append_type_dogma_attributes(payload, type_id, values)
        compiled[table_name] = payload
        output = resource_root / f"{table_name}.fsdbinary"
        output.write_bytes(payload)
        source_digest, source_count = _native_digest(
            native,
            table_name,
            source_index.physical_path(source_record),
            keys,
        )
        target_digest, target_count = _native_digest(
            native, table_name, output, keys
        )
        if (
            source_digest != target_digest
            or source_count != len(keys)
            or target_count != len(keys)
        ):
            raise FsdMigrationCompileError(
                f"{table_name}: transplanted native semantics differ from "
                "the Serenity source"
            )
        changed_target_keys = {
            int(membership.key)
            for membership in plan.memberships
            if (
                membership.table.casefold() == table_name.casefold()
                and isinstance(membership.key, int)
            )
        } | set(table_attribute_overlays)
        target_root_keys = list(
            integer_root_keys(target_payload, migrated.stride)
        )
        compiled_root_keys = list(
            integer_root_keys(payload, migrated.stride)
        )
        expected_root_keys = sorted(set(target_root_keys) | set(keys))
        if compiled_root_keys != expected_root_keys:
            raise FsdMigrationCompileError(
                f"{table_name}: compiled root keys are not the exact union "
                "of target and Serenity records"
            )
        preserved_keys = [
            key
            for key in target_root_keys
            if key not in changed_target_keys
            # Zero-field generated objects normalize to a repr containing
            # their process address. Their only semantic state is presence,
            # which the exact root-key union above already proves.
            and target_values.get(key, object()) != {}
        ]
        original_digest, original_count = _native_digest(
            native,
            table_name,
            target_index.physical_path(target_record),
            preserved_keys,
        )
        preserved_digest, preserved_count = _native_digest(
            native, table_name, output, preserved_keys
        )
        if (
            original_digest != preserved_digest
            or original_count != len(preserved_keys)
            or preserved_count != len(preserved_keys)
        ):
            raise FsdMigrationCompileError(
                f"{table_name}: existing target records changed during "
                "Serenity migration"
            )

        table_memberships = [
            membership
            for membership in plan.memberships
            if membership.table.casefold() == table_name.casefold()
        ]
        membership_checks: list[dict[str, Any]] = []
        for membership in table_memberships:
            original_probe, compiled_probe = (
                _native_probe_values(
                    native,
                    table_name,
                    target_index.physical_path(target_record),
                    [
                        {
                            "key": membership.key,
                            "path": [membership.field],
                        }
                    ],
                )[0],
                _native_probe_values(
                    native,
                    table_name,
                    output,
                    [
                        {
                            "key": membership.key,
                            "path": [membership.field],
                        }
                    ],
                )[0],
            )
            before = list(original_probe.get("pathValue") or [])
            after = list(compiled_probe.get("pathValue") or [])
            expected = list(before)
            for value in membership.values:
                if value not in expected:
                    expected.append(value)
            if after != expected:
                raise FsdMigrationCompileError(
                    f"{table_name}[{membership.key}].{membership.field} "
                    "did not preserve and append the expected membership"
                )
            membership_checks.append(
                {
                    "key": membership.key,
                    "field": membership.field,
                    "values": membership.values,
                    "verified": True,
                }
            )
        # Each grown record, read back through the target's own loader: the
        # attributes it had, in the order it had them, plus the added ones
        # at their sorted place. The export row stands in for "what it had"
        # because that is what the loader produced from the original file.
        attribute_overlay_checks: list[dict[str, Any]] = []
        if table_attribute_overlays:
            probes = _native_probe_values(
                native,
                table_name,
                output,
                [
                    {"key": type_id, "path": ["dogmaAttributes"]}
                    for type_id in sorted(table_attribute_overlays)
                ],
            )
            for type_id, probe in zip(sorted(table_attribute_overlays), probes):
                before = _attribute_entries(target_values.get(type_id))
                expected = sorted(
                    before + list(table_attribute_overlays[type_id].items()),
                    key=lambda entry: entry[0],
                )
                after = _probed_attribute_entries(probe)
                if not probe.get("present") or after != expected:
                    raise FsdMigrationCompileError(
                        f"{table_name}[{type_id}].dogmaAttributes did not "
                        "preserve the target's attributes and add the "
                        "fitting restriction"
                    )
                attribute_overlay_checks.append(
                    {
                        "key": type_id,
                        "added": {
                            str(attribute_id): value
                            for attribute_id, value in sorted(
                                table_attribute_overlays[type_id].items()
                            )
                        },
                        "attributeCount": len(after),
                        "verified": True,
                    }
                )
        table_reports[table_name] = {
            "logicalPath": target_table.logical_path,
            "keys": keys,
            "inserted": len(keys),
            "sourceFingerprint": source_payload[:16].hex(),
            "targetFingerprint": target_payload[:16].hex(),
            "stride": migrated.stride,
            "sourceDigest": source_digest,
            "compiledDigest": target_digest,
            "sourceSize": len(source_payload),
            "targetSize": len(target_payload),
            "compiledSize": len(payload),
            "compiledSha256": hashlib.sha256(payload).hexdigest(),
            "preservedTargetRecordCount": len(preserved_keys),
            "preservedZeroFieldRecordCount": (
                len(target_root_keys)
                - len(changed_target_keys)
                - len(preserved_keys)
            ),
            "preservedTargetDigest": preserved_digest,
            "membershipChecks": membership_checks,
            "attributeOverlayChecks": attribute_overlay_checks,
        }

    manufacturable = [
        value
        for value in plan.memberships
        if value.table.casefold() == "manufacturableitems"
    ]
    if manufacturable:
        table_name = "manufacturableitems"
        table = target_profile.table(table_name)
        payload = target_index.read(table.logical_path)
        additions = sorted(
            {
                type_id
                for patch in manufacturable
                for type_id in patch.values
            }
        )
        payload = append_manufacturable_type_ids(payload, additions)
        compiled[table_name] = payload
        output = resource_root / f"{table_name}.fsdbinary"
        output.write_bytes(payload)
        report = native.verify_table(
            table_name,
            resource_path=output,
            probes=[
                {
                    "key": "ManufacturableItems",
                    "keyBytes": True,
                    "contains": type_id,
                }
                for type_id in additions
            ],
            persist=False,
            semantic=False,
        )
        if (
            not report.success
            or len(report.probes) != len(additions)
            or not all(
                value.get("present") and value.get("contains")
                for value in report.probes
            )
        ):
            raise FsdMigrationCompileError(
                "manufacturableitems failed native membership verification"
            )
        original_value = _native_probe_values(
            native,
            table_name,
            target_index.physical_path(
                target_index.require(table.logical_path)
            ),
            [
                {
                    "key": "ManufacturableItems",
                    "keyBytes": True,
                }
            ],
        )[0].get("value")
        compiled_value = _native_probe_values(
            native,
            table_name,
            output,
            [
                {
                    "key": "ManufacturableItems",
                    "keyBytes": True,
                }
            ],
        )[0].get("value")
        expected_value = list(original_value or [])
        for value in additions:
            if value not in expected_value:
                expected_value.append(value)
        if compiled_value != expected_value:
            raise FsdMigrationCompileError(
                "manufacturableitems did not preserve and append the exact "
                "target sequence"
            )
        table_reports[table_name] = {
            "logicalPath": table.logical_path,
            "membershipValues": additions,
            "compiledSize": len(payload),
            "compiledSha256": hashlib.sha256(payload).hexdigest(),
            "preservedTargetCount": len(original_value or []),
        }

    report = {
        "format": "elysian-serenity-compiled-fsd",
        "version": 1,
        "sourceBuild": plan.source_build,
        "targetBuild": plan.target_build,
        "tables": table_reports,
        # Tables the plan could not carry, and why. Neither is a failure and
        # neither is silent: the first is a table the target does not have,
        # the second one both builds have and encode differently.
        "unsupportedSourceTables": plan.unsupported_source_tables,
        "schemaDivergentSourceTables": plan.schema_divergent_source_tables,
        # Every `iconids` row this compile inserts, resolved to the file it
        # names. The compiler carries the row; `prepare-bundle` reads this to
        # carry the art, and refuses if it cannot.
        "iconPayloads": [
            value.to_dict() for value in plan.icon_payloads
        ],
        "stagedIconPaths": plan.staged_icon_paths,
        # The target records this compile grew by a fitting slot, and which
        # of those slots are authored rather than Serenity's own. The server
        # compiler reports the same two lists; the gate compares them.
        "dogmaAttributeOverlays": {
            str(type_id): {
                str(attribute_id): value
                for attribute_id, value in sorted(values.items())
            }
            for type_id, values in sorted(plan.dogma_attribute_overlays.items())
        },
        "authoredFitRestrictions": plan.authored_fit_restrictions,
        "summary": {
            "tableCount": len(table_reports),
            "recordCount": sum(
                len(value.get("keys", []))
                for value in table_reports.values()
            ),
            "membershipPatchCount": len(plan.memberships),
            "dogmaAttributeOverlayCount": len(plan.dogma_attribute_overlays),
            "iconRowCount": len(plan.icon_payloads),
            "stagedIconCount": len(plan.staged_icon_paths),
        },
    }
    (destination / "compiled-fsd-report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        "utf-8",
    )
    return report
