"""Native 3712181 Smart Storage drag routing, refresh, and archive handling."""

from contextlib import nullcontext
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
import hashlib
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock
import zipfile


TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import patch_3712181_storage_transfer as patcher


RETAIL = (TOOLS.parent.parent / "clientbuilds" / "EF-3712181" /
          "EVE Frontier" / "stillness" / "code.ccp")
FLAG = 66
SOURCE = 9988400000212
DESTINATION = 9988400000213


class InventoryEntry:
    def __init__(self, type_id, quantity, *, variant_id=None, flag=FLAG, source=SOURCE):
        self.type_id = type_id
        self.quantity = quantity
        self.variant_id = variant_id
        self.flagID = flag
        self.locationID = source


class WithdrawItem:
    def __init__(self, row):
        self.type_id = row.type_id
        self.quantity = row.quantity
        self.variant_id = row.variant_id

    @property
    def chain_key(self):
        return ((self.variant_id or 0) << 32) | self.type_id


class StorageTransferTests(unittest.TestCase):
    def setUp(self):
        self.logger = mock.Mock()
        self.original_drop = mock.Mock(return_value="original")
        self.service = mock.Mock()
        self.service.is_online.return_value = True
        self.service.withdraw_items.return_value = "withdrawal"
        self.jobs = []
        self.native_completion = mock.Mock()

        class StorageController:
            smart_assembly_svc = self.service

            def __init__(controller, assembly_id):
                controller.assembly_id = assembly_id
                controller._items = None
                controller._fetching_items = False
                controller.redraw = mock.Mock()
                controller._load_variant_properties = mock.Mock()

            def on_drop_items(controller, items, quantity):
                return self.original_drop(controller, items, quantity)

            def _on_withdraw_items_completed(controller, assembly_id, success, items):
                if controller.assembly_id == assembly_id:
                    self.native_completion(assembly_id, success, items)

            def _lock(controller, key):
                return nullcontext()

            @property
            def items(controller):
                return controller._items

            @items.setter
            def items(controller, rows):
                controller._items = rows
                controller.redraw(controller.assembly_id)

        self.controller = StorageController(DESTINATION)
        self.source = StorageController(SOURCE)
        self.other = StorageController(42)
        self.convert = mock.Mock(side_effect=WithdrawItem)

        def chain_quantity(amount):
            rounded = Decimal(str(amount)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            return int(rounded.to_integral_value(rounding=ROUND_DOWN))

        modules = {
            "inventorycommon.const": types.SimpleNamespace(flagSmartStorageUnit=FLAG),
            "frontier.smart_assemblies.client.smart_assembly_svc": types.SimpleNamespace(
                _to_withdraw_item=self.convert,
            ),
            "neotype.chainkey": types.SimpleNamespace(to_chain_quantity=chain_quantity),
        }
        module_patch = mock.patch.dict(sys.modules, modules)
        module_patch.start()
        self.addCleanup(module_patch.stop)
        patcher._evejs_install_storage_transfer({
            "StorageController": StorageController,
            "UserError": RuntimeError,
            "logger": self.logger,
            "session": types.SimpleNamespace(charid=140000001),
            "uthread": types.SimpleNamespace(new=self.jobs.append),
        })

    def complete_transfer(self, success):
        self.controller.on_drop_items([InventoryEntry(91376, 10)], 7)
        items = list(self.service.withdraw_items.call_args.args[2])
        for controller in (self.source, self.controller, self.other):
            controller._on_withdraw_items_completed(SOURCE, success, items)
        self.native_completion.assert_called_once_with(SOURCE, success, items)
        return items

    def drain_refreshes(self):
        while self.jobs:
            self.jobs.pop(0)()

    def test_storage_drop_calls_native_withdrawal_for_both_types_and_preserves_variants(self):
        rows = [InventoryEntry(91376, 1000), InventoryEntry(98211, 192, variant_id=17)]
        self.assertEqual(self.controller.on_drop_items(rows, None), "withdrawal")
        destination, flag, items, source = self.service.withdraw_items.call_args.args
        self.assertEqual((source, destination, flag), (SOURCE, DESTINATION, FLAG))
        self.assertEqual([(row.chain_key, row.quantity) for row in items], [
            (91376, 1000), ((17 << 32) | 98211, 192),
        ])
        self.original_drop.assert_not_called()

    def test_single_row_uses_the_quantity_prompt_without_mutating_the_grid_row(self):
        row = InventoryEntry(91376, 1000)
        self.controller.on_drop_items([row], 25)
        self.assertEqual(self.service.withdraw_items.call_args.args[2][0].quantity, 25)
        self.assertEqual(row.quantity, 1000)

    def test_cargo_and_mixed_sources_use_original_drop(self):
        cargo = [InventoryEntry(91376, 1000, flag=5)]
        mixed_sources = [InventoryEntry(91376, 1000), InventoryEntry(98211, 192, source=42)]
        mixed_flags = [InventoryEntry(91376, 1000), InventoryEntry(98211, 192, flag=65)]
        for rows in [cargo, mixed_sources, mixed_flags, []]:
            with self.subTest(rows=rows):
                self.assertEqual(self.controller.on_drop_items(rows, None), "original")
                self.original_drop.assert_called_with(self.controller, rows, None)
        self.service.withdraw_items.assert_not_called()

    def test_same_inventory_and_empty_quantity_do_not_dispatch_a_transfer(self):
        self.assertIsNone(self.controller.on_drop_items([InventoryEntry(91376, 1, source=DESTINATION)], None))
        self.assertIsNone(self.controller.on_drop_items([InventoryEntry(91376, 10)], 0))
        self.service.withdraw_items.assert_not_called()
        self.original_drop.assert_not_called()

    def test_conversion_failure_preserves_original_route_and_next_drop(self):
        rows = [InventoryEntry(91376, 1000)]
        self.convert.side_effect = [ValueError("bad model"), WithdrawItem(rows[0])]
        self.assertEqual(self.controller.on_drop_items(rows, None), "original")
        self.assertEqual(self.controller.on_drop_items(rows, None), "withdrawal")
        self.logger.exception.assert_called_once()
        self.original_drop.assert_called_once()
        self.service.withdraw_items.assert_called_once()

    def test_offline_destination_or_a_native_withdrawal_error_does_not_send_a_deposit(self):
        rows = [InventoryEntry(91376, 1000)]
        self.service.is_online.return_value = False
        with self.assertRaisesRegex(RuntimeError, "AssemblyOffline"):
            self.controller.on_drop_items(rows, None)
        self.service.withdraw_items.assert_not_called()
        self.service.is_online.return_value = True
        self.service.withdraw_items.side_effect = RuntimeError("withdrawal failed")
        with self.assertRaisesRegex(RuntimeError, "withdrawal failed"):
            self.controller.on_drop_items(rows, None)
        self.original_drop.assert_not_called()

    def test_success_reloads_both_open_panes_and_late_notices_do_not_apply_a_second_delta(self):
        self.source._items = [(91376, 10)]
        self.controller._items = [(91376, 3)]
        snapshots = {SOURCE: [(91376, 3)], DESTINATION: [(91376, 10)]}
        self.service.get_inventory_for_ssu.side_effect = lambda _, assembly: snapshots[assembly]
        items = self.complete_transfer(success=True)
        self.assertEqual(len(self.jobs), 2)
        self.drain_refreshes()
        self.source.redraw.assert_called_once_with(SOURCE)
        self.controller.redraw.assert_called_once_with(DESTINATION)
        self.other.redraw.assert_not_called()
        self.assertEqual(self.service.get_inventory_for_ssu.call_args_list, [
            mock.call(140000001, SOURCE), mock.call(140000001, DESTINATION),
        ])

        self.source._on_items_withdrawn(SOURCE, items)
        self.controller._on_items_deposited(DESTINATION, items)
        self.drain_refreshes()
        self.assertEqual(self.source.items, snapshots[SOURCE])
        self.assertEqual(self.controller.items, snapshots[DESTINATION])

    def test_failed_transfer_does_not_refresh_either_pane(self):
        self.complete_transfer(success=False)
        self.assertEqual(self.jobs, [])

    def test_one_unavailable_inventory_does_not_clear_it_or_block_the_other_pane(self):
        self.source._items = [(91376, 10)]
        self.service.get_inventory_for_ssu.side_effect = [RuntimeError("connection lost"), None, [(91376, 7)], []]
        items = self.complete_transfer(success=True)
        self.drain_refreshes()
        self.assertEqual(self.source.items, [(91376, 10)])
        self.source.redraw.assert_not_called()
        self.assertEqual(self.controller.items, [(91376, 7)])
        self.controller.redraw.assert_called_once_with(DESTINATION)

        self.source._on_items_withdrawn(SOURCE, items)
        self.drain_refreshes()
        self.assertEqual(self.source.items, [])
        self.source.redraw.assert_called_once_with(SOURCE)

    def test_transient_read_failure_retries_once_after_a_notice(self):
        self.service.get_inventory_for_ssu.side_effect = [None, [(91376, 6)]]
        self.source._on_items_deposited(SOURCE, [])
        self.drain_refreshes()
        self.assertEqual(self.service.get_inventory_for_ssu.call_count, 2)
        self.assertEqual(self.source.items, [(91376, 6)])
        self.source.redraw.assert_called_once_with(SOURCE)

    def test_change_during_a_fetch_discards_the_stale_reply(self):
        def read_stale_inventory(_, assembly):
            self.source._on_items_withdrawn(assembly, [])
            self.assertEqual(len(self.jobs), 0)
            return [(91376, 10)]

        responses = iter([read_stale_inventory, []])

        def read_inventory(*args):
            response = next(responses)
            return response(*args) if callable(response) else response

        self.service.get_inventory_for_ssu.side_effect = read_inventory
        self.source._on_items_withdrawn(SOURCE, [])
        self.drain_refreshes()
        self.assertEqual(self.source.items, [])
        self.source._load_variant_properties.assert_called_once_with([])
        self.source.redraw.assert_called_once_with(SOURCE)


@unittest.skipUnless(sys.version_info[:2] == (3, 12) and RETAIL.is_file(),
                     "Requires CPython 3.12 and the retail 3712181 archive")
class StorageTransferArchiveTests(unittest.TestCase):
    def test_patches_only_the_controller_on_disposable_archive_and_repeats_identically(self):
        with zipfile.ZipFile(RETAIL) as retail, tempfile.TemporaryDirectory() as scratch:
            source = retail.read(patcher.MEMBER)
            self.assertEqual(hashlib.sha256(source).hexdigest(), patcher.SOURCE_SHA256)
            candidate = Path(scratch) / "candidate.ccp"
            with zipfile.ZipFile(candidate, "w") as archive:
                archive.writestr(patcher.MEMBER, source)
                archive.writestr("untouched.pyc", b"untouched fixture")

            self.assertEqual(patcher.inspect_archive(candidate), "source")
            patcher.patch_archive(candidate)
            self.assertEqual(patcher.inspect_archive(candidate), "patched")
            with zipfile.ZipFile(candidate) as archive:
                self.assertEqual(archive.read("untouched.pyc"), b"untouched fixture")
                self.assertEqual(patcher.inspect_member(archive.read(patcher.MEMBER)), ("patched", source))
            patched = candidate.read_bytes()
            patcher.patch_archive(candidate)
            self.assertEqual(candidate.read_bytes(), patched)
