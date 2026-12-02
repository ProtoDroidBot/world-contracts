from pathlib import Path
import struct
from types import SimpleNamespace

import pytest

from eve_online_importer import memberships


def test_new_role_uses_target_template_with_exact_optional_fields():
    rows = {1: {"name": "Base", "includedTypeIDs": []},
            2: {"name": "Display", "displayNameID": 10, "includedTypeIDs": [1, 2]}}
    assert memberships._template(rows, {"name": "Imported", "includedTypeIDs": [606]}) == 1
    assert memberships._template(rows, {"name": "Imported", "displayNameID": 20, "includedTypeIDs": []}) == 2
    with pytest.raises(memberships.MembershipCompileError, match="template"):
        memberships._template(rows, {"name": "Imported", "displayDescriptionID": 20, "includedTypeIDs": []})


@pytest.mark.parametrize("desired", [
    {"name": "Changed", "includedTypeIDs": [1, 606]},
    {"name": "Role", "includedTypeIDs": [606]},
    {"name": "Role", "includedTypeIDs": [606, 1]},
    {"name": "Role", "includedTypeIDs": [1, -1]},
    {"name": "Role", "includedTypeIDs": [1, True]},
])
def test_existing_role_never_loses_metadata_or_memberships(desired):
    with pytest.raises(memberships.MembershipCompileError):
        memberships._check_existing(232, {"name": "Role", "includedTypeIDs": [1]}, desired)


def test_existing_empty_and_nonempty_memberships_accept_append():
    memberships._check_existing(232, {"name": "Role", "includedTypeIDs": []},
                                 {"name": "Role", "includedTypeIDs": [606]})
    memberships._check_existing(232, {"name": "Role", "includedTypeIDs": [1]},
                                 {"name": "Role", "includedTypeIDs": [1, 606]})


def test_vector_pointer_is_derived_from_empty_and_nonempty_target_rows(monkeypatch):
    body = bytearray(104)
    struct.pack_into("<Q", body, 8, 2)
    struct.pack_into("<I", body, 16, 1)
    struct.pack_into("<I", body, 48, 2)
    struct.pack_into("<Q", body, 32, 88)
    struct.pack_into("<Q", body, 64, 96)
    struct.pack_into("<Q", body, 80, 0)
    struct.pack_into("<Q", body, 88, 1)
    struct.pack_into("<I", body, 96, 606)
    monkeypatch.setattr(memberships, "CfsdHeader", SimpleNamespace(parse=lambda _: None))
    monkeypatch.setattr(memberships, "CfsdRootIndex", SimpleNamespace(parse=lambda *_: SimpleNamespace(bucket_offsets=[16])))
    records = {1: {"includedTypeIDs": []}, 2: {"includedTypeIDs": [606]}}
    assert memberships._vector_offsets(bytes(32) + body, 32, records, "includedTypeIDs") == [16]
    records[2]["includedTypeIDs"] = [607]
    assert memberships._vector_offsets(bytes(32) + body, 32, records, "includedTypeIDs") == []


def test_failed_native_preservation_does_not_overwrite_staged_output(tmp_path, monkeypatch):
    source = tmp_path / "original"
    source.write_bytes(b"client original")
    output = tmp_path / "typelist.fsdbinary"
    output.write_bytes(b"previous staged artifact")
    profile = SimpleNamespace(table=lambda _: SimpleNamespace(resource_path=source))
    class Native:
        def __init__(self, _): pass
        def verify_table(self, _name, resource_path=None, **_kwargs):
            return SimpleNamespace(success=resource_path is None, error="rejected candidate" if resource_path else None,
                                   row_count=1, probes=[{"keysDigestSha256": "baseline"}])
    class General:
        def __init__(self, *_args, **_kwargs): pass
        def layout(self, *_): return SimpleNamespace(editable_mapping=True, key_kind="integer")
    monkeypatch.setattr(memberships, "NativeLoaderHost", Native)
    monkeypatch.setattr(memberships, "GeneralCfsdDocumentEncoder", General)
    monkeypatch.setattr(memberships, "DocumentLoader", lambda *_: None)
    with pytest.raises(memberships.MembershipCompileError, match="preservation"):
        memberships.compile_memberships(profile, None, {1: {"name": "Role"}}, {}, output)
    assert output.read_bytes() == b"previous staged artifact"
    assert source.read_bytes() == b"client original"
    assert not list(tmp_path.glob(".typelist-memberships-*"))
