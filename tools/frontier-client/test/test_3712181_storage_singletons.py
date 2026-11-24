import functools
import hashlib
import importlib
import logging
import marshal
from pathlib import Path
import sys
import tempfile
from types import CodeType, FunctionType, SimpleNamespace
import unittest
from unittest import mock
import zipfile


TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import patch_3712181_storage_singletons as patch
import storage_singletons_adapter as adapter


RETAIL = TOOLS.parent.parent / "clientbuilds/EF-3712181/EVE Frontier/stillness/code.ccp"
SERVICE = "frontier/smart_assemblies/client/smart_assembly_svc.pyc"


def code_objects(code):
    yield code
    for constant in code.co_consts:
        if isinstance(constant, CodeType):
            yield from code_objects(constant)


class StoredItem:
    def __init__(self, item_id, type_id=95777, quantity=1, is_singleton=True, variant_id=None):
        self.item_id = item_id
        self.type_id = type_id
        self.quantity = quantity
        self.is_singleton = is_singleton
        self.variant_id = variant_id

    @property
    def chain_key(self):
        if self.variant_id:
            raise ValueError("Explicit singleton variants cannot use the stock chain key")
        return self.type_id

    @classmethod
    def from_jsonable(cls, values):
        return cls(**values)


class StackList(list):
    def add(self, **data):
        self.append(SimpleNamespace(item=SimpleNamespace(sequential=0), **data))


class PrepareWithdrawal:
    def __init__(self, **data):
        self.stacks = StackList()
        self.source_container = data["source_container"]
        self.generic_location = data["generic_location"]


class ExecuteWithdrawal:
    def __init__(self, **data):
        self.signature = data["signature"]
        self.prepared_transaction = data["prepared_transaction"]


