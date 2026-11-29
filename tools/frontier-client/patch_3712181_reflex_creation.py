#!/usr/bin/env python3
"""Install legacy ship Creation fitting in a staged Stillness 3712181 archive."""

import argparse
import hashlib
import importlib.util
import json
import marshal
from pathlib import Path
import shutil
import sys
import types
from zipfile import BadZipFile, ZipFile

from patch_frontier_creation_transform import CreationTransformPatchError, rewrite_archive
from patch_frontier_features import FeaturePatchError


BUILD = 3712181
REFLEX_TYPE_ID = 87847
CATALOG_REVISION = 2
ROSTER_CATALOG_REVISION = 1
ROSTER_TYPE_IDS = frozenset((
    81609, 81611, 81808, 81904, 82424, 82425, 82426, 82430,
    87698, 87846, 87847, 87848, 91106, 91107,
))
UNPUBLISHED_CATALOG_REVISION = 1
# Unpublished category-6 rows without a retail Creation template in 3712181.
UNPUBLISHED_LEGACY_TYPE_IDS = frozenset((
    670, 1233, 9854, 9860, 11019, 24702, 71495, 72512, 72636, 72637, 72638,
    72716, 72732, 72734, 72735, 72736, 72737, 73199, 77744, 77745, 77746,
    77747, 77748, 77749, 77750, 77751, 77752, 77777, 77799, 79190, 79191,
    81809, 81810, 81895, 81905, 81906, 81907, 82427, 82428, 82429, 82431,
    82483, 83930, 84213, 84216, 84533, 84534, 84535, 84536, 85036, 85156,
    85157, 85158, 85702, 86368, 87184, 91157, 91158, 91159, 91160, 91161,
    93244, 95748,
))
NON_CONVERTIBLE_UNPUBLISHED_TYPE_IDS = frozenset((670, 95748))
CATALOG_MEMBER = "frontier/creation/common/data_loader.pyc"
INVENTORY_MEMBER = "eve/client/script/ui/shared/item.pyc"
COMMAND_MEMBER = "eve/client/script/ui/eveCommands.pyc"
SANDBOX_MEMBER = "frontier/creation/common/sandbox_dogma_location.pyc"
MESH_MEMBER = "frontier/creation/client/scene/overlay.pyc"
MENU_MEMBER = "frontier/creation/client/management/integration.pyc"
FITTING_ADAPTER = Path(__file__).with_name("reflex_creation_3712181_adapter.py")
CATALOG_ADAPTER = Path(__file__).with_name("reflex_creation_3712181_catalog_adapter.py")
CATALOG_PATH = (
    Path(__file__).resolve().parents[2]
    / "server/src/services/frontier/data/reflexCreation3712181.json"
)
BOX_CATALOG_PATH = CATALOG_PATH.with_name("legacyCreationBoxes3712181.json")
ROSTER_CATALOG_PATH = CATALOG_PATH.with_name("legacyShipCreations3712181.json")
UNPUBLISHED_CATALOG_PATH = CATALOG_PATH.with_name("unpublishedLegacyShipCreations3712181.json")
BOX_CATALOG_REVISION = 1
PREVIOUS_LAYOUT_SHA256 = "76db156248a838b424c52963502387d227caaa4069481bdf6861192301627f7b"
PREVIOUS_BOX_CATALOG_SHA256 = "040c4011fb42b60765aaeee71dd109e7683ec4fcf8ee04d73c9c3d3fcc468c7d"
ROSTER_RECEIPT_FORMAT = "evejs-frontier-legacy-ship-creation-fitting-v2"
PREVIOUS_PUBLISHED_RECEIPT = {
    "format": "evejs-frontier-legacy-ship-creation-fitting-v1",
    "layoutRevision": 2,
    "layoutSha256": PREVIOUS_LAYOUT_SHA256,
    "rosterRevision": 1,
    "rosterSha256": "4a064f9cb0a816d707297a06111e3f9a61dd334b6569d9db3629ae9c2bacae09",
    "legacyBoxRevision": 1,
    "legacyBoxSha256": PREVIOUS_BOX_CATALOG_SHA256,
}
MODULES = {
    CATALOG_MEMBER: (
        "d9eaa43150a5b9df575aec4dd7653bb8e06cca97f2bec0da87bf721061f260f0",
        CATALOG_ADAPTER,
        "_evejs_install_3712181_reflex_creation_catalog",
    ),
    MESH_MEMBER: (
        "e6cca50d76285aafa77800ed14936ff711f6398a30a44bdcb0240a95e1d4deb9",
        CATALOG_ADAPTER,
        "_evejs_install_3712181_legacy_creation_mesh",
    ),
    MENU_MEMBER: (
        "df85f354484de8014cb80b31fedad8072a3882138b0c0be8726f8b7921bc3085",
        CATALOG_ADAPTER,
        "_evejs_install_3712181_legacy_creation_menu",
    ),
    INVENTORY_MEMBER: (
        "453ad04d0b78027e3224c00e9776bcc162e3f2cd9c8bd63c50a7da523415c4a1",
        FITTING_ADAPTER,
        "_evejs_install_reflex_creation_preview",
    ),
    COMMAND_MEMBER: (
        "cf283c1d6db3b6671c1eb2d27f26d968c4c6a03ac3b77ca542ae626abefd6c7a",
        FITTING_ADAPTER,
        "_evejs_install_reflex_creation_preview",
    ),
    SANDBOX_MEMBER: (
        "3718de56ef7232af803e19b392fcd07515dd13bad4e094a2280ce6cfd749ecd2",
        FITTING_ADAPTER,
        "_evejs_install_reflex_creation_preview",
    ),
}
PREVIEW_ONLY_SHA256 = {
    CATALOG_MEMBER: "c1a04591aee53050ea39731d1ab5f57aaed5e1760e5081fadf3b4da7696ce358",
    INVENTORY_MEMBER: "62474809fefebfb0dfe7e6cdc6ec9231fb4af551b3e94352f7587e75de4314be",
}
PREVIOUS_FITTING_SHA256 = {
    CATALOG_MEMBER: "c1a04591aee53050ea39731d1ab5f57aaed5e1760e5081fadf3b4da7696ce358",
    INVENTORY_MEMBER: "0d8a5bd3e3c94a7d24321a3ae6190d9b5c2a5844b042b35720ef60eefc53b356",
    COMMAND_MEMBER: "9c775af82c80ae02a14e888f40005d0b1beb2610be53978f705ecb93911b5a3d",
    SANDBOX_MEMBER: "60be0ae6c5c8798d46b6c487a446dd5072c58988f553348c96246fef9cb2a1a2",
}
PREVIOUS_BOX_FITTING_SHA256 = {
    CATALOG_MEMBER: "c0c471fa31c001a63f47068fef4f16a530cc9c3f04829cedb144c81dcf88534a",
    MESH_MEMBER: "145e516afc554a28490a6617e105cf959700b9d1a5b99bdcd5e4626b175471d7",
    MENU_MEMBER: "ab655b75c6b025bff622302f3be2df38669d9f944708d38b493bd50bd9b80231",
    INVENTORY_MEMBER: "6d34d8eec12021b74ff2c2054cb9f2ed46cee239b30feddb74f516a0eb4a3fc0",
    COMMAND_MEMBER: "610e9529d917d43d89322108e12a0ca599245f2f567aa2c2e847f4d795799cd0",
    SANDBOX_MEMBER: "709242315b6a9786b6b0befbd520710ad2f2a7dc162dc3807e0119218a33b655",
}
PREVIOUS_PUBLISHED_FITTING_SHA256 = {
    CATALOG_MEMBER: "a2f4cc35bb0b2f1a0902d8a7d9e4ce765fa3f12e980a87f9f43b1229801995f3",
    MESH_MEMBER: "3d78ddbad5929ca6b21a8376c900c7f986e725560c30d05b691230ce4c5a50d8",
    MENU_MEMBER: "ed3236202dd2182e233bbdc73e6e0e5bfddfa9c33b21df0ea809913129356d32",
    INVENTORY_MEMBER: "3582c4940fc3b52df417576727120cd527efd7a06a83f4cce4b6c0823583c29e",
    COMMAND_MEMBER: "4bd8c2d96a3d957ff56c6d21b89c9f87c7ced4532be8c8a0a47297aafaf83115",
    SANDBOX_MEMBER: "d3169fa732e9a3bd3b1774912b649a1b935b0cc9fcb10b090d7b4406fc76f5b5",
}
PREVIOUS_MEMBER_HASHES = {
    "previous-preview": PREVIEW_ONLY_SHA256,
    "previous-fitting": PREVIOUS_FITTING_SHA256,
    "previous-box-fitting": PREVIOUS_BOX_FITTING_SHA256,
    "previous-published-fitting": PREVIOUS_PUBLISHED_FITTING_SHA256,
}
SOURCE_SENTINEL = b"EVEJS_3712181_REFLEX_CREATION_ORIGINAL_V1"
ADAPTER_SENTINEL = b"EVEJS_3712181_REFLEX_CREATION_ADAPTER_V1"
CATALOG_SENTINEL = b"EVEJS_3712181_REFLEX_CREATION_CATALOG_V1"


