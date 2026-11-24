import hashlib
import importlib.util
import marshal
import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import patch_3712181_dapp_config as patcher


class DappConfigTests(unittest.TestCase):
    def test_patched_module_reads_config_after_service_start(self):
        source = """
class SmartAssemblySvc:
    def get_base_dapp_url(self):
        return self._base_dapp_url

    def withdraw_items(self, *_args):
        pass

    withdraw_items.__wrapped__ = withdraw_items
"""
        header = importlib.util.MAGIC_NUMBER + bytes(12)
        original = header + marshal.dumps(compile(source, "retail/smart_assembly_svc.py", "exec"))

        with patch.object(patcher, "SOURCE_SHA256", hashlib.sha256(original).hexdigest()):
            patched = patcher.prepare_member(original)
            self.assertEqual(patcher.inspect_member(original), ("source", original))
            self.assertEqual(patcher.inspect_member(patched), ("patched", original))
            with self.assertRaises(ValueError):
                patcher.inspect_member(patched + b"tampered")

        namespace = {
            "_to_withdraw_item": None,
            "send_request": None,
            "ssu_requests": SimpleNamespace(PrepareWithdrawItemsRequest=object),
        }
        exec(marshal.loads(patched[16:]), namespace)
        service = namespace["SmartAssemblySvc"]()
        service._base_dapp_url = "https://dev.dapps.evefrontier.com"
        config = {}
        service.macho_net = SimpleNamespace(GetGlobalConfig=config.copy)

        self.assertEqual(service.get_base_dapp_url(), service._base_dapp_url)
        config["smart_assembly_base_dapp_url"] = "https://localhost"
        self.assertEqual(service.get_base_dapp_url(), "https://localhost")
        config.clear()
        self.assertEqual(service.get_base_dapp_url(), service._base_dapp_url)


if __name__ == "__main__":
    unittest.main()
