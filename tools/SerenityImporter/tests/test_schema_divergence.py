"""Tables both builds have and encode differently.

The transplanter copies a record's bytes from one payload into the other and
refuses when the leading 16 bytes -- the schema fingerprint -- differ. While
the import was hulls only nothing in scope named such a table, so the refusal
only ever surfaced as a crash halfway through the compile's table walk.

Category 18 onwards it does: every drone, MTU, structure and fighter names
`spacecomponentsbytype`, and builds 3416949 and 3396210 encode it differently
(one field each way, `massBasedToll` against `starterShipcaster`, neither used
by any row in scope). Finding it while planning turns a crash into a fact the
plan reports, kept apart from "the target does not have this table at all"
because the two are different losses.
"""
from __future__ import annotations

import unittest

from serenity_importer.data import schema_divergent_tables

SHARED = b"\x01" * 16
DIVERGED = b"\x02" * 16


class SchemaDivergenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source = {
            "types": SHARED,
            "typedogma": SHARED,
            "spacecomponentsbytype": SHARED,
        }
        self.target = dict(self.source)

    def _divergent(self, names=None):
        return schema_divergent_tables(
            names if names is not None else sorted(self.source),
            self.source.get,
            self.target.get,
        )

    def test_identical_schemas_are_all_carried(self) -> None:
        self.assertEqual(self._divergent(), [])

    def test_a_differing_fingerprint_is_named(self) -> None:
        self.target["spacecomponentsbytype"] = DIVERGED
        self.assertEqual(self._divergent(), ["spacecomponentsbytype"])

    def test_a_table_neither_build_resolves_is_not_divergence(self) -> None:
        # Absent is the other gate's business. Reporting it here would put one
        # table under two reasons and make neither list mean anything.
        self.assertEqual(self._divergent(["nosuchtable"]), [])

    def test_a_table_only_the_source_has_is_not_divergence(self) -> None:
        self.source["serenityonly"] = SHARED
        self.assertEqual(self._divergent(sorted(self.source)), [])

    def test_the_result_is_sorted_and_unique(self) -> None:
        self.target["types"] = DIVERGED
        self.target["typedogma"] = DIVERGED
        self.assertEqual(
            self._divergent(["types", "typedogma", "types"]),
            ["typedogma", "types"],
        )


if __name__ == "__main__":
    unittest.main()