def _digest(payload):
    return hashlib.sha256(payload).hexdigest()


def _load_catalog(raw):
    try:
        catalog = json.loads(raw)
        exact_reflex = (
            catalog["build"] == BUILD
            and catalog["revision"] == CATALOG_REVISION
            and catalog["template"]["_key"] == REFLEX_TYPE_ID
            and catalog["parts"][str(REFLEX_TYPE_ID)]["_key"] == REFLEX_TYPE_ID
        )
    except (ValueError, TypeError, KeyError) as error:
        raise CreationTransformPatchError("Invalid Reflex Creation catalog") from error
    if not exact_reflex:
        raise CreationTransformPatchError("Catalog does not describe Reflex on build 3712181")
    return catalog


def _load_roster_catalog(raw):
    try:
        catalog = json.loads(raw)
        ships = catalog["ships"]
        expected = {str(type_id) for type_id in ROSTER_TYPE_IDS - {REFLEX_TYPE_ID}}
        if (catalog["build"] != BUILD or catalog["revision"] != ROSTER_CATALOG_REVISION
                or set(ships) != expected):
            raise ValueError("Unexpected standard legacy ship roster")
        for type_key, ship in ships.items():
            _validate_ship_root(type_key, ship)
    except (ValueError, TypeError, KeyError) as error:
        raise CreationTransformPatchError("Invalid 3712181 standard legacy Creation catalog") from error
    return catalog


