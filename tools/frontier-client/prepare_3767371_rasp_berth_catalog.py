#!/usr/bin/env python3
"""Prepare a separate Stillness 3767371 archive with the local RASP Berth entry."""

import argparse
from contextlib import contextmanager
import hashlib
import importlib.util
import json
import marshal
import os
from pathlib import Path
import shutil
import sys
import tempfile
import zipfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_frontier_features import FeaturePatchError, rewrite_archive


BUILD = 3767371
MEMBER = "neotype/data.pyc"
MEMBER_SHA256 = "6db94d112612fd581fa2e45240ee3459d6517af1c50b4811588db5d011e00837"
DEPLOYMENT_MEMBER = "frontier/base_building/client/build/browse_mode/view_mode.pyc"
DEPLOYMENT_MEMBER_SHA256 = "3878b0c5c513bf0274499706d338dfac76e3d2f1b57f792e21271e675bd06c0e"
TOOLS = Path(__file__).resolve().parent
RECIPE = TOOLS.parents[1] / "server/src/services/frontier/data/raspBerth3767371.json"
ADAPTER = TOOLS / "legacy_chemistry_3712181_adapter.py"
DEPLOYMENT_ADAPTER = TOOLS / "rasp_berth_deployment_3767371_adapter.py"


def read_recipe():
    row = json.loads(RECIPE.read_text(encoding="utf-8"))
    identity = (row["build"], row["facilityTypeID"], row["recipeID"], row["hullTypeID"], row["maxMultiplier"])
    if identity != (BUILD, 88070, 10098323, 98323, 1):
        raise ValueError("Expected the 3767371 regular Berth's single-run RASP definition")
    return row


def recipe_catalog(row):
    recipe = {
        "duration": row["duration"], "nameID": row["nameID"], "name": row["name"],
        "recipeType": "manufacturing", "maxMultiplier": row["maxMultiplier"],
        "inputs": [{"typeID": type_id, "quantity": quantity}
                   for type_id, quantity in sorted((int(key), count) for key, count in row["cost"].items())],
        "outputs": [{"typeID": row["hullTypeID"], "quantity": 1}], "transforms": [],
    }
    return {row["facilityTypeID"]: {row["recipeID"]: recipe}}


