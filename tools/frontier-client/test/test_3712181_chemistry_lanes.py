import hashlib
import logging
from pathlib import Path
import sys
import tempfile
import types
import unittest
import zipfile


TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import chemistry_lanes_adapter as adapter
import patch_3712181_chemistry_lanes as patcher


class Signal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def disconnect(self, callback):
        self.callbacks.remove(callback)

    def __call__(self):
        for callback in tuple(self.callbacks):
            callback()


class ButtonGroup:
    def __init__(self, callback=None, **_kwargs):
        self.callback = callback
        self.buttons = {}
        self.selected = None

    def AddButton(self, lane_id, label, isDisabled):
        button = types.SimpleNamespace(label=label, isDisabled=isDisabled)
        button.SetText = lambda text: setattr(button, "label", text)
        self.buttons[lane_id] = button
        return button

    def SelectByID(self, lane_id):
        if lane_id in self.buttons and self.buttons[lane_id].isDisabled:
            return
        self.selected = lane_id
        if self.callback:
            self.callback(lane_id)


class ChemistryLaneTests(unittest.TestCase):
    def make_page(self, lanes):
        class Remote:
            calls = []
            rows = lanes

            def get_job_lanes(self, facility_id):
                assert facility_id == 10
                if self.rows is None:
                    raise AttributeError("RPC absent")
                return self.rows

            def get_facility_job(self, *_args):
                return None

        class Facility:
            facility_id = 10
            _remote_service = Remote()

            def _call(self, method, header, *args, **kwargs):
                self._remote_service.calls.append((method, header, args, kwargs))
                if method == "get_facility_job":
                    lane_id = args[1] if len(args) == 2 else 1
                    return next((row.get("job") for row in self._remote_service.rows
                                 if isinstance(row, dict) and row.get("lane_id") == lane_id), None)

        class Controller:
            _facility = Facility()
            recipe_id = 5
            facility_job_recipe_id = None

            def __init__(self):
                self.on_jobs_changed = Signal()
                self._slot_choices = {0: "old draft"}

            def refresh_jobs(self):
                job = self._facility._call("get_facility_job", "jobs", 10)
                self.facility_job_recipe_id = job and job["recipe_id"]
                self.on_jobs_changed()

            def select_recipe(self, recipe_id):
                self.recipe_id = recipe_id
                self._slot_choices.clear()

            def _replan(self):
                self.replanned = True

        class Page:
            def __init__(self):
                self._controller = Controller()
                self._toggle = ButtonGroup()
                self._main = types.SimpleNamespace(padTop=72)
                self.picker_open = True

            def _build_body(self):
                self.native_built = True

            def Close(self):
                self.native_closed = True

            def step_back(self):
                self.picker_open = False

        def create_group(**kwargs):
            group = ButtonGroup(**kwargs)
            kwargs["parent"].lane_group = group
            return group

        adapter._evejs_install_chemistry_lanes({"AssemblyClientFacility": Facility}, "facility")
        adapter._evejs_install_chemistry_lanes({
            "RecipePage": Page, "FloatingToggleButtonGroup": create_group,
            "Align": types.SimpleNamespace(CENTERTOP=0), "_PRODUCTION": "production",
            "logger": logging.getLogger(__name__),
        }, "page")
        page = Page()
        page._build_body()
        return page, page._controller._facility

    def test_selection_routes_native_commands_and_displays_selected_job(self):
        page, facility = self.make_page([
            {"lane_id": 1, "enabled": True, "can_use": True},
            "malformed row",
            {"lane_id": 2, "enabled": True, "can_use": True, "occupied": True,
             "job": {"recipe_id": 234}},
            {"lane_id": 3, "enabled": True, "can_use": False, "occupied": True},
        ])
        self.assertTrue(page.native_built)
        self.assertEqual(page._main.padTop, 112)
        self.assertEqual(page.lane_group.buttons[2].label, "Lane 2 *")
        self.assertTrue(page.lane_group.buttons[3].isDisabled)
        page.lane_group.SelectByID(2)
        self.assertEqual(page._controller.recipe_id, 234)
        self.assertEqual(page._toggle.selected, "production")
        self.assertFalse(page.picker_open)
        self.assertFalse(page._controller._slot_choices)
        self.assertIn(("get_facility_job", "jobs", (10, 2), {}), facility._remote_service.calls)
        mutations = {
            "start": (10, 234, {1: [65]}, 4), "discontinue": (10,),
            "complete": (10, 60, 5), "jettison": (10,),
        }
        for method, args in mutations.items():
            facility._call(method, "header", *args)
            self.assertEqual(facility._remote_service.calls[-1], (method, "header", (*args, 2), {}))
        facility._call("preview", "header", 10, 234, {}, 1)
        self.assertEqual(facility._remote_service.calls[-1][2], (10, 234, {}, 1))
        page.Close()
        self.assertTrue(page.native_closed)
        self.assertFalse(page._controller.on_jobs_changed.callbacks)

    def test_legacy_or_single_lane_keeps_retail_page_and_rpc_arity(self):
        for rows in (None, [{"lane_id": 1, "enabled": True, "can_use": True}]):
            page, facility = self.make_page(rows)
            self.assertTrue(page.native_built)
            self.assertFalse(hasattr(page, "lane_group"))
            self.assertEqual(page._main.padTop, 72)
            facility._call("start", "header", 10, 234, {}, 1)
            self.assertEqual(facility._remote_service.calls[-1][2], (10, 234, {}, 1))

    def test_disabled_paid_lane_is_selectable_until_withdrawn(self):
        rows = [
            {"lane_id": 1, "enabled": True, "can_use": True},
            {"lane_id": 2, "enabled": False, "can_use": False, "occupied": True,
             "job": {"recipe_id": 234}},
        ]
        page, facility = self.make_page(rows)
        self.assertFalse(page.lane_group.buttons[2].isDisabled)
        page.lane_group.SelectByID(2)
        self.assertEqual(facility._evejs_chemistry_lane_id, 2)
        rows.pop()
        page._controller.refresh_jobs()
        self.assertTrue(page.lane_group.buttons[2].isDisabled)
        self.assertEqual(facility._evejs_chemistry_lane_id, 1)
        self.assertEqual(page.lane_group.selected, 1)

    def test_optional_lane_refresh_failure_keeps_other_controls_available(self):
        page, facility = self.make_page([
            {"lane_id": n, "enabled": True, "can_use": True} for n in (1, 2, 3)
        ])
        refresh = page._controller.refresh_jobs

        def broken_refresh():
            if facility._evejs_chemistry_lane_id == 2:
                raise RuntimeError("temporary lane failure")
            refresh()

        page._controller.refresh_jobs = broken_refresh
        with self.assertLogs(__name__, level="ERROR"):
            page.lane_group.SelectByID(2)
        self.assertEqual(page.lane_group.selected, 1)
        page.lane_group.SelectByID(3)
        self.assertEqual(facility._evejs_chemistry_lane_id, 3)

    @unittest.skipUnless(sys.version_info[:2] == (3, 12), "requires native archive bytecode version")
    def test_exact_archive_members_round_trip_without_touching_source(self):
        source = (TOOLS.parent.parent / "clientbuilds" / "EF-3712181" /
                  "EVE Frontier" / "stillness" / "code.ccp")
        if not source.is_file():
            self.skipTest("3712181 source archive is not available")
        with tempfile.TemporaryDirectory() as scratch:
            candidate = Path(scratch) / "code.ccp"
            with zipfile.ZipFile(source) as archive, zipfile.ZipFile(candidate, "w") as reduced:
                for name in patcher.MEMBERS:
                    reduced.writestr(name, archive.read(name))
                reduced.writestr("untouched", b"keep")
            self.assertEqual(patcher.inspect_archive(candidate), "source")
            patcher.patch_archive(candidate)
            self.assertEqual(patcher.inspect_archive(candidate), "patched")
            digest = hashlib.sha256(candidate.read_bytes()).digest()
            patcher.patch_archive(candidate)
            self.assertEqual(hashlib.sha256(candidate.read_bytes()).digest(), digest)
            with zipfile.ZipFile(candidate) as archive:
                self.assertEqual(archive.read("untouched"), b"keep")


if __name__ == "__main__":
    unittest.main()
