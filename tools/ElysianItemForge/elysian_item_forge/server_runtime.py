from __future__ import annotations

import re
from pathlib import Path

from elysian_fsd.evejs import server_data_root


# The adapter's manifest module, relative to the EveJS ``server`` directory.
#
# It used to live in ``src/services/inventory``. ``_secondary`` is EveJS's own
# seam for added modules: ``secondaryServiceLoader.js`` only auto-discovers
# files named ``server.js``, so this one stays inert until something requires
# it, and it does not have to be reconciled at the next upstream release.
MANIFEST_RELATIVE_PARTS = (
    "src",
    "_secondary",
    "elysianItems",
    "elysianItemManifest.js",
)

# Releases whose layout was checked against the anchors below.
VERIFIED_EVEJS_RELEASES = ("v0.12.3.1", "v0.12.6", "v0.12.7", "v0.12.7.1")

# Anchors this adapter needs, and how many times each must appear. This
# replaces a whole-file SHA-256 of runtime.js and chatCommands.js, which pinned
# the adapter to one exact build of one exact release: any local edit to either
# file — including the ones an EveJS fork or mod makes — refused the install
# even when every hook site was untouched. These are the sites the patch
# actually writes to, and they are identical across every release above.
_RUNTIME_ITEM_IMPORT = '''const {
  resolveItemByTypeID,
} = require(path.join(__dirname, "../services/inventory/itemTypeRegistry"));
'''
_EFFECT_MARKER = "moduleTypeID: effectState.typeID,"
_PRESENTATION_MARKER = "moduleTypeID: presentationEffectState.typeID,"

_CHAT_ITEM_IMPORT = '''const {
  resolveItemByName,
  resolveItemByTypeID,
} = require("../inventory/itemTypeRegistry");
'''
_CHAT_ALLOWED_COMMAND = '''  "giveitem",
  "create",'''
_CHAT_HELP_COMMAND = '''  "/giveitem <item name|typeID> [amount]",
'''
_CHAT_CREATE_HANDLER = "\nfunction handleCreateItemCommand"
_CHAT_GIVE_ROUTE = '''  if (command === "giveitem" || command === "item") {
    return handleGiveItemCommand(session, argumentText, chatHub, options);
  }
'''

_RUNTIME_ANCHORS: tuple[tuple[str, int, str], ...] = (
    (_RUNTIME_ITEM_IMPORT, 1, "item registry import"),
    (_EFFECT_MARKER, 10, "module special-FX binding"),
    (_PRESENTATION_MARKER, 2, "presentation special-FX binding"),
)
_CHAT_ANCHORS: tuple[tuple[str, int, str], ...] = (
    (_CHAT_ITEM_IMPORT, 1, "item command import"),
    (_CHAT_ALLOWED_COMMAND, 1, "allowed command"),
    (_CHAT_HELP_COMMAND, 1, "help command"),
    (_CHAT_CREATE_HANDLER, 1, "create-item handler"),
    (_CHAT_GIVE_ROUTE, 1, "give-item route"),
)

# Helpers the injected command handler calls. A surviving anchor says the hook
# site is still there; it does not say the functions around it still exist.
_CHAT_REQUIRED_SYMBOLS = (
    "getDockedLocationID",
    "handledResult",
    "grantStationHangarBatchAndSyncSession",
    "resolveItemByTypeID",
)

