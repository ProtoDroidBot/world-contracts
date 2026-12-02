from __future__ import annotations

from dataclasses import dataclass

from .catalog import ClientCatalog
from .models import ItemPack


# inventorycommon.typeHelpers.GetIcon routes type IDs >= 350000 through the
# legacy DUST icon table instead of iconIDs.fsdbinary. Custom EVE item types
# must therefore remain below that boundary if their normal inventory icons
# are expected to resolve. Build 3444265 has no type rows in this range.
TYPE_RANGE = range(340_000, 350_000)
ICON_RANGE = range(900_000, 1_000_000)
MESSAGE_RANGE = range(2_000_000, 3_000_000)
CLIENT_DUST_TYPE_MIN = 350_000


class AllocationError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class AllocationSummary:
    type_ids: dict[str, int]
    icon_ids: dict[str, int]
    message_ids: dict[str, tuple[int, int]]


def _next_free(used: set[int], allowed: range) -> int:
    for value in allowed:
        if value not in used:
            used.add(value)
            return value
    raise AllocationError(f"ID range {allowed.start}-{allowed.stop - 1} is exhausted")


def allocate_pack(pack: ItemPack, catalog: ClientCatalog, existing_messages: set[int] | None = None) -> AllocationSummary:
    used_types = set(catalog.types)
    used_icons = set(catalog.icons)
    used_messages = set(existing_messages or ())
    for item in pack.items:
        if item.target_type_id is not None:
            if item.target_type_id in catalog.types or item.target_type_id not in TYPE_RANGE:
                raise AllocationError(f"Type ID collision or out-of-range allocation: {item.target_type_id}")
            used_types.add(item.target_type_id)
        if item.native_icon_id is not None:
            if item.native_icon_id not in catalog.icons:
                raise AllocationError(
                    f"Native icon ID does not exist in this client: {item.native_icon_id}"
                )
        elif not item.inherit_no_icon and item.target_icon_id is not None:
            if item.target_icon_id in catalog.icons or item.target_icon_id not in ICON_RANGE:
                raise AllocationError(f"Icon ID collision or out-of-range allocation: {item.target_icon_id}")
            used_icons.add(item.target_icon_id)
        for value in (item.name_message_id, item.description_message_id):
            if value is not None:
                if value in (existing_messages or set()) or value not in MESSAGE_RANGE:
                    raise AllocationError(f"Message ID collision or out-of-range allocation: {value}")
                used_messages.add(value)

    for item in sorted(pack.items, key=lambda value: value.item_id):
        item.target_type_id = item.target_type_id or _next_free(used_types, TYPE_RANGE)
        if item.native_icon_id is None and not item.inherit_no_icon:
            item.target_icon_id = item.target_icon_id or _next_free(used_icons, ICON_RANGE)
        item.name_message_id = item.name_message_id or _next_free(used_messages, MESSAGE_RANGE)
        item.description_message_id = item.description_message_id or _next_free(used_messages, MESSAGE_RANGE)

    return AllocationSummary(
        {item.item_id: int(item.target_type_id) for item in pack.items},
        {
            item.item_id: int(item.effective_icon_id)
            for item in pack.items
            if item.effective_icon_id is not None
        },
        {
            item.item_id: (int(item.name_message_id), int(item.description_message_id))
            for item in pack.items
        },
    )
