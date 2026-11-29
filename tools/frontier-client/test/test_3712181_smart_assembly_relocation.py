"""Exercise owner menu, relocation RPCs, and the stock hologram lifecycle."""

from copy import deepcopy
import math
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_3712181_creation_presets import SingleLineEditText, Widget

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import smart_assembly_relocation_3712181_adapter as adapter  # noqa: E402


ASSEMBLY_ID = 9001
OWNER_ID = 9002
REFUGE = 87160
FIELD_STORAGE = 87566


class Remote:
    def __init__(self):
        self.calls = []
        self.failure = None
        self.preview_revision_delta = 0
        self.state = {
            "itemID": ASSEMBLY_ID, "phase": "anchored", "revision": 0,
            "position": {"x": 1_000_000, "y": 3_000_000, "z": 8_000_000},
            "rotation": [90, -20, 10],
        }

    def get_assembly_relocation_protocol(self):
        return {"version": 1, "position_frame": "world"}

    def get_assembly_relocation(self, item_id):
        self.calls.append(("read", item_id))
        return deepcopy(self.state)

    def unanchor_assembly(self, item_id, revision):
        self.calls.append(("unanchor", item_id, revision))
        self.state.update(phase="unanchored", revision=revision + 1)
        return deepcopy(self.state)

    def preview_assembly_move(self, item_id, position):
        self.calls.append(("preview", item_id, position))
        state = deepcopy(self.state)
        state["position"] = {axis: round(value) for axis, value in zip("xyz", position)}
        state["revision"] += self.preview_revision_delta
        return state

    def move_assembly(self, item_id, revision, position):
        self.calls.append(("move", item_id, revision, position))
        if self.failure:
            raise RuntimeError(self.failure)
        self.state.update(position=dict(zip("xyz", position)), revision=revision + 1)
        return deepcopy(self.state)

    def anchor_assembly(self, item_id, revision):
        self.calls.append(("anchor", item_id, revision))
        self.state.update(phase="anchored", revision=revision + 1)
        return deepcopy(self.state)


class Edit(SingleLineEditText):
    def SetValue(self, value):
        super().SetValue(value)
        self.OnChange(value)


class SceneObjects(list):
    def fremove(self, value):
        self.remove(value)


