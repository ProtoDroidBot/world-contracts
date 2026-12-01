#!/usr/bin/env python3
"""Route Smart Storage Unit drags through native 3712181 withdrawals and refresh both panes."""

import argparse
import hashlib
import importlib.util
import inspect
import marshal
from pathlib import Path
import sys
import types
import zipfile

from patch_frontier_features import rewrite_archive


BUILD = 3712181
MEMBER = "frontier/smart_assemblies/client/storage/controller.pyc"
SOURCE_SHA256 = "c95abc489789a6db62fb93361299c4375d1b10459f58ca6b7682de5799eabfae"
SOURCE_3767371_SHA256 = "2002f77a6d5917de5c53bbc64eaa875afc45a24132272bc43764748c86eebfc6"

PREVIOUS_WRAPPER_SHA256 = "4f2a6de46e02be6512d208bf70c088ac4f3f1b48f3a399e5c0164755a4faa45d"
SOURCE_SENTINEL = b"EVEJS_3712181_STORAGE_TRANSFER_ORIGINAL_V1"
ADAPTER_SENTINEL = b"EVEJS_3712181_STORAGE_TRANSFER_ADAPTER_V1"

def source_sha256(build):
    if build == BUILD:
        return SOURCE_SHA256
    if build == 3767371:
        return SOURCE_3767371_SHA256
    raise ValueError(f"Unsupported Stillness build: {build}")



def _evejs_install_storage_transfer(namespace):
    import builtins

    controller = namespace["StorageController"]
    original_drop = controller.on_drop_items
    original_withdraw_completed = controller._on_withdraw_items_completed
    logger = namespace["logger"]

    def fetch_items_background(self):
        try:
            while True:
                refresh_requested = getattr(self, "_evejs_inventory_refresh_pending", False)
                self._evejs_inventory_refresh_pending = False
                client_session = namespace.get("session", getattr(builtins, "session", None))
                character_id = getattr(client_session, "charid", None)
                if not character_id:
                    return
                rows = None
                for _ in range(2 if refresh_requested else 1):
                    try:
                        rows = self.smart_assembly_svc.get_inventory_for_ssu(character_id, self.assembly_id)
                    except Exception:
                        logger.exception("Could not refresh inventory for Smart Storage Unit %s", self.assembly_id)
                    if rows is not None or self._evejs_inventory_refresh_pending or character_id != client_session.charid:
                        break
                if rows is not None and not self._evejs_inventory_refresh_pending:
                    try:
                        self._load_variant_properties(rows)
                    except Exception:
                        logger.exception("Could not load item details for Smart Storage Unit %s", self.assembly_id)
                    if not self._evejs_inventory_refresh_pending and character_id == client_session.charid:
                        try:
                            self.items = rows
                        except Exception:
                            logger.exception("Could not redraw inventory for Smart Storage Unit %s", self.assembly_id)
                if not self._evejs_inventory_refresh_pending:
                    break
        finally:
            self._fetching_items = False

    def refresh_inventory(self, assembly_id, _items):
        if self.assembly_id != assembly_id:
            return
        try:
            with self._lock("fetch_items"):
                self._evejs_inventory_refresh_pending = True
                if not self._fetching_items:
                    self._fetching_items = True
                    try:
                        namespace["uthread"].new(self._fetch_items_background)
                    except Exception:
                        self._fetching_items = False
                        raise
        except Exception:
            logger.exception("Could not queue an inventory refresh for Smart Storage Unit %s", self.assembly_id)

    def on_withdraw_items_completed(self, source_id, success, items):
        # The native worker keeps the InventoryItem instances when it creates
        # its completion payload, so concurrent withdrawals keep their own destination.
        destination_id = getattr(items[0], "_evejs_storage_destination", None) if items else None
        if success and destination_id is not None and self.assembly_id in (source_id, destination_id):
            refresh_inventory(self, self.assembly_id, items)
        return original_withdraw_completed(self, source_id, success, items)

    def on_drop_items(self, items, quantity):
        try:
            from inventorycommon.const import flagSmartStorageUnit

            source_id = items[0].locationID
            is_storage_drop = source_id > 0 and all(
                row.locationID == source_id and row.flagID == flagSmartStorageUnit
                for row in items
            )
        except (ImportError, AttributeError, IndexError, TypeError):
            is_storage_drop = False
        if not is_storage_drop:
            return original_drop(self, items, quantity)

        destination_id = self.assembly_id
        if source_id == destination_id:
            return None

        try:
            from frontier.smart_assemblies.client.smart_assembly_svc import _to_withdraw_item
            from neotype.chainkey import to_chain_quantity

            requested_quantity = quantity if len(items) == 1 else None
            withdrawal_items = []
            for row in items:
                item = _to_withdraw_item(row)
                amount = item.quantity if requested_quantity is None else requested_quantity
                item.quantity = to_chain_quantity(amount)
                if item.quantity > 0:
                    withdrawal_items.append(item)
        except (ImportError, AttributeError, IndexError, KeyError, TypeError, ValueError, ArithmeticError):
            namespace["logger"].exception("Could not prepare a Smart Storage Unit withdrawal")
            return original_drop(self, items, quantity)

        if not withdrawal_items:
            return None
        service = self.smart_assembly_svc
        if not service.is_online(destination_id):
            raise namespace["UserError"]("AssemblyOffline")
        withdrawal_items[0]._evejs_storage_destination = destination_id
        return service.withdraw_items(destination_id, flagSmartStorageUnit, withdrawal_items, source_id)

    controller.on_drop_items = on_drop_items
    controller._on_withdraw_items_completed = on_withdraw_items_completed
    controller._fetch_items_background = fetch_items_background
    # Gateway notices can arrive after the successful withdrawal. Refresh the
    # server snapshot instead of applying their quantities to a fresh balance twice.
    controller._on_items_deposited = refresh_inventory
    controller._on_items_withdrawn = refresh_inventory


