from __future__ import annotations

import hashlib
import json
import pickle
import pickletools
import sqlite3
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from elysian_fsd.resource_index import ResourceIndex

from .data import DataMigrationPlan, ExportTables
from .fighter_abilities import (
    BY_TYPE_LOGICAL_PATH as FIGHTER_ABILITIES_BY_TYPE_LOGICAL_PATH,
    imported_fighter_type_ids,
)
from .models import ImportAudit
from .skins import (
    CLIENT_CACHE_LOGICAL_PATHS,
    SkinImportError,
    client_cache_rows,
    read_skin_tables,
    rows_to_write,
    static_cache_index_rows,
    verify_static_cache_indexes,
)


INFO_BUBBLES_LOGICAL_PATH = "res:/staticdata/infobubbles.static"
INFO_BUBBLE_CACHE_KEYS = {
    "infobubbles__infobubbleelements": "infoBubbleElements",
    "infobubbles__infobubblefactions": "infoBubbleFactions",
    "infobubbles__infobubblegroups": "infoBubbleGroups",
    "infobubbles__infobubbletypebonuses": "infoBubbleTypeBonuses",
    "infobubbles__infobubbletypeelements": "infoBubbleTypeElements",
}


@dataclass(slots=True)
class AuxiliaryCompileResult:
    resources: dict[str, bytes]
    report: dict[str, Any]


def _localization_records(index: ResourceIndex) -> dict[str, Any]:
    return {
        record.logical_path.casefold(): record
        for record in index.records
        if record.logical_path.casefold().startswith(
            "res:/localizationfsd/localization_fsd_"
        )
        and record.logical_path.casefold().endswith(".pickle")
        and not record.logical_path.casefold().endswith("_main.pickle")
    }


def _read_language_payload(
    payload: bytes,
) -> tuple[str, dict[int, Any]]:
    if _pickle_globals(payload):
        raise ValueError("Localization pickle contains whitelist-unsafe globals")
    language, messages = pickle.loads(payload, encoding="bytes")
    if isinstance(language, bytes):
        language = language.decode("ascii")
    if not isinstance(messages, dict):
        raise TypeError(
            "Localization pickle did not contain a message dictionary"
        )
    return str(language), messages


def _pickle_globals(payload: bytes) -> tuple[str, ...]:
    return tuple(
        str(argument)
        for opcode, argument, _position in pickletools.genops(payload)
        if opcode.name in {"GLOBAL", "STACK_GLOBAL"}
    )


def _protocol_zero_unicode(value: str) -> bytes:
    escaped = value.replace("\\", "\\u005c")
    escaped = escaped.replace("\0", "\\u0000")
    escaped = escaped.replace("\n", "\\u000a")
    escaped = escaped.replace("\r", "\\u000d")
    escaped = escaped.replace("\x1a", "\\u001a")
    return (
        pickle.UNICODE
        + escaped.encode("raw-unicode-escape")
        + b"\n"
    )


def _primitive_value(value: Any) -> bool:
    if value is None or isinstance(value, (bool, int, float, str, bytes)):
        return True
    if isinstance(value, (list, tuple)):
        return all(_primitive_value(child) for child in value)
    if isinstance(value, dict):
        return all(
            _primitive_value(key) and _primitive_value(child)
            for key, child in value.items()
        )
    return False


def _message_tuple(value: Any) -> tuple[Any, Any, Any]:
    if isinstance(value, str):
        return value, None, None
    if (
        isinstance(value, tuple)
        and len(value) == 3
        and isinstance(value[0], str)
        and _primitive_value(value)
    ):
        return value
    raise ValueError("Localization message does not have a safe native tuple shape")


def _protocol_zero_message(message_id: int, value: Any) -> bytes:
    message = _message_tuple(value)
    if message[1:] == (None, None):
        encoded = (
            pickle.MARK
            + _protocol_zero_unicode(message[0])
            + pickle.NONE
            + pickle.NONE
            + pickle.TUPLE
        )
    else:
        encoded = pickle.dumps(message, protocol=0)[:-1]
    return (
        pickle.INT
        + str(int(message_id)).encode("ascii")
        + b"\n"
        + encoded
        + pickle.SETITEM
    )