_MANIFEST_MODULE = r'''"use strict";

// ELYSIAN_ITEM_FORGE_PUBLIC_V1
const fs = require("fs");
const path = require("path");

// Four levels up from server/src/_secondary/elysianItems is the repository
// root, the same depth this module resolved from its old services/inventory
// home.
const ELYSIAN_ITEM_MANIFEST_PATH =
  process.env.EVEJS_GAMESTORE_DATA_DIR
    ? path.resolve(
        process.env.EVEJS_GAMESTORE_DATA_DIR,
        "elysianItems",
        "data.json",
      )
    : path.resolve(
        __dirname,
        "../../../../_local/gameStore/data/elysianItems/data.json",
      );

let cachedMtimeMs = -1;
let cachedItems = Object.freeze([]);
let cachedByTypeID = new Map();

function toPositiveInteger(value, fallback = 0) {
  const numeric = Number(value);
  return Number.isSafeInteger(numeric) && numeric > 0
    ? numeric
    : fallback;
}

function loadManifestItems() {
  let stats = null;
  try {
    stats = fs.statSync(ELYSIAN_ITEM_MANIFEST_PATH);
  } catch (_error) {
    cachedMtimeMs = -1;
    cachedItems = Object.freeze([]);
    cachedByTypeID = new Map();
    return cachedItems;
  }
  if (stats.mtimeMs === cachedMtimeMs) {
    return cachedItems;
  }

  const document = JSON.parse(
    fs.readFileSync(ELYSIAN_ITEM_MANIFEST_PATH, "utf8"),
  );
  const normalized = (Array.isArray(document && document.items)
    ? document.items
    : [])
    .map((entry) => {
      const typeID = toPositiveInteger(entry && entry.typeID);
      const sourceTypeID = toPositiveInteger(entry && entry.sourceTypeID);
      if (typeID <= 0 || sourceTypeID <= 0) {
        return null;
      }
      return Object.freeze({
        ...entry,
        typeID,
        sourceTypeID,
        presentationTypeID: toPositiveInteger(
          entry.presentationTypeID,
          sourceTypeID,
        ),
        grantQuantity: toPositiveInteger(entry.grantQuantity, 1),
      });
    })
    .filter(Boolean)
    .sort((left, right) => left.typeID - right.typeID);

  cachedMtimeMs = stats.mtimeMs;
  cachedItems = Object.freeze(normalized);
  cachedByTypeID = new Map(
    normalized.map((entry) => [entry.typeID, entry]),
  );
  return cachedItems;
}

function listElysianItems() {
  return [...loadManifestItems()];
}

function getElysianItem(typeID) {
  loadManifestItems();
  return cachedByTypeID.get(toPositiveInteger(typeID)) || null;
}

function resolveElysianPresentationTypeID(typeID) {
  const normalizedTypeID = toPositiveInteger(typeID);
  const entry = getElysianItem(normalizedTypeID);
  return entry
    ? entry.presentationTypeID
    : normalizedTypeID;
}

module.exports = {
  ELYSIAN_ITEM_MANIFEST_PATH,
  getElysianItem,
  listElysianItems,
  resolveElysianPresentationTypeID,
};
'''

_MANIFEST_IMPORT = '''const {
  listElysianItems,
} = require("../../_secondary/elysianItems/elysianItemManifest");
'''

_RUNTIME_IMPORT = '''const {
  resolveElysianPresentationTypeID,
} = require(path.join(
  __dirname,
  "../_secondary/elysianItems/elysianItemManifest",
));
// ELYSIAN_ITEM_FORGE_PUBLIC_V1
'''

_COMMAND_HANDLER = r'''
// ELYSIAN_ITEM_FORGE_PUBLIC_V1
function handleElysianItemsCommand(session, chatHub, options) {
  const stationID = Number(getDockedLocationID(session) || 0) || 0;
  if (stationID <= 0) {
    return handledResult(
      chatHub,
      session,
      options,
      "You must be docked before using /elysianitems because the pack may include a ship.",
    );
  }
  const manifestItems = listElysianItems();
  if (manifestItems.length === 0) {
    return handledResult(
      chatHub,
      session,
      options,
      "No active Elysian Item Forge or Serenity pack is installed.",
    );
  }
  const entries = [];
  for (const item of manifestItems) {
    const itemType = resolveItemByTypeID(item.typeID);
    if (!itemType) {
      return handledResult(
        chatHub,
        session,
        options,
        `Elysian item type ${item.typeID} is missing from server authority data.`,
      );
    }
    entries.push({
      itemType,
      quantity: item.grantQuantity || 1,
    });
  }
  const grantResult = grantStationHangarBatchAndSyncSession(
    session,
    stationID,
    entries,
  );
  if (!grantResult.success) {
    return handledResult(
      chatHub,
      session,
      options,
      `Elysian item pack grant failed: ${grantResult.errorMsg || "UNKNOWN_ERROR"}.`,
    );
  }
  return handledResult(
    chatHub,
    session,
    options,
    `Granted all ${entries.length} Elysian items to your station hangar: ${
      manifestItems.map((item) => item.name).join(", ")
    }.`,
  );
}

'''

