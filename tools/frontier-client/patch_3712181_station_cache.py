#!/usr/bin/env python3
"""Make Stillness expose its server-supplied stations."""

import argparse
import hashlib
import importlib.util
import inspect
import marshal
from pathlib import Path
import sys
import types
import zipfile

from patch_frontier_features import rewrite_archive


BUILD = 3712181
MEMBER = "eve/common/script/sys/eveCfg.pyc"
SOURCE_MEMBER_SHA256 = "8e8feabf4e6f25df8f67e3d61095546fe8ede1b1667c72a64a9703cda51e7c91"
SOURCE_3767371_SHA256 = "2dcb3ab652b6a768f1ec9fecaa9dd6bf4ae9c5c63fdeee0ad9853234d1a6376a"

ORIGINAL_SENTINEL = b"EVEJS_3712181_STATION_CACHE_ORIGINAL_V1"
ADAPTER_SENTINEL = b"EVEJS_3712181_STATION_CACHE_ADAPTER_V1"

def source_sha256(build):
    if build == BUILD:
        return SOURCE_MEMBER_SHA256
    if build == 3767371:
        return SOURCE_3767371_SHA256
    raise ValueError(f"Unsupported Stillness build: {build}")



def _evejs_install_station_cache(namespace):
    config_type = namespace["EveConfig"]
    columns = namespace["NPCStationProps"]
    load_npc_stations = config_type.LoadNPCStations
    load_old_stations = config_type._LoadOldStationsInfo

    def merge_server_stations(config):
        fallback = getattr(config, "oldStations", None)
        stations = getattr(config, "stations", None)
        if fallback is None or stations is None:
            return
        for key in fallback.data:
            if key in stations.data:
                continue
            try:
                row = fallback.GetIfExists(key)
                if row is not None and row.stationID == key:
                    stations.data[key] = tuple(getattr(row, name) for name in columns)
            except (AttributeError, TypeError, KeyError, IndexError):
                # One stale or incomplete station must leave both native and other rows usable.
                continue

    def LoadNPCStations(config):
        result = load_npc_stations(config)
        merge_server_stations(config)
        return result

    def _LoadOldStationsInfo(config):
        result = load_old_stations(config)
        merge_server_stations(config)
        return result

    config_type.LoadNPCStations = LoadNPCStations
    config_type._LoadOldStationsInfo = _LoadOldStationsInfo


def prepare_member(original, build=BUILD):
    if hashlib.sha256(original).hexdigest() != source_sha256(build):
        raise ValueError("Station cache source is not the audited Stillness member")
    code = marshal.loads(original[16:])
    adapter = compile(
        inspect.getsource(_evejs_install_station_cache), "evejs/station_cache_adapter.py", "exec",
        dont_inherit=True,
    )
    wrapper = compile(
        "import marshal as _evejs_station_cache_marshal\n"
        "exec(_evejs_station_cache_marshal.loads(b'EVEJS_3712181_STATION_CACHE_ORIGINAL_V1'[16:]))\n"
        "exec(_evejs_station_cache_marshal.loads(b'EVEJS_3712181_STATION_CACHE_ADAPTER_V1'))\n"
        "_evejs_install_station_cache(globals())\n"
        "del _evejs_install_station_cache, _evejs_station_cache_marshal\n",
        code.co_filename,
        "exec",
        dont_inherit=True,
    )
    constants = tuple(
        original if value == ORIGINAL_SENTINEL else
        marshal.dumps(adapter) if value == ADAPTER_SENTINEL else value
        for value in wrapper.co_consts
    )
    return original[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def inspect_member(member, build=BUILD):
    expected = source_sha256(build)
    if len(member) < 16 or member[:4] != importlib.util.MAGIC_NUMBER:
        raise ValueError("Unexpected station cache bytecode header")
    if hashlib.sha256(member).hexdigest() == expected:
        return "source", member
    wrapper = marshal.loads(member[16:])
    if isinstance(wrapper, types.CodeType):
        for value in wrapper.co_consts:
            if (isinstance(value, bytes) and hashlib.sha256(value).hexdigest() == expected
                    and prepare_member(value, build) == member):
                return "patched", value
    raise ValueError("Station cache bytecode differs from the exact source and patch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=[BUILD, 3767371], required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        raise ValueError("Python 3.12 exactly is required for Stillness client bytecode")
    with zipfile.ZipFile(args.archive) as archive:
        members = [entry for entry in archive.infolist() if entry.filename == MEMBER]
        if len(members) != 1:
            raise ValueError(f"Expected exactly one {MEMBER} entry")
        state, original = inspect_member(archive.read(members[0]), args.build)
    if not args.check and state == "source":
        patched = prepare_member(original, args.build)
        rewrite_archive(args.archive, {MEMBER: patched})
        with zipfile.ZipFile(args.archive) as archive:
            state, _ = inspect_member(archive.read(MEMBER), args.build)
        if state != "patched":
            raise ValueError("Station cache patch verification failed")
    print(state)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, EOFError, zipfile.BadZipFile) as error:
        print(f"[evejs-frontier] {error}", file=sys.stderr)
        raise SystemExit(1)