def _patch_language_payload(
    target_payload: bytes,
    additions: dict[int, Any],
) -> bytes:
    normalized = {
        int(message_id): _message_tuple(value)
        for message_id, value in additions.items()
    }
    if _pickle_globals(target_payload):
        raise ValueError(
            "Target localization contains whitelist-unsafe globals"
        )
    if target_payload.startswith(pickle.PROTO):
        # Frontier's framed protocol-4 stream cannot accept protocol-0 byte
        # insertions. Rebuild the primitive tuple with its original protocol.
        language, messages = pickle.loads(target_payload, encoding="bytes")
        if not isinstance(messages, dict):
            raise TypeError("Localization pickle did not contain a message dictionary")
        updated = dict(messages)
        updated.update(normalized)
        payload = pickle.dumps((language, updated), protocol=target_payload[1])
    else:
        operations = list(pickletools.genops(target_payload))
        tuple_positions = [
            position
            for opcode, _argument, position in operations
            if opcode.name == "TUPLE"
        ]
        if not tuple_positions or operations[-1][0].name != "STOP":
            raise ValueError(
                "Localization pickle has no safe protocol-0 root tuple"
            )
        root_tuple = tuple_positions[-1]
        trailing = [
            opcode.name
            for opcode, _argument, position in operations
            if position > root_tuple
        ]
        if any(
            name not in {"PUT", "BINPUT", "LONG_BINPUT", "MEMOIZE", "STOP"}
            for name in trailing
        ):
            raise ValueError(
                "Localization pickle has operations after its protocol-0 root tuple"
            )
        encoded = bytearray()
        for message_id, value in sorted(normalized.items()):
            encoded.extend(_protocol_zero_message(message_id, value))
        payload = (
            target_payload[:root_tuple]
            + encoded
            + target_payload[root_tuple:]
        )
    if _pickle_globals(payload):
        raise ValueError(
            "Compiled localization contains whitelist-unsafe globals"
        )
    return payload


