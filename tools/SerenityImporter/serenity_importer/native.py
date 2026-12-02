from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from elysian_fsd.evejs import configured_client_root
from elysian_fsd.client_runtime import native_process_error, native_worker_environment, resolve_client_python
from elysian_fsd.resource_index import ResourceIndex


TOOL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = TOOL_ROOT.parents[1]
WORKER = Path(__file__).with_name("sof_worker.py")
_PROCESS_START_LOCK = threading.Lock()


class NativeSofError(RuntimeError):
    pass


def _geometry_path(value: str, suffix: str | None = None) -> str:
    if not isinstance(value, str):
        raise ValueError("Geometry resource paths must be strings")
    value = value.replace("\\", "/").lower()
    if not value.startswith("res:/") or any(
        not part or part in (".", "..") or ":" in part or "\x00" in part
        for part in value[5:].split("/")
    ) or (suffix and not value.endswith(suffix)):
        raise ValueError(f"Invalid geometry resource path: {value}")
    return value


def _geometry_mapping(mapping: dict[str, str]) -> dict[str, str]:
    if not isinstance(mapping, dict) or not mapping:
        raise ValueError("Geometry rewrite requires a nonempty mapping")
    normalized = {}
    for old, new in mapping.items():
        old, new = _geometry_path(old, ".gr2"), _geometry_path(new, ".cmf")
        if old in normalized and normalized[old] != new:
            raise ValueError(f"Conflicting geometry rewrite for {old}")
        normalized[old] = new
    return normalized


def _serialized_geometry_graph(value: Any, mapping: dict[str, str] | None = None) -> dict[str, Any]:
    """Inspect the complete native YAML graph, retaining shared nodes/cycles.

    Only strings equal to an explicit normalized resource path are rewritten.
    The snapshot includes every other value and the alias topology so a native
    save/reload cannot silently drop private fields or change object structure.
    """
    snapshot, references, changes, visited = {}, {}, [], {}

    def visit(child: Any, path: str, depth: int) -> Any:
        if depth > 256 or len(snapshot) > 500000:
            raise NativeSofError(f"Serialized object graph exceeds verification limits at {path}")
        if isinstance(child, str):
            try:
                normalized = _geometry_path(child)
            except ValueError:
                normalized = None
            if normalized and normalized.endswith((".gr2", ".cmf")):
                if mapping and normalized in mapping:
                    changes.append({"property": path, "from": normalized, "to": mapping[normalized]})
                    child = mapping[normalized]
                    normalized = child
                references[path] = normalized
            snapshot[path] = ("str", child)
            return child
        if child is None or type(child) in (bool, int, float):
            snapshot[path] = (type(child).__name__, repr(child))
            return child
        if not isinstance(child, (dict, list)):
            raise NativeSofError(f"Unsupported serialized value {type(child).__name__} at {path}")
        identity = id(child)
        if identity in visited:
            snapshot[path] = ("alias", visited[identity])
            return child
        visited[identity] = path
        if isinstance(child, list):
            snapshot[path] = ("list", len(child))
            for index, item in enumerate(child):
                child[index] = visit(item, f"{path}[{index}]", depth + 1)
        else:
            if any(type(key) not in (str, int, float, bool, type(None)) for key in child):
                raise NativeSofError(f"Unsupported serialized mapping key at {path}")
            keys = sorted(child, key=lambda key: (type(key).__name__, repr(key)))
            snapshot[path] = ("dict", tuple((type(key).__name__, repr(key)) for key in keys))
            for key in keys:
                if isinstance(key, str) and mapping:
                    try:
                        normalized = _geometry_path(key)
                    except ValueError:
                        normalized = None
                    if normalized in mapping:
                        raise NativeSofError(f"A geometry resource path is used as a serialized mapping key at {path}")
                child[key] = visit(child[key], f"{path}[{key!r}]", depth + 1)
        return child

    visit(value, "$", 0)
    return {"snapshot": snapshot, "references": references, "changes": changes,
            "visitedObjects": len(visited)}


