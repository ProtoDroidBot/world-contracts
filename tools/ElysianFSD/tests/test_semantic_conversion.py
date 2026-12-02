from __future__ import annotations

import unittest
from unittest import mock

from elysian_fsd.semantic_conversion import (
    SemanticConversionError,
    plan_integer_record_conversions,
)


class SemanticConversionTests(unittest.TestCase):
    def test_projects_source_values_onto_destination_shape(self) -> None:
        root = {
            1: {
                "name": "destination template",
                "mass": 10.0,
                "destinationOnly": True,
                "nested": {"enabled": False},
            }
        }
        source = {
            1: {
                "name": "source template",
                "mass": 4,
                "legacyOnly": 7,
                "nested": {"enabled": True},
            },
            2: {
                "name": "imported record",
                "mass": 23,
                "legacyOnly": 8,
                "nested": {"enabled": True},
            },
        }

        (plan,) = plan_integer_record_conversions(root, source, [2])

        self.assertEqual(plan.template_key, 1)
        self.assertIs(plan.template, root[1])
        self.assertEqual(
            plan.projected,
            {
                "name": "imported record",
                "mass": 23,
                "destinationOnly": True,
                "nested": {"enabled": True},
            },
        )
        self.assertEqual(plan.ignored_paths, ("$.legacyOnly",))
        self.assertEqual(
            {path for path, _value in plan.updates},
            {("name",), ("mass",), ("nested", "enabled")},
        )

    def test_destination_defaults_survive_incompatible_source_values(self) -> None:
        root = {1: {"mode": "native", "members": [10, 20]}}
        source = {
            1: {"mode": "old", "members": [1]},
            2: {"mode": {"legacy": True}, "members": [9, 8, 7]},
        }

        (plan,) = plan_integer_record_conversions(root, source, [2])

        self.assertEqual(plan.projected, root[1])
        self.assertEqual(plan.updates, ())
        self.assertEqual(plan.ignored_paths, ("$.members", "$.mode"))

    def test_requires_a_real_cross_version_template_pair(self) -> None:
        with self.assertRaisesRegex(SemanticConversionError, "no shared keys"):
            plan_integer_record_conversions(
                {1: {"name": "destination"}},
                {2: {"name": "source"}},
                [2],
            )

    def test_string_keyed_records_use_shared_named_templates(self) -> None:
        root = {
            "effects.Shared": {"duration": 2.0, "targetOnly": True},
        }
        source = {
            "effects.Shared": {"duration": 1.0},
            "effects.Legacy": {"duration": 7.5},
        }

        (plan,) = plan_integer_record_conversions(
            root, source, ["effects.Legacy"]
        )

        self.assertEqual(plan.key, "effects.Legacy")
        self.assertEqual(plan.template_key, "effects.Shared")
        self.assertEqual(
            plan.projected,
            {"duration": 7.5, "targetOnly": True},
        )

    def test_compares_each_shared_shape_only_once(self) -> None:
        root = {
            key: {"members": [0], "enabled": False}
            for key in range(1, 101)
        }
        source = {
            key: {"members": [key], "enabled": True}
            for key in range(1, 101)
        }
        source[1000] = {"members": [10, 20], "enabled": True}

        from elysian_fsd import semantic_conversion

        with mock.patch.object(
            semantic_conversion,
            "_shape_distance",
            wraps=semantic_conversion._shape_distance,
        ) as distance:
            (plan,) = plan_integer_record_conversions(root, source, [1000])

        self.assertEqual(plan.template_key, 1)
        # One top-level comparison plus its three recursive child calls. The
        # old all-row scan made the same four calls for every shared row.
        self.assertEqual(distance.call_count, 4)


if __name__ == "__main__":
    unittest.main()