def _merge_localization_messages(
    source_index: ResourceIndex,
    target_index: ResourceIndex,
    message_ids: Iterable[int] | None,
    *,
    compile_payloads: bool,
    message_id_map: Mapping[int, int] | None = None,
) -> tuple[dict[str, bytes], dict[str, Any]]:
    """Plan or compile a target-wins localization merge.

    The source English table is the message-ID authority, matching the
    Serenity importer's existing selection pipeline.  Each target language
    keeps every existing tuple, takes the donor language's text for missing
    IDs, and falls back to donor English when that language has no entry.
    """

    source_records = _localization_records(source_index)
    target_records = _localization_records(target_index)
    english_record = next(
        (
            record
            for logical, record in source_records.items()
            if logical.endswith("_en-us.pickle")
        ),
        None,
    )
    if english_record is None:
        raise FileNotFoundError(
            "Serenity English localization is missing"
        )
    _english_language, english_messages = _read_language_payload(
        source_index.read(english_record)
    )
    normalized_map: dict[int, int] = {}
    for raw_source, raw_stored in (message_id_map or {}).items():
        if (
            isinstance(raw_source, bool)
            or isinstance(raw_stored, bool)
            or not isinstance(raw_source, int)
            or not isinstance(raw_stored, int)
            or not 0 < raw_source <= 0xFFFFFFFF
            or not 0 < raw_stored <= 0xFFFFFFFF
        ):
            raise ValueError(
                "Localization ID migrations require positive 32-bit integer IDs"
            )
        if raw_source == raw_stored:
            raise ValueError(
                f"Stored localization ID for {raw_source} must differ from its source ID"
            )
        normalized_map[raw_source] = raw_stored
    if len(set(normalized_map.values())) != len(normalized_map):
        raise ValueError("Stored localization IDs must be unique")

    source_payloads = {
        logical: _read_language_payload(source_index.read(record))
        for logical, record in source_records.items()
    }
    target_payloads = {
        logical: _read_language_payload(target_index.read(record))
        for logical, record in target_records.items()
    }
    donor_ids = {
        message_id
        for _language, messages in source_payloads.values()
        for message_id in messages
        if isinstance(message_id, int) and not isinstance(message_id, bool)
    }
    target_ids = {
        message_id
        for _language, messages in target_payloads.values()
        for message_id in messages
        if isinstance(message_id, int) and not isinstance(message_id, bool)
    }
    missing = sorted(set(normalized_map) - set(english_messages))
    if missing:
        raise ValueError(
            f"Localization ID migrations name missing donor English entries: {missing[:20]}"
        )
    donor_collisions = sorted(set(normalized_map.values()) & donor_ids)
    if donor_collisions:
        raise ValueError(
            f"Stored localization IDs already exist in the donor client: {donor_collisions[:20]}"
        )
    target_collisions = sorted(set(normalized_map.values()) & target_ids)
    if target_collisions:
        raise ValueError(
            f"Stored localization IDs already exist in the target client: {target_collisions[:20]}"
        )
    resources: dict[str, bytes] = {}
    language_reports: dict[str, Any] = {}
    if message_ids is None:
        requested = {
            int(message_id)
            for message_id in english_messages
            if isinstance(message_id, int) and not isinstance(message_id, bool)
        }
    else:
        requested = set()
        for message_id in message_ids:
            if not isinstance(message_id, int) or isinstance(message_id, bool):
                raise TypeError(
                    f"Localization message ID is not an integer: {message_id!r}"
                )
            requested.add(int(message_id))
    unknown_migrations = sorted(set(normalized_map) - requested)
    if unknown_migrations:
        raise ValueError(
            "Localization ID migrations name entries outside the requested merge: "
            f"{unknown_migrations[:20]}"
        )

    for logical, target_record in sorted(target_records.items()):
        target_payload = target_index.read(target_record)
        language, target_messages = target_payloads[logical]
        source_record = source_records.get(logical)
        source_messages: dict[int, Any] = {}
        if source_record is not None:
            _source_language, source_messages = source_payloads[logical]
        additions: dict[int, tuple[Any, Any, Any]] = {}
        fallback_count = 0
        preserved_count = 0
        migrated_count = 0
        for message_id in sorted(requested):
            stored_id = normalized_map.get(message_id, message_id)
            if stored_id in target_messages:
                preserved_count += 1
                continue
            value = source_messages.get(message_id)
            if value is None:
                value = english_messages.get(message_id)
                fallback_count += 1
            try:
                message = _message_tuple(value)
            except ValueError as exc:
                raise ValueError(
                    f"Localization message {message_id} for {language} "
                    "does not have the native text tuple shape"
                ) from exc
            additions[stored_id] = message
            migrated_count += int(stored_id != message_id)
        compiled: bytes | None = None
        compiled_messages = target_messages
        if compile_payloads:
            compiled = _patch_language_payload(target_payload, additions)
            compiled_language, compiled_messages = _read_language_payload(compiled)
            if compiled_language != language:
                raise ValueError(
                    f"Localization language changed for {logical}"
                )
            for message_id, original in target_messages.items():
                if compiled_messages.get(message_id) != original:
                    raise ValueError(
                        f"Existing {language} localization changed at "
                        f"{message_id}"
                    )
            for message_id, message in additions.items():
                if compiled_messages.get(message_id) != message:
                    raise ValueError(
                        f"Compiled {language} localization is wrong at "
                        f"{message_id}"
                    )
            resources[target_record.logical_path] = compiled
        language_report = {
            "logicalPath": target_record.logical_path,
            "added": len(additions),
            "preservedExisting": preserved_count,
            "migrated": migrated_count,
            "englishFallbacks": fallback_count,
            "messageCount": len(compiled_messages),
        }
        if compiled is not None:
            language_report.update(
                {
                    "whitelistGlobals": list(_pickle_globals(compiled)),
                    "sha256": hashlib.sha256(compiled).hexdigest(),
                }
            )
        language_reports[language] = language_report

    return resources, language_reports


