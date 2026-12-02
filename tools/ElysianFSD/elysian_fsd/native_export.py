from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sqlite3
import tempfile
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from .evejs import local_export_root
from .models import BuildProfile
from .paths import REPO_ROOT
from .jsonlines import write_jsonl_table
from .client_runtime import (
    WORKER_BOOTSTRAP, native_process_error, native_worker_environment, resolve_client_python,
)


INFO_BUBBLE_LOGICAL_PATH = "res:/staticdata/infobubbles.static"
INFO_BUBBLE_EXPORTS = {
    "infobubbles__infobubbleelements": "infoBubbleElements",
    "infobubbles__infobubblefactions": "infoBubbleFactions",
    "infobubbles__infobubblegroups": "infoBubbleGroups",
    "infobubbles__infobubbletypebonuses": "infoBubbleTypeBonuses",
    "infobubbles__infobubbletypeelements": "infoBubbleTypeElements",
}


WORKER_SOURCE = 'from __future__ import print_function\n' + WORKER_BOOTSTRAP + r'''
import json
import os
import sys
import traceback

try:
    text_type = unicode
    integer_types = (int, long)
    string_types = (str, unicode)
except NameError:
    text_type = str
    integer_types = (int,)
    string_types = (str, bytes)

def text(value):
    if isinstance(value, text_type):
        return value
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return text_type(value)

def scalar(value):
    if value is None or isinstance(value, (bool, float) + integer_types):
        return value
    if isinstance(value, string_types):
        if isinstance(value, bytes):
            try:
                return value.decode("utf-8")
            except UnicodeDecodeError:
                import binascii
                return {"$bytes": binascii.hexlify(value).decode("ascii")}
        return text(value)
    return None

def mapping_keys(value):
    fn = getattr(value, "keys", None)
    if not callable(fn):
        return None
    try:
        return list(fn())
    except Exception:
        return None

def get_mapping(value, key):
    fn = getattr(value, "get", None)
    return fn(key) if callable(fn) else value[key]

def normalize(value, depth=0):
    if depth > 80:
        raise ValueError("FSD value exceeds the export depth limit")
    simple = scalar(value)
    if simple is not None or value is None:
        return simple
    keys = mapping_keys(value)
    if keys is not None:
        result = {}
        for key in keys:
            result[text(key)] = normalize(get_mapping(value, key), depth + 1)
        return result
    if isinstance(value, (set, frozenset)):
        items = [normalize(item, depth + 1) for item in value]
        items.sort(key=lambda item: json.dumps(
            item, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ))
        return {"$frozenset" if isinstance(value, frozenset) else "$set": items}
    if isinstance(value, (list, tuple)):
        return [normalize(item, depth + 1) for item in value]
    if (
        hasattr(value, "__iter__")
        and hasattr(value, "__len__")
        and not isinstance(value, string_types)
    ):
        try:
            return [normalize(item, depth + 1) for item in value]
        except Exception:
            pass
    result = {}
    for name in dir(value):
        if name.startswith("_"):
            continue
        try:
            child = getattr(value, name)
        except Exception:
            continue
        if callable(child):
            continue
        result[text(name)] = normalize(child, depth + 1)
    if result or type(value).__module__ == task["loaderModule"]:
        return result
    raise TypeError("Cannot export opaque value of type %s.%s" %
                    (type(value).__module__, type(value).__name__))

def write_line(stream, value):
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    if isinstance(encoded, text_type):
        encoded = encoded.encode("utf-8")
    stream.write(encoded)
    stream.write(b"\n")

task_path, result_path = sys.argv[1:3]
task = json.load(open(task_path, "rb"))
result = {"success": False, "tableName": task["tableName"]}
temporary = task["outputPath"] + ".tmp"
try:
    module = __import__(task["loaderModule"])
    rows = module.load(task["resourcePath"])
    if rows is None:
        raise RuntimeError("Generated loader returned None")
    count = 0
    output = open(temporary, "wb")
    try:
        if task.get("singletonObjectRoot"):
            write_line(output, normalize(rows))
            count = 1
        else:
            keys = mapping_keys(rows)
            if keys is not None:
                for key in sorted(keys, key=lambda item: (type(item).__name__, repr(item))):
                    value = normalize(get_mapping(rows, key))
                    row = {"_key": normalize(key)}
                    if task.get("rootValueProjection"):
                        row["value"] = value
                    elif isinstance(value, dict):
                        row.update(value)
                    else:
                        row["_value"] = value
                    write_line(output, row)
                    count += 1
            else:
                try:
                    iterator = iter(rows)
                except Exception:
                    iterator = None
                if iterator is None:
                    # Some generated loaders return a schema layout instance
                    # for a singleton root. These classes are not mappings or
                    # sequences and cannot be identified reliably by class
                    # name across builds, so preserve the object as one row.
                    write_line(output, normalize(rows))
                    count = 1
                else:
                    for index, child in enumerate(iterator):
                        value = normalize(child)
                        row = {"_index": index}
                        if isinstance(value, dict):
                            row.update(value)
                        else:
                            row["_value"] = value
                        write_line(output, row)
                        count += 1
    finally:
        output.close()
    if hasattr(os, "replace"):
        os.replace(temporary, task["outputPath"])
    else:
        if os.path.exists(task["outputPath"]):
            os.remove(task["outputPath"])
        os.rename(temporary, task["outputPath"])
    result.update({
        "success": True,
        "rowCount": count,
        "rootType": "%s.%s" % (type(rows).__module__, type(rows).__name__),
    })
except Exception:
    try:
        if os.path.exists(temporary):
            os.remove(temporary)
    except Exception:
        pass
    result["error"] = traceback.format_exc()
with open(result_path, "wb") as stream:
    payload = json.dumps(result, ensure_ascii=False, sort_keys=True)
    if isinstance(payload, text_type):
        payload = payload.encode("utf-8")
    stream.write(payload)
sys.exit(0 if result["success"] else 1)
'''


