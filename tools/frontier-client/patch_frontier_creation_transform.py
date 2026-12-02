#!/usr/bin/env python3
"""Install verified Creation mirror/flip support in Frontier build 3502403."""

import argparse
import hashlib
import importlib.util
import marshal
from pathlib import Path
import sys
import types
import zipfile

from patch_frontier_features import rewrite_archive


BUILD = 3502403
MODULES = {
    "frontier/creation/client/management/integration.pyc": (
        "5d06b9f846c4bfee3b0dcda925144306a5754777bf93f0bf077c2327bdc8dd60",
        Path(__file__).with_name("creation_transform_adapter.py"),
        "_evejs_install_creation_transforms",
        b"EVEJS_CREATION_TRANSFORM_INTEGRATION_ORIGINAL_V1",
        b"EVEJS_CREATION_TRANSFORM_INTEGRATION_ADAPTER_V1",
    ),
    "frontier/creation/common/validation.pyc": (
        "578a21c3f7ff5c6bf62a4672a684958c7f18765687846bc3a5adbb84975e0ef5",
        Path(__file__).with_name("creation_transform_validation_adapter.py"),
        "_evejs_install_creation_transform_validation",
        b"EVEJS_CREATION_TRANSFORM_VALIDATION_ORIGINAL_V1",
        b"EVEJS_CREATION_TRANSFORM_VALIDATION_ADAPTER_V1",
    ),
    "frontier/creation/client/management/view.pyc": (
        "e9996dee87d5e243706e4ffbd83fd45f1a8f8b838e779fbd66f7ea527b8095c4",
        Path(__file__).with_name("creation_preset_view_adapter.py"),
        "_evejs_install_creation_preset_view",
        b"EVEJS_CREATION_PRESET_VIEW_ORIGINAL_V1",
        b"EVEJS_CREATION_PRESET_VIEW_ADAPTER_V1",
    ),
}
PREVIOUS_WRAPPER_SHA256 = {
    "galaxy_map_channels_adapter.py": {
        "3a0b5981a889280ab3f297523f71e9732ab0d2a2672d86b4ddf768c4bb50020e",
        "863085a7541d13e5fe9057f410ac3060c87669f2d7fe64d0d1d844476d9d8ba0",
    },
    "solar_system_map_channels_adapter.py": {
        "e20fb320c78599ecdfceebaa8c474f33920ffdc9c1c15d75dc0001b29bde43ff",
        "4842c095a36f82cb13397a635bf1c054b97cded3bcdb9fa9561d7664bac25c47",
    },
    "heavy_creation_modules_3712181_adapter.py": {
        "c036396d25dbacf4ef6576adf712e4a24e1040c5f528cb94abb2fda5c81d3941",
        "9b3de9a47191965d9bebdbf1949e91829d295db21044934f36f4d08decb2a634",
        "d9470aa51ab5e989db1318fb2a80ad4f6c050302fb37a8eb2cd02d1a8b79b0da",
        "7d2ab65d433f6748036688d4c2b8b7c18557a0178010ca00fd91a7127b7fed9d",
        "7b8c789608e1884422a98b7a219e4ca2a33ab14a282c73648c4117c9ca39a4a6",
        "4677f1083e6bf89becfe98823a5d592e689901e1ad97865e0ddb8e3247e813e2",
        "6c878b527f27ba3fa7a5790141fca03cb08ad5fdb9c10c24ace7a5929cfa70e1",
    },
    "creation_transform_adapter.py": {
        "21f0847e98fec8942dc02726a570fcb501bfbb3288bd80874d232b9cbf17d496",
        "d150d80d35ea1f083c42f91100cf19b1b8a9f1163620f0e8f67477f5e2c8e74a",
    },
    "creation_transform_validation_adapter.py": {
        "cf01cd48c5a144710e77f0ee6f86125f95481e05d774c9212289e36904baad2a",
    },
    "creation_preset_view_adapter.py": {
        "c12b64acca01686d1b85f5b8bc9e00addee14db3239938f84d03f8fb503609da",
    },
    "creation_preset_view_3712181_adapter.py": {
        "a28868b466c62ff2651b8fbf2ed420e48deedfc02872a3d793db4f3ea82dc064",
        "3cdefa351d87e036d05ecf447659942d419b849990d4f459a8c8603281495985",
        "92388c4fc30172f260cc8f34b40ce3de52d02cbdc187c5aa2ad5d3cf7e2b94b5",
        "53d3e8015145fed5d5150fe0c0e3d5a3d0c2a2f73ed0b0633ab7d4391524522b",
        "00922dc9bb950e2b5a5cc7ddf6ef04ce8248686451db82b67dd4fbb31df39424",
        "6eb99984924e10d35139bab59970793d574772bc378fa64eb342e865557ad9bd",
        "96ebcb0a93e1b8e1b595b5c7a1e36515ee91a1c8e7e10978bb02b7dbe334016d",
    },
    "smart_assembly_fitting_3712181_adapter.py": {
        "fd41157fe463ce17f6d55a5b20e70f395a19312816f13178e0deb6a053e9c17a",
        "7530b08917872f52490208845799deb18fa41f35611a8909df0bc727d53f4074",
        "2f6f35581e774c97c063b098322509d4eafa195e7785883f293b02398250b62f",
        "82bb206b38b7bef0846ba15dd4df34585e433e59415c6a28053d2b65252a9145",
        "eb5fc5236d98f723f0e9afcce174c7bd99e10ac49b4737a2b551d40bff95a115",
        "1313de4eebefb224bcc3a6726a79787baf33ffad8ae43ce93b6e44d5567dee09",
        "9e2c85cf51f266e3ba73584c68083ef363784b5b7536b4fb84f1dfee9f755204",
        "101c8816c44c3cabeabfe8a0625155f71fec281a19315e73bad138a6f09a9774",
        "d22941274741bbcfdb73cb0bbaaeee01c4ca9a461c61f88341670a6033bd263b",
        "b4135962f424234213b66e9ef1cc573a4c87b203459366eab43675916c3f857c",
        "06f4fb7b8215c996d62f2ad5c658dd2da4a99790bcfbbe3c4de1d3144583034f",
        "d42383e3271eee807cbf32f2f9b3dc12f9374656885eb4c8fb2ff9c8c3db73b8",
        "6a0902345050f8482be9148e4e34e2ed4e3d1cf644ad9b0287b6d941c7a44362",
        "3dacb145d835d36d9bbc1f62029486fbd21577ba93247776c149e6d7b0e45e6a",
        "86c2f94586085575490ffa194de02453f2da733a83c9bd66a6f0c71ca02f77d8",
        "c4108f053d5e5b6f348ed7bc940a29a476af478eba7e2002ea636b8e51736aa8",
    },
    "smart_assembly_relocation_3712181_adapter.py": {
        "f3ddc200f928ea27698f5c7b84d94caf2c755fc81d9b350b70f275ee35a863a0",
        "22159aa28f88158973879b2075282fdf01bca6831ef4871e43d56d43e216f580",
        "12ab2b9d5d7e15611ca6e1e2d9fcd5bdaef2ec340f45a03ce4db65978256d706",
        "4fdb45b1c1d2b99ac95436d9864034dcb560192126473235306d24fc19f75fb4",
        "311aaf95541a675ace6339bae7a0f0911f79d8c7eebf51e8db23ddcacae080f0",
        "edf1ecc3752d2e66ab00060bc37f521afb5dabc99ea9feb80712afb243be8ff2",
        "58dcd4ef8d8845eab6b3add5f4d82b6c991c357e7cf1d0675c265f5804bb1046",
        "b8bba0785546fb037d1022cc5f2519abe8f2de9aef95ef4bdf4f614022f3f13a",
        "63591f76c59b0a280589592ed37f5f941cc9139b36b0c7e4351b6c2456faf604",
    },
}