def analyze_localization_merge(
    source_index: ResourceIndex,
    target_index: ResourceIndex,
    message_ids: Iterable[int] | None = None,
    message_id_map: Mapping[int, int] | None = None,
) -> dict[str, Any]:
    """Describe a target-wins donor localization merge without serializing it."""

    _resources, languages = _merge_localization_messages(
        source_index,
        target_index,
        message_ids,
        compile_payloads=False,
        message_id_map=message_id_map,
    )
    return {
        "languages": languages,
        "languageCount": len(languages),
        "addedEntries": sum(
            int(report["added"]) for report in languages.values()
        ),
    }


def merge_localization_messages(
    source_index: ResourceIndex,
    target_index: ResourceIndex,
    message_ids: Iterable[int] | None = None,
    message_id_map: Mapping[int, int] | None = None,
) -> tuple[dict[str, bytes], dict[str, Any]]:
    """Compile verified donor localization additions into target pickles.

    Passing ``None`` imports every integer message ID present in the donor's
    English localization table.  Supplying IDs retains the Serenity
    importer's selective localization behavior.
    """

    return _merge_localization_messages(
        source_index,
        target_index,
        message_ids,
        compile_payloads=True,
        message_id_map=message_id_map,
    )


def compile_localization(
    plan: DataMigrationPlan,
    audit: ImportAudit,
) -> tuple[dict[str, bytes], dict[str, Any]]:
    source_index = ResourceIndex.load(Path(audit.source.client_root))
    target_index = ResourceIndex.load(Path(audit.target.client_root))
    resources, language_reports = merge_localization_messages(
        source_index,
        target_index,
        plan.message_ids,
    )

    if len(language_reports) != 9:
        raise ValueError(
            f"Expected 9 target languages, found {len(language_reports)}"
        )
    return resources, language_reports


def _sqlite_cache(path: Path) -> dict[str, tuple[dict[str, Any], float]]:
    connection = sqlite3.connect(path)
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if tables != {"cache", "indexes"}:
            raise ValueError(
                f"Unexpected Info Bubble SQLite tables: {sorted(tables)}"
            )
        return {
            str(key): (json.loads(value), float(timestamp))
            for key, value, timestamp in connection.execute(
                "SELECT key, value, time FROM cache"
            )
        }
    finally:
        connection.close()


