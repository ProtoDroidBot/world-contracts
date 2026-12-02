"""Character selection can read a donor station after either native loader finishes."""

import contextlib
import hashlib
import importlib.util
import marshal
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import frontier_windows_client as windows
import patch_3712181_station_cache as patch


NATIVE_FIXTURE = """
from types import SimpleNamespace

NPCStationProps = [
    'stationID', 'stationName', 'x', 'y', 'z',
    'stationTypeID', 'solarSystemID', 'orbitID', 'ownerID',
]

class Recordset:
    def __init__(self, rows):
        self.data = dict(rows)

    def GetIfExists(self, key):
        values = self.data.get(key)
        if values is None:
            return None
        return SimpleNamespace(**dict(zip(NPCStationProps, values)))

class EveConfig:
    def LoadNPCStations(self):
        self.stations = Recordset({64000004: (64000004, 'Native', 0, 0, 0, 56, 30000001, 42000004, 1000)})
        return 'native result'

    def _LoadOldStationsInfo(self):
        self.oldStations = Recordset({
            64000001: (64000001, 'Donor', 1, 2, 3, 56, 30000001, 42000001, 1000),
            64000004: (64000004, 'Duplicate', 1, 2, 3, 56, 30000001, 42000001, 1000),
            64000005: (64000005, 'Malformed', 1, 2, 3, 56, 30000001),
            64000006: (64000006, 'Later', 1, 2, 3, 56, 30000001, 42000006, 1000),
        })
        return 'server result'
"""


class StationCacheTest(unittest.TestCase):
    def test_station_picker_gets_donor_location_in_either_loader_order(self):
        code = compile(NATIVE_FIXTURE, "eve/common/script/sys/eveCfg.py", "exec")
        original = importlib.util.MAGIC_NUMBER + bytes(12) + marshal.dumps(code)
        with mock.patch.object(patch, "SOURCE_MEMBER_SHA256", hashlib.sha256(original).hexdigest()):
            prepared = patch.prepare_member(original)
            self.assertEqual(patch.inspect_member(prepared), ("patched", original))
        namespace = {}
        exec(marshal.loads(prepared[16:]), namespace)
        for first, second in [("LoadNPCStations", "_LoadOldStationsInfo"),
                              ("_LoadOldStationsInfo", "LoadNPCStations")]:
            with self.subTest(first=first):
                config = namespace["EveConfig"]()
                results = {name: getattr(config, name)() for name in [first, second]}
                self.assertEqual(results["LoadNPCStations"], "native result")
                self.assertEqual(results["_LoadOldStationsInfo"], "server result")
                station = config.stations.GetIfExists(64000001)
                self.assertEqual((station.orbitID, station.solarSystemID), (42000001, 30000001))
                self.assertEqual(config.stations.GetIfExists(64000004).stationName, "Native")
                self.assertIsNone(config.stations.GetIfExists(64000005))
                self.assertEqual(config.stations.GetIfExists(64000006).stationName, "Later")