_ROUTE_ADDITION = '''
  if (command === "elysianitems") {
    return handleElysianItemsCommand(session, chatHub, options);
  }
'''


class ServerRuntimeAdapterError(RuntimeError):
    pass


def _eol_agnostic(literal: str) -> re.Pattern[str]:
    """Match a literal block whatever line endings the target file uses.

    EveJS source is mixed CRLF/LF, sometimes within one file, and the endings
    are load-bearing: a tool that normalises a whole file flattens the minority
    convention on thousands of lines the patch never touched. Matching either
    ending here means the adapter only ever splices text in, and every line it
    does not touch keeps its own bytes.
    """
    return re.compile(
        "".join(
            r"\r?\n" if piece == "\n" else re.escape(piece)
            for piece in re.split(r"(\n)", literal)
            if piece
        )
    )


def _matches(text: str, literal: str) -> list[re.Match[str]]:
    return list(_eol_agnostic(literal).finditer(text))


def _verify_anchors(
    text: str,
    anchors: tuple[tuple[str, int, str], ...],
    source_label: str,
) -> None:
    problems = [
        f"{label} (expected {expected}, found {len(_matches(text, literal))})"
        for literal, expected, label in anchors
        if len(_matches(text, literal)) != expected
    ]
    if problems:
        raise ServerRuntimeAdapterError(
            f"{source_label} does not match the Elysian adapter's hook-site "
            "layout, verified against EveJS "
            + " and ".join(VERIFIED_EVEJS_RELEASES)
            + ": "
            + "; ".join(problems)
        )


def _verify_symbols(
    text: str,
    symbols: tuple[str, ...],
    source_label: str,
) -> None:
    missing = [symbol for symbol in symbols if symbol not in text]
    if missing:
        raise ServerRuntimeAdapterError(
            f"{source_label} is missing helpers the Elysian command handler "
            "calls: " + ", ".join(missing)
        )


def _local_newline(matched: str, *, trailing: bool = True) -> str:
    """The line ending the matched text itself carries, at the splice point."""
    if trailing:
        return "\r\n" if matched.endswith("\r\n") else "\n"
    return "\r\n" if matched.startswith("\r\n") else "\n"


def _replace_once(
    text: str,
    literal: str,
    build: "callable[[str], str]",
    label: str,
) -> str:
    found = _matches(text, literal)
    if len(found) != 1:
        raise ServerRuntimeAdapterError(
            f"Public EveJS server adapter expected one {label} marker; "
            f"found {len(found)}."
        )
    match = found[0]
    return text[: match.start()] + build(match.group(0)) + text[match.end() :]


def _append_block(matched: str, block: str) -> str:
    """Emit the matched text, then a block in that text's own line ending."""
    newline = _local_newline(matched)
    return matched + block.replace("\n", newline)


def _insert_line_after_first(matched: str, line: str) -> str:
    """Insert one line after the matched block's first line."""
    index = matched.find("\n")
    newline = "\r\n" if index > 0 and matched[index - 1] == "\r" else "\n"
    head = matched[: index + 1]
    return head + line + newline + matched[index + 1 :]


def _prepend_block(matched: str, block: str) -> str:
    """The matched text starts with a newline; emit it, then the block."""
    newline = _local_newline(matched, trailing=False)
    return (
        newline
        + block.replace("\n", newline)
        + matched[len(newline) :]
    )


def _dominant_newline(text: str) -> str:
    crlf = text.count("\r\n")
    return "\r\n" if crlf >= text.count("\n") - crlf else "\n"


