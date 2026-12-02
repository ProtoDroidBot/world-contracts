from __future__ import annotations

import pickle
import pickletools
from pathlib import Path
from typing import Any

from elysian_fsd.resource_index import ResourceIndex, ResourceRecord

from .models import ItemPack


def localization_records(index: ResourceIndex) -> list[ResourceRecord]:
    return [
        record
        for record in index.records
        if record.logical_path.casefold().startswith("res:/localizationfsd/localization_fsd_")
        and record.logical_path.casefold().endswith(".pickle")
        and not record.logical_path.casefold().endswith("_main.pickle")
    ]


def read_language_payload(payload: bytes) -> tuple[str, dict[int, Any]]:
    language, messages = pickle.loads(payload, encoding="bytes")
    if isinstance(language, bytes):
        language = language.decode("ascii")
    if not isinstance(messages, dict):
        raise TypeError("Localization pickle did not contain a message dictionary")
    return str(language), messages


def localization_pickle_globals(payload: bytes) -> tuple[str, ...]:
    """Return every global reference used by a localization pickle.

    Both legacy protocol-0 and Frontier protocol-4 language pickles contain
    primitive values only. Keep the client's whitelistpickle boundary when
    writing either format.
    """

    return tuple(
        str(argument)
        for opcode, argument, _position in pickletools.genops(payload)
        if opcode.name in {"GLOBAL", "STACK_GLOBAL"}
    )


def _protocol_zero_unicode(value: str) -> bytes:
    # This is the primitive UNICODE encoding used by Python's protocol-0
    # pickler. It creates no memo or GLOBAL references and preserves the legacy
    # format without reserializing existing byte strings through reducers.
    escaped = value.replace("\\", "\\u005c")
    escaped = escaped.replace("\0", "\\u0000")
    escaped = escaped.replace("\n", "\\u000a")
    escaped = escaped.replace("\r", "\\u000d")
    escaped = escaped.replace("\x1a", "\\u001a")
    return pickle.UNICODE + escaped.encode("raw-unicode-escape") + b"\n"


def _protocol_zero_message(message_id: int, text: str) -> bytes:
    # The messages dictionary is still on the pickle stack immediately before
    # the root tuple's final TUPLE/STOP opcodes. Push key + value, then SETITEM.
    return (
        pickle.INT
        + str(int(message_id)).encode("ascii")
        + b"\n"
        + pickle.MARK
        + _protocol_zero_unicode(text)
        + pickle.NONE
        + pickle.NONE
        + pickle.TUPLE
        + pickle.SETITEM
    )


def patch_language_payload(payload: bytes, pack: ItemPack) -> bytes:
    source_globals = localization_pickle_globals(payload)
    if source_globals:
        raise ValueError(
            "Localization source contains client-whitelist global references: "
            + ", ".join(source_globals)
        )
    language, messages = read_language_payload(payload)
    additions: dict[int, str] = {}
    for item in pack.items:
        if item.name_message_id is None or item.description_message_id is None:
            raise ValueError(f"{item.name} does not have localization IDs")
        if (
            item.name_message_id in messages or item.name_message_id in additions
            or item.description_message_id in messages or item.description_message_id in additions
            or item.name_message_id == item.description_message_id
        ):
            raise ValueError(f"{item.name} localization ID collides with client data")
        translated = item.translations.get(language, {})
        additions[item.name_message_id] = translated.get("name") or item.name
        additions[item.description_message_id] = translated.get("description") or item.description
    if payload.startswith(pickle.PROTO):
        # Frontier uses protocol 4, including FRAME and MEMOIZE opcodes: byte
        # splicing would invalidate frame lengths and dictionary memo indexes.
        # Preserve the source protocol and every existing message tuple.
        protocol = payload[1]
        language_value, original_messages = pickle.loads(payload, encoding="bytes")
        updated = dict(original_messages)
        updated.update({key: (text, None, None) for key, text in additions.items()})
        patched = pickle.dumps((language_value, updated), protocol=protocol)
    else:
        if not payload.endswith(pickle.TUPLE + pickle.STOP):
            raise ValueError("Localization pickle does not end with the expected protocol-0 root tuple")
        encoded = b"".join(_protocol_zero_message(key, text) for key, text in additions.items())
        patched = payload[:-2] + encoded + payload[-2:]
    globals_used = localization_pickle_globals(patched)
    if globals_used:
        raise ValueError(
            "Patched localization contains client-whitelist global references: "
            + ", ".join(globals_used)
        )
    return patched


def used_message_ids(index: ResourceIndex) -> set[int]:
    english = next(
        (
            record
            for record in localization_records(index)
            if record.logical_path.casefold().endswith("_en-us.pickle")
        ),
        None,
    )
    if not english:
        return set()
    _language, messages = read_language_payload(index.read(english))
    return {int(key) for key in messages if isinstance(key, int)}
