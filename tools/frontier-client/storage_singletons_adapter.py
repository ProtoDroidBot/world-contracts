"""Preserve 3712181 Smart Storage module identity in the native signed flows."""


def _evejs_install_storage_singletons(namespace, member):
    if member == "messenger":
        _evejs_patch_storage_messenger(namespace)
    elif member == "inventory":
        _evejs_patch_storage_inventory(namespace)
    else:
        _evejs_patch_storage_service(namespace)


def _evejs_storage_read_varint(data, offset):
    value = 0
    for shift in range(0, 70, 7):
        byte = data[offset]
        offset += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, offset
    raise ValueError("Invalid Smart Storage protobuf varint")


def _evejs_storage_write_varint(value):
    data = bytearray()
    while value > 127:
        data.append((value & 127) | 128)
        value >>= 7
    data.append(value)
    return bytes(data)


def _evejs_storage_inventory_metadata(attrs):
    singleton = getattr(attrs, "singleton", None)
    variant_id = getattr(attrs, "variant_id", None)
    if singleton is not None and variant_id is not None:
        return singleton, variant_id

    # The installed client can decode gateway messages using the retail
    # descriptor pool. Its protobuf classes keep the additional fields on wire.
    serialize = getattr(attrs, "SerializeToString", None)
    if serialize is None:
        return bool(singleton), variant_id or 0
    data = serialize()
    offset = 0
    while offset < len(data):
        tag, offset = _evejs_storage_read_varint(data, offset)
        wire_type = tag & 7
        if wire_type == 0:
            value, offset = _evejs_storage_read_varint(data, offset)
            if tag >> 3 == 4:
                singleton = bool(value)
            elif tag >> 3 == 5:
                variant_id = value
        elif wire_type == 2:
            length, offset = _evejs_storage_read_varint(data, offset)
            offset += length
        elif wire_type == 5:
            offset += 4
        elif wire_type == 1:
            offset += 8
        else:
            raise ValueError("Unexpected wire type in Smart Storage item attributes")
    return bool(singleton), variant_id or 0


def _evejs_storage_withdraw_item_id(stack, item_id):
    if hasattr(stack, "item"):
        stack.item.sequential = item_id
        return
    # Stack.item is field 3, a GenericItem.Identifier with sequential field 1.
    identifier = b"\x08" + _evejs_storage_write_varint(item_id)
    stack.MergeFromString(b"\x1a" + _evejs_storage_write_varint(len(identifier)) + identifier)


def _evejs_patch_storage_messenger(namespace):
    messenger = namespace["AssemblyMessenger"]
    requests = namespace["ssu_requests"]
    send_request = namespace["send_request"]
    inventory_item = namespace["InventoryItem"]
    logger = namespace["logger"]

    def get_inventory_for_ssu(self, character_id, ssu_item_id):
        request = requests.GetInventoryRequest()
        request.storage_unit.sequential = ssu_item_id
        request.inventory_owner.sequential = character_id
        response = send_request(self._public_gateway, request, requests.GetInventoryResponse)
        if not response.success:
            return None
        rows = []
        for item in response.data.items:
            try:
                attrs = item.attributes
                singleton, variant_id = _evejs_storage_inventory_metadata(attrs)
                row = inventory_item.from_jsonable({
                    "item_id": item.identifier.sequential,
                    "type_id": attrs.identifier.sequential,
                    "quantity": attrs.quantity,
                    "is_singleton": singleton,
                })
                if variant_id:
                    row.variant_id = variant_id
                if singleton:
                    row._evejs_ssu_unit_volume = attrs.volume
                rows.append(row)
            except Exception:
                logger.exception("Unable to decode an inventory row for Smart Storage Unit %s", ssu_item_id)
        return rows

    messenger.get_inventory_for_ssu = get_inventory_for_ssu