def _patch_runtime(payload: bytes) -> bytes:
    text = payload.decode("utf-8")
    if (
        "resolveElysianPresentationTypeID" in text
        and "ELYSIAN_ITEM_FORGE_PUBLIC_V1" in text
    ):
        return payload
    _verify_anchors(text, _RUNTIME_ANCHORS, "server/src/space/runtime.js")
    text = _replace_once(
        text,
        _RUNTIME_ITEM_IMPORT,
        lambda matched: _append_block(matched, _RUNTIME_IMPORT),
        "item registry import",
    )
    text = text.replace(
        _EFFECT_MARKER,
        "moduleTypeID: resolveElysianPresentationTypeID(effectState.typeID),",
    )
    text = text.replace(
        _PRESENTATION_MARKER,
        "moduleTypeID: resolveElysianPresentationTypeID("
        "presentationEffectState.typeID),",
    )
    return text.encode("utf-8")


def _patch_chat_commands(payload: bytes) -> bytes:
    text = payload.decode("utf-8")
    if (
        "function handleElysianItemsCommand" in text
        and 'command === "elysianitems"' in text
        and "ELYSIAN_ITEM_FORGE_PUBLIC_V1" in text
    ):
        return payload
    label = "server/src/services/chat/chatCommands.js"
    _verify_anchors(text, _CHAT_ANCHORS, label)
    _verify_symbols(text, _CHAT_REQUIRED_SYMBOLS, label)
    text = _replace_once(
        text,
        _CHAT_ITEM_IMPORT,
        lambda matched: _append_block(matched, _MANIFEST_IMPORT),
        "item command import",
    )
    text = _replace_once(
        text,
        _CHAT_ALLOWED_COMMAND,
        lambda matched: _insert_line_after_first(
            matched, '  "elysianitems",'
        ),
        "allowed command",
    )
    text = _replace_once(
        text,
        _CHAT_HELP_COMMAND,
        lambda matched: _append_block(matched, '  "/elysianitems",\n'),
        "help command",
    )
    text = _replace_once(
        text,
        _CHAT_CREATE_HANDLER,
        lambda matched: _prepend_block(matched, _COMMAND_HANDLER),
        "create-item handler",
    )
    text = _replace_once(
        text,
        _CHAT_GIVE_ROUTE,
        lambda matched: _append_block(matched, _ROUTE_ADDITION),
        "give-item route",
    )
    return text.encode("utf-8")


def manifest_module_path(server_root: Path) -> Path:
    return Path(server_root).resolve().joinpath(*MANIFEST_RELATIVE_PARTS)


def is_public_evejs_server(server_root: Path) -> bool:
    data_root = server_data_root(server_root)
    return (
        data_root.parent.name.casefold() == "gamestore"
        and data_root.parent.parent.name.casefold() == "_local"
    )


def build_server_runtime_payloads(server_root: Path) -> dict[Path, bytes]:
    server_root = Path(server_root).resolve()
    manifest_target = manifest_module_path(server_root)
    if not is_public_evejs_server(server_root):
        if not manifest_target.is_file():
            raise ServerRuntimeAdapterError(
                "This server layout has no Elysian item-manifest runtime adapter."
            )
        return {}

    runtime_target = server_root / "src" / "space" / "runtime.js"
    chat_target = (
        server_root / "src" / "services" / "chat" / "chatCommands.js"
    )
    if not runtime_target.is_file() or not chat_target.is_file():
        raise ServerRuntimeAdapterError(
            "The public EveJS runtime or chat command source is missing."
        )
    chat_payload = chat_target.read_bytes()
    manifest_newline = _dominant_newline(chat_payload.decode("utf-8"))
    return {
        runtime_target: _patch_runtime(runtime_target.read_bytes()),
        chat_target: _patch_chat_commands(chat_payload),
        manifest_target: _MANIFEST_MODULE.replace(
            "\n", manifest_newline
        ).encode("utf-8"),
    }


def server_runtime_issues(server_root: Path) -> list[str]:
    try:
        build_server_runtime_payloads(server_root)
        return []
    except (OSError, UnicodeError, ServerRuntimeAdapterError) as exc:
        return [str(exc)]