class CreationTransformPatchError(RuntimeError):
    pass


def patched_member(member, adapter_path, installer, source_sentinel, adapter_sentinel,
                   *, support_sources=(), adapter_data=None, optional=False):
    original = marshal.loads(member[16:])
    adapter = compile(
        "\n".join(path.read_text(encoding="utf-8") for path in (*support_sources, adapter_path)),
        f"evejs/{adapter_path.name}",
        "exec",
        dont_inherit=True,
    )
    data_sentinel = b"EVEJS_CREATION_TRANSFORM_ADAPTER_DATA_V1"
    arguments = "globals()"
    if adapter_data is not None:
        arguments += f", _evejs_creation_transform_marshal.loads({data_sentinel!r})"
    installation = (
        f"exec(_evejs_creation_transform_marshal.loads({adapter_sentinel!r}))\n"
        f"{installer}({arguments})\n"
    )
    if optional:
        installation = (
            "try:\n"
            "    _evejs_adapter_namespace = {'__name__': globals().get('__name__', '__evejs_adapter__'),\n"
            "                                '__package__': globals().get('__package__')}\n"
            f"    exec(_evejs_creation_transform_marshal.loads({adapter_sentinel!r}), _evejs_adapter_namespace)\n"
            f"    _evejs_adapter_namespace[{installer!r}]({arguments})\n"
            "except Exception:\n    pass\n"
        )
    wrapper = compile(
        "import marshal as _evejs_creation_transform_marshal\n"
        f"exec(_evejs_creation_transform_marshal.loads({source_sentinel!r}[16:]))\n"
        + installation,
        original.co_filename,
        "exec",
        dont_inherit=True,
    )
    constants = tuple(
        member if value == source_sentinel
        else marshal.dumps(adapter) if value == adapter_sentinel
        else marshal.dumps(adapter_data) if adapter_data is not None and value == data_sentinel
        else value
        for value in wrapper.co_consts
    )
    return member[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def inspect_member(member, module_config, *, support_sources=(), adapter_data=None, optional=False, previous_hashes=()):
    expected, adapter_path, installer, source_sentinel, adapter_sentinel = module_config
    if len(member) < 16 or member[:4] != importlib.util.MAGIC_NUMBER:
        raise CreationTransformPatchError("Unexpected Python bytecode header")
    if hashlib.sha256(member).hexdigest() == expected:
        return "source", member
    digest = hashlib.sha256(member).hexdigest()
    try:
        wrapper = marshal.loads(member[16:])
        if not isinstance(wrapper, types.CodeType):
            raise ValueError("Not a code object")
        originals = [
            value for value in wrapper.co_consts
            if isinstance(value, bytes)
            and hashlib.sha256(value).hexdigest() == expected
        ]
        if len(originals) == 1:
            if patched_member(
                originals[0], adapter_path, installer,
                source_sentinel, adapter_sentinel,
                support_sources=support_sources, adapter_data=adapter_data, optional=optional,
            ) == member:
                return "patched", originals[0]
            if digest in previous_hashes or digest in PREVIOUS_WRAPPER_SHA256.get(adapter_path.name, ()):
                return "outdated", originals[0]
    except (EOFError, TypeError, ValueError):
        pass
    raise CreationTransformPatchError(
        "Creation transform module differs from the supported source or patch"
    )


def inspect_archive(archive, build=BUILD):
    if build != BUILD:
        raise CreationTransformPatchError(
            f"No Creation transform patch is available for build {build}"
        )
    states = {}
    originals = {}
    with zipfile.ZipFile(archive) as source:
        for module_name, config in MODULES.items():
            entries = [
                entry for entry in source.infolist()
                if entry.filename == module_name
            ]
            if len(entries) != 1:
                raise CreationTransformPatchError(
                    f"Expected exactly one {module_name}"
                )
            states[module_name], originals[module_name] = inspect_member(
                source.read(entries[0]), config
            )
    unique = set(states.values())
    if unique == {"source"}:
        state = "source"
    elif unique == {"patched"}:
        state = "patched"
    else:
        # Every member has independently passed an exact source-or-current-
        # wrapper check. A mixture is therefore a safely upgradeable older
        # adapter set, including stages created before the Presets view member
        # was added.
        state = "outdated"
    return state, states, originals


def patch_archive(archive, build=BUILD):
    state, states, originals = inspect_archive(archive, build)
    if state in {"source", "outdated"}:
        replacements = {}
        for module_name, config in MODULES.items():
            _, adapter_path, installer, source_sentinel, adapter_sentinel = config
            if states[module_name] != "patched":
                replacements[module_name] = patched_member(
                    originals[module_name], adapter_path, installer,
                    source_sentinel, adapter_sentinel,
                )
        rewrite_archive(archive, replacements)
    if inspect_archive(archive, build)[0] != "patched":
        raise CreationTransformPatchError(
            "Creation transform patch verification failed"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, default=BUILD)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        raise CreationTransformPatchError(
            "Python 3.12 exactly is required for client bytecode"
        )
    if args.check:
        print(inspect_archive(args.archive, args.build)[0])
    else:
        patch_archive(args.archive, args.build)
        print("patched")


if __name__ == "__main__":
    try:
        main()
    except (CreationTransformPatchError, OSError, zipfile.BadZipFile) as error:
        print(f"[evejs-frontier] {error}", file=sys.stderr)
        raise SystemExit(1)