def _merge_info_bubbles_once(
    target_payload: bytes,
    source_cache: dict[str, tuple[dict[str, Any], float]],
    plan: DataMigrationPlan,
    destination: Path,
) -> bytes:
    destination.write_bytes(target_payload)
    connection = sqlite3.connect(destination)
    try:
        connection.execute("PRAGMA journal_mode=DELETE")
        connection.execute("BEGIN IMMEDIATE")
        for table_name, keys in sorted(plan.sqlite_records.items()):
            cache_key = INFO_BUBBLE_CACHE_KEYS[table_name.casefold()]
            target_json, _target_time = _sqlite_cache(
                destination
            )[cache_key]
            source_json = source_cache[cache_key][0]
            for raw_key in keys:
                key = str(int(raw_key))
                if key in target_json:
                    raise ValueError(
                        f"{cache_key}[{key}] already exists in target"
                    )
                if key not in source_json:
                    raise KeyError(
                        f"{cache_key}[{key}] is missing in Serenity"
                    )
                target_json[key] = source_json[key]
            encoded = json.dumps(
                target_json,
                ensure_ascii=False,
                separators=(",", ":"),
            )
            connection.execute(
                "UPDATE cache SET value = ? WHERE key = ?",
                (encoded, cache_key),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    return destination.read_bytes()


def compile_info_bubbles(
    plan: DataMigrationPlan,
    audit: ImportAudit,
) -> tuple[bytes, dict[str, Any]]:
    source_index = ResourceIndex.load(Path(audit.source.client_root))
    target_index = ResourceIndex.load(Path(audit.target.client_root))
    source_payload = source_index.read(INFO_BUBBLES_LOGICAL_PATH)
    target_payload = target_index.read(INFO_BUBBLES_LOGICAL_PATH)
    with tempfile.TemporaryDirectory(
        prefix="elysian-serenity-infobubbles-"
    ) as temporary:
        root = Path(temporary)
        source_path = root / "source.static"
        source_path.write_bytes(source_payload)
        source_cache = _sqlite_cache(source_path)
        first_path = root / "compiled-a.static"
        second_path = root / "compiled-b.static"
        first = _merge_info_bubbles_once(
            target_payload, source_cache, plan, first_path
        )
        second = _merge_info_bubbles_once(
            target_payload, source_cache, plan, second_path
        )
        if first != second:
            raise ValueError(
                "Info Bubble SQLite compilation is not deterministic"
            )
        target_path = root / "target.static"
        target_path.write_bytes(target_payload)
        target_cache = _sqlite_cache(target_path)
        compiled_cache = _sqlite_cache(first_path)

    cache_reports: dict[str, Any] = {}
    for table_name, cache_key in INFO_BUBBLE_CACHE_KEYS.items():
        before = target_cache[cache_key][0]
        after = compiled_cache[cache_key][0]
        keys = [
            str(value)
            for value in plan.sqlite_records.get(table_name, [])
        ]
        expected = dict(before)
        for key in keys:
            expected[key] = source_cache[cache_key][0][key]
        if after != expected:
            raise ValueError(
                f"{cache_key} did not preserve and append exact records"
            )
        if compiled_cache[cache_key][1] != target_cache[cache_key][1]:
            raise ValueError(
                f"{cache_key} cache timestamp unexpectedly changed"
            )
        cache_reports[cache_key] = {
            "before": len(before),
            "added": len(keys),
            "after": len(after),
            "keys": [int(key) for key in keys],
        }
    return first, {
        "logicalPath": INFO_BUBBLES_LOGICAL_PATH,
        "sourceSha256": hashlib.sha256(source_payload).hexdigest(),
        "targetSha256": hashlib.sha256(target_payload).hexdigest(),
        "compiledSha256": hashlib.sha256(first).hexdigest(),
        "compiledSize": len(first),
        "deterministic": True,
        "caches": cache_reports,
    }


def _sqlite_cache_rows(path: Path) -> dict[str, tuple[str, float]]:
    """Every `cache` row as stored, without parsing the JSON.

    `_sqlite_cache` decodes, because Info Bubbles merges keys *into* one row's
    blob and has to. A fighter's row is copied whole, so the source text is
    carried verbatim -- a decode/encode round trip would reorder keys and
    respell floats for no gain, and the value the client reads would stop
    being the value Serenity shipped.
    """

    connection = sqlite3.connect(path)
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if tables != {"cache", "indexes"}:
            raise ValueError(
                f"Unexpected static cache SQLite tables: {sorted(tables)}"
            )
        return {
            str(key): (str(value), float(timestamp))
            for key, value, timestamp in connection.execute(
                "SELECT key, value, time FROM cache"
            )
        }
    finally:
        connection.close()


def _merge_fighter_abilities_once(
    target_payload: bytes,
    source_rows: dict[str, tuple[str, float]],
    type_ids: list[int],
    row_time: float,
    destination: Path,
) -> bytes:
    destination.write_bytes(target_payload)
    connection = sqlite3.connect(destination)
    try:
        connection.execute("PRAGMA journal_mode=DELETE")
        connection.execute("BEGIN IMMEDIATE")
        existing = {
            str(row[0])
            for row in connection.execute("SELECT key FROM cache")
        }
        for type_id in type_ids:
            key = str(int(type_id))
            if key in existing:
                raise ValueError(
                    f"fighterabilitiesbytype[{key}] already exists in target"
                )
            if key not in source_rows:
                raise KeyError(
                    f"fighterabilitiesbytype[{key}] is missing in Serenity"
                )
            connection.execute(
                "INSERT INTO cache (key, value, time) VALUES (?, ?, ?)",
                (key, source_rows[key][0], row_time),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    return destination.read_bytes()


def compile_fighter_ability_cache(
    plan: DataMigrationPlan,
    audit: ImportAudit,
) -> tuple[bytes | None, dict[str, Any] | None]:
    """The client's half of a fighter's abilities.

    The server document `server.py` writes is what lets an ability fire; this
    is what draws the button. See `fighter_abilities` for why they are two
    stores rather than one.

    Compiled only when the selection carries a fighter, on the same rule the
    `fighterAbilities` document follows: a ships-only import that replaced
    this file would own a client resource it changed nothing in.
    """

    source_tables = ExportTables(Path(audit.source.public_export_root))
    type_ids = imported_fighter_type_ids(
        plan.all_type_ids,
        source_tables.load("types"),
        source_tables.load("groups"),
    )
    if not type_ids:
        return None, None

    source_index = ResourceIndex.load(Path(audit.source.client_root))
    target_index = ResourceIndex.load(Path(audit.target.client_root))
    source_payload = source_index.read(
        FIGHTER_ABILITIES_BY_TYPE_LOGICAL_PATH
    )
    target_payload = target_index.read(
        FIGHTER_ABILITIES_BY_TYPE_LOGICAL_PATH
    )
    with tempfile.TemporaryDirectory(
        prefix="elysian-serenity-fighterabilities-"
    ) as temporary:
        root = Path(temporary)
        source_path = root / "source.static"
        source_path.write_bytes(source_payload)
        source_rows = _sqlite_cache_rows(source_path)
        target_path = root / "target.static"
        target_path.write_bytes(target_payload)
        target_rows = _sqlite_cache_rows(target_path)
        if not target_rows:
            raise ValueError(
                "The target's fighterabilitiesbytype cache is empty"
            )
        # An inserted row takes the newest timestamp the target's own table
        # carries rather than Serenity's, so it is indistinguishable from a
        # row that build generated. Deterministic for the same reason: it is
        # read off the file being patched, not off the clock.
        row_time = max(timestamp for _value, timestamp in target_rows.values())
        first_path = root / "compiled-a.static"
        second_path = root / "compiled-b.static"
        first = _merge_fighter_abilities_once(
            target_payload, source_rows, type_ids, row_time, first_path
        )
        second = _merge_fighter_abilities_once(
            target_payload, source_rows, type_ids, row_time, second_path
        )
        if first != second:
            raise ValueError(
                "Fighter ability SQLite compilation is not deterministic"
            )
        compiled_rows = _sqlite_cache_rows(first_path)

    expected = dict(target_rows)
    for type_id in type_ids:
        key = str(int(type_id))
        expected[key] = (source_rows[key][0], row_time)
    if compiled_rows != expected:
        raise ValueError(
            "fighterabilitiesbytype did not preserve and append exact records"
        )
    return first, {
        "logicalPath": FIGHTER_ABILITIES_BY_TYPE_LOGICAL_PATH,
        "sourceSha256": hashlib.sha256(source_payload).hexdigest(),
        "targetSha256": hashlib.sha256(target_payload).hexdigest(),
        "compiledSha256": hashlib.sha256(first).hexdigest(),
        "compiledSize": len(first),
        "deterministic": True,
        "before": len(target_rows),
        "added": len(type_ids),
        "after": len(compiled_rows),
        "rowTime": row_time,
        "fighterTypeIDs": type_ids,
    }


def _sqlite_index_rows(path: Path) -> list[tuple[str, str]]:
    connection = sqlite3.connect(path)
    try:
        return [
            (str(key), str(value))
            for key, value in connection.execute(
                "SELECT key, value FROM indexes"
            )
        ]
    finally:
        connection.close()


def _merge_skin_cache_once(
    target_payload: bytes,
    table: str,
    new_rows: dict[str, dict[str, Any]],
    row_time: float,
    destination: Path,
) -> bytes:
    destination.write_bytes(target_payload)
    connection = sqlite3.connect(destination)
    try:
        connection.execute("PRAGMA journal_mode=DELETE")
        connection.execute("BEGIN IMMEDIATE")
        for key in sorted(new_rows, key=int):
            row = new_rows[key]
            # A replaced row's old buckets go with it. Leaving them would point
            # a hull at a skin whose `types` list no longer names it, which is
            # exactly the stale entry a narrowed selection must not leave in
            # the browse list.
            connection.execute("DELETE FROM indexes WHERE value = ?", (key,))
            connection.execute(
                "INSERT OR REPLACE INTO cache (key, value, time) "
                "VALUES (?, ?, ?)",
                (key, json.dumps(row), row_time),
            )
            connection.executemany(
                "INSERT INTO indexes (key, value) VALUES (?, ?)",
                static_cache_index_rows(table, key, row),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    return destination.read_bytes()


def compile_skin_static_caches(
    audit: ImportAudit,
) -> tuple[dict[str, bytes], dict[str, Any] | None]:
    """The client's half of a skin: three `.static` caches it resolves against.

    The server's `shipCosmeticsCatalog` says a licence exists and which hull it
    dresses. It does not put the skin in front of the player, and it cannot:
    `cosmeticsSvc` resolves every skin ID it is handed against the client's own
    `skins.static` and raises `KeyError: 'No Static Data'` on a miss, killing
    the Personalization panel rather than omitting one row. So a bundle that
    wrote only the server half installed a skin that could not be browsed and
    could not safely be granted.

    Compiled only when the selection carries a skin, on the same rule the
    fighter ability cache follows.

    Existing rows are left alone, with one exception per table's own logic: a
    skin ID this import carries is replaced, because the audit has already
    declared that and warned about it. A licence or material the target already
    has is *not* touched -- a shared material is reuse rather than a collision,
    the same reading `shared_record_blocker` gives a shared graphic, and
    rewriting one would repaint the target's own skins to fix ours.
    """

    # `compatible_skins`, matching what the acceptance gate holds this compiler
    # to. A blocked skin is one whose source rows the audit could not resolve,
    # so there is nothing to write for it here in any case.
    skins = audit.compatible_skins
    if not skins:
        return {}, None

    source_index = ResourceIndex.load(Path(audit.source.client_root))
    target_index = ResourceIndex.load(Path(audit.target.client_root))
    source_tables = read_skin_tables(source_index)
    wanted = client_cache_rows(skins, source_tables)

    resources: dict[str, bytes] = {}
    tables: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(
        prefix="elysian-serenity-skincaches-"
    ) as temporary:
        root = Path(temporary)
        for table, logical_path in CLIENT_CACHE_LOGICAL_PATHS.items():
            target_payload = target_index.read(logical_path)
            target_path = root / f"{table}-target.static"
            target_path.write_bytes(target_payload)
            target_rows = _sqlite_cache_rows(target_path)
            if not target_rows:
                raise SkinImportError(f"The target's {table} cache is empty")
            # Before writing a single bucket, prove the spec reproduces the
            # ones already there. A build that indexed differently fails here
            # rather than shipping a skin nothing can find.
            verify_static_cache_indexes(
                table,
                {key: json.loads(value) for key, (value, _) in target_rows.items()},
                _sqlite_index_rows(target_path),
            )

            new_rows = rows_to_write(table, wanted[table], target_rows)
            replaced = sorted(
                int(key) for key in new_rows if key in target_rows
            )
            if not new_rows:
                tables[table] = {
                    "logicalPath": logical_path,
                    "before": len(target_rows),
                    "added": 0,
                    "replaced": [],
                    "after": len(target_rows),
                    "skipped": sorted(int(key) for key in wanted[table]),
                }
                continue

            row_time = max(
                timestamp for _value, timestamp in target_rows.values()
            )
            first = _merge_skin_cache_once(
                target_payload,
                table,
                new_rows,
                row_time,
                root / f"{table}-a.static",
            )
            second = _merge_skin_cache_once(
                target_payload,
                table,
                new_rows,
                row_time,
                root / f"{table}-b.static",
            )
            if first != second:
                raise SkinImportError(
                    f"{table} SQLite compilation is not deterministic"
                )

            compiled_path = root / f"{table}-a.static"
            compiled_rows = _sqlite_cache_rows(compiled_path)
            expected = dict(target_rows)
            for key, row in new_rows.items():
                expected[key] = (json.dumps(row), row_time)
            if compiled_rows != expected:
                raise SkinImportError(
                    f"{table} did not preserve and append exact records"
                )
            # The merged file has to satisfy the same rule its untouched half
            # already did, so the check that licensed the write also audits it.
            verify_static_cache_indexes(
                table,
                {
                    key: json.loads(value)
                    for key, (value, _) in compiled_rows.items()
                },
                _sqlite_index_rows(compiled_path),
            )

            resources[logical_path] = first
            tables[table] = {
                "logicalPath": logical_path,
                "sourceSha256": hashlib.sha256(
                    source_index.read(logical_path)
                ).hexdigest(),
                "targetSha256": hashlib.sha256(target_payload).hexdigest(),
                "compiledSha256": hashlib.sha256(first).hexdigest(),
                "compiledSize": len(first),
                "deterministic": True,
                "before": len(target_rows),
                "added": len(new_rows) - len(replaced),
                "replaced": replaced,
                "after": len(compiled_rows),
                "rowTime": row_time,
                "keys": sorted(int(key) for key in new_rows),
                "skipped": sorted(
                    int(key) for key in wanted[table] if key not in new_rows
                ),
            }

    return resources, {
        "skinIDs": sorted(skin.skin_id for skin in skins),
        "tables": tables,
    }


def compile_auxiliary_resources(
    plan: DataMigrationPlan,
    audit: ImportAudit,
    destination: Path,
) -> AuxiliaryCompileResult:
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    localization, localization_report = compile_localization(
        plan, audit
    )
    info_payload, info_report = compile_info_bubbles(plan, audit)
    fighter_payload, fighter_report = compile_fighter_ability_cache(
        plan, audit
    )
    skin_payloads, skin_report = compile_skin_static_caches(audit)
    resources = {
        **localization,
        INFO_BUBBLES_LOGICAL_PATH: info_payload,
    }
    if fighter_payload is not None:
        resources[FIGHTER_ABILITIES_BY_TYPE_LOGICAL_PATH] = fighter_payload
    resources.update(skin_payloads)
    for logical_path, payload in resources.items():
        name = logical_path.rsplit("/", 1)[-1]
        (destination / name).write_bytes(payload)
    report = {
        "format": "elysian-serenity-compiled-auxiliary",
        "version": 1,
        "sourceBuild": plan.source_build,
        "targetBuild": plan.target_build,
        "localization": localization_report,
        "infoBubbles": info_report,
        "summary": {
            "resourceCount": len(resources),
            "languageCount": len(localization_report),
            "messageIDCount": len(plan.message_ids),
            "infoBubbleRecordCount": sum(
                len(values)
                for values in plan.sqlite_records.values()
            ),
            "fighterTypeIDCount": len(
                (fighter_report or {}).get("fighterTypeIDs") or []
            ),
            "skinCacheCount": len(skin_payloads),
        },
    }
    # Present only when the selection carries a fighter, so the report's own
    # shape says whether this bundle owns the client cache.
    if fighter_report is not None:
        report["fighterAbilitiesByType"] = fighter_report
    # Likewise for skins, with one difference: a selection can carry a skin
    # whose every row the target already has, and that stages nothing. The
    # report is still written, because "this bundle carries skins and needed to
    # change no client cache" is a different statement from "no skins".
    if skin_report is not None:
        report["skinStaticCaches"] = skin_report
    (destination / "compiled-auxiliary-report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        "utf-8",
    )
    return AuxiliaryCompileResult(resources, report)
