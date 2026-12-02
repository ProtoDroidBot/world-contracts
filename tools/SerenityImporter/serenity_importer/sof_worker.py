# Python 3 worker hosted by the target EVE client's exefile /py mode.
#
# Blue and Trinity are the format authority for .black resources. This worker
# deliberately uses the target client runtime so a saved aggregate can never
# depend on a class that the target does not understand.
from __future__ import print_function

import json
import io
import os
import sys
import time
import traceback

try:
    text_type = unicode
    integer_types = (int, long)
    string_types = (str, unicode)
except NameError:
    text_type = str
    integer_types = (int,)
    string_types = (str, bytes)


if os.name == "nt":
    try:
        import ctypes
    except ImportError:
        # Older embedded Python 2 clients cannot load a newer stdlib's
        # _ctypes extension. NativeSofRunner already sets the inherited mode
        # before exefile starts, so this optional reinforcement is redundant.
        pass
    else:
        ctypes.windll.kernel32.SetErrorMode(0x8003)
        try:
            ctypes.windll.kernel32.WerSetFlags(0x20)
        except AttributeError:
            pass


# The controlling host passes these paths separately from PYTHONPATH so the
# client's code archive cannot shadow stdlib modules before worker startup.
_dll_handles = []
if hasattr(os, "add_dll_directory"):
    for _directory in json.loads(os.environ.get("ELYSIAN_CLIENT_DLL_DIRS", "[]")):
        if os.path.isdir(_directory):
            _dll_handles.append(os.add_dll_directory(_directory))
for _directory in json.loads(os.environ.get("ELYSIAN_CLIENT_IMPORT_PATHS", "[]")):
    if _directory not in sys.path:
        sys.path.append(_directory)


def initialize_resource_cache(blue):
    overlay = os.environ.get("ELYSIAN_SERENITY_RESOURCE_OVERLAY")
    if overlay:
        if not os.path.isdir(overlay):
            raise RuntimeError("Resource overlay does not exist: %s" % overlay)
        blue.paths.SetSearchPath("res", overlay)
        if blue.paths.IsFileSystemRegistered("Remote"):
            blue.paths.UnregisterFileSystem("Remote")
        blue.paths.RegisterFileSystemAfterLocal("Remote")
    elif not blue.paths.IsFileSystemRegistered("Remote"):
        blue.paths.RegisterFileSystemBeforeLocal("Remote")
    client_root = os.getcwd()
    cache_root = os.environ["ELYSIAN_SERENITY_TARGET_RESFILES"]
    blue.remoteFileCache.cacheFolder = cache_root
    # Retain the target client's configured endpoint. Frontier resources must
    # not be redirected to the EVE Online CDN.
    resource_server = os.environ.get("ELYSIAN_CLIENT_RESOURCE_SERVER")
    if overlay:
        # Validation must only consume the declared, frozen closure. An
        # undeclared resource must not fetch into either client cache.
        blue.remoteFileCache.server = ""
        blue.remoteFileCache.backupServer = ""
    elif resource_server:
        blue.remoteFileCache.server = resource_server
        blue.remoteFileCache.backupServer = resource_server
    for filename in ("resfileindex.txt", "resfileindex_Windows.txt"):
        path = os.path.join(client_root, filename)
        if os.path.isfile(path):
            handle = open(path, "rb")
            try:
                payload = handle.read()
                blue.remoteFileCache.AddFileIndex(payload.decode("utf-8") if sys.version_info[0] >= 3 else payload)
            finally:
                handle.close()


