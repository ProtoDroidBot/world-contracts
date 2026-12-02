"""What it means for a Serenity type to name a graphic the target already has.

The ships-era check refused any graphic ID the target already carried, because
a Serenity hull always brings a new model and a taken ID could only mean the
two builds disagreed. That stops being true past category 6: a variant reuses
its stock model, so it names a graphic the target has *and* means the same
thing by it. Four of the 74 seed roots on build 3416949 are exactly that -- the
drone Hammerhead II (SF) on graphic 1095, and three Enhanced MTUs sharing
20387 -- and all four rows compare identical against the target's.

Reuse is the easy case. `data.py` already skips the `graphicids` row when the
target has the ID, so nothing is inserted and no art is staged. What the check
has to guard is a genuine *collision*: the same ID meaning different things in
the two builds, where importing would overwrite a record the target owns. So
the rows get compared, not merely counted.
"""
from __future__ import annotations

import unittest

from serenity_importer.audit import shared_record_blocker


class SharedRecordTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source = {
            "_key": 20387,
            "graphicFile": "res:/dx9/model/deployable/mtu.red",
            "sofHullName": "mtu_t1",
            "description": "Mobile Tractor Unit",
        }

    def test_an_id_the_target_lacks_is_not_a_blocker(self) -> None:
        self.assertIsNone(
            shared_record_blocker("graphic ID", 20387, self.source, None)
        )

    def test_an_identical_row_is_reuse_and_imports(self) -> None:
        self.assertIsNone(
            shared_record_blocker(
                "graphic ID", 20387, self.source, dict(self.source)
            )
        )

    def test_the_export_key_is_not_a_difference(self) -> None:
        # `_key` is the export's own row key, not content, and both builds
        # carry it. Comparing it would make every shared row a collision.
        target = dict(self.source)
        target["_key"] = "20387"
        self.assertIsNone(
            shared_record_blocker("graphic ID", 20387, self.source, target)
        )

    def test_a_differing_row_is_a_collision_and_refuses(self) -> None:
        target = dict(self.source, sofHullName="something_else")
        blocker = shared_record_blocker(
            "graphic ID", 20387, self.source, target
        )
        self.assertIsNotNone(blocker)
        self.assertIn("20387", blocker)
        # The refusal names its cause, like every other gate in the suite.
        self.assertIn("sofHullName", blocker)

    def test_a_field_only_one_build_has_is_a_difference(self) -> None:
        target = {key: value for key, value in self.source.items()
                  if key != "description"}
        blocker = shared_record_blocker(
            "graphic ID", 20387, self.source, target
        )
        self.assertIsNotNone(blocker)
        self.assertIn("description", blocker)

    def test_every_differing_field_is_named(self) -> None:
        target = dict(
            self.source, sofHullName="other", graphicFile="res:/other.red"
        )
        blocker = shared_record_blocker(
            "graphic ID", 20387, self.source, target
        )
        self.assertIn("graphicFile", blocker)
        self.assertIn("sofHullName", blocker)

    def test_the_label_is_the_caller_s(self) -> None:
        # The same comparison guards `graphicmaterialsets`, which fails the
        # same way for the same reason.
        target = dict(self.source, sofHullName="other")
        blocker = shared_record_blocker(
            "material-set ID", 11, self.source, target
        )
        self.assertTrue(blocker.startswith("material-set ID 11"))


if __name__ == "__main__":
    unittest.main()
