from __future__ import annotations

import hashlib
import pickle
from pathlib import Path

from elysian_fsd.resource_index import ResourceIndex, ResourceRecord
from serenity_importer.auxiliary import (
    analyze_localization_merge,
    merge_localization_messages,
)


def _index(root: Path, messages: dict[str, dict[int, tuple]]) -> ResourceIndex:
    records = []
    for position, (language, values) in enumerate(sorted(messages.items()), 1):
        logical = f"res:/localizationfsd/localization_fsd_{language}.pickle"
        payload = pickle.dumps((language, values), protocol=4)
        relative = f"{position:02x}/{position:02x}_localization"
        physical = root / "ResFiles" / Path(relative)
        physical.parent.mkdir(parents=True, exist_ok=True)
        physical.write_bytes(payload)
        records.append(
            ResourceRecord(
                logical,
                relative,
                hashlib.md5(payload).hexdigest(),
                len(payload),
                len(payload),
            )
        )
    return ResourceIndex(root, root, records)


def test_reusable_localization_merge_preserves_target_and_adds_donor_messages(
    tmp_path,
):
    target = _index(
        tmp_path / "target",
        {
            "en-us": {1: ("Target", {"role": "existing"}, None)},
            "de": {1: ("Ziel", {"role": "existing"}, None)},
        },
    )
    source = _index(
        tmp_path / "source",
        {
            "en-us": {
                1: ("Donor conflict", None, None),
                2: ("Donor new", None, None),
                3: ("English fallback", None, None),
            },
            "de": {
                1: ("Spenderkonflikt", None, None),
                2: (
                    "Spender {name}",
                    None,
                    {"{name}": {"variableType": 10, "args": 0}},
                ),
            },
        },
    )

    analysis = analyze_localization_merge(source, target)
    resources, report = merge_localization_messages(source, target)

    assert analysis["addedEntries"] == 4
    assert analysis["languageCount"] == 2
    assert report["en-us"]["added"] == 2
    assert report["de"]["englishFallbacks"] == 1

    _language, english = pickle.loads(
        resources["res:/localizationfsd/localization_fsd_en-us.pickle"]
    )
    _language, german = pickle.loads(
        resources["res:/localizationfsd/localization_fsd_de.pickle"]
    )
    assert english[1] == ("Target", {"role": "existing"}, None)
    assert german[1] == ("Ziel", {"role": "existing"}, None)
    assert english[2] == ("Donor new", None, None)
    assert german[2] == (
        "Spender {name}",
        None,
        {"{name}": {"variableType": 10, "args": 0}},
    )
    assert german[3] == ("English fallback", None, None)