class RelocationTests(unittest.TestCase):
    def setUp(self):
        self.session = SimpleNamespace(charid=OWNER_ID, solarsystemid=30000001, shipid=8500)
        self.remote = Remote()
        self.data = SimpleNamespace(typeID=REFUGE, ownerID=OWNER_ID)
        self.scene = SimpleNamespace(objects=SceneObjects())
        self.ballpark = SimpleNamespace(GetBallPosition=lambda _item_id: (20, -10, 100))
        self.manager = SimpleNamespace(
            RemoteSvc=lambda _name: self.remote,
            GetService=lambda name: self.services[name],
            RegisterNotify=lambda window: self.notifications.add(window),
            UnregisterNotify=lambda window: self.notifications.remove(window),
        )
        self.services = {
            "michelle": SimpleNamespace(GetCrData=lambda _item_id: self.data, GetBallpark=lambda: self.ballpark),
            "sceneManager": SimpleNamespace(GetRegisteredScene=lambda _name: self.scene),
        }
        self.notifications = set()

        class MenuSvc:
            def CelestialMenu(self, item_id, *args):
                return [["Dismantle", item_id]]

        manager = self.manager

        class Window(Widget):
            _instance = None

            @classmethod
            def GetIfOpen(cls):
                if cls._instance is not None and not cls._instance.destroyed:
                    return cls._instance
                return None

            @classmethod
            def Open(cls, **attributes):
                cls._instance = cls.GetIfOpen() or cls()
                if not hasattr(cls._instance, "_item_id"):
                    cls._instance.ApplyAttributes(attributes)
                    manager.RegisterNotify(cls._instance)
                return cls._instance

            def ApplyAttributes(self, _attributes):
                return None

            def GetMainArea(self):
                return self

            def Close(self):
                manager.UnregisterNotify(self)
                return super().Close()

        self.namespace = {"MenuSvc": MenuSvc, "sm": self.manager, "session": self.session}
        self.enterContext(patch.dict(sys.modules, {
            "carbonui.control.window": SimpleNamespace(Window=Window),
            "carbonui.control.singlelineedits.singleLineEditText": SimpleNamespace(SingleLineEditText=Edit),
            "eveui": SimpleNamespace(Container=Widget, Button=Widget, EveLabelMedium=Widget,
                                     Align=SimpleNamespace(to_all=1, to_top=2, to_left=3)),
            "geo2": SimpleNamespace(Vector=lambda *args: args),
            "mathext": SimpleNamespace(quat_from_yaw_pitch_roll=lambda *args: args),
            "trinity": SimpleNamespace(Tr2TranslationAdapter=SimpleNamespace, Tr2RotationAdapter=SimpleNamespace),
            "frontier.smart_assemblies.client.bases.ghost": SimpleNamespace(
                build_ghost_model=lambda type_id: SimpleNamespace(type_id=type_id),
            ),
        }))
        adapter._evejs_install_3712181_smart_assembly_relocation(self.namespace)
        self.menu = MenuSvc()

    def open(self):
        entry = self.menu.CelestialMenu(ASSEMBLY_ID)[-1]
        self.assertEqual(entry[0], "Relocate Assembly")
        entry[1](*entry[2])
        return self.namespace["_evejs_assembly_relocation_window"].GetIfOpen()

    def test_menu_only_offers_to_owner_of_one_supported_structure_in_space(self):
        for type_id in (REFUGE, FIELD_STORAGE):
            self.data.typeID = type_id
            self.assertEqual([row[0] for row in self.menu.CelestialMenu(ASSEMBLY_ID)],
                             ["Dismantle", "Relocate Assembly"])
        adapter._evejs_install_3712181_smart_assembly_relocation(self.namespace)
        self.assertEqual(len(self.menu.CelestialMenu(ASSEMBLY_ID)), 2)
        self.assertEqual(len(self.menu.CelestialMenu([ASSEMBLY_ID])), 1)
        self.data.ownerID = 1
        self.assertEqual(self.menu.CelestialMenu(ASSEMBLY_ID), [["Dismantle", ASSEMBLY_ID]])
        self.data.ownerID = OWNER_ID
        self.data.typeID = 88092
        self.assertEqual(len(self.menu.CelestialMenu(ASSEMBLY_ID)), 1)
        self.data.typeID = REFUGE
        self.session.solarsystemid = None
        self.assertEqual(len(self.menu.CelestialMenu(ASSEMBLY_ID)), 1)
        self.assertEqual(self.remote.calls, [])

    def test_stock_menu_remains_available_after_an_optional_target_lookup_fails(self):
        self.services["michelle"].GetCrData = lambda _item_id: 1 / 0
        with self.assertLogs(adapter._relocation_log, "ERROR"):
            self.assertEqual(self.menu.CelestialMenu(ASSEMBLY_ID), [["Dismantle", ASSEMBLY_ID]])

    def test_unanchor_render_move_and_anchor_through_the_menu_window(self):
        window = self.open()
        self.assertTrue(window._unanchor.enabled)
        self.assertFalse(window._move.enabled)
        window._unanchor.func()
        self.assertEqual(self.remote.calls[-1], ("unanchor", ASSEMBLY_ID, 0))
        window._offsets[0].SetValue("100.2")
        window._offsets[1].SetValue("-50")
        window._preview.func()
        self.assertTrue(window._move.enabled)
        self.assertEqual(self.remote.calls[-1], ("preview", ASSEMBLY_ID, (1_000_100.2, 2_999_950, 8_000_000)))
        self.assertEqual(len(self.scene.objects), 1)
        ghost = self.scene.objects[0]
        self.assertFalse(ghost.isPickable)
        self.assertEqual(ghost.translationCurve.value, (120, -60, 100))
        self.assertEqual(ghost.modelRotationCurve.value, tuple(map(math.radians, [90, -20, 10])))
        window._offsets[1].SetValue("-60")
        self.assertEqual(self.scene.objects, [])
        self.assertFalse(window._move.enabled)
        window._preview.func()
        window._move.func()
        self.assertEqual(self.remote.calls[-1], ("move", ASSEMBLY_ID, 1, (1_000_100, 2_999_940, 8_000_000)))
        self.assertEqual(self.scene.objects, [])
        window._anchor.func()
        self.assertEqual(self.remote.calls[-1], ("anchor", ASSEMBLY_ID, 2))
        self.assertEqual(window._phase.text, "Anchored")

    def test_invalid_preview_and_stale_revision_never_send_a_move(self):
        window = self.open()
        window._unanchor.func()
        window._offsets[0].SetValue("nan")
        window._preview.func()
        self.assertIn("finite", window._status.text)
        self.assertEqual(self.remote.calls[-1][0], "unanchor")
        window._offsets[0].SetValue("80")
        self.remote.preview_revision_delta = 1
        window._preview.func()
        self.assertIn("Refresh", window._status.text)
        self.assertFalse(window._move.enabled)
        self.assertEqual(self.scene.objects, [])

    def test_rpc_denial_is_visible_and_scene_change_cleans_up_preview(self):
        window = self.open()
        window._unanchor.func()
        window._offsets[0].SetValue("100")
        window._preview.func()
        self.remote.failure = "The destination is occupied."
        window._move.func()
        self.assertEqual(window._status.text, self.remote.failure)
        self.assertEqual(window._phase.text, "Unanchored")
        self.assertFalse(window._move.enabled)
        self.assertEqual(self.scene.objects, [])
        window._preview.func()
        self.assertEqual(len(self.scene.objects), 1)
        window.OnSessionChanged(False, None, {"solarsystemid": (1, 2)})
        self.assertTrue(window.destroyed)
        self.assertEqual(self.scene.objects, [])
        self.assertEqual(self.notifications, set())

    def test_validation_is_usable_when_rendering_fails(self):
        window = self.open()
        window._unanchor.func()
        window._offsets[0].SetValue("100")
        with patch.object(adapter, "_prepare_relocation_ghost", side_effect=RuntimeError("no model")):
            with self.assertLogs(adapter._relocation_log, "ERROR"):
                window._preview.func()
        self.assertTrue(window._move.enabled)
        self.assertIn("visual preview is unavailable", window._status.text)
        window._move.func()
        self.assertEqual(self.remote.calls[-1][0], "move")


if __name__ == "__main__":
    unittest.main()
