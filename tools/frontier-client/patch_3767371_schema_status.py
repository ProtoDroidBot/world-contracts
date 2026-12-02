#!/usr/bin/env python3
"""Refresh open Schema actions when a Frontier 3767371 assembly changes state."""

import argparse
import hashlib
import importlib.util
import inspect
import marshal
from pathlib import Path
import sys
from types import CodeType
from zipfile import BadZipFile, ZipFile

from patch_frontier_features import rewrite_archive


BUILD = 3767371
MEMBER = "frontier/industry/client/ui/page.pyc"
SOURCE_SHA256 = "83be028fe50165a792a7472411e8c3c1b77ea0fbfb7f865dfe0abb8def16751a"
ORIGINAL_SENTINEL = b"EVEJS_3767371_SCHEMA_STATUS_ORIGINAL"
ADAPTER_SENTINEL = b"EVEJS_3767371_SCHEMA_STATUS_ADAPTER"


def _evejs_install_schema_status(namespace):
    import logging

    logger = logging.getLogger(__name__)
    page_type = namespace["IndustryFacilityPage"]
    original_on_online_state_changed = page_type._on_online_state_changed

    def _on_online_state_changed(self):
        original_on_online_state_changed(self)

        # The native page already subscribes to the facility's status signal.
        # Refresh hovered Schema actions in place so focus and filters survive.
        try:
            panel = self._selection_panel
            if panel is None or panel.destroyed or not panel.display:
                return
            cards = panel.focus_cards()
        except Exception:
            logger.exception("Could not find visible Schema cards for a status refresh")
            return

        for card in cards:
            try:
                if card.hovered:
                    card._update_cta_button()
            except Exception:
                logger.exception("Could not refresh a Schema card after an assembly status change")

    page_type._on_online_state_changed = _on_online_state_changed


def _evejs_install_chemistry_schema_status(namespace):
    logger = namespace["logger"]
    page_type = namespace["RecipePage"]
    original_on_assembly_state_changed = page_type._on_assembly_state_changed

    def refresh_selection(self, panel):
        recipes = tuple(self._controller.recipes)
        if not recipes or recipes == self._evejs_schema_catalog:
            panel._construct_content()
            return

        replacement = namespace["RecipeSelectionPanel"](
            parent=self._main,
            align=namespace["Align"].CENTER_STRETCH_VERTICAL,
            width=namespace["_SELECTION_COLUMN_WIDTH"],
            padBottom=namespace["_SELECTION_COLUMN_PAD_BOTTOM"],
            controller=self._controller,
            on_view_production=self._view_production,
            display=panel.display,
        )
        if self.destroyed or panel.destroyed:
            replacement.Close()
            return
        self._selection_panel = replacement
        self._evejs_schema_catalog = recipes

        try:
            selected = panel._selected_tab_id
            if selected is not None and replacement._group_tabs.GetTabByID(selected):
                replacement._group_tabs.SelectByID(selected)
        except Exception:
            logger.debug("Could not restore the Digital Chemistry Schema category", exc_info=True)
        try:
            if panel._search_filter.text:
                replacement._search_filter.SetValue(panel._search_filter.text)
        except Exception:
            logger.debug("Could not restore the Digital Chemistry Schema search", exc_info=True)
        try:
            panel.Close()
        except Exception:
            logger.exception("Could not close the previous Digital Chemistry Schema panel")

    def reload_schema(self):
        try:
            while self._evejs_schema_reload_pending and not self.destroyed:
                self._evejs_schema_reload_pending = False
                panel = self._selection_panel
                if panel is None or panel.destroyed:
                    return
                try:
                    if not hasattr(self, "_evejs_schema_catalog"):
                        self._evejs_schema_catalog = tuple(self._controller.recipes)
                    self._controller.load()
                except Exception:
                    logger.exception("Could not reload Digital Chemistry recipes after an assembly status change")
                    continue
                if self._evejs_schema_reload_pending:
                    continue
                if not self.destroyed and not panel.destroyed and panel is self._selection_panel:
                    try:
                        refresh_selection(self, panel)
                    except Exception:
                        logger.exception("Could not refresh the Digital Chemistry Schema panel")
        finally:
            self._evejs_schema_reloading = False

    def _on_assembly_state_changed(self, *args, **kwargs):
        original_on_assembly_state_changed(self, *args, **kwargs)
        if self.destroyed or self._selection_panel is None:
            return
        self._evejs_schema_reload_pending = True
        if getattr(self, "_evejs_schema_reloading", False):
            return
        self._evejs_schema_reloading = True
        try:
            namespace["uthread2"].start_tasklet(reload_schema, self)
        except Exception:
            self._evejs_schema_reloading = False
            logger.exception("Could not schedule a Digital Chemistry Schema refresh")

    page_type._on_assembly_state_changed = _on_assembly_state_changed


def patched_member(source):
    adapter = compile(inspect.getsource(_evejs_install_schema_status),
                      "evejs/schema_status_3767371.py", "exec", dont_inherit=True)
    wrapper = compile(
        "import marshal as _evejs_schema_marshal\n"
        f"exec(_evejs_schema_marshal.loads({ORIGINAL_SENTINEL!r}[16:]))\n"
        f"exec(_evejs_schema_marshal.loads({ADAPTER_SENTINEL!r}))\n"
        "_evejs_install_schema_status(globals())\n"
        "del _evejs_install_schema_status, _evejs_schema_marshal\n",
        marshal.loads(source[16:]).co_filename, "exec", dont_inherit=True,
    )
    replacements = {ORIGINAL_SENTINEL: source, ADAPTER_SENTINEL: marshal.dumps(adapter)}
    constants = tuple(replacements.get(value, value) for value in wrapper.co_consts)
    return source[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def inspect_archive(archive):
    with ZipFile(archive) as source:
        entries = [entry for entry in source.infolist() if entry.filename == MEMBER]
        if len(entries) != 1:
            raise ValueError(f"Expected exactly one {MEMBER} entry")
        data = source.read(entries[0])

    if len(data) < 16 or data[:4] != importlib.util.MAGIC_NUMBER:
        raise ValueError("Unexpected Schema status bytecode header")
    if hashlib.sha256(data).hexdigest() == SOURCE_SHA256:
        return "source", data

    wrapper = marshal.loads(data[16:])
    if isinstance(wrapper, CodeType):
        for value in wrapper.co_consts:
            if (isinstance(value, bytes) and hashlib.sha256(value).hexdigest() == SOURCE_SHA256
                    and patched_member(value) == data):
                return "patched", value
    raise ValueError(f"Schema status module differs from the exact {BUILD} source and patch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=[BUILD], required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        raise ValueError("The Schema status adapter requires Python 3.12")

    state, source = inspect_archive(args.archive)
    if not args.check and state == "source":
        rewrite_archive(args.archive, {MEMBER: patched_member(source)})
        state, _ = inspect_archive(args.archive)
        if state != "patched":
            raise ValueError("Schema status patch verification failed")
    print(state)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, EOFError, BadZipFile) as error:
        print(f"[evejs-frontier] {error}", file=sys.stderr)
        raise SystemExit(1)