def _load_native_yaml(path: Path) -> dict[str, Any]:
    import yaml

    try:
        # Native .red graphs contain ordinary YAML dictionaries, lists and
        # anchors. Reject custom constructors and Python-object tags outright.
        value = yaml.safe_load(path.read_text("utf-8"))
    except (yaml.YAMLError, UnicodeError) as exc:
        raise NativeSofError(f"Unsupported native serialized YAML in {path}: {exc}") from exc
    if not isinstance(value, dict) or not isinstance(value.get("type"), str):
        raise NativeSofError(f"Native serialized YAML has no root object type: {path}")
    return value


def _run_client_process(command: list[str], *, cwd: Path, env: dict[str, str],
                         timeout: float, progress_path: Path | None = None,
                         progress: Callable[[str, int, int], None] | None = None) -> subprocess.CompletedProcess:
    # exefile initializes Python and native DLLs before sof_worker can suppress
    # dialogs. Give the child a noninteractive error mode at process creation,
    # then immediately restore the desktop application's original error mode.
    with _PROCESS_START_LOCK:
        previous_mode = None
        if os.name == "nt":
            import ctypes

            previous_mode = ctypes.windll.kernel32.SetErrorMode(0x8003)
            ctypes.windll.kernel32.SetErrorMode(previous_mode | 0x8003)
        try:
            process = subprocess.Popen(
                command, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        finally:
            if previous_mode is not None:
                ctypes.windll.kernel32.SetErrorMode(previous_mode)
    last_progress = None

    def publish_progress() -> bool:
        nonlocal last_progress
        if progress_path is None or not progress_path.is_file():
            return False
        try:
            payload = json.loads(progress_path.read_text("utf-8"))
            state = (str(payload["phase"]), int(payload["current"]), int(payload["total"]))
        except (OSError, ValueError, KeyError, TypeError):
            return False
        if state != last_progress:
            last_progress = state
            if progress is not None:
                progress(*state)
            return True
        return False

    with process:
        deadline = time.monotonic() + timeout
        while True:
            # Geometry probes can legitimately take longer than the nominal
            # process timeout as a batch. Treat each worker progress update as
            # proof that the native scheduler is healthy and renew the
            # deadline. Calls without a progress file retain the original hard
            # process timeout.
            if publish_progress():
                deadline = time.monotonic() + timeout
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                process.kill()
                process.communicate()
                detail = " without progress" if progress_path is not None else ""
                raise NativeSofError(
                    f"Native SOF worker timed out after {timeout} seconds{detail}"
                )
            try:
                stdout, stderr = process.communicate(timeout=min(0.1, remaining))
                publish_progress()
                return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
            except subprocess.TimeoutExpired:
                if publish_progress():
                    deadline = time.monotonic() + timeout


class NativeSofRunner:
    def __init__(
        self,
        target_repository: Path,
        *,
        client_root: Path | None = None,
        resfiles: Path | None = None,
        exefile: Path | None = None,
        python_home: Path | None = None,
        python_executable: Path | None = None,
        resource_overlay: Path | None = None,
    ) -> None:
        self.repository = Path(target_repository).resolve()
        configured = (
            Path(client_root).resolve()
            if client_root is not None
            else configured_client_root(self.repository)
        )
        client_index = ResourceIndex.load(configured)
        self.client_root = client_index.tq_root
        self.exefile = (
            Path(exefile).resolve()
            if exefile is not None
            else self.client_root / "bin64" / "exefile.exe"
        )
        self.resfiles = (
            Path(resfiles).resolve()
            if resfiles is not None
            else client_index.client_root / "ResFiles"
        )
        self.python_home = (
            Path(python_home).resolve()
            if python_home is not None
            else None
        )
        for required in (
            self.exefile,
            self.resfiles,
            WORKER,
        ):
            if not required.exists():
                raise FileNotFoundError(required)
        if self.python_home is not None and not self.python_home.is_dir():
            raise FileNotFoundError(self.python_home)
        self.python_executable = python_executable
        self.resource_overlay = Path(resource_overlay).resolve() if resource_overlay is not None else None
        if self.resource_overlay is not None and not self.resource_overlay.is_dir():
            raise FileNotFoundError(self.resource_overlay)

    def _environment(self) -> dict[str, str]:
        environment = native_worker_environment(self.exefile.parent)
        executable = resolve_client_python(self.exefile.parent, self.python_executable)
        # exefile embeds Python, but Frontier's code.ccp omits its stdlib.
        # Resolve paths from the ABI-matched interpreter instead of assuming
        # that an arbitrary Python 3 or legacy C:\\Python27 installation fits.
        runtime = subprocess.run(
            [str(executable), "-E", "-S", "-c", "import json,sys; print(json.dumps({"
             "'prefix':getattr(sys,'base_prefix',sys.prefix),"
             "'paths':[p for p in sys.path if p]}))"],
            env=environment, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=15, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if runtime.returncode:
            raise NativeSofError(f"Cannot resolve the client's matching Python stdlib: {runtime.stderr[-2000:]}")
        paths = json.loads(runtime.stdout)
        prefix = self.python_home or Path(paths["prefix"])
        environment["PYTHONHOME"] = str(prefix)
        import_paths = ([str(prefix / "Lib"), str(prefix / "DLLs")]
                        if self.python_home else list(paths["paths"]))
        import_paths.append(str(self.client_root / "code.ccp"))
        environment["PYTHONPATH"] = os.pathsep.join(dict.fromkeys(import_paths))
        for name in ("ELYSIAN_SERENITY_MERGE_REQUEST", "ELYSIAN_SERENITY_SAVE_PATH",
                     "ELYSIAN_SERENITY_BUILD_DNA", "ELYSIAN_SERENITY_BUILD_DNAS",
                     "ELYSIAN_SERENITY_RESOURCE_OVERLAY", "ELYSIAN_SERENITY_GEOMETRY_PATHS",
                     "ELYSIAN_SERENITY_GEOMETRY_REWRITE_REQUEST",
                     "ELYSIAN_SERENITY_SERIALIZED_EXPORT_PATH",
                     "ELYSIAN_SERENITY_PROGRESS_PATH"):
            environment.pop(name, None)
        if self.resource_overlay is not None:
            environment["ELYSIAN_SERENITY_RESOURCE_OVERLAY"] = str(self.resource_overlay)
        return environment

    @classmethod
    def for_serenity_source(
        cls, source_repository: Path, target_repository: Path
    ) -> "NativeSofRunner":
        from .discovery import discover_source

        source = discover_source(source_repository, target_repository)
        source_client = Path(source.client_root)
        return cls(
            target_repository,
            client_root=source_client,
            resfiles=Path(source.resfiles_root),
            exefile=source_client / "bin64" / "exefile.exe",
        )

    def inspect(
        self,
        output_path: Path,
        resource_path: str = "res:/dx9/model/spaceobjectfactory/data.black",
        *,
        include_names: bool = False,
        save_path: Path | None = None,
        build_dna: str | None = None,
        build_dnas: list[str] | None = None,
        merge_request: Path | None = None,
        serialized_export_path: Path | None = None,
        geometry_paths: list[str] | None = None,
        progress: Callable[[str, int, int], None] | None = None,
        timeout: float = 120,
    ) -> dict[str, Any]:
        output_path = Path(output_path).resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.unlink(missing_ok=True)
        environment = self._environment()
        settings = {
                "ELYSIAN_SERENITY_TARGET_RESFILES": str(self.resfiles),
                "ELYSIAN_SERENITY_INCLUDE_NAMES": (
                    "1" if include_names else "0"
                ),
        }
        if self.python_home is not None:
            settings["PYTHONHOME"] = str(self.python_home)
        if merge_request is not None:
            settings["ELYSIAN_SERENITY_MERGE_REQUEST"] = str(Path(merge_request).resolve())
        if serialized_export_path is not None:
            serialized_export_path = Path(serialized_export_path).resolve()
            serialized_export_path.parent.mkdir(parents=True, exist_ok=True)
            serialized_export_path.unlink(missing_ok=True)
            settings["ELYSIAN_SERENITY_SERIALIZED_EXPORT_PATH"] = str(serialized_export_path)
        if save_path is not None:
            save_path = Path(save_path).resolve()
            save_path.parent.mkdir(parents=True, exist_ok=True)
            save_path.unlink(missing_ok=True)
            settings["ELYSIAN_SERENITY_SAVE_PATH"] = str(save_path)
        if build_dna:
            settings["ELYSIAN_SERENITY_BUILD_DNA"] = build_dna
        if build_dnas:
            settings["ELYSIAN_SERENITY_BUILD_DNAS"] = json.dumps(
                build_dnas
            )
        if geometry_paths is not None:
            if not geometry_paths or any(not isinstance(path, str) or not path.strip() for path in geometry_paths):
                raise ValueError("Geometry inspection requires at least one nonempty resource path")
            settings["ELYSIAN_SERENITY_GEOMETRY_PATHS"] = json.dumps(list(dict.fromkeys(geometry_paths)))
        progress_path = None
        if geometry_paths is not None:
            progress_path = output_path.with_suffix(".progress.json")
            progress_path.unlink(missing_ok=True)
            settings["ELYSIAN_SERENITY_PROGRESS_PATH"] = str(progress_path)
        environment.update(settings)
        try:
            completed = _run_client_process(
                [
                    str(self.exefile),
                    "/py",
                    str(WORKER),
                    str(output_path),
                    resource_path,
                    "/inherit",
                ],
                cwd=self.client_root,
                env=environment,
                timeout=timeout,
                progress_path=progress_path,
                progress=progress,
            )
        finally:
            if progress_path is not None:
                progress_path.unlink(missing_ok=True)
        if not output_path.is_file():
            raise NativeSofError(
                "Target exefile did not produce an SOF probe result. "
                f"{native_process_error(completed, 'SOF engine')}; stdout={completed.stdout[-2000:]}"
            )
        result = json.loads(output_path.read_text("utf-8"))
        if completed.returncode or not result.get("success"):
            raise NativeSofError(str(result.get("error") or native_process_error(completed, "SOF engine")))
        return result

    def inspect_geometry(self, output_path: Path, resource_paths: list[str], *,
                         timeout: float = 120,
                         progress: Callable[[str, int, int], None] | None = None) -> dict[str, Any]:
        """Prepare native mesh resources using the client's unchanged settings."""
        return self.inspect(output_path, geometry_paths=resource_paths, timeout=timeout,
                            progress=progress)

    def rewrite_geometry(self, output_report: Path, save_path: Path,
                         resource_path: str, mapping: dict[str, str], *,
                         timeout: float = 120) -> dict[str, Any]:
        """Rewrite serialized mesh references and prove the staged object reloads.

        An object with no matching references is never reserialized. The caller
        retains its original bytes unless this returns a positive changedCount.
        """
        import yaml

        normalized = _geometry_mapping(mapping)
        output_report = Path(output_report).resolve()
        save_path = Path(save_path).resolve()
        if save_path == output_report:
            raise ValueError("Geometry rewrite report and saved object must be different files")
        if not resource_path.lower().startswith("res:/") and Path(resource_path).resolve() == save_path:
            raise ValueError("Geometry rewriting requires a separate staged output file")
        if save_path.suffix.casefold() not in {".black", ".red"}:
            raise ValueError("Geometry rewriting requires a .black or .red staged output")
        before_path = output_report.with_suffix(".source.red")
        rewritten_path = output_report.with_suffix(".rewritten.red")
        after_path = output_report.with_suffix(".reloaded.red")
        candidate = save_path.with_name(save_path.stem + ".candidate" + save_path.suffix)
        source_report = output_report.with_suffix(".source-native.json")
        candidate_report = output_report.with_suffix(".candidate-native.json")
        outputs = [output_report, save_path, before_path, rewritten_path, after_path,
                   candidate, source_report, candidate_report]
        if len(set(outputs)) != len(outputs):
            raise ValueError("Geometry rewrite output paths must not overlap")
        if not resource_path.lower().startswith("res:/") and Path(resource_path).resolve() in outputs:
            raise ValueError("Geometry rewriting requires separate staged output files")
        output_report.parent.mkdir(parents=True, exist_ok=True)
        save_path.parent.mkdir(parents=True, exist_ok=True)
        output_report.unlink(missing_ok=True)
        source = self.inspect(source_report, resource_path,
                              serialized_export_path=before_path, timeout=timeout)
        value = _load_native_yaml(before_path)
        expected = _serialized_geometry_graph(value, normalized)
        result = dict(source, changedCount=len(expected["changes"]), references=expected["changes"],
                      visitedObjects=expected["visitedObjects"], saved=False)
        if expected["changes"]:
            rewritten_path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), "utf-8")
            try:
                saved = self.inspect(candidate_report, str(rewritten_path),
                                     save_path=candidate, serialized_export_path=after_path, timeout=timeout)
                actual = _serialized_geometry_graph(_load_native_yaml(after_path))
                mismatches = sorted(path for path in set(expected["snapshot"]) | set(actual["snapshot"])
                                    if expected["snapshot"].get(path) != actual["snapshot"].get(path))
                remaining = [path for path, resource in actual["references"].items() if resource in normalized]
                if mismatches or remaining or saved.get("reloadedBlueType") != source.get("blueType"):
                    raise NativeSofError("Saved geometry rewrite changed the serialized object graph: "
                                         f"mismatches={mismatches[:12]}, oldReferences={remaining[:12]}, "
                                         f"sourceType={source.get('blueType')}, savedType={saved.get('reloadedBlueType')}")
                if not candidate.is_file() or not candidate.stat().st_size:
                    raise NativeSofError("Native geometry rewrite did not produce a saved object")
                os.replace(candidate, save_path)
                result.update(saved=True, savePath=str(save_path), savedSize=save_path.stat().st_size,
                              reloadedBlueType=saved["reloadedBlueType"], remainingMappedReferences=0,
                              verifiedReferenceCount=len(actual["references"]),
                              serializedVerification={"passed": True, "values": len(actual["snapshot"]),
                                                      "source": str(before_path), "reloaded": str(after_path)})
                result["diagnostics"] = source.get("diagnostics", []) + saved.get("diagnostics", [])
            finally:
                candidate.unlink(missing_ok=True)
        output_report.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", "utf-8")
        return result

    def merge(
        self,
        output_path: Path,
        save_path: Path,
        definitions: dict[str, list[Path]],
        resource_path: str = "res:/dx9/model/spaceobjectfactory/data.black",
    ) -> dict[str, Any]:
        output_path = Path(output_path).resolve()
        request_path = output_path.with_suffix(".merge-request.json")
        request_path.parent.mkdir(parents=True, exist_ok=True)
        request_path.write_text(
            json.dumps(
                {
                    "version": 1,
                    "definitions": {
                        key: [str(Path(path).resolve()) for path in paths]
                        for key, paths in sorted(definitions.items())
                    },
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            "utf-8",
        )
        result = self.inspect(
            output_path,
            resource_path,
            include_names=True,
            save_path=save_path,
            merge_request=request_path,
        )
        expected = {
            name
            for names in result.get("merge", {}).get("added", {}).values()
            for name in names
        }
        reloaded = {
            name
            for names in result.get("reloadedNames", {}).values()
            for name, present in names.items()
            if present
        }
        if expected != reloaded:
            raise NativeSofError(
                "Saved SOF aggregate did not reload every merged definition: "
                f"missing={sorted(expected - reloaded)}"
            )
        return result