def _validate_ship_root(type_key, ship):
    type_id = int(type_key)
    template, parts = ship["template"], ship["parts"]
    root = template["parts"]["0"]
    if (template["_key"] != type_id or set(template["parts"]) != {"0"}
            or root["type_id"] != type_id or tuple(root["position"]) != (0, 0, 0)
            or tuple(root["rotation"]) != (0, 0, 0, 1) or root.get("mirrored")
            or set(parts) != {type_key} or parts[type_key]["_key"] != type_id):
        raise ValueError(f"Unexpected root layout for legacy ship {type_id}")


def _read_unpublished_catalog(boxes):
    raw = UNPUBLISHED_CATALOG_PATH.read_bytes()
    try:
        catalog = json.loads(raw)
        ships, excluded = catalog["ships"], catalog["excluded"]
        expected = {str(type_id) for type_id in UNPUBLISHED_LEGACY_TYPE_IDS}
        if (catalog["build"] != BUILD or type(catalog["revision"]) is not int
                or catalog["revision"] != UNPUBLISHED_CATALOG_REVISION
                or not isinstance(ships, dict) or not ships or not isinstance(excluded, dict)
                or ships.keys() & excluded.keys() or (ships.keys() | excluded.keys()) != expected
                or any(str(type_id) in ships for type_id in
                       NON_CONVERTIBLE_UNPUBLISHED_TYPE_IDS.union(boxes["legacy_box_type_ids"]))):
            raise ValueError("Unexpected unpublished legacy ship roster")
        for type_key, ship in ships.items():
            _validate_ship_root(type_key, ship)
        if any(not isinstance(row, dict) or not isinstance(row.get("reason"), str) or not row["reason"]
               for row in excluded.values()):
            raise ValueError("Incomplete unpublished legacy ship exclusion")
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise CreationTransformPatchError("Invalid 3712181 unpublished legacy Creation catalog") from error
    return raw, catalog


def _load_box_catalog(raw):
    try:
        catalog = json.loads(raw)
        type_ids = catalog["legacy_box_type_ids"]
        if (catalog["build"] != BUILD or catalog["revision"] != BOX_CATALOG_REVISION
                or catalog["mesh_type_id"] != 95325 or catalog["graphic_id"] != 35839
                or not isinstance(type_ids, list) or not type_ids
                or any(type(type_id) is not int or type_id <= 0 for type_id in type_ids)
                or type_ids != sorted(set(type_ids))
                or any(type_id in ROSTER_TYPE_IDS for type_id in type_ids)
                or catalog["mesh_type_id"] in type_ids):
            raise ValueError("Unexpected legacy Creation box catalog")
    except (ValueError, TypeError, KeyError) as error:
        raise CreationTransformPatchError("Invalid 3712181 legacy Creation box catalog") from error
    return catalog


