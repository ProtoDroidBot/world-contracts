from __future__ import annotations

import json
import subprocess
import tempfile
import time
from pathlib import Path

from .hashing import sha256_file
from .models import (
    BuildProfile,
    NativeVerificationReport,
    VerificationState,
)
from .client_runtime import (
    WORKER_BOOTSTRAP, native_process_error, native_worker_environment, resolve_client_python,
)


WORKER_SOURCE = 'from __future__ import print_function\n' + WORKER_BOOTSTRAP + r'''
import hashlib
import json
import os
import sys
import time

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

def canonical_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")

def safe(value):
    if isinstance(value, string_types):
        return text(value)
    if isinstance(value, integer_types + (float, bool)) or value is None:
        return value
    return repr(value)

def keys_for(value):
    fn = getattr(value, "keys", None)
    if callable(fn):
        return list(fn())
    return None

def contains_key(rows, key):
    try:
        return key in rows if hasattr(rows, "__contains__") else False
    except (TypeError, ValueError):
        return False

def key_token(value):
    if isinstance(value, bool):
        return "b:%s" % value
    if isinstance(value, integer_types):
        return "i:%s" % value
    return "s:" + text(value)

def normalize(value, depth=0):
    if depth > 64:
        return {"$depthLimit": True}
    if value is None or isinstance(value, (bool, float) + integer_types):
        return value
    if isinstance(value, string_types):
        if isinstance(value, bytes):
            try:
                return value.decode("utf-8")
            except UnicodeDecodeError:
                import binascii
                return {"$bytes": binascii.hexlify(value).decode("ascii")}
        return value
    if isinstance(value, dict) or callable(getattr(value, "keys", None)):
        keys = list(value.keys())
        return {
            key_token(key): normalize(
                value.get(key) if hasattr(value, "get") else value[key], depth + 1
            )
            for key in sorted(keys, key=lambda item: key_token(item))
        }
    if isinstance(value, (set, frozenset)):
        items = [normalize(item, depth + 1) for item in value]
        return {"$frozenset" if isinstance(value, frozenset) else "$set":
                sorted(items, key=canonical_bytes)}
    if isinstance(value, (list, tuple)) or (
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
            item = getattr(value, name)
        except Exception:
            continue
        if callable(item):
            continue
        result[name] = normalize(item, depth + 1)
    if result:
        return result
    # Empty generated layouts are valid records, represented as {} by the
    # JSONL exporter. Their default repr contains a process allocation address.
    # Only recognize layouts owned by this loader; unrelated opaque types must
    # fail verification instead of silently hiding potentially meaningful state.
    if type(value).__module__ == task["loaderModule"]:
        return {}
    raise TypeError("Cannot deterministically normalize opaque value of type %s.%s" %
                    (type(value).__module__, type(value).__name__))

task_path, result_path = sys.argv[1], sys.argv[2]
task = json.load(open(task_path, "rb"))
started = time.time()
result = {
    "tableName": task["tableName"],
    "loaderModule": task["loaderModule"],
    "resourcePath": task["resourcePath"],
    "success": False,
}
try:
    module = __import__(task["loaderModule"])
    rows = module.load(task["resourcePath"])
    if rows is None:
        raise RuntimeError("Loader returned None")
    keys = keys_for(rows)
    result["rootType"] = "%s.%s" % (type(rows).__module__, type(rows).__name__)
    result["rowCount"] = len(rows) if hasattr(rows, "__len__") else None
    result["sampleKeys"] = [safe(key) for key in (keys or [])[:16]]
    fields = set()
    if keys:
        for key in keys[:min(64, len(keys))]:
            value = rows.get(key) if hasattr(rows, "get") else rows[key]
            if value is None:
                continue
            for name in dir(value):
                if not name.startswith("_"):
                    fields.add(name)
    elif isinstance(rows, (list, tuple)):
        for value in rows[:64]:
            for name in dir(value):
                if not name.startswith("_"):
                    fields.add(name)
    result["schemaFields"] = sorted(fields)
    if task.get("computeSemantic", True):
        normalized = normalize(rows)
        canonical = canonical_bytes(normalized)
        result["semanticSha256"] = hashlib.sha256(canonical).hexdigest()
    else:
        result["semanticSha256"] = None
    probes = []
    for probe in task.get("probes", []):
        if "keysDigest" in probe or "valuesDigest" in probe:
            values_only = "valuesDigest" in probe
            digest_keys = probe.get(
                "valuesDigest" if values_only else "keysDigest",
                [],
            )
            digest_values = [] if values_only else {}
            for digest_key in digest_keys:
                lookup_key = digest_key
                if (isinstance(lookup_key, text_type)
                        and not contains_key(rows, lookup_key)):
                    lookup_key = lookup_key.encode("utf-8")
                if contains_key(rows, lookup_key):
                    digest_value = (
                        rows.get(lookup_key)
                        if hasattr(rows, "get")
                        else rows[lookup_key]
                    )
                    record_fields = probe.get("recordFields") or []
                    if record_fields and not isinstance(
                        digest_value,
                        (bool, float) + integer_types + string_types,
                    ):
                        projected = {}
                        for field_name in record_fields:
                            try:
                                if isinstance(digest_value, dict) or callable(
                                    getattr(digest_value, "keys", None)
                                ):
                                    if field_name in digest_value:
                                        field_value = digest_value[field_name]
                                    else:
                                        projected[field_name] = {
                                            "$missing": True
                                        }
                                        continue
                                else:
                                    field_value = getattr(
                                        digest_value, field_name
                                    )
                                projected[field_name] = normalize(field_value)
                            except Exception:
                                projected[field_name] = {"$missing": True}
                        normalized_digest_value = projected
                    else:
                        normalized_digest_value = normalize(digest_value)
                    if values_only:
                        digest_values.append(normalized_digest_value)
                    else:
                        digest_values[
                            key_token(digest_key)
                        ] = normalized_digest_value
            digest_canonical = canonical_bytes(digest_values)
            probes.append(
                {
                    (
                        "valuesDigestSha256"
                        if values_only
                        else "keysDigestSha256"
                    ): hashlib.sha256(
                        digest_canonical
                    ).hexdigest(),
                    (
                        "valuesDigestCount"
                        if values_only
                        else "keysDigestCount"
                    ): len(digest_values),
                }
            )
            continue
        key = probe.get("key")
        if probe.get("root"):
            present = True
            value = rows
        else:
            lookup_key = key
            if probe.get("keyBytes"):
                # keyBytes was emitted for every string by legacy compilers.
                # Python 3 generated loaders use str; only try bytes when the
                # original text key is absent (actual byte-key maps still work).
                if (isinstance(lookup_key, text_type)
                        and not contains_key(rows, lookup_key)):
                    lookup_key = lookup_key.encode("utf-8")
            present = contains_key(rows, lookup_key)
            value = None
            if present:
                value = rows.get(lookup_key) if hasattr(rows, "get") else rows[lookup_key]
        probe_result = {
            "key": safe(key),
            "present": present,
            "value": (
                normalize(value)
                if present and probe.get("includeValue", True)
                else None
            ),
        }
        if present and "contains" in probe:
            candidate = value
            try:
                for component in probe.get("path", []):
                    if isinstance(candidate, dict):
                        candidate = candidate[component]
                    elif isinstance(component, integer_types):
                        candidate = candidate[component]
                    else:
                        candidate = getattr(candidate, component)
                probe_result["contains"] = probe["contains"] in candidate
            except Exception as exc:
                probe_result["contains"] = False
                probe_result["containsError"] = repr(exc)
        if present and "path" in probe:
            candidate = value
            try:
                for component in probe.get("path", []):
                    if isinstance(candidate, dict) or callable(
                        getattr(candidate, "keys", None)
                    ):
                        if hasattr(candidate, "get"):
                            mapping = candidate
                            candidate = mapping.get(component)
                            if candidate is None and isinstance(component, text_type):
                                candidate = mapping.get(component.encode("utf-8"))
                            if (
                                candidate is None
                                and isinstance(component, string_types)
                                and component.lstrip("-").isdigit()
                            ):
                                candidate = mapping.get(int(component))
                        else:
                            candidate = candidate[component]
                    elif isinstance(component, integer_types):
                        candidate = candidate[component]
                    else:
                        candidate = getattr(candidate, component)
                if probe.get("pathLengthOnly"):
                    probe_result["pathLength"] = len(candidate)
                else:
                    probe_result["pathValue"] = normalize(candidate)
            except Exception as exc:
                probe_result["pathError"] = repr(exc)
        probes.append(probe_result)
    result["probes"] = probes
    result["success"] = True
except Exception as exc:
    result["error"] = repr(exc)
result["durationMs"] = int((time.time() - started) * 1000)
with open(result_path, "wb") as stream:
    stream.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))
sys.exit(0 if result["success"] else 1)
'''


