from __future__ import annotations

import unittest

from serenity_importer.server import _build_effect_definition


class EffectDefinitionTests(unittest.TestCase):
    def test_native_export_activation_fields_reach_the_server(self) -> None:
        # This is the field shape in build 3416949's dogmaeffects.jsonl.
        # EveJS resolves a named request by `name`, and its default fallback
        # accepts only active effect categories. Losing both fields makes the
        # Sacribis Bastion impossible to activate.
        source = {
            "effectID": 11692,
            "effectName": "moduleBonusSacribisBastion",
            "effectCategory": 1,
            "durationAttributeID": 73,
            "guid": "effects.SiegeMode",
            "modifierInfo": [],
        }

        compiled = _build_effect_definition(11692, source)

        self.assertEqual(compiled["name"], "moduleBonusSacribisBastion")
        self.assertEqual(compiled["effectCategoryID"], 1)
        self.assertEqual(compiled["durationAttributeID"], 73)
        self.assertEqual(compiled["guid"], "effects.SiegeMode")

    def test_server_shaped_aliases_remain_supported(self) -> None:
        compiled = _build_effect_definition(
            90001,
            {
                "name": "syntheticActivation",
                "effectCategoryID": 2,
                "modifierInfo": [],
            },
        )

        self.assertEqual(compiled["name"], "syntheticActivation")
        self.assertEqual(compiled["effectCategoryID"], 2)


if __name__ == "__main__":
    unittest.main()