def patched_member(source, build=BUILD):
    if hashlib.sha256(source).hexdigest() != source_sha256(build):
        raise ValueError("Smart Storage transfer source is not the audited Stillness member")
    original = marshal.loads(source[16:])
    adapter = compile(inspect.getsource(_evejs_install_storage_transfer),
                      "evejs/storage_transfer_adapter.py", "exec", dont_inherit=True)
    wrapper = compile(
        "import marshal as _evejs_storage_transfer_marshal\n"
        "exec(_evejs_storage_transfer_marshal.loads(b'EVEJS_3712181_STORAGE_TRANSFER_ORIGINAL_V1'[16:]))\n"
        "exec(_evejs_storage_transfer_marshal.loads(b'EVEJS_3712181_STORAGE_TRANSFER_ADAPTER_V1'))\n"
        "_evejs_install_storage_transfer(globals())\n"
        "del _evejs_install_storage_transfer, _evejs_storage_transfer_marshal\n",
        original.co_filename, "exec", dont_inherit=True,
    )
    replacements = {SOURCE_SENTINEL: source, ADAPTER_SENTINEL: marshal.dumps(adapter)}
    constants = tuple(replacements.get(value, value) for value in wrapper.co_consts)
    return source[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def inspect_member(data, build=BUILD):
    expected = source_sha256(build)
    if len(data) < 16 or data[:4] != importlib.util.MAGIC_NUMBER:
        raise ValueError("Unexpected Smart Storage transfer bytecode header")
    digest = hashlib.sha256(data).hexdigest()
    if digest == expected:
        return "source", data
    wrapper = marshal.loads(data[16:])
    if isinstance(wrapper, types.CodeType):
        for value in wrapper.co_consts:
            if isinstance(value, bytes) and hashlib.sha256(value).hexdigest() == expected:
                if digest == PREVIOUS_WRAPPER_SHA256:
                    return "outdated", value
                if patched_member(value, build) == data:
                    return "patched", value
    raise ValueError("Smart Storage transfer bytecode differs from the exact source and patch")


def _inspect_archive(archive, build):
    if sys.version_info[:2] != (3, 12):
        raise ValueError("Smart Storage transfers require Python 3.12")
    with zipfile.ZipFile(archive) as source:
        entries = [entry for entry in source.infolist() if entry.filename == MEMBER]
        if len(entries) != 1:
            raise ValueError(f"Expected exactly one {MEMBER} entry")
        return inspect_member(source.read(entries[0]), build)


def inspect_archive(archive, build=BUILD):
    return _inspect_archive(archive, build)[0]


def patch_archive(archive, build=BUILD):
    state, original = _inspect_archive(archive, build)
    if state in {"source", "outdated"}:
        rewrite_archive(archive, {MEMBER: patched_member(original, build)})
    if inspect_archive(archive, build) != "patched":
        raise ValueError("Smart Storage transfer patch verification failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=[BUILD, 3767371], required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if not args.check:
        patch_archive(args.archive, args.build)
    print(inspect_archive(args.archive, args.build))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, EOFError, TypeError, zipfile.BadZipFile) as error:
        print(f"[evejs-frontier] {error}", file=sys.stderr)
        raise SystemExit(1)
