"""Resolve and store path fields in Windows Frontier stage markers."""

from copy import deepcopy
import os
from pathlib import Path


_REPOSITORY = Path(__file__).resolve().parents[2]


def _convert_paths(marker, convert):
    updated = deepcopy(marker)

    def convert_fields(record, fields):
        if isinstance(record, dict):
            for field in fields:
                value = record.get(field)
                if isinstance(value, str) and value:
                    record[field] = convert(value)

    convert_fields(updated, ("stagePath", "stagingBase", "sourceRoot", "sourceClientRoot",
                             "nativeBluePatchProfile"))
    convert_fields(updated, (field for field in updated if field.endswith("PatchBackup")))
    convert_fields(updated.get("resFiles"), ("path", "sourceTarget", "target", "linkPath"))
    convert_fields(updated.get("sourceSync"), ("backupRoot",))
    for receipt in updated.values():
        convert_fields(receipt, ("clientPatchBackup", "backup"))

    chains = updated.get("certificateChains")
    if isinstance(chains, dict) and isinstance(chains.get("bundles"), dict):
        chains["bundles"] = {convert(key): value for key, value in chains["bundles"].items()}
    return updated


def _resolve(stage_root: Path, value: str) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    if path.anchor:
        raise ValueError(f"Invalid stage-relative path: {value!r}")
    return Path(os.path.abspath(stage_root / path))


def resolve_marker_paths(stage_root: Path, marker: dict) -> dict:
    if "pathBase" not in marker:
        return marker
    if marker["pathBase"] != "stage":
        raise ValueError("Unrecognized Frontier stage marker path base.")
    return _convert_paths(marker, lambda value: str(_resolve(stage_root, value)))


def store_marker_paths(stage_root: Path, marker: dict, previous: dict | None = None) -> dict:
    if "pathBase" not in marker:
        return marker
    if marker["pathBase"] != "stage":
        raise ValueError("Unrecognized Frontier stage marker path base.")

    def relative(value):
        path = _resolve(stage_root, value)
        try:
            return Path(os.path.relpath(path, stage_root)).as_posix()
        except ValueError:
            # Windows paths on another drive have no relative representation.
            return str(path)

    updated = _convert_paths(marker, relative)
    preserve_existing = previous and previous.get("pathBase") == "stage"
    stage_in_repo = stage_root.is_relative_to(_REPOSITORY)

    def preserve_retail_paths(fields, current, stored, old):
        if not isinstance(current, dict):
            return
        for field in fields:
            value = current.get(field)
            if not isinstance(value, str) or not Path(value).is_absolute():
                continue
            prior = old.get(field) if isinstance(old, dict) else None
            if preserve_existing and isinstance(prior, str) and prior:
                keep_absolute = Path(prior).is_absolute()
            else:
                keep_absolute = not (stage_in_repo and Path(value).is_relative_to(_REPOSITORY))
            if keep_absolute:
                stored[field] = value

    preserve_retail_paths(("sourceRoot", "sourceClientRoot"), marker, updated, previous)
    preserve_retail_paths(("sourceTarget", "target"), marker.get("resFiles"), updated.get("resFiles"),
                          previous.get("resFiles") if preserve_existing else None)
    return updated