def _read_catalogs():
    sources = {
        "layout": CATALOG_PATH,
        "roster": ROSTER_CATALOG_PATH,
        "boxes": BOX_CATALOG_PATH,
    }
    raw = {name: path.read_bytes() for name, path in sources.items()}
    return raw, _load_catalog(raw["layout"]), _load_roster_catalog(raw["roster"]), _load_box_catalog(raw["boxes"])


def catalog_identity():
    raw, reflex, roster, boxes = _read_catalogs()
    unpublished_raw, unpublished = _read_unpublished_catalog(boxes)
    return {
        "format": ROSTER_RECEIPT_FORMAT,
        "layoutRevision": reflex["revision"],
        "layoutSha256": _digest(raw["layout"]),
        "rosterRevision": roster["revision"],
        "rosterSha256": _digest(raw["roster"]),
        "unpublishedRevision": unpublished["revision"],
        "unpublishedSha256": _digest(unpublished_raw),
        "legacyBoxRevision": boxes["revision"],
        "legacyBoxSha256": _digest(raw["boxes"]),
    }


def is_previous_receipt(state, receipt):
    if not isinstance(receipt, dict) or state not in PREVIOUS_MEMBER_HASHES:
        return False
    if state == "previous-published-fitting":
        return all(receipt.get(key) == value for key, value in PREVIOUS_PUBLISHED_RECEIPT.items())
    kind = "preview" if state == "previous-preview" else "fitting"
    version = 2 if state == "previous-box-fitting" else 1
    if (receipt.get("format") != f"evejs-frontier-reflex-creation-{kind}-v{version}"
            or receipt.get("layoutRevision") != CATALOG_REVISION
            or receipt.get("layoutSha256") != PREVIOUS_LAYOUT_SHA256):
        return False
    return version == 1 or (
        receipt.get("legacyBoxRevision") == BOX_CATALOG_REVISION
        and receipt.get("legacyBoxSha256") == PREVIOUS_BOX_CATALOG_SHA256
    )


def _retail_member(name, member, expected):
    if len(member) < 16 or member[:4] != importlib.util.MAGIC_NUMBER:
        raise CreationTransformPatchError(f"Unexpected Python bytecode header for {name}")
    if _digest(member) == expected:
        return member

    try:
        wrapper = marshal.loads(member[16:])
        if not isinstance(wrapper, types.CodeType):
            raise ValueError("Expected a Python code object")
        originals = [
            constant for constant in wrapper.co_consts
            if isinstance(constant, bytes) and _digest(constant) == expected
        ]
    except (EOFError, TypeError, ValueError) as error:
        raise CreationTransformPatchError(f"Invalid wrapped bytecode for {name}") from error
    if len(originals) != 1:
        raise CreationTransformPatchError(f"Unsupported 3712181 source or patch for {name}")
    return originals[0]


