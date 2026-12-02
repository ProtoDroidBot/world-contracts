from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from elysian_fsd.evejs import configured_client_root


class FrontierDefaultClientTests(TestCase):
    def test_shared_cache_defaults_to_latest_build_stillness(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            repo = root / "EveJS-Frontier"
            repo.mkdir()
            for build in (3502403, 3490000):
                shared = root / "clients" / str(build) / "EVE Frontier"
                (shared / "ResFiles").mkdir(parents=True)
                for name in ("utopia", "stillness"):
                    channel = shared / name
                    channel.mkdir()
                    (channel / "start.ini").write_text("[main]\nappname=FRONTIER\n")
                    (channel / "resfileindex.txt").write_text("")
            with patch.dict("os.environ", {}, clear=True):
                self.assertEqual(configured_client_root(repo),
                                 root / "clients/3502403/EVE Frontier/stillness")

    def test_explicit_missing_client_is_not_silently_replaced(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            selected = root / "missing-client"
            with patch.dict("os.environ", {"EVEJS_CLIENT_PATH": str(selected)}, clear=True):
                self.assertEqual(configured_client_root(root), selected)