class NativeExportError(RuntimeError):
    pass


def _profile_overrides(profile: BuildProfile) -> dict[str, dict]:
    from .paths import PROFILES_ROOT

    path = PROFILES_ROOT / f"build-{profile.build}" / "overrides.json"
    if not path.is_file():
        reference_path = PROFILES_ROOT / "build-3444265" / "overrides.json"
        reference_profile = PROFILES_ROOT / "build-3444265" / "profile.json"
        if not reference_path.is_file() or not reference_profile.is_file():
            return {}
        reference = json.loads(reference_profile.read_text("utf-8"))
        fingerprints = {
            str(name).casefold(): str(value.get("schemaFingerprint", ""))
            for name, value in dict(reference.get("tables", {})).items()
        }
        value = json.loads(reference_path.read_text("utf-8"))
        return {
            str(name).casefold(): dict(settings)
            for name, settings in dict(value.get("overrides", {})).items()
            if name.casefold() in profile.tables
            and profile.table(name).schema_fingerprint
            == fingerprints.get(name.casefold())
        }
    value = json.loads(path.read_text("utf-8"))
    return {
        str(name).casefold(): dict(settings)
        for name, settings in dict(value.get("overrides", {})).items()
    }


def _source_fingerprint(profile: BuildProfile) -> str:
    digest = hashlib.sha256()
    digest.update(str(profile.build).encode("ascii"))
    digest.update(profile.resource_index_path.read_bytes())
    for table in sorted(
        profile.tables.values(), key=lambda value: value.name.casefold()
    ):
        digest.update(table.name.casefold().encode("utf-8"))
        digest.update(table.resource_md5.encode("ascii"))
    return digest.hexdigest()


def export_is_current(profile: BuildProfile, root: Path | None = None) -> bool:
    root = root or local_export_root(REPO_ROOT, profile.build)
    metadata = root / "_elysian_export.json"
    if not metadata.is_file():
        return False
    try:
        value = json.loads(metadata.read_text("utf-8"))
        return (
            int(value.get("build", 0)) == profile.build
            and value.get("sourceFingerprint") == _source_fingerprint(profile)
            and int(value.get("tableCount", 0)) == len(profile.tables)
            and all(
                (root / f"{table.name}.jsonl").is_file()
                for table in profile.tables.values()
            )
            and all((root / f"{name}.jsonl").is_file()
                    for name in value.get("staticTables", INFO_BUBBLE_EXPORTS))
        )
    except (OSError, TypeError, ValueError):
        return False


def read_static_cache(index, logical_path: str) -> dict[str, Any]:
    """Read a `res:/staticdata/*.static` client cache as `{key: value}`.

    A `.static` is not an `.fsdbinary` -- it is a SQLite database with one
    `cache(key, value)` table holding JSON, and it needs neither the generated
    loaders nor a client-matched Python runtime. `resource_index.fsd_records`
    matches `.fsdbinary` only, so these files are absent from the JSONL export
    and this is the only way to reach them.

    Keys come back as strings because that is what SQLite stores; callers that
    want integer type IDs convert.
    """

    payload = index.read(index.require(logical_path))
    with tempfile.TemporaryDirectory(
        prefix="elysian-static-cache-"
    ) as temporary_name:
        database = Path(temporary_name) / "table.static"
        database.write_bytes(payload)
        connection = sqlite3.connect(database)
        try:
            return {
                str(key): json.loads(value)
                for key, value in connection.execute(
                    "SELECT key, value FROM cache"
                )
            }
        finally:
            connection.close()


