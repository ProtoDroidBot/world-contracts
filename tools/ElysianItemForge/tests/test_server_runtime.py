from __future__ import annotations

import unittest

from elysian_item_forge import server_runtime


# A line no anchor covers, used to prove an untouched line keeps its ending.
RUNTIME_UNTOUCHED = "// a line the adapter must not touch"
CHAT_UNTOUCHED = "  grantStationHangarBatchAndSyncSession,"

RUNTIME_SOURCE = (
    'const {\n'
    '  resolveItemByTypeID,\n'
    '} = require(path.join(__dirname, "../services/inventory/itemTypeRegistry"));\n'
    + "".join(
        "moduleTypeID: effectState.typeID,\n" for _ in range(10)
    )
    + "".join(
        "moduleTypeID: presentationEffectState.typeID,\n" for _ in range(2)
    )
    + RUNTIME_UNTOUCHED
    + "\n"
).encode("utf-8")

CHAT_SOURCE = b"""const {
  resolveItemByName,
  resolveItemByTypeID,
} = require("../inventory/itemTypeRegistry");
const helpers = {
  getDockedLocationID,
  handledResult,
  grantStationHangarBatchAndSyncSession,
};
const ALLOWED = [
  "giveitem",
  "create",
];
const HELP = [
  "/giveitem <item name|typeID> [amount]",
];
function handleCreateItemCommand() {}
function route(command, session, argumentText, chatHub, options) {
  if (command === "giveitem" || command === "item") {
    return handleGiveItemCommand(session, argumentText, chatHub, options);
  }
}
"""


def line_endings(payload: bytes) -> tuple[int, int]:
    """(CRLF count, bare LF count) — the only honest way to read EOL damage."""
    crlf = payload.count(b"\r\n")
    return crlf, payload.count(b"\n") - crlf


class PublicServerRuntimeAdapterTests(unittest.TestCase):
    def test_runtime_patch_is_anchored_and_idempotent(self) -> None:
        result = server_runtime._patch_runtime(RUNTIME_SOURCE)
        self.assertEqual(
            result.count(
                b"resolveElysianPresentationTypeID(effectState.typeID)"
            ),
            10,
        )
        self.assertEqual(
            result.count(
                b"resolveElysianPresentationTypeID("
                b"presentationEffectState.typeID)"
            ),
            2,
        )
        self.assertIn(b"ELYSIAN_ITEM_FORGE_PUBLIC_V1", result)
        self.assertIn(b"_secondary/elysianItems/elysianItemManifest", result)
        self.assertEqual(server_runtime._patch_runtime(result), result)

    def test_chat_patch_registers_batch_grant_command(self) -> None:
        result = server_runtime._patch_chat_commands(CHAT_SOURCE)
        self.assertIn(b'"elysianitems"', result)
        self.assertIn(b"function handleElysianItemsCommand", result)
        self.assertIn(b"grantStationHangarBatchAndSyncSession", result)
        self.assertIn(
            b'require("../../_secondary/elysianItems/elysianItemManifest")',
            result,
        )
        self.assertEqual(
            server_runtime._patch_chat_commands(result),
            result,
        )

    def test_a_changed_hook_site_is_refused_by_name(self) -> None:
        broken = RUNTIME_SOURCE.replace(
            b"moduleTypeID: effectState.typeID,\n", b"", 1
        )
        with self.assertRaises(
            server_runtime.ServerRuntimeAdapterError
        ) as caught:
            server_runtime._patch_runtime(broken)
        self.assertIn("module special-FX binding", str(caught.exception))
        self.assertIn("expected 10, found 9", str(caught.exception))

    def test_a_missing_helper_is_refused_by_name(self) -> None:
        stripped = CHAT_SOURCE.replace(
            b"  grantStationHangarBatchAndSyncSession,\n", b""
        )
        with self.assertRaises(
            server_runtime.ServerRuntimeAdapterError
        ) as caught:
            server_runtime._patch_chat_commands(stripped)
        self.assertIn(
            "grantStationHangarBatchAndSyncSession", str(caught.exception)
        )

    def test_a_minority_line_ending_survives_the_patch(self) -> None:
        """The real EveJS files are mixed CRLF/LF, and the endings are
        load-bearing. A whole-file rewrite flattens the minority convention
        silently, so this pins one untouched LF line inside a CRLF file."""
        for patch, source, untouched in (
            (server_runtime._patch_runtime, RUNTIME_SOURCE, RUNTIME_UNTOUCHED),
            (server_runtime._patch_chat_commands, CHAT_SOURCE, CHAT_UNTOUCHED),
        ):
            with self.subTest(patch=patch.__name__):
                line = untouched.encode("utf-8")
                crlf = source.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
                self.assertEqual(crlf.count(line + b"\r\n"), 1)
                payload = crlf.replace(line + b"\r\n", line + b"\n")
                result = patch(payload)
                self.assertIn(
                    line + b"\n",
                    result,
                    "the minority LF line was flattened to CRLF",
                )
                self.assertNotIn(line + b"\r\n", result)

    def test_a_uniform_file_stays_uniform(self) -> None:
        """Inserted lines take the convention of the line they follow."""
        for patch, source in (
            (server_runtime._patch_runtime, RUNTIME_SOURCE),
            (server_runtime._patch_chat_commands, CHAT_SOURCE),
        ):
            with self.subTest(patch=patch.__name__):
                lf = source.replace(b"\r\n", b"\n")
                self.assertNotIn(b"\r\n", patch(lf))

                crlf = lf.replace(b"\n", b"\r\n")
                result = patch(crlf)
                self.assertEqual(
                    line_endings(result)[1],
                    0,
                    "an inserted line introduced a bare LF into a CRLF file",
                )


if __name__ == "__main__":
    unittest.main()
