#!/usr/bin/env python3
"""Read the authenticated MachoNet dApp URL when opening a 3712181 assembly."""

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
from patch_3712181_storage_singletons import ADAPTER as STORAGE_SINGLETON_ADAPTER


BUILD = 3712181
MEMBER = "frontier/smart_assemblies/client/smart_assembly_svc.pyc"
SOURCE_SHA256 = "e8a02c4672e8c7a060b27754355a9f97ad153e508a00762247644e885ed69788"
PREVIOUS_SHA256 = frozenset((
    "3d1e7fa87b64998b794a17e3034416baa96ddd0a665da38f81a05bd77e79bfc2",
    "601b4b44dc12bc69b35faefadcac74dffad81eb58b6f900ecc309c926b725c33",
))
ORIGINAL_SENTINEL = b"EVEJS_3712181_DAPP_CONFIG_ORIGINAL_V1"
ADAPTER_SENTINEL = b"EVEJS_3712181_DAPP_CONFIG_ADAPTER_V1"


def _evejs_install_dapp_config(namespace):
    service_type = namespace["SmartAssemblySvc"]
    original_get_base_dapp_url = service_type.get_base_dapp_url

    def get_base_dapp_url(self):
        # Run can execute before the login handshake populates global config.
        configured_url = self.macho_net.GetGlobalConfig().get("smart_assembly_base_dapp_url")
        return configured_url or original_get_base_dapp_url(self)

    service_type.get_base_dapp_url = get_base_dapp_url


def prepare_member(original):
    if hashlib.sha256(original).hexdigest() != SOURCE_SHA256:
        raise ValueError("dApp config source is not the audited 3712181 member")
    code = marshal.loads(original[16:])
    adapter = compile(
        inspect.getsource(_evejs_install_dapp_config) + "\n\n"
        + STORAGE_SINGLETON_ADAPTER.read_text(encoding="utf-8"),
        "evejs/smart_assembly_service_adapter.py", "exec",
        dont_inherit=True,
    )
    wrapper = compile(
        "import marshal as _evejs_dapp_config_marshal\n"
        "exec(_evejs_dapp_config_marshal.loads(b'EVEJS_3712181_DAPP_CONFIG_ORIGINAL_V1'[16:]))\n"
        "exec(_evejs_dapp_config_marshal.loads(b'EVEJS_3712181_DAPP_CONFIG_ADAPTER_V1'))\n"
        "_evejs_install_dapp_config(globals())\n"
        "_evejs_install_storage_singletons(globals(), 'service')\n"
        "del _evejs_install_dapp_config, _evejs_dapp_config_marshal\n",
        code.co_filename,
        "exec",
        dont_inherit=True,
    )
    replacements = {ORIGINAL_SENTINEL: original, ADAPTER_SENTINEL: marshal.dumps(adapter)}
    constants = tuple(replacements.get(value, value) for value in wrapper.co_consts)
    return original[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def inspect_member(member):
    if len(member) < 16 or member[:4] != importlib.util.MAGIC_NUMBER:
        raise ValueError("Unexpected dApp config bytecode header")
    digest = hashlib.sha256(member).hexdigest()
    if digest == SOURCE_SHA256:
        return "source", member
    wrapper = marshal.loads(member[16:])
    if isinstance(wrapper, types.CodeType):
        for value in wrapper.co_consts:
            if isinstance(value, bytes) and hashlib.sha256(value).hexdigest() == SOURCE_SHA256:
                if digest in PREVIOUS_SHA256:
                    return "outdated", value
                if prepare_member(value) == member:
                    return "patched", value
    raise ValueError("dApp config bytecode differs from the exact source and patch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=[BUILD], required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        raise ValueError("Python 3.12 exactly is required for 3712181 client bytecode")
    with zipfile.ZipFile(args.archive) as archive:
        members = [entry for entry in archive.infolist() if entry.filename == MEMBER]
        if len(members) != 1:
            raise ValueError(f"Expected exactly one {MEMBER} entry")
        state, original = inspect_member(archive.read(members[0]))
    if not args.check and state in {"source", "outdated"}:
        rewrite_archive(args.archive, {MEMBER: prepare_member(original)})
        with zipfile.ZipFile(args.archive) as archive:
            state, _ = inspect_member(archive.read(MEMBER))
        if state != "patched":
            raise ValueError("dApp config patch verification failed")
    print(state)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, EOFError, zipfile.BadZipFile) as error:
        print(f"[evejs-frontier] {error}", file=sys.stderr)
        raise SystemExit(1)
