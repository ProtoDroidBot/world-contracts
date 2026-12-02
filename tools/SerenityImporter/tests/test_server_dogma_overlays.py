from __future__ import annotations

import unittest

from serenity_importer.server import (
    install_server_dogma_attribute_overlays,
    install_server_dogma_overlays,
)


class ServerDogmaOverlayTests(unittest.TestCase):
    def test_existing_module_gains_the_declared_fitting_restriction(self) -> None:
        document = {
            "typesByTypeID": {
                "4383": {
                    "typeID": 4383,
                    "typeName": "Large Micro Jump Drive",
                    "attributeCount": 3,
                    "effectCount": 0,
                    "attributes": {"633": 27, "1298": 898, "1299": 900},
                    "effects": [],
                }
            }
        }
        source_types = {4383: {"name": "Large Micro Jump Drive"}}
        source_dogma = {
            4383: {
                "dogmaAttributes": [
                    {"attributeID": 633, "value": 27.0},
                    {"attributeID": 1298, "value": 898.0},
                    {"attributeID": 1299, "value": 900.0},
                    {"attributeID": 1301, "value": 4622.0},
                ],
                "dogmaEffects": [],
            }
        }

        installed = install_server_dogma_overlays(
            document,
            source_types,
            source_dogma,
            {},
            [4383],
        )

        self.assertEqual(installed, [4383])
        self.assertEqual(
            document["typesByTypeID"]["4383"]["attributes"]["1301"],
            4622,
        )
        self.assertEqual(
            document["typesByTypeID"]["4383"]["attributeCount"],
            4,
        )

    def test_restriction_only_repair_preserves_the_rest_of_the_server_row(self) -> None:
        original = {
            "typeID": 4383,
            "typeName": "Large Micro Jump Drive",
            "attributeCount": 3,
            "effectCount": 1,
            "attributes": {"633": 27, "1298": 898, "1299": 900},
            "effects": [4921],
        }
        document = {"typesByTypeID": {"4383": dict(original)}}

        installed = install_server_dogma_attribute_overlays(
            document, {4383: {1301: 4622}}
        )

        self.assertEqual(installed, [4383])
        self.assertEqual(
            document["typesByTypeID"]["4383"],
            {
                **original,
                "attributeCount": 4,
                "attributes": {
                    **original["attributes"],
                    "1301": 4622,
                },
            },
        )

    def test_a_repair_refuses_to_evict_an_attribute_the_target_owns(self) -> None:
        # The plan allocates a free slot; if one ever arrives occupied, the
        # restriction it would overwrite is one the target's own hulls rely on.
        document = {
            "typesByTypeID": {
                "4383": {
                    "typeID": 4383,
                    "attributeCount": 1,
                    "attributes": {"1298": 898},
                    "effects": [],
                }
            }
        }

        with self.assertRaises(ValueError):
            install_server_dogma_attribute_overlays(
                document, {4383: {1298: 4622}}
            )


if __name__ == "__main__":
    unittest.main()
