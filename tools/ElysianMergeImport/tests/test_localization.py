from __future__ import annotations

import hashlib
import pickle
from pathlib import Path

import pytest

from elysian_fsd.resource_index import ResourceIndex, ResourceRecord
import elysian_merge_import.localization as localization_module
from elysian_merge_import.localization import (
    analyze_client_localization,
    merge_localization_resources,
    prepare_localization_merge,
    transform_merge_resources,
)


LOGICAL = "res:/localizationfsd/localization_fsd_en-us.pickle"


def _index(root: Path, messages: dict[int, tuple], suffix: str) -> ResourceIndex:
    payload = pickle.dumps(("en-us", messages), protocol=4)
    relative = f"aa/localization_{suffix}"
    physical = root / "ResFiles" / Path(relative)
    physical.parent.mkdir(parents=True, exist_ok=True)
    physical.write_bytes(payload)
    record = ResourceRecord(
        LOGICAL,
        relative,
        hashlib.md5(payload).hexdigest(),
        len(payload),
        len(payload),
    )
    return ResourceIndex(root, root, [record])


def test_composite_transform_merges_localization_without_source_only_assets(tmp_path):
    target = _index(
        tmp_path / "target",
        {1: ("Target", {"metadata": True}, None)},
        "target",
    )
    source = _index(
        tmp_path / "source",
        {
            1: ("Donor conflict", None, None),
            2: ("Donor addition", None, None),
        },
        "source",
    )

    analysis = analyze_client_localization(target, source)
    result = transform_merge_resources(
        target,
        source,
        tmp_path / "stage",
        {},
    )

    assert analysis.added_entries == 1
    assert result.report["status"] == "not-required"
    assert result.localization_merge["status"] == "merged"
    assert result.localization_merge["addedEntries"] == 1
    assert set(result.assets) == {LOGICAL}

    asset = result.assets[LOGICAL]
    assert asset.record.hashed_path.startswith("aa/localization_")
    _language, messages = pickle.loads(asset.source_path.read_bytes())
    assert messages[1] == ("Target", {"metadata": True}, None)
    assert messages[2] == ("Donor addition", None, None)


def test_localization_id_migration_preserves_collision_and_rekeys_donor_entry(
    tmp_path,
):
    target = _index(
        tmp_path / "target",
        {1: ("Target", {"metadata": True}, None)},
        "target",
    )
    source = _index(
        tmp_path / "source",
        {
            1: ("Donor collision", None, None),
            2: ("Donor addition", None, None),
        },
        "source",
    )

    analysis = analyze_client_localization(target, source, {1: 900001})
    result = transform_merge_resources(
        target,
        source,
        tmp_path / "stage",
        {},
        localization_id_map={1: 900001},
    )

    assert analysis.added_entries == 2
    assert result.localization_merge["migratedEntries"] == 1
    _language, messages = pickle.loads(
        result.assets[LOGICAL].source_path.read_bytes()
    )
    assert messages[1] == ("Target", {"metadata": True}, None)
    assert messages[2] == ("Donor addition", None, None)
    assert messages[900001] == ("Donor collision", None, None)


def test_prepared_localization_is_reused_as_the_fsd_mapping_source_of_truth(
    tmp_path, monkeypatch
):
    target = _index(
        tmp_path / "target",
        {1: ("Target", None, None)},
        "target",
    )
    source = _index(
        tmp_path / "source",
        {1: ("Donor collision", None, None)},
        "source",
    )
    prepared = prepare_localization_merge(target, source, {1: 900001})

    def unexpected_lookup(*_args, **_kwargs):
        raise AssertionError("localization pickles were looked up a second time")

    monkeypatch.setattr(
        localization_module,
        "merge_localization_messages",
        unexpected_lookup,
    )
    result = merge_localization_resources(
        target,
        source,
        tmp_path / "stage",
        {},
        localization_id_map={1: 900001},
        prepared_localization=prepared,
    )

    assert result.localization_merge["migratedEntries"] == 1
    _language, messages = pickle.loads(
        result.assets[LOGICAL].source_path.read_bytes()
    )
    assert messages[1] == ("Target", None, None)
    assert messages[900001] == ("Donor collision", None, None)


@pytest.mark.parametrize(
    ("target_messages", "source_messages", "message"),
    (
        ({900001: ("Used", None, None)}, {1: ("Donor", None, None)}, "target"),
        ({}, {1: ("Donor", None, None), 900001: ("Used", None, None)}, "donor"),
    ),
)
def test_localization_id_migration_rejects_stored_id_used_by_either_client(
    tmp_path, target_messages, source_messages, message
):
    target = _index(tmp_path / "target", target_messages, "target")
    source = _index(tmp_path / "source", source_messages, "source")

    with pytest.raises(ValueError, match=message):
        analyze_client_localization(target, source, {1: 900001})