class StageUpgradeTest(unittest.TestCase):
    def test_existing_stage_upgrade_verifies_or_restores_all_three_files(self):
        workspace = Path(__file__).resolve().parents[3]
        for build, station_patched, dapp_patched, presets_state, chemistry_patched, storage_patched, fail_verification in [
            (3767371, False, False, "source", False, False, False),
            (3767371, False, False, "source", False, False, True),
            (3712181, False, False, "source", False, False, False), (3712181, True, False, "source", True, False, False),
            (3712181, True, True, "source", True, True, False), (3712181, True, True, "source", True, True, True),
            (3712181, True, True, "outdated", True, True, False), (3712181, True, True, "outdated", True, True, True),
            (3712181, True, True, "patched", False, True, False), (3712181, True, True, "patched", False, True, True),
            (3712181, True, True, "patched", True, False, False), (3712181, True, True, "patched", True, False, True),
        ]:
            with (self.subTest(build=build, station_patched=station_patched, dapp_patched=dapp_patched,
                               presets_state=presets_state, chemistry_patched=chemistry_patched,
                               storage_patched=storage_patched,
                               fail_verification=fail_verification),
                  contextlib.ExitStack() as mocks):
                scratch = Path(mocks.enter_context(tempfile.TemporaryDirectory(dir=workspace)))
                source = scratch / "retail"
                source.mkdir()
                stage = scratch / str(build)
                stage.mkdir()
                marker = {
                    "format": windows.STAGE_FORMAT, "platform": "windows", "build": build,
                    "patchState": "complete", "stagePath": str(stage), "stagingBase": str(scratch),
                    "sourceRoot": str(source), "nativeBlue": "blue.pyd", "manifestTrailerSha256": "trailer",
                }
                paths = windows.stage_paths(stage, marker)
                paths["code"].write_bytes(b"original code")
                paths["manifest"].write_bytes(b"original manifest")
                marker["currentHashes"] = {
                    paths[key].name: windows.sha256_file(paths[key]) for key in ["code", "manifest"]
                }
                windows.write_json_atomic(paths["marker"], marker)
                touched = [paths[key] for key in ["code", "manifest", "marker"]]
                if station_patched:
                    backup, hashes = windows.backup_transaction_files(stage, touched)
                    marker["stationCacheUpgrade"] = {"clientPatchBackup": str(backup), "prePatchHashes": hashes}
                    if dapp_patched:
                        marker["dappConfigUpgrade"] = marker["stationCacheUpgrade"]
                    if presets_state != "source":
                        marker["creationPresetsUpgrade"] = marker["stationCacheUpgrade"]
                    if chemistry_patched:
                        marker["chemistryLanesUpgrade"] = marker["stationCacheUpgrade"]
                    if storage_patched:
                        marker["storageTransferUpgrade"] = marker["stationCacheUpgrade"]
                    windows.write_json_atomic(paths["marker"], marker)
                old_marker = paths["marker"].read_bytes()
                initial_states = {
                    "stationCache": "patched" if station_patched else "source",
                    "dappConfig": "patched" if dapp_patched else "source",
                    "creationPresets": presets_state,
                    "chemistryLanes": "patched" if chemistry_patched else "source",
                    "chemistryStorage": "source",
                    "storageTransfer": "patched" if storage_patched else "source",
                    "storageSingletons": "source",
                    "assemblyFitting": "source",
                    "optionalProduction": "source",
                    "assemblyRelocation": "source",
                    "localShipyard": "source",
                    "legacyChemistry": "source",
                    "smartNetworkLinks": "source",
                    "mapChannels": "source",
                }
                if build == 3767371:
                    initial_states["schemaStatus"] = "source"
                expected_writers = {
                    key: script for key, script in [
                        ("stationCache", windows.STATION_CACHE_PATCHER),
                        ("dappConfig", windows.DAPP_CONFIG_PATCHER),
                        ("creationPresets", windows.CREATION_PRESETS_PATCHER),
                        ("chemistryLanes", windows.CHEMISTRY_LANES_PATCHER),
                        ("chemistryStorage", windows.CHEMISTRY_STORAGE_PATCHER),
                        ("storageTransfer", windows.STORAGE_TRANSFER_PATCHER),
                        ("storageSingletons", windows.STORAGE_SINGLETONS_PATCHER),
                        ("assemblyFitting", windows.ASSEMBLY_FITTING_PATCHER),
                        ("optionalProduction", windows.OPTIONAL_PRODUCTION_PATCHER),
                        ("assemblyRelocation", windows.ASSEMBLY_RELOCATION_PATCHER),
                        ("localShipyard", windows.LOCAL_SHIPYARD_PATCHER),
                        ("legacyChemistry", windows.LEGACY_CHEMISTRY_PATCHER),
                        ("smartNetworkLinks", windows.SMART_NETWORK_LINKS_PATCHER),
                        ("mapChannels", windows.MAP_CHANNELS_PATCHER),
                        ("schemaStatus", windows.SCHEMA_STATUS_PATCHER),
                    ] if initial_states.get(key) in {"source", "outdated"}
                }
                writes = []

                def check_stage(root, *, allow_stillness_upgrade_sources=False, **check_options):
                    if allow_stillness_upgrade_sources:
                        return {
                            "codeStates": initial_states,
                            "codeCcpSha256": marker["currentHashes"]["code.ccp"],
                            "manifestSha256": marker["currentHashes"]["manifest.dat"],
                        }
                    if fail_verification:
                        raise windows.FrontierWindowsError("injected post-write verification failure")
                    return {"codeStates": dict.fromkeys(initial_states, "patched"), "valid": True}

                def patch_candidate(script, archive, selected_build, *, check):
                    self.assertEqual((selected_build, check), (build, False))
                    self.assertNotEqual(archive, paths["code"])
                    self.assertEqual(archive.read_bytes(), b"patched code" if writes else b"original code")
                    writes.append(script)
                    archive.write_bytes(b"patched code")
                    return "patched"

                def refresh_manifest(manifest, root, profile):
                    manifest.write_bytes(b"updated manifest")
                    return {"trailerSha256": "trailer"}

                for name, side_effect in [("check_stage", check_stage), ("run_python_patcher", patch_candidate),
                                          ("refresh_manifest_atomic", refresh_manifest)]:
                    mocks.enter_context(mock.patch.object(windows, name, side_effect=side_effect))
                mocks.enter_context(mock.patch.object(windows, "resolve_profile", return_value=(None, {})))
                mocks.enter_context(mock.patch.object(windows, "assert_protected_stage_paths"))
                stopped = mocks.enter_context(mock.patch.object(windows, "assert_stage_stopped"))

                if fail_verification:
                    with self.assertRaisesRegex(windows.FrontierWindowsError, "rolled back"):
                        windows.patch_stage(stage)
                    self.assertEqual(paths["code"].read_bytes(), b"original code")
                    self.assertEqual(paths["manifest"].read_bytes(), b"original manifest")
                    self.assertEqual(paths["marker"].read_bytes(), old_marker)
                else:
                    self.assertTrue(windows.patch_stage(stage)["valid"])
                    self.assertEqual(paths["code"].read_bytes(), b"patched code")
                    self.assertEqual(paths["manifest"].read_bytes(), b"updated manifest")
                    updated = windows.read_json(paths["marker"])
                    receipt = updated[f"{next(iter(expected_writers))}Upgrade"]
                    self.assertEqual(len(windows.verify_backup(stage, receipt, touched)), 3)
                    for key, state in initial_states.items():
                        receipt_key = f"{key}Upgrade"
                        if state == "patched":
                            self.assertEqual(updated[receipt_key], marker[receipt_key])
                            self.assertNotEqual(updated[receipt_key], receipt)
                        else:
                            self.assertEqual(updated[receipt_key], receipt)
                            self.assertNotEqual(updated[receipt_key], marker.get(receipt_key))
                    for key in ["code", "manifest"]:
                        self.assertEqual(updated["currentHashes"][paths[key].name], windows.sha256_file(paths[key]))
                self.assertEqual(writes, list(expected_writers.values()))
                self.assertEqual(stopped.call_count, 2)


if __name__ == "__main__":
    unittest.main()
