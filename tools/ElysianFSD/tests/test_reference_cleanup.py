from __future__ import annotations

import unittest

from elysian_fsd.models import FsdChangeSet, FsdDocument, FsdSchema
from elysian_fsd.reference_cleanup import (
    ReferenceCleanupError,
    apply_linked_reference_cleanup,
    inspect_invalid_linked_references,
    remove_invalid_linked_references,
    supports_linked_reference_cleanup,
)


def document(table_name, records):
    return FsdDocument(
        table_name=table_name,
        logical_path=f"res:/staticdata/{table_name}.fsdbinary",
        source_sha256="0" * 64,
        schema=FsdSchema(table_name),
        records=records,
        change_set=FsdChangeSet(table_name, "0" * 64),
    )


class Documents:
    def __init__(self, values):
        self.values = {name.casefold(): value for name, value in values.items()}

    def load(self, table_name):
        return self.values[table_name.casefold()]


class LinkedReferenceCleanupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.targets = Documents(
            {
                "dogmaattributes": document("dogmaattributes", {1: {}, 2: {}}),
                "dogmaeffects": document("dogmaeffects", {10: {}, 20: {}}),
            }
        )

    def test_typedogma_removes_every_missing_attribute_and_effect(self) -> None:
        source = document(
            "typeDogma",
            {
                100: {
                    "dogmaAttributes": [
                        {"attributeID": 1, "value": 5.0},
                        {"attributeID": 99, "value": 8.0},
                        {"attributeID": 2, "value": 3.0},
                    ],
                    "dogmaEffects": [
                        {"effectID": 10, "isDefault": 0},
                        {"effectID": 77, "isDefault": 1},
                    ],
                },
                200: {
                    "dogmaAttributes": [{"attributeID": 404, "value": 1.0}],
                    "dogmaEffects": [{"effectID": 20, "isDefault": 0}],
                },
            },
        )

        report = remove_invalid_linked_references(source, self.targets)

        self.assertEqual(report.checked_references, 7)
        self.assertEqual(report.invalid_references, 3)
        self.assertEqual(report.affected_records, 2)
        self.assertEqual(
            report.counts_by_path(),
            {
                "dogmaAttributes[].attributeID": 2,
                "dogmaEffects[].effectID": 1,
            },
        )
        self.assertEqual(
            source.records[100]["dogmaAttributes"],
            [
                {"attributeID": 1, "value": 5.0},
                {"attributeID": 2, "value": 3.0},
            ],
        )
        self.assertEqual(
            source.records[100]["dogmaEffects"],
            [{"effectID": 10, "isDefault": 0}],
        )
        self.assertEqual(source.records[200]["dogmaAttributes"], [])
        self.assertEqual(len(source.change_set.changes), 2)
        self.assertEqual(
            [(change.key, change.path) for change in source.change_set.changes],
            [
                (100, ()),
                (200, ()),
            ],
        )

    def test_clean_scan_does_not_add_changes(self) -> None:
        source = document(
            "typedogma",
            {
                100: {
                    "dogmaAttributes": [{"attributeID": "1", "value": 5.0}],
                    "dogmaEffects": [{"effectID": 10, "isDefault": 0}],
                }
            },
        )

        report = remove_invalid_linked_references(source, self.targets)

        self.assertEqual(report.checked_references, 2)
        self.assertEqual(report.invalid_references, 0)
        self.assertFalse(source.dirty)

    def test_apply_rejects_a_stale_scan_before_mutating(self) -> None:
        source = document(
            "typedogma",
            {
                100: {
                    "dogmaAttributes": [{"attributeID": 99, "value": 5.0}],
                    "dogmaEffects": [],
                }
            },
        )
        report = inspect_invalid_linked_references(source, self.targets)
        source.records[100]["dogmaAttributes"].clear()

        with self.assertRaisesRegex(ReferenceCleanupError, "scan again"):
            apply_linked_reference_cleanup(source, report)
        self.assertFalse(source.dirty)

    def test_apply_rejects_a_changed_reference_at_the_same_index(self) -> None:
        source = document(
            "typedogma",
            {
                100: {
                    "dogmaAttributes": [
                        {"attributeID": 99, "value": 5.0}
                    ],
                    "dogmaEffects": [],
                }
            },
        )
        report = inspect_invalid_linked_references(source, self.targets)
        source.records[100]["dogmaAttributes"][0]["attributeID"] = 1

        with self.assertRaisesRegex(ReferenceCleanupError, "scan again"):
            apply_linked_reference_cleanup(source, report)
        self.assertFalse(source.dirty)

    def test_only_explicitly_profiled_tables_offer_cleanup(self) -> None:
        self.assertTrue(supports_linked_reference_cleanup("typeDogma"))
        self.assertFalse(supports_linked_reference_cleanup("types"))

    def test_missing_target_fails_without_modifying_the_source(self) -> None:
        source = document(
            "typedogma",
            {100: {"dogmaAttributes": [], "dogmaEffects": []}},
        )

        with self.assertRaisesRegex(ReferenceCleanupError, "dogmaeffects"):
            inspect_invalid_linked_references(
                source,
                Documents(
                    {
                        "dogmaattributes": document("dogmaattributes", {}),
                    }
                ),
            )
        self.assertFalse(source.dirty)


if __name__ == "__main__":
    unittest.main()