class SmartStorageSingletonTests(unittest.TestCase):
    def test_reads_real_ids_and_variant_width_from_native_inventory_response(self):
        class Messenger:
            _public_gateway = object()

        def new_request():
            return SimpleNamespace(storage_unit=SimpleNamespace(sequential=0),
                                   inventory_owner=SimpleNamespace(sequential=0))

        def item(item_id, variant=0, singleton=False):
            return SimpleNamespace(
                identifier=SimpleNamespace(sequential=item_id),
                attributes=SimpleNamespace(
                    identifier=SimpleNamespace(sequential=95777), quantity=1, volume=20,
                    singleton=singleton, variant_id=variant,
                ),
            )

        send = mock.Mock(return_value=SimpleNamespace(success=True, data=SimpleNamespace(items=[
            item(102, (1 << 62) + 7, True), item(103, (1 << 62) + 7, True), item(104),
        ])))
        adapter._evejs_patch_storage_messenger({
            "AssemblyMessenger": Messenger, "ssu_requests": SimpleNamespace(
                GetInventoryRequest=new_request, GetInventoryResponse=object(),
            ),
            "send_request": send, "InventoryItem": StoredItem, "logger": mock.Mock(),
        })
        rows = Messenger().get_inventory_for_ssu(100, 80)
        request = send.call_args.args[1]
        self.assertEqual((request.inventory_owner.sequential, request.storage_unit.sequential), (100, 80))
        self.assertEqual([(row.item_id, row.variant_id, row.is_singleton) for row in rows], [
            (102, (1 << 62) + 7, True), (103, (1 << 62) + 7, True), (104, None, False),
        ])
        self.assertEqual(rows[0]._evejs_ssu_unit_volume, 20)

    def test_ordinary_row_without_extension_attributes_is_still_displayed(self):
        class Messenger:
            _public_gateway = object()

        def new_request():
            return SimpleNamespace(storage_unit=SimpleNamespace(), inventory_owner=SimpleNamespace())

        stock_attrs = SimpleNamespace(
            identifier=SimpleNamespace(sequential=98214), quantity=25, volume=50,
        )
        logger = mock.Mock()
        adapter._evejs_patch_storage_messenger({
            "AssemblyMessenger": Messenger, "ssu_requests": SimpleNamespace(
                GetInventoryRequest=new_request, GetInventoryResponse=object(),
            ),
            "send_request": mock.Mock(return_value=SimpleNamespace(success=True, data=SimpleNamespace(
                items=[SimpleNamespace(identifier=SimpleNamespace(sequential=207), attributes=stock_attrs)],
            ))),
            "InventoryItem": StoredItem, "logger": logger,
        })
        rows = Messenger().get_inventory_for_ssu(100, 80)
        self.assertEqual([(row.item_id, row.type_id, row.quantity, row.is_singleton) for row in rows],
                         [(207, 98214, 25, False)])
        logger.exception.assert_not_called()

    def test_grid_keeps_distinct_ids_and_admits_only_one_unit_discrete_modules(self):
        class ItemRow:
            def __init__(self, item_type, quantity, singleton, owner, flag, location,
                         is_owner, variant, volume):
                self.typeID, self.quantity, self.singleton = item_type, quantity, singleton
                self.ownerID, self.locationID, self.flagID = owner, location, flag
                self.variant_id, self.volume, self.categoryID = variant, volume, 7
                self.item = SimpleNamespace(itemID=None)

            @property
            def itemID(self):
                return self.item.itemID

            def __getitem__(self, index):
                return {0: None, 9: self.singleton}[index]

        stock_drop = mock.Mock()

        class Inventory:
            locationFlag = 66
            smart_storage_controller = SimpleNamespace(
                assembly_id=80, assembly_owner_id=100, is_owner=True,
                unit_volume=lambda _item: 20, items=[
                    StoredItem(105, variant_id=77), StoredItem(106, variant_id=77),
                    StoredItem(107, quantity=12, is_singleton=False),
                ],
                is_online=mock.Mock(return_value=True), on_drop_items=mock.Mock(),
            )
            OnDropData = stock_drop

            def _GetItems(self):
                return ["native stacks"]

            def GetCapacity(self):
                return SimpleNamespace(capacity=200, used=40)

        class UserError(ValueError):
            def __init__(self, *args, **_kwargs):
                super().__init__(*args)

        details = SimpleNamespace(
            ensure_loaded_for_items=mock.Mock(), get_details=mock.Mock(return_value={
                "quantity": 1, "quantity_kind": "discrete",
            }),
        )
        ownership = mock.Mock()
        with mock.patch.dict(sys.modules, {"neotype.client": SimpleNamespace(variantdetails=details)}):
            adapter._evejs_patch_storage_inventory({
                "SmartStorageUnitInventory": Inventory, "StorageInventoryItem": ItemRow,
                "UserError": UserError, "appConst": SimpleNamespace(
                    ixItemID=0, ixSingleton=9, categoryModule=7,
                ),
                "check_items_owned": ownership, "GetItemVolume": lambda item: item.volume,
                "session": SimpleNamespace(charid=100),
            })
            grid = Inventory()
            first, second, stack = grid._GetItems()
            self.assertEqual([first[0], second[0], stack[0]], [105, 106, None])
            details.ensure_loaded_for_items.assert_called_once_with([first, second])

            grid.OnDropData([SimpleNamespace(item=first)])
            grid.smart_storage_controller.on_drop_items.assert_called_once_with([first], None)
            ownership.assert_called_once_with([first], 100)

            for invalid in [{"quantity": 1, "quantity_kind": "continuous"},
                            {"quantity": 2, "quantity_kind": "discrete"}]:
                details.get_details.return_value = invalid
                with self.assertRaisesRegex(UserError, "DoesNotAcceptSingleton"):
                    grid.OnDropData([SimpleNamespace(item=second)])
            grid.OnDropData([SimpleNamespace(item=stack)])
            stock_drop.assert_called_once()
            self.assertEqual(grid.smart_storage_controller.on_drop_items.call_count, 1)


@unittest.skipUnless(sys.version_info[:2] == (3, 12) and RETAIL.is_file(),
                     "Requires CPython 3.12 and the exact retail 3712181 archive")