def patched_member(original, row):
    adapter = compile(ADAPTER.read_text(encoding="utf-8"), "evejs/chemistry_catalog_adapter.py",
                      "exec", dont_inherit=True)
    catalog = recipe_catalog(row)
    wrapper = compile(
        "import marshal as _evejs_catalog_marshal\n"
        "exec(_evejs_catalog_marshal.loads(b'EVEJS_CATALOG_SOURCE'[16:]))\n"
        "exec(_evejs_catalog_marshal.loads(b'EVEJS_CATALOG_ADAPTER'))\n"
        "_evejs_install_legacy_chemistry(globals(), _evejs_catalog_marshal.loads(b'EVEJS_CATALOG_RECIPES'))\n"
        "del _evejs_catalog_marshal\n",
        marshal.loads(original[16:]).co_filename, "exec", dont_inherit=True,
    )
    replacements = {b"EVEJS_CATALOG_SOURCE": original, b"EVEJS_CATALOG_ADAPTER": marshal.dumps(adapter),
                    b"EVEJS_CATALOG_RECIPES": marshal.dumps(catalog)}
    constants = tuple(replacements.get(value, value) for value in wrapper.co_consts)
    return original[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def patched_deployment_member(original):
    adapter = compile(DEPLOYMENT_ADAPTER.read_text(encoding="utf-8"),
                      "evejs/rasp_berth_deployment.py", "exec", dont_inherit=True)
    wrapper = compile(
        "import marshal as _evejs_berth_marshal\n"
        "exec(_evejs_berth_marshal.loads(b'EVEJS_BERTH_DEPLOYMENT_SOURCE'[16:]))\n"
        "exec(_evejs_berth_marshal.loads(b'EVEJS_BERTH_DEPLOYMENT_ADAPTER'))\n"
        "_evejs_install_rasp_berth_deployment(globals())\n"
        "del _evejs_berth_marshal\n",
        marshal.loads(original[16:]).co_filename, "exec", dont_inherit=True,
    )
    replacements = {b"EVEJS_BERTH_DEPLOYMENT_SOURCE": original,
                    b"EVEJS_BERTH_DEPLOYMENT_ADAPTER": marshal.dumps(adapter)}
    constants = tuple(replacements.get(value, value) for value in wrapper.co_consts)
    return original[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def read_exact_member(archive, name, sha256):
    members = [entry for entry in archive.infolist() if entry.filename == name]
    if len(members) != 1:
        raise ValueError(f"Expected exactly one {name}")
    member = archive.read(members[0])
    if (len(member) < 16 or member[:4] != importlib.util.MAGIC_NUMBER
            or hashlib.sha256(member).hexdigest() != sha256):
        raise ValueError(f"Unexpected exact 3767371 member: {name}")
    return member


@contextmanager
def open_exact_source(path, row, berth_deployment):
    if sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 12):
        raise ValueError("The 3767371 client catalog requires CPython 3.12")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != row["source"]["archiveSHA256"]:
            raise ValueError("Source archive differs from exact retail 3767371")
        with zipfile.ZipFile(stream) as archive:
            expected = {MEMBER: patched_member(read_exact_member(archive, MEMBER, MEMBER_SHA256), row)}
            if berth_deployment:
                original = read_exact_member(archive, DEPLOYMENT_MEMBER, DEPLOYMENT_MEMBER_SHA256)
                expected[DEPLOYMENT_MEMBER] = patched_deployment_member(original)
            yield stream, archive, expected


def verify_prepared_archive(retail, path, expected):
    with zipfile.ZipFile(path) as prepared:
        if retail.namelist() != prepared.namelist() or retail.comment != prepared.comment:
            raise ValueError("Prepared archive has a different member list or comment")
        for before, after in zip(retail.infolist(), prepared.infolist()):
            expected_payload = expected.get(before.filename)
            if expected_payload is None:
                expected_payload = retail.read(before)
            if prepared.read(after) != expected_payload:
                raise ValueError(f"Unexpected prepared archive member: {before.filename}")


def prepare_archive(source, output, *, check=False, berth_deployment=False):
    if source.resolve() == output.resolve():
        raise ValueError("Choose a separate archive output")
    with open_exact_source(source, read_recipe(), berth_deployment) as (stream, retail, expected):
        if check:
            verify_prepared_archive(retail, output, expected)
            return
        if output.exists():
            raise FileExistsError(f"Output already exists: {output}")
        with tempfile.NamedTemporaryFile(dir=output.parent, prefix=f".{output.name}.",
                                         suffix=".tmp", delete=False) as handle:
            candidate = Path(handle.name)
        try:
            stream.seek(0)
            with candidate.open("wb") as handle:
                shutil.copyfileobj(stream, handle)
            rewrite_archive(candidate, expected)
            verify_prepared_archive(retail, candidate, expected)
            # Windows rename refuses an existing output. POSIX rename can overwrite it.
            if os.name == "nt":
                candidate.rename(output)
            else:
                os.link(candidate, output)
        finally:
            candidate.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-archive", type=Path, required=True)
    parser.add_argument("--output-archive", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--berth-deployment", action="store_true",
                        help="Include the server-authorized regular Berth build menu")
    args = parser.parse_args()
    try:
        prepare_archive(args.source_archive, args.output_archive, check=args.check,
                        berth_deployment=args.berth_deployment)
    except (OSError, ValueError, EOFError, KeyError, TypeError, zipfile.BadZipFile, FeaturePatchError) as error:
        parser.exit(1, f"[evejs-frontier] {error}\n")
    contents = "RASP Berth catalog entry and regular Berth build menu" if args.berth_deployment else "RASP Berth catalog entry"
    print(f"Verified {args.output_archive} with the 3767371 {contents}")


if __name__ == "__main__":
    main()