class NativeLoaderHost:
    def __init__(self, profile: BuildProfile, python27: Path | None = None,
                 *, python_executable: Path | None = None) -> None:
        self.profile = profile
        if python27 is not None and python_executable is not None:
            raise ValueError("Use python_executable or the legacy python27 alias, not both")
        self.python_executable = python_executable or python27
        self._resolved_python: Path | None = None

    def verify_table(
        self,
        table_name: str,
        *,
        resource_path: Path | None = None,
        probes: list[dict] | None = None,
        timeout: int = 120,
        persist: bool = True,
        semantic: bool = True,
    ) -> NativeVerificationReport:
        table = self.profile.table(table_name)
        candidate = Path(resource_path or table.resource_path)
        try:
            if self._resolved_python is None:
                self._resolved_python = resolve_client_python(
                    self.profile.bin_root, self.python_executable
                )
        except Exception as exc:
            report = NativeVerificationReport(
                table.name,
                table.loader_module,
                str(candidate),
                False,
                VerificationState.LOAD_FAILED,
                error=str(exc),
            )
            if persist:
                self._apply(report)
            return report
        if not table.loader_module:
            report = NativeVerificationReport(
                table.name,
                None,
                str(candidate),
                False,
                VerificationState.LOAD_FAILED,
                error="Generated loader is missing",
            )
            if persist:
                self._apply(report)
            return report

        with tempfile.TemporaryDirectory(prefix="elysian-fsd-loader-") as temporary_name:
            temporary = Path(temporary_name)
            task_path = temporary / "task.json"
            worker_path = temporary / "worker.py"
            result_path = temporary / "result.json"
            task_path.write_text(
                json.dumps(
                    {
                        "tableName": table.name,
                        "loaderModule": table.loader_module,
                        "resourcePath": str(candidate.resolve()),
                        "probes": probes or [],
                        "computeSemantic": semantic,
                    }
                ),
                encoding="utf-8",
            )
            worker_path.write_text(WORKER_SOURCE, encoding="utf-8")
            environment = native_worker_environment(self.profile.bin_root)
            started = time.perf_counter()
            try:
                completed = subprocess.run(
                    [str(self._resolved_python), str(worker_path), str(task_path), str(result_path)],
                    cwd=self.profile.bin_root,
                    env=environment,
                    capture_output=True,
                    timeout=timeout,
                    check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if not result_path.is_file():
                    raise RuntimeError(native_process_error(
                        completed, f"{table.name}: native loader {table.loader_module}"
                    ))
                raw = json.loads(result_path.read_text("utf-8"))
                success = bool(raw.get("success")) and completed.returncode == 0
                process_error = (
                    None
                    if completed.returncode == 0
                    else native_process_error(completed, f"{table.name}: native loader")
                )
                report = NativeVerificationReport(
                    table_name=table.name,
                    loader_module=table.loader_module,
                    resource_path=str(candidate),
                    success=success,
                    state=(
                        VerificationState.NATIVE_READABLE
                        if success
                        else VerificationState.LOAD_FAILED
                    ),
                    row_count=raw.get("rowCount"),
                    root_type=raw.get("rootType"),
                    schema_fields=list(raw.get("schemaFields", [])),
                    sample_keys=list(raw.get("sampleKeys", [])),
                    error=raw.get("error") or process_error,
                    duration_ms=int(raw.get("durationMs", 0)),
                    source_sha256=sha256_file(candidate),
                    semantic_sha256=raw.get("semanticSha256"),
                    probes=list(raw.get("probes", [])),
                )
            except Exception as exc:
                report = NativeVerificationReport(
                    table.name,
                    table.loader_module,
                    str(candidate),
                    False,
                    VerificationState.LOAD_FAILED,
                    error=str(exc),
                    duration_ms=int((time.perf_counter() - started) * 1000),
                )
        if persist:
            self._apply(report)
        return report

    def verify_all(self) -> list[NativeVerificationReport]:
        return [
            self.verify_table(table.name)
            for table in sorted(self.profile.tables.values(), key=lambda item: item.name.casefold())
        ]

    def _apply(self, report: NativeVerificationReport) -> None:
        table = self.profile.table(report.table_name)
        table.verification_state = report.state
        table.row_count = report.row_count
        table.root_type = report.root_type
        table.diagnostic = report.error or ""
        from .verification_store import save_verification_report

        save_verification_report(self.profile, report)
