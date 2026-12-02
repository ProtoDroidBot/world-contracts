from __future__ import annotations

import pickle
import unittest
from types import SimpleNamespace

from serenity_importer.audit import SerenityAuditor
from serenity_importer.data import localization_texts
from serenity_importer.server import _build_type_record


def _pickled(language: bytes, messages: dict[int, tuple]) -> bytes:
    return pickle.dumps((language, messages), protocol=2)


class _FakeIndex:
    """A client index holding one localization pickle per language."""

    def __init__(self, payload: bytes, **by_language: bytes) -> None:
        self.payloads = {"en-us": payload, **by_language}
        self.records = [
            SimpleNamespace(
                logical_path=(
                    f"res:/localizationfsd/localization_fsd_{language}.pickle"
                ),
                language=language,
            )
            for language in self.payloads
        ]

    def read(self, record: object) -> bytes:
        return self.payloads[record.language]


class SerenityLocalizedNameTests(unittest.TestCase):
    def test_client_localization_supplies_server_type_names(self) -> None:
        payload = pickle.dumps(
            (
                b"en-us",
                {
                    595745: (b"Mohs", None, None),
                    63597: (b"Frigate", None, None),
                },
            ),
            protocol=2,
        )
        messages = localization_texts(_FakeIndex(payload))
        row = _build_type_record(
            62915,
            {
                "groupID": 25,
                "typeNameID": 595745,
                "published": True,
            },
            {"categoryID": 6, "groupNameID": 63597},
            messages,
        )
        self.assertEqual(row["name"], "Mohs")
        self.assertEqual(row["groupName"], "Frigate")


class SerenityDisplayLanguageTests(unittest.TestCase):
    """Reading a second language, for the window and for nothing else."""

    def setUp(self) -> None:
        self.index = _FakeIndex(
            _pickled(b"en-us", {595745: (b"Mohs", None, None)}),
            zh=_pickled(b"zh", {595745: ("莫氏", None, None)}),
        )

    def test_the_default_is_still_english(self) -> None:
        self.assertEqual(localization_texts(self.index)[595745], "Mohs")

    def test_a_named_language_reads_its_own_pickle(self) -> None:
        self.assertEqual(
            localization_texts(self.index, "zh")[595745], "莫氏"
        )

    def test_a_language_the_client_does_not_ship_is_empty(self) -> None:
        """Empty, not an error: the window falls back to English."""

        self.assertEqual(localization_texts(self.index, "ru"), {})

    def test_the_audit_carries_a_name_group_and_blurb_per_language(
        self,
    ) -> None:
        auditor = SimpleNamespace(
            display_messages={"zh": {10: "莫氏", 20: "护卫舰", 30: "一段说明"}}
        )
        values = SerenityAuditor._localized_set(
            auditor,
            {"typeNameID": 10, "descriptionID": 30},
            {"groupNameID": 20},
        )
        self.assertEqual(
            values,
            {
                "zh": {
                    "name": "莫氏",
                    "groupName": "护卫舰",
                    "description": "一段说明",
                }
            },
        )

    def test_a_language_that_resolves_nothing_is_left_out(self) -> None:
        """Absent, rather than three empty strings the window would show."""

        auditor = SimpleNamespace(display_messages={"zh": {99: "元素"}})
        self.assertEqual(
            SerenityAuditor._localized_set(
                auditor, {"typeNameID": 10}, {"groupNameID": 20}
            ),
            {},
        )


if __name__ == "__main__":
    unittest.main()
