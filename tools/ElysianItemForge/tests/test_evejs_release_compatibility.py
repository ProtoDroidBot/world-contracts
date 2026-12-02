"""Check the runtime adapter against a real EveJS tree, when one is available.

The rest of the suite patches synthetic sources, which proves the mechanism but
cannot tell you whether a released EveJS still has the hook sites the adapter
expects. That question is what `VERIFIED_EVEJS_RELEASES` claims to answer, and
until now it was answered by hand at each release and then written down.

Point `EVEJS_VERIFY_ROOT` at an EveJS repository root to check it:

    EVEJS_VERIFY_ROOT=C:/EveJS python -m pytest

Nothing is written. The adapter builds the patched bytes in memory, and these
compare them against the files on disk. Without the variable the checks skip,
so a normal run does not need a client or a server tree.
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path

from elysian_item_forge.server_runtime import (
    VERIFIED_EVEJS_RELEASES,
    build_server_runtime_payloads,
    is_public_evejs_server,
    manifest_module_path,
)

_ROOT = os.environ.get("EVEJS_VERIFY_ROOT")
_SERVER = Path(_ROOT).resolve() / "server" if _ROOT else None

# The patch footprint, identical on every release verified so far. A release
# that still matches every anchor but produces a different number of changed
# lines has moved something the adapter did not expect to be near.
_EXPECTED_CHANGED_LINES = {
    "runtime.js": 31,
    "chatCommands.js": 69,
}


def _changed_lines(before: bytes, after: bytes) -> int:
    import difflib

    return sum(
        1
        for line in difflib.ndiff(
            before.decode("utf-8").splitlines(keepends=True),
            after.decode("utf-8").splitlines(keepends=True),
        )
        if line[0] in "+-"
    )


def _line_endings(payload: bytes) -> tuple[int, int]:
    crlf = payload.count(b"\r\n")
    return crlf, payload.count(b"\n") - crlf


@unittest.skipUnless(
    _SERVER is not None and _SERVER.is_dir(),
    "set EVEJS_VERIFY_ROOT to an EveJS repository root to run these",
)
class ReleaseCompatibilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.server = _SERVER
        self.payloads = build_server_runtime_payloads(self.server)

    def test_the_tree_is_a_public_evejs_layout(self) -> None:
        self.assertTrue(is_public_evejs_server(self.server))

    def test_every_hook_site_is_present(self) -> None:
        # build_server_runtime_payloads raises by name and count when an anchor
        # has moved, so reaching here at all is the check. This states what the
        # patch is expected to produce.
        self.assertIn(manifest_module_path(self.server), self.payloads)
        patched = {
            path.name for path in self.payloads if path.name.endswith(".js")
        }
        self.assertIn("runtime.js", patched)
        self.assertIn("chatCommands.js", patched)

    def test_the_patch_footprint_has_not_moved(self) -> None:
        for path, after in self.payloads.items():
            expected = _EXPECTED_CHANGED_LINES.get(path.name)
            if expected is None:
                continue
            with self.subTest(file=path.name):
                self.assertEqual(_changed_lines(path.read_bytes(), after), expected)

    def test_no_line_the_patch_does_not_touch_is_re_encoded(self) -> None:
        # EveJS source is mixed CRLF/LF within single files and its own
        # eol-guard rejects a wholesale re-encoding. Inserted lines take the
        # ending of the line they follow, so the bare-LF count cannot move.
        for path, after in self.payloads.items():
            if not path.is_file():
                continue
            with self.subTest(file=path.name):
                _, before_lf = _line_endings(path.read_bytes())
                _, after_lf = _line_endings(after)
                self.assertEqual(before_lf, after_lf)

    def test_this_release_is_one_the_adapter_claims_to_support(self) -> None:
        # A tree that patches cleanly but is not on the list means somebody
        # verified a release and did not record it; the refusal messages quote
        # this list, so it has to stay true.
        package = Path(self.server).parent / "package.json"
        if not package.is_file():
            self.skipTest("no package.json to read a version from")
        import json

        version = json.loads(package.read_text("utf-8")).get("version")
        self.assertIn(f"v{version}", VERIFIED_EVEJS_RELEASES)


if __name__ == "__main__":
    unittest.main()
