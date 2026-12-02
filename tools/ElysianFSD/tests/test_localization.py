import hashlib
import pickle
import tempfile
import unittest
from pathlib import Path

from elysian_fsd.localization import NameIdResolver


def _add_resource(root, logical_path, payload):
    digest = hashlib.md5(payload).hexdigest()
    hashed_path = f"{digest[:2]}/{digest}"
    path = root / "ResFiles" / hashed_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return f"{logical_path},{hashed_path},{digest},{len(payload)},{len(payload)}"


class NameIdResolverTests(unittest.TestCase):
    def test_prefers_english_us_catalog(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            french = pickle.dumps(("fr", {20: ("Vingt", None, {})}))
            english = pickle.dumps(
                (
                    "en_us",
                    {
                        20: ("Twenty", None, {}),
                        100: "One hundred",
                    },
                )
            )
            rows = [
                _add_resource(
                    root,
                    "res:/localizationfsd/localization_fsd_fr.pickle",
                    french,
                ),
                _add_resource(
                    root,
                    "res:/localizationfsd/localization_fsd_en_us.pickle",
                    english,
                ),
            ]
            (root / "resfileindex.txt").write_text(
                "\n".join(rows) + "\n", "utf-8"
            )

            resolver = NameIdResolver.from_client(root)

            self.assertEqual(resolver.language, "en-us")
            self.assertEqual(resolver.resolve(20), "Twenty")
            self.assertEqual(resolver.resolve("100"), "One hundred")
            self.assertIsNone(resolver.resolve(999))
            self.assertIsNone(resolver.resolve(20.5))


if __name__ == "__main__":
    unittest.main()