def _evejs_patch_storage_inventory(namespace):
    import logging

    inventory = namespace["SmartStorageUnitInventory"]
    row_type = namespace["StorageInventoryItem"]
    original_get_items = inventory._GetItems
    original_get_field = row_type.__getitem__
    original_drop = inventory.OnDropData
    logger = logging.getLogger(__name__)
    user_error = namespace["UserError"]
    app_const = namespace["appConst"]

    def get_field(self, index):
        if index == app_const.ixItemID and self.itemID is not None:
            return self.itemID
        return original_get_field(self, index)

    def get_items(self):
        controller = self.smart_storage_controller
        items = controller.items
        if not any(item.is_singleton for item in items):
            return original_get_items(self)
        rows = []
        modules = []
        for item in items:
            try:
                unit_volume = getattr(item, "_evejs_ssu_unit_volume", None)
                row = row_type(
                    item.type_id, item.quantity, item.is_singleton,
                    controller.assembly_owner_id, self.locationFlag, controller.assembly_id,
                    controller.is_owner, item.variant_id,
                    controller.unit_volume(item) if unit_volume is None else unit_volume,
                )
                if item.is_singleton:
                    row.item.itemID = item.item_id
                    modules.append(row)
                rows.append(row)
            except Exception:
                logger.exception("Unable to display an item in Smart Storage Unit %s", controller.assembly_id)
        try:
            from neotype.client import variantdetails
            variantdetails.ensure_loaded_for_items(modules)
        except Exception:
            logger.exception("Unable to load stats for modules in Smart Storage Unit %s", controller.assembly_id)
        return rows

    def is_unit_module(item):
        if item.categoryID != app_const.categoryModule or not item.itemID:
            return False
        from neotype.client import variantdetails
        variantdetails.ensure_loaded_for_items((item,))
        details = variantdetails.get_details(item.itemID)
        return bool(details and details.get("quantity_kind") == "discrete"
                    and details.get("quantity") == 1)

    def on_drop(self, nodes):
        items = [node.item for node in nodes if hasattr(node, "item")]
        singletons = [item for item in items if item[app_const.ixSingleton]]
        if not singletons:
            return original_drop(self, nodes)
        controller = self.smart_storage_controller
        if not controller.is_online():
            raise user_error("SmartStorageOffline")
        try:
            authorized = all(is_unit_module(item) for item in singletons)
        except Exception:
            logger.exception("Unable to validate the selected Smart Storage module")
            authorized = False
        if not authorized:
            raise user_error("SmartDeployableDoesNotAcceptSingleton", name="Smart storage unit")
        namespace["check_items_owned"](items, namespace_session().charid)
        # A unit singleton cannot be split. Require the entire selected set to fit.
        capacity = self.GetCapacity()
        volume = sum(namespace["GetItemVolume"](item) for item in items)
        available = capacity.capacity - capacity.used
        if volume > available:
            raise user_error("NotEnoughCargoSpace", {"available": available, "volume": volume})
        return controller.on_drop_items(items, None)

    def namespace_session():
        import builtins
        return namespace.get("session", getattr(builtins, "session", None))

    row_type.__getitem__ = get_field
    inventory._GetItems = get_items
    inventory.OnDropData = on_drop


def _evejs_patch_storage_service(namespace):
    from copy import copy
    from types import FunctionType

    service = namespace["SmartAssemblySvc"]
    original = service.withdraw_items
    worker = original.__wrapped__
    to_inventory_item = namespace["_to_withdraw_item"]
    send_request = namespace["send_request"]
    request_type = namespace["ssu_requests"].PrepareWithdrawItemsRequest

    def withdraw_items(self, destination_id, destination_flag, items, assembly_id):
        if not any(getattr(item, "is_singleton", getattr(item, "singleton", False)) for item in items):
            return original(self, destination_id, destination_flag, items, assembly_id)
        selected = [to_inventory_item(item) for item in items]
        exact = {}
        for index, item in enumerate(selected):
            if item.is_singleton:
                if not isinstance(item.item_id, int) or item.item_id <= 0:
                    raise namespace["UserError"]("SmartDeployableDoesNotAcceptSingleton",
                                                 name="Smart storage unit")
                exact[index] = item.item_id
                # The native worker builds the item-type key before calling
                # send_request. The physical ID and type identify this unit.
                selected[index] = copy(item)
                selected[index].variant_id = None
                selected[index].quantity = 1
        if not exact:
            return original(self, destination_id, destination_flag, items, assembly_id)

        def send_exact_request(gateway, request, response_type):
            if isinstance(request, request_type):
                for index, item_id in exact.items():
                    _evejs_storage_withdraw_item_id(request.stacks[index], item_id)
            return send_request(gateway, request, response_type)

        # Each worker owns its request builder. Both prepare/execute and signing
        # remain stock, including concurrent withdrawals of the same module type.
        exact_globals = {**worker.__globals__, "send_request": send_exact_request}
        exact_worker = FunctionType(worker.__code__, exact_globals, worker.__name__,
                                    worker.__defaults__, worker.__closure__)
        return namespace["threadutils"].threaded(exact_worker)(
            self, destination_id, destination_flag, selected, assembly_id,
        )

    service.withdraw_items = withdraw_items