def safe(value):
    if value is None or isinstance(value, (bool, float, text_type) + integer_types):
        return value
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, dict):
        return {str(safe(key)): safe(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [safe(item) for item in value]
    if isinstance(value, list):
        return [safe(item) for item in value]
    return repr(value)


def collection_snapshot(value, include_names=False):
    try:
        count = len(value)
    except Exception:
        return None
    names = []
    try:
        for item in list(value)[:12]:
            names.append(safe(getattr(item, "name", None)))
    except Exception:
        pass
    tail = []
    try:
        for item in list(value)[-12:]:
            tail.append(safe(getattr(item, "name", None)))
    except Exception:
        pass
    result = {
        "count": count,
        "firstNames": names,
        "lastNames": tail,
    }
    if include_names:
        try:
            result["names"] = [
                safe(getattr(item, "name", None)) for item in list(value)
            ]
        except Exception:
            result["names"] = []
    return result


def load_object(blue, resource_path):
    try:
        value = blue.resMan.LoadObject(resource_path)
        blue.resMan.Wait()
    except Exception:
        raise RuntimeError("Blue/Trinity could not load %s: %s" % (resource_path, traceback.format_exc()))
    if value is None:
        raise RuntimeError("Blue/Trinity could not load %s: blue.resMan.LoadObject returned None" % resource_path)
    return value


def inspect_object(value, resource_path):
    attributes = {}
    collections = {}
    include_names = (
        os.environ.get("ELYSIAN_SERENITY_INCLUDE_NAMES", "0") == "1"
    )
    for name in dir(value):
        if name.startswith("_"):
            continue
        try:
            child = getattr(value, name)
        except Exception:
            continue
        if callable(child):
            continue
        snapshot = collection_snapshot(child, include_names)
        if snapshot is not None and not isinstance(
            child, string_types + (dict, tuple)
        ):
            collections[name] = snapshot
        elif isinstance(child, (bool, float, tuple) + integer_types + string_types):
            attributes[name] = safe(child)
    return {
        "resourcePath": resource_path,
        "blueType": getattr(value, "__bluetype__", type(value).__name__),
        "pythonType": type(value).__name__,
        "attributes": attributes,
        "collections": collections,
        "dir": sorted(name for name in dir(value) if not name.startswith("_")),
    }


def inspect_data(blue, resource_path):
    return inspect_object(load_object(blue, resource_path), resource_path)


def write_progress(progress_path, phase, current, total):
    if not progress_path:
        return
    handle = io.open(progress_path, "w", encoding="utf-8")
    try:
        handle.write(json.dumps({"phase": phase, "current": current, "total": total}))
        handle.flush()
    finally:
        handle.close()


def inspect_geometry_resources(blue, resource_paths, progress_path=None):
    rows = []
    total = len(resource_paths)
    for number, path in enumerate(resource_paths):
        write_progress(progress_path, "Natively verifying geometry: %s" % path, number, total)
        native_path = path.encode("utf-8") if sys.version_info[0] == 2 and isinstance(path, text_type) else path
        row = {"path": path, "good": False, "prepared": False, "meshCount": 0, "meshes": []}
        try:
            resource = blue.resMan.GetResource(native_path)
            blue.resMan.Wait()
            if resource is not None:
                row.update(good=bool(resource.isGood), prepared=bool(resource.isPrepared),
                           meshCount=int(resource.meshCount))
                if row["good"] and row["prepared"]:
                    for index in range(row["meshCount"]):
                        row["meshes"].append({
                            "name": safe(resource.GetMeshName(index)),
                            "areaCount": resource.GetMeshAreaCount(index),
                            "bounds": safe(resource.GetBoundingBox(index)),
                            "vertexElements": safe(resource.GetMeshVertexElements(index)),
                        })
        except Exception:
            # Native verification is advisory. Preserve the engine failure in
            # the report and continue checking the rest of the batch instead
            # of aborting an otherwise usable conversion plan.
            row["error"] = traceback.format_exc()
        rows.append(row)
        write_progress(progress_path, "Natively verified geometry: %s" % path, number + 1, total)
    return rows


def geometry_verification(rows):
    failures = []
    for row in rows:
        issues = []
        if row.get("error"):
            issues.append("native inspection raised an exception")
        if not row.get("good"):
            issues.append("resource is not good")
        if not row.get("prepared"):
            issues.append("resource is not prepared")
        if row.get("meshCount", 0) < 1:
            issues.append("resource contains no usable meshes")
        if issues:
            failure = {
                "path": row.get("path"),
                "issues": issues,
                "message": "; ".join(issues),
            }
            if row.get("error"):
                failure["error"] = row["error"]
            failures.append(failure)
    return {
        "status": "reported-errors" if failures else "passed",
        "failureCount": len(failures),
        "failedPaths": [failure["path"] for failure in failures],
        "failures": failures,
    }


def merge_data(blue, value, request_path):
    handle = open(request_path, "rb")
    try:
        request = json.loads(handle.read())
    finally:
        handle.close()
    added = {}
    skipped = {}
    before = {}
    for collection_name, paths in sorted(
        request.get("definitions", {}).items()
    ):
        collection = getattr(value, collection_name)
        before[collection_name] = len(collection)
        existing = set(
            getattr(item, "name", None) for item in list(collection)
        )
        added[collection_name] = []
        skipped[collection_name] = []
        for path in paths:
            definition = load_object(blue, path)
            name = getattr(definition, "name", None)
            if not name:
                raise RuntimeError(
                    "%s definition has no native name: %s"
                    % (collection_name, path)
                )
            if name in existing:
                skipped[collection_name].append(name)
                continue
            collection.append(definition)
            existing.add(name)
            added[collection_name].append(name)
    validation = None
    validation_error = None
    try:
        validation = safe(value.Validate())
    except Exception:
        validation_error = traceback.format_exc()
    return {
        "beforeCounts": before,
        "added": added,
        "skippedExisting": skipped,
        "validation": validation,
        "validationError": validation_error,
    }


def initialize_graphics(blue, tri):
    render_jobs = blue.classes.CreateInstance("trinity.Tr2RenderJobs")
    device = blue.classes.CreateInstance("trinity.TriDevice")
    device.deviceType = tri.TriDeviceType.SOFTWARE
    device.tickInterval = 0
    device.disableAsyncLoad = False
    device.SetRenderJobs(render_jobs)
    device.CreateWindowlessDevice()
    tri.SetShaderModel("SM_3_0_DEPTH")
    return render_jobs, device


def build_dnas(blue, tri, dnas, data_path, device=None):
    if device is None:
        render_jobs, device = initialize_graphics(blue, tri)
    sof_factory = blue.classes.CreateInstance("trinity.EveSOF")
    sof_factory.dataMgr.LoadData(data_path)
    blue.resMan.Wait()
    results = []
    for dna in dnas:
        if sys.version_info[0] == 2 and isinstance(dna, text_type):
            dna = dna.encode("utf-8")
        elif sys.version_info[0] >= 3 and isinstance(dna, bytes):
            dna = dna.decode("utf-8")
        model = None
        started = time.time()
        while model is None and time.time() - started < 20.0:
            model = sof_factory.BuildFromDNA(dna)
            blue.resMan.Wait()
            blue.os.Pump()
            device.Render()
        if model is None:
            raise RuntimeError("Trinity could not build SOF DNA %s" % dna)
        result = {
            "dna": dna,
            "blueType": getattr(
                model, "__bluetype__", type(model).__name__
            ),
            "pythonType": type(model).__name__,
        }
        for key, method in (
            ("boundingSphereRadius", "GetBoundingSphereRadius"),
            ("boundingSphereCenter", "GetBoundingSphereCenter"),
        ):
            if hasattr(model, method):
                try:
                    result[key] = safe(getattr(model, method)())
                except Exception:
                    result[key + "Error"] = traceback.format_exc()
        results.append(result)
    return results


def run_in_tasklet(blue, action, timeout=90.0):
    outcome = {}

    def execute():
        try:
            outcome["value"] = action()
        except Exception:
            outcome["error"] = traceback.format_exc()

    clock = getattr(time, "monotonic", time.time)
    deadline = clock() + timeout if timeout is not None else None
    create = (getattr(getattr(blue, "pyos", None), "CreateTasklet", None)
              if sys.version_info[0] >= 3 else None)
    if create is not None:
        # Frontier's Python 3 runtime uses scheduler.tasklet; it no longer
        # provides the legacy Stackless module.
        task = create(execute, (), {})
    else:
        import stackless
        task = stackless.tasklet(execute)()
    while task.alive:
        if deadline is not None and clock() >= deadline:
            task.kill()
            raise RuntimeError("Native resource tasklet timed out after %s seconds" % timeout)
        blue.os.Pump()
    if "error" in outcome:
        raise RuntimeError(outcome["error"])
    return outcome.get("value")


def main():
    output_path = sys.argv[1]
    resource_path = (
        sys.argv[2]
        if len(sys.argv) > 2
        else "res:/dx9/model/spaceobjectfactory/data.black"
    )
    result = {"success": False, "pythonVersion": list(sys.version_info[:3])}
    try:
        import blue
        import _trinity_dx11
        import _audio2
        # Audio curves create emitters while deserializing. The manager must
        # exist even in this silent inspection process; playback stays disabled.
        audio_manager = _audio2.GetOrCreateManager()

        logger = getattr(blue, "logInMemory", None)
        if logger is not None:
            logger.Start()

        def process():
            # LoadObject/Wait, saving and SOF construction can yield while
            # resolving dependent resources. The /py entry tasklet cannot block.
            initialize_resource_cache(blue)
            # Resource preparation requires a real device even when no scene
            # is rendered. Software rendering creates no desktop window.
            render_jobs, device = initialize_graphics(blue, _trinity_dx11)
            geometry_request = os.environ.get("ELYSIAN_SERENITY_GEOMETRY_PATHS")
            if geometry_request is not None:
                paths = json.loads(geometry_request)
                if not isinstance(paths, list) or not paths or any(not isinstance(path, string_types) or not path.strip() for path in paths):
                    raise RuntimeError("Geometry inspection requires nonempty resource paths")
                result["geometrySettings"] = {
                    "grannyDeprecationLevel": safe(_trinity_dx11.settings.GetValue("grannyDeprecationLevel"))
                }
                result["geometries"] = inspect_geometry_resources(
                    blue, paths, os.environ.get("ELYSIAN_SERENITY_PROGRESS_PATH")
                )
                # Verification findings belong in the staged report. They do
                # not make conversion itself fail; callers can review the
                # individual paths without losing the rest of the batch.
                result["geometryVerification"] = geometry_verification(result["geometries"])
                return
            value = load_object(blue, resource_path)
            merge_request = os.environ.get("ELYSIAN_SERENITY_MERGE_REQUEST")
            if merge_request:
                result["merge"] = merge_data(blue, value, merge_request)
            save_path = os.environ.get("ELYSIAN_SERENITY_SAVE_PATH")
            if save_path:
                save_result = blue.resMan.SaveObject(value, save_path)
                blue.resMan.Wait()
                if not save_result or not os.path.isfile(save_path):
                    raise RuntimeError("Blue failed to save %s" % save_path)
                reloaded = load_object(blue, save_path)
                result["savePath"] = save_path
                result["savedSize"] = os.path.getsize(save_path)
                result["reloadedBlueType"] = getattr(reloaded, "__bluetype__", type(reloaded).__name__)
                if merge_request:
                    result["reloadedCounts"] = {}
                    result["reloadedNames"] = {}
                    for collection_name, names in sorted(result["merge"]["added"].items()):
                        collection = getattr(reloaded, collection_name)
                        result["reloadedCounts"][collection_name] = len(collection)
                        available = set(getattr(item, "name", None) for item in list(collection))
                        result["reloadedNames"][collection_name] = dict((name, name in available) for name in names)
            serialized_export = os.environ.get("ELYSIAN_SERENITY_SERIALIZED_EXPORT_PATH")
            if serialized_export:
                serialized_value = reloaded if save_path else value
                serialized = blue.resMan.SaveObjectToYamlString(serialized_value)
                if isinstance(serialized, bytes):
                    serialized = serialized.decode("utf-8")
                with io.open(serialized_export, "w", encoding="utf-8") as handle:
                    handle.write(serialized)
                result["serializedExportPath"] = serialized_export
            dna = os.environ.get("ELYSIAN_SERENITY_BUILD_DNA")
            dnas_value = os.environ.get("ELYSIAN_SERENITY_BUILD_DNAS")
            if dna or dnas_value:
                dnas = json.loads(dnas_value) if dnas_value else [dna]
                result["builtModels"] = build_dnas(blue, _trinity_dx11, dnas, save_path or resource_path, device=device)
                if dna:
                    result["builtModel"] = result["builtModels"][0]
            result.update(inspect_object(value, resource_path))
        # Geometry batches report activity before and after every resource.
        # Their controlling host applies the timeout to inactivity, so do not
        # also impose one 90-second deadline on the entire batch here. Other
        # native operations retain the bounded tasklet deadline.
        if os.environ.get("ELYSIAN_SERENITY_GEOMETRY_PATHS") is not None:
            run_in_tasklet(blue, process, timeout=None)
        else:
            run_in_tasklet(blue, process)
        audio_manager.Disable()
        result["success"] = True
    except Exception:
        result["error"] = traceback.format_exc()
        try:
            result["nativeMessages"] = safe(blue.logInMemory.GetEntries()[-80:])
        except Exception:
            pass
    try:
        result["diagnostics"] = [
            {"source": safe(entry[0]), "channel": safe(entry[1]),
             "severity": entry[2], "message": safe(entry[4])}
            for entry in blue.logInMemory.GetEntries() if entry[2] >= 2
        ][-80:]
    except Exception:
        pass
    handle = io.open(output_path, "w", encoding="utf-8")
    try:
        serialized = json.dumps(result, indent=2, sort_keys=True)
        handle.write(serialized if isinstance(serialized, text_type) else serialized.decode("utf-8"))
    finally:
        handle.close()
    return 0 if result["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