def export_info_bubble_tables(
    profile: BuildProfile, destination: Path
) -> list[Path]:
    from .resource_index import ResourceIndex

    # A BuildProfile keeps the shared ResFiles parent in client_root and the
    # concrete region directory in tq_root. The latter is not necessarily
    # named "tq" (Serenity clients commonly use "serenity"), so never try to
    # rediscover it from the parent here.
    index = ResourceIndex.load(profile.tq_root)
    # Frontier builds can omit EVE Online's info bubble static cache entirely.
    if index.get(INFO_BUBBLE_LOGICAL_PATH) is None:
        return []
    rows = read_static_cache(index, INFO_BUBBLE_LOGICAL_PATH)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for table_name, cache_key in INFO_BUBBLE_EXPORTS.items():
        raw = rows.get(cache_key, {})
        if not isinstance(raw, dict):
            raise NativeExportError(
                f"{INFO_BUBBLE_LOGICAL_PATH}:{cache_key} is not a mapping"
            )
        normalized = {
            (
                int(key)
                if isinstance(key, str) and key.lstrip("-").isdigit()
                else key
            ): value
            for key, value in raw.items()
        }
        path = destination / f"{table_name}.jsonl"
        write_jsonl_table(path, normalized)
        paths.append(path)
    return paths


def export_client_tables(
    profile: BuildProfile,
    table_names: Iterable[str] | None = None,
    *,
    destination: Path | None = None,
    python27: Path | None = None,
    python_executable: Path | None = None,
    progress: Callable[[int, int, str], None] | None = None,
    timeout: int = 900,
) -> Path:
    destination = (
        Path(destination)
        if destination is not None
        else local_export_root(REPO_ROOT, profile.build)
    ).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    if python27 is not None and python_executable is not None:
        raise ValueError("Use python_executable or the legacy python27 alias, not both")
    python_executable = resolve_client_python(
        profile.bin_root, python_executable or python27
    )
    overrides = _profile_overrides(profile)
    tables = (
        [profile.table(name) for name in table_names]
        if table_names is not None
        else sorted(
            profile.tables.values(), key=lambda value: value.name.casefold()
        )
    )
    # Stage on the destination volume so os.replace remains atomic on Windows.
    with tempfile.TemporaryDirectory(prefix=".elysian-fsd-export-", dir=destination) as name:
        temporary = Path(name)
        worker = temporary / "worker.py"
        worker.write_text(WORKER_SOURCE, "utf-8")
        environment = native_worker_environment(profile.bin_root)
        for index, table in enumerate(tables, 1):
            if progress:
                progress(index, len(tables), table.name)
            if not table.loader_module:
                raise NativeExportError(
                    f"{table.name}: generated loader is unavailable"
                )
            settings = overrides.get(table.name.casefold(), {})
            task = temporary / "task.json"
            result = temporary / "result.json"
            staged_output = temporary / "table.jsonl"
            result.unlink(missing_ok=True)
            staged_output.unlink(missing_ok=True)
            task.write_text(
                json.dumps(
                    {
                        "tableName": table.name,
                        "loaderModule": table.loader_module,
                        "resourcePath": str(table.resource_path.resolve()),
                        "outputPath": str(staged_output),
                        "rootValueProjection": bool(
                            settings.get("rootValueProjection")
                        ),
                        "singletonObjectRoot": bool(
                            settings.get("singletonObjectRoot")
                        ),
                    }
                ),
                "utf-8",
            )
            completed = subprocess.run(
                [str(python_executable), str(worker), str(task), str(result)],
                cwd=profile.bin_root,
                env=environment,
                capture_output=True,
                timeout=timeout,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            raw = (
                json.loads(result.read_text("utf-8"))
                if result.is_file()
                else {}
            )
            if completed.returncode or not raw.get("success"):
                error = raw.get("error") or native_process_error(completed, "native export worker")
                raise NativeExportError(f"{table.name}: {error}")
            if not staged_output.is_file():
                raise NativeExportError(f"{table.name}: native worker did not produce a table export")
            # Commit only after both the native process and its result succeed.
            # A crash during finalization must leave the previous cached table intact.
            os.replace(staged_output, destination / f"{table.name}.jsonl")
    if ({table.name.casefold() for table in tables}
            == {table.name.casefold() for table in profile.tables.values()}):
        static_paths = export_info_bubble_tables(profile, destination)
        metadata = {
            "format": "elysian-native-fsd-jsonl-export",
            "version": 2,
            "build": profile.build,
            "profileId": profile.profile_id,
            "tableCount": len(profile.tables),
            "sourceFingerprint": _source_fingerprint(profile),
            "staticTables": [path.stem for path in static_paths],
        }
        (destination / "_elysian_export.json").write_text(
            json.dumps(metadata, indent=2) + "\n", "utf-8"
        )
        # Preserve compatibility with consumers expecting ClientSDE metadata.
        (destination / "_sde.jsonl").write_text(
            json.dumps(
                {
                    "build": profile.build,
                    "source": "native generated loaders",
                    "tableCount": len(profile.tables),
                },
                separators=(",", ":"),
            )
            + "\n",
            "utf-8",
        )
    return destination
