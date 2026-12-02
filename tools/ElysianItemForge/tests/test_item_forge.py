from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image

from elysian_item_forge.allocation import CLIENT_DUST_TYPE_MIN, TYPE_RANGE
from elysian_item_forge.icons import forge_icon, validate_icon
from elysian_item_forge.localization import (
    localization_pickle_globals,
    patch_language_payload,
    read_language_payload,
)
from elysian_item_forge.models import CustomItem, ItemPack
from elysian_item_forge.project import load_item_pack, save_item_pack


class IconTests(unittest.TestCase):
    def test_icon_pipeline_outputs_rgba_64(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "source.webp"
            Image.new("RGB", (120, 80), "#4455aa").save(source, "WEBP")
            payload = forge_icon(
                source,
                tint="#ff8844",
                tint_strength=0.25,
                frame_color="#ffffff",
                badge_color="#65dfb3",
            )
            validate_icon(payload)


class LocalizationTests(unittest.TestCase):
    def test_english_fallback_and_translation(self) -> None:
        pack = ItemPack.create("test")
        item = CustomItem.create(447, "Warp Scrambler I")
        item.name = "Custom Scrambler"
        item.description = "English description"
        item.name_message_id = 2_000_000
        item.description_message_id = 2_000_001
        item.translations["de"] = {"name": "Eigener Störsender"}
        pack.items.append(item)
        payload = (
            b"(S'de'\n"
            b"p0\n"
            b"(dp1\n"
            b"I1\n"
            b"(S'base'\n"
            b"p2\n"
            b"NNtp3\n"
            b"st"
            b"."
        )
        patched = patch_language_payload(payload, pack)
        language, messages = read_language_payload(patched)
        self.assertEqual(language, "de")
        self.assertEqual(messages[2_000_000][0], "Eigener Störsender")
        self.assertEqual(messages[2_000_001][0], "English description")
        self.assertEqual(localization_pickle_globals(patched), ())
        self.assertNotIn(b"_codecs", patched)
        self.assertTrue(patched.startswith(payload[:-2]))


class ItemProjectTests(unittest.TestCase):
    def test_portable_project_round_trip(self) -> None:
        pack = ItemPack.create("test")
        pack.items.append(CustomItem.create(447, "Warp Scrambler I"))
        with tempfile.TemporaryDirectory() as temporary:
            path = save_item_pack(pack, Path(temporary) / "test.elysianitempack")
            loaded = load_item_pack(path)
        self.assertEqual(loaded.items[0].source_type_id, 447)

    def test_custom_type_range_stays_below_dust_icon_boundary(self) -> None:
        self.assertLess(TYPE_RANGE.start, CLIENT_DUST_TYPE_MIN)
        self.assertEqual(TYPE_RANGE.stop, CLIENT_DUST_TYPE_MIN)


if __name__ == "__main__":
    unittest.main()