def _build_member(original, adapter_path, installer, catalog=None):
    adapter = compile(
        adapter_path.read_text(encoding="utf-8"),
        f"evejs/{adapter_path.name}",
        "exec",
        dont_inherit=True,
    )
    invocation = f"{installer}(globals())\n"
    payloads = {SOURCE_SENTINEL: original, ADAPTER_SENTINEL: marshal.dumps(adapter)}
    if catalog is not None:
        invocation = (
            "import json as _evejs_reflex_json\n"
            f"{installer}(globals(), _evejs_reflex_json.loads({CATALOG_SENTINEL!r}))\n"
        )
        payloads[CATALOG_SENTINEL] = catalog

    original_code = marshal.loads(original[16:])
    wrapper = compile(
        "import marshal as _evejs_reflex_marshal\n"
        f"exec(_evejs_reflex_marshal.loads({SOURCE_SENTINEL!r}[16:]))\n"
        f"exec(_evejs_reflex_marshal.loads({ADAPTER_SENTINEL!r}))\n"
        + invocation,
        original_code.co_filename,
        "exec",
        dont_inherit=True,
    )
    constants = tuple(
        payloads.get(constant, constant) if isinstance(constant, bytes) else constant
        for constant in wrapper.co_consts
    )
    return original[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def _archive_members(archive):
    members = {}
    with ZipFile(archive) as source:
        for name in MODULES:
            entries = [entry for entry in source.infolist() if entry.filename == name]
            if len(entries) != 1:
                raise CreationTransformPatchError(f"Expected exactly one {name}")
            members[name] = source.read(entries[0])
    return members


def is_previous_archive(archive, state):
    hashes = PREVIOUS_MEMBER_HASHES[state]
    return all(_digest(member) == hashes.get(name, MODULES[name][0])
               for name, member in _archive_members(archive).items())


def _prepare_archive(archive):
    if sys.version_info[:2] != (3, 12):
        raise CreationTransformPatchError("Legacy ship Creation fitting requires CPython 3.12")
    _, reflex, roster, boxes = _read_catalogs()
    _, unpublished = _read_unpublished_catalog(boxes)
    ships = {
        key: {"template": ship["template"], "parts": ship["parts"]}
        for key, ship in {**roster["ships"], str(REFLEX_TYPE_ID): reflex, **unpublished["ships"]}.items()
    }
    revisions = dict.fromkeys(roster["ships"], roster["revision"])
    revisions[str(REFLEX_TYPE_ID)] = reflex["revision"]
    revisions.update(dict.fromkeys(unpublished["ships"], unpublished["revision"]))
    fitting_payload = {"layout_revisions": revisions, "legacy_box_revision": boxes["revision"]}
    payloads = {
        CATALOG_MEMBER: {"build": BUILD, "ships": ships, "legacy_boxes": boxes},
        MESH_MEMBER: boxes,
        MENU_MEMBER: {**boxes, "ship_type_ids": sorted(map(int, ships))},
        INVENTORY_MEMBER: fitting_payload,
        COMMAND_MEMBER: fitting_payload,
        SANDBOX_MEMBER: fitting_payload,
    }
    patched = {}
    states = set()
    previous_states = set(PREVIOUS_MEMBER_HASHES)
    for name, member in _archive_members(archive).items():
        retail_hash, adapter, installer = MODULES[name]
        original = _retail_member(name, member, retail_hash)
        member_digest = _digest(member)
        previous_states.intersection_update(
            state for state, hashes in PREVIOUS_MEMBER_HASHES.items()
            if member_digest == hashes.get(name, retail_hash)
        )
        replacement = _build_member(
            original, adapter, installer, json.dumps(payloads[name], separators=(",", ":")).encode("utf-8"),
        )
        if member == original:
            states.add("source")
        elif member == replacement:
            states.add("patched")
        elif any(member_digest == hashes.get(name) for hashes in PREVIOUS_MEMBER_HASHES.values()):
            states.add("outdated")
        else:
            raise CreationTransformPatchError(f"Legacy ship Creation wrapper differs for {name}")
        patched[name] = replacement
    if states in ({"source"}, {"patched"}):
        return states.pop(), patched
    if len(previous_states) == 1:
        return previous_states.pop(), patched
    raise CreationTransformPatchError("Archive contains a partial legacy ship Creation patch")


def inspect_archive(archive):
    """Return the exact source or complete patched state without writing."""
    return _prepare_archive(archive)[0]


def expected_member_hashes(archive):
    """Calculate deterministic post-patch member hashes without writing."""
    _, members = _prepare_archive(archive)
    return {name: _digest(member) for name, member in members.items()}


def patch_archive(archive, *, dry_run=False, backup=False):
    archive = Path(archive)
    state, members = _prepare_archive(archive)
    if dry_run or state == "patched":
        return state
    if backup:
        backup_path = archive.with_name(f"{archive.name}.before-reflex-creation.bak")
        with archive.open("rb") as source, backup_path.open("xb") as target:
            shutil.copyfileobj(source, target)
        shutil.copystat(archive, backup_path)
    rewrite_archive(archive, members)
    if inspect_archive(archive) != "patched":
        raise CreationTransformPatchError("Legacy ship Creation patch verification failed")
    return "patched"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=[BUILD], required=True)
    parser.add_argument("--check", "--dry-run", action="store_true", dest="dry_run")
    parser.add_argument("--backup", action="store_true")
    args = parser.parse_args()
    print(patch_archive(args.archive, dry_run=args.dry_run, backup=args.backup))


if __name__ == "__main__":
    try:
        main()
    except (CreationTransformPatchError, FeaturePatchError, BadZipFile, OSError, SyntaxError) as error:
        print(f"[evejs-frontier] {error}", file=sys.stderr)
        raise SystemExit(1)