class NativeSingletonTests(unittest.TestCase):
    def test_runtime_with_retail_descriptor_preserves_unknown_inventory_and_withdrawal_fields(self):
        try:
            from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
        except ImportError:
            self.skipTest("Requires protobuf for actual descriptor-pool round trips")

        descriptors = {
            filename: role for role, (filename, _, _) in patch.DESCRIPTOR_CHANGES.items()
        }
        with zipfile.ZipFile(RETAIL) as archive:
            def message_types(extend):
                pool = descriptor_pool.DescriptorPool()
                loaded = set()

                def load(filename):
                    if filename in loaded:
                        return
                    if filename.startswith("google/"):
                        module = filename.removesuffix(".proto").replace("/", ".") + "_pb2"
                        encoded = importlib.import_module(module).DESCRIPTOR.serialized_pb
                    else:
                        member = "eveProto/generated/" + filename.removesuffix(".proto") + "_pb2.pyc"
                        code = marshal.loads(archive.read(member)[16:])
                        if extend and filename in descriptors:
                            code = patch.patch_descriptor(code, descriptors[filename])
                        file_header = patch.text_field(1, filename.encode())
                        encoded = next(data for data in code.co_consts
                                       if isinstance(data, bytes) and data.startswith(file_header))
                    for dependency in descriptor_pb2.FileDescriptorProto.FromString(encoded).dependency:
                        load(dependency)
                    pool.AddSerializedFile(encoded)
                    loaded.add(filename)

                for filename in descriptors:
                    load(filename)
                request = "eve_public.assembly.storageunit.api.PrepareWithdrawItemsRequest"
                response = "eve_public.assembly.storageunit.api.GetInventoryResponse"
                return (message_factory.GetMessageClass(pool.FindMessageTypeByName(request)),
                        message_factory.GetMessageClass(pool.FindMessageTypeByName(response)))

            RetailRequest, RetailResponse = message_types(extend=False)
            ExtendedRequest, ExtendedResponse = message_types(extend=True)

        response = ExtendedResponse()
        normal = response.items.add()
        normal.identifier.sequential = 216
        normal.attributes.identifier.sequential = 91376
        normal.attributes.quantity = 784
        normal.attributes.volume = 289.8
        unit = response.items.add()
        unit.identifier.sequential = 587
        unit.attributes.identifier.sequential = 95759
        unit.attributes.quantity = 1
        unit.attributes.volume = 20
        unit.attributes.singleton = True
        unit.attributes.variant_id = 0x7ffffffffffffff9
        other_unit = response.items.add()
        other_unit.CopyFrom(unit)
        other_unit.identifier.sequential = 588
        stock_response = RetailResponse.FromString(response.SerializeToString())
        self.assertTrue(stock_response.items[0].HasField("attributes"))
        with self.assertRaises(ValueError):
            stock_response.items[1].attributes.HasField("singleton")
        self.assertFalse(hasattr(stock_response.items[1].attributes, "singleton"))
        recovered = ExtendedResponse.FromString(stock_response.SerializeToString())
        self.assertEqual(recovered, response)
        self.assertEqual([
            adapter._evejs_storage_inventory_metadata(item.attributes) for item in stock_response.items
        ], [(False, 0), (True, 0x7ffffffffffffff9), (True, 0x7ffffffffffffff9)])

        request = RetailRequest()
        request.source_container.sequential = 9988400000213
        ordinary_stack = request.stacks.add(quantity=10)
        ordinary_stack.item_type.sequential = 91376
        for item_id in (9988400000587, 9988400000588):
            stack = request.stacks.add(quantity=1)
            stack.item_type.sequential = 95759
            self.assertFalse(hasattr(stack, "item"))
            adapter._evejs_storage_withdraw_item_id(stack, item_id)
        server_request = ExtendedRequest.FromString(request.SerializeToString())
        self.assertFalse(server_request.stacks[0].HasField("item"))
        self.assertEqual([(stack.item.sequential, stack.quantity) for stack in server_request.stacks],
                         [(0, 10), (9988400000587, 1), (9988400000588, 1)])

    def test_native_worker_signs_with_exact_ids_and_preserves_stock_stacks(self):
        with zipfile.ZipFile(RETAIL) as original:
            compiled = marshal.loads(original.read(SERVICE)[16:])
        native = next(code for code in code_objects(compiled)
                      if code.co_qualname == "SmartAssemblySvc.withdraw_items")

        def threaded(action):
            @functools.wraps(action)
            def synchronous(*args, **kwargs):
                return action(*args, **kwargs)
            return synchronous

        class Service:
            is_online = mock.Mock(return_value=True)
            sui_wallet = SimpleNamespace(validate_wallet_address=mock.Mock(),
                                         sign_transaction=mock.Mock(return_value="native signature"))
            on_withdraw_items_started = mock.Mock()
            on_withdraw_items_completed = mock.Mock()
            _messenger = SimpleNamespace(_public_gateway=object())

        accounts = SimpleNamespace(
            PrepareWithdrawItemsRequest=PrepareWithdrawal, ExecuteWithdrawItemsRequest=ExecuteWithdrawal,
            PrepareWithdrawItemsResponse=object(), ExecuteWithdrawItemsResponse=object(),
        )
        prepare = SimpleNamespace(success=True, data=SimpleNamespace(
            prepared_transaction_attributes=SimpleNamespace(bcs_data_b64_bytes="native payload"),
            prepared_transaction=SimpleNamespace(uuid="native uuid"),
        ))
        send = mock.Mock(side_effect=[prepare, SimpleNamespace(success=True)] * 2)
        identity = SimpleNamespace(Identifier=SimpleNamespace)
        namespace = {
            "SmartAssemblySvc": Service, "threadutils": SimpleNamespace(threaded=threaded),
            "_to_withdraw_item": lambda item: item, "send_request": send,
            "ssu_requests": accounts, "pub_assembly": identity, "pub_genericitem": SimpleNamespace(
                Identifier=SimpleNamespace, Location=SimpleNamespace,
            ),
            "pub_inventory": SimpleNamespace(LocationFlag=SimpleNamespace),
            "pub_genericitemtype": identity, "pub_prep": identity, "logger": logging.getLogger(__name__),
        }
        Service.withdraw_items = threaded(FunctionType(native, namespace))
        adapter._evejs_patch_storage_service(namespace)
        first = StoredItem(845, quantity=1, variant_id=(1 << 62) + 8)
        first._evejs_storage_destination = 100
        second = StoredItem(846, quantity=1, variant_id=(1 << 62) + 8)
        stack = StoredItem(847, type_id=91000, quantity=13, is_singleton=False)
        service = Service()
        service.withdraw_items(100, 66, [first, second, stack], 80)
        request = send.call_args_list[0].args[1]
        self.assertEqual((request.source_container.sequential, request.generic_location.item.sequential,
                          request.generic_location.flag.value), (80, 100, 66))
        self.assertEqual([
            (row.item_type.sequential, row.item.sequential, row.quantity) for row in request.stacks
        ], [(95777, 845, 1), (95777, 846, 1), (91000, 0, 13)])
        execute = send.call_args_list[1].args[1]
        self.assertEqual((execute.prepared_transaction.uuid, execute.signature), ("native uuid", "native signature"))
        self.assertEqual(first.variant_id, (1 << 62) + 8)
        source, success, completed = service.on_withdraw_items_completed.call_args.args
        self.assertEqual((source, success, completed[0]._evejs_storage_destination), (80, True, 100))

        service.withdraw_items(20, 5, [stack], 80)
        native_request = send.call_args_list[2].args[1]
        self.assertEqual((native_request.stacks[0].item.sequential, native_request.stacks[0].quantity), (0, 13))
        self.assertEqual(service.sui_wallet.sign_transaction.call_args.args, ("native payload",))

    def test_exact_descriptor_edits_are_additive_and_archive_patch_is_repeatable(self):
        with zipfile.ZipFile(RETAIL) as original, tempfile.TemporaryDirectory() as scratch:
            archive_path = Path(scratch) / "storage.ccp"
            with zipfile.ZipFile(archive_path, "w") as archive:
                for name, (_, expected) in patch.MEMBERS.items():
                    source = original.read(name)
                    self.assertEqual(hashlib.sha256(source).hexdigest(), expected)
                    archive.writestr(name, source)
                archive.writestr("untouched.pyc", b"bytestream")
            self.assertEqual(patch.inspect_archive(archive_path), "source")
            patch.patch_archive(archive_path)
            first = archive_path.read_bytes()
            patch.patch_archive(archive_path)
            self.assertEqual(archive_path.read_bytes(), first)
            with zipfile.ZipFile(archive_path) as archive:
                self.assertEqual(archive.read("untouched.pyc"), b"bytestream")
                for name, (member, _) in patch.MEMBERS.items():
                    if member not in patch.DESCRIPTOR_CHANGES:
                        continue
                    wrapper = marshal.loads(archive.read(name)[16:])
                    source = original.read(name)
                    code = next(marshal.loads(data) for data in wrapper.co_consts
                                if isinstance(data, bytes) and data != source)
                    filename, path, expected_fields = patch.DESCRIPTOR_CHANGES[member]
                    marker = patch.text_field(1, filename.encode())
                    descriptor = next(data for data in code.co_consts
                                      if isinstance(data, bytes) and data.startswith(marker))
                    group = 4
                    for target in path:
                        descriptor = next(value for number, value, _, _ in patch.descriptor_fields(descriptor)
                                          if number == group and next(patch.descriptor_fields(value))[1] == target.encode())
                        group = 3
                    field_names = {
                        dict((number, value) for number, value, _, _ in patch.descriptor_fields(data))[1].decode()
                        for number, data, _, _ in patch.descriptor_fields(descriptor) if number == 2
                    }
                    self.assertTrue({"item_type", "quantity"} <= field_names if member == "withdraw"
                                    else {"identifier", "quantity", "volume"} <= field_names)
                    self.assertTrue({field[0] for field in expected_fields} <= field_names)
