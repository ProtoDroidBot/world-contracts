"""The selection tree, driven the way a user drives it.

Runs the real `SerenityImporterWindow` against a synthetic audit on Qt's
offscreen platform. What is being checked is the part that decides what a
build carries -- grouping, propagation, what a blocked type may do, and what
the modules say about themselves -- not how any of it looks.
"""

from __future__ import annotations

import dataclasses
import os

import pytest

pytest.importorskip("PySide6")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from serenity_importer.ui import app as app_module  # noqa: E402
from serenity_importer.ui.app import SerenityImporterWindow  # noqa: E402

from test_selection import _module, _profile, _type  # noqa: E402
from serenity_importer.models import ImportAudit  # noqa: E402


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def audit() -> ImportAudit:
    return ImportAudit(
        format="elysian-serenity-audit",
        version=1,
        source=_profile(3416949, "source"),
        target=_profile(3396210, "target"),
        modelled=[
            _type(100, 6, "Hull A"),
            _type(101, 6, "Hull B"),
            _type(200, 18, "Drone"),
            _type(300, 65, "Structure", blocked=True),
        ],
        unpublished_ship_ids=[],
        shared_ship_changes=[],
        modules=[
            _module(500, [100]),
            _module(501, [101]),
            _module(
                502, [], restriction="", origins=["faction"], name="rig-502"
            ),
            _module(
                503, [], restriction="", origins=["charge"], name="ammo-503"
            ),
            # Faction and hull-restricted at once, the way Mordu's Legion
            # Rapid Torpedo Launcher is. Offered as a choice, and still
            # arriving with its hull when the box is clear.
            _module(
                504, [100], origins=["faction", "hull-restricted"],
                name="dual-504",
            ),
        ],
    )


@pytest.fixture
def config(monkeypatch):
    """Keep the shared suite config out of the window, in both directions.

    The window remembers its language there. Reading the real file would let a
    developer's own choice decide what these tests start in, and writing it
    would let one test decide what the next one starts in -- either way the
    English literals asserted below would depend on machine state.
    """

    stored: dict[str, object] = {}
    monkeypatch.setattr(app_module, "load_suite_config", lambda _root: {})
    monkeypatch.setattr(
        app_module,
        "save_suite_config",
        lambda _root, values: stored.update(values),
    )
    return stored


@pytest.fixture
def window(qt_app, audit, config, monkeypatch):
    monkeypatch.setattr(
        app_module,
        "fitting_runtime_status",
        lambda _server_root: [
            {
                "key": "turret-fitting",
                "name": "Colossus turret fitting",
                "file": "src/services/fitting/liveFittingState.js",
                "status": "Applied",
            },
            {
                "key": "stellian-drone-cap",
                "name": "Stellian active-drone cap",
                "file": "src/services/fitting/liveFittingState.js",
                "status": "Not applied yet",
            },
            {
                "key": "off-grid-drone-cap",
                "name": "Off-grid mining-drone cap",
                "file": "src/services/drone/droneDogma.js",
                "status": "Not needed by this EveJS version",
            },
        ],
    )
    window = SerenityImporterWindow()
    # The window builds its icon source from a real client tree; there is none
    # here, and an absent one is already a supported state.
    window.audit = audit
    window.icons = None
    window._populate_tree(audit)
    window._update_selection_summary()
    yield window
    window.close()


def _category(window, label: str):
    for index in range(window.tree.topLevelItemCount()):
        item = window.tree.topLevelItem(index)
        if item.text(0).split("  —  ")[0] == label:
            return item
    raise AssertionError(f"No category section named {label!r}")


def test_every_seed_category_gets_a_section(window) -> None:
    """Including an empty one -- absent says nothing, empty says none found."""

    labels = {
        window.tree.topLevelItem(index).text(0).split("  —  ")[0]
        for index in range(window.tree.topLevelItemCount())
    }
    assert {
        "Ships",
        "Drones",
        "Fighters",
        "Structures",
        "Deployables",
    } <= labels
    assert _category(window, "Fighters").childCount() == 0


def test_everything_compatible_starts_selected(window) -> None:
    assert window._selected_type_ids() == {100, 101, 200, 502, 503, 504}


def test_a_blocked_type_is_not_selectable(window) -> None:
    item = window.type_items[300]
    assert not item.flags() & Qt.ItemIsUserCheckable
    assert 300 not in window._selected_type_ids()


def test_select_none_then_all_round_trips(window) -> None:
    window._select_none()
    assert window._selected_type_ids() == set()
    window._select_all()
    assert window._selected_type_ids() == {100, 101, 200, 502, 503, 504}


def test_select_all_does_not_reach_a_blocked_type(window) -> None:
    window._select_all()
    assert window.type_items[300].checkState(0) == Qt.Unchecked


def test_unchecking_one_child_makes_its_category_partial(window) -> None:
    window.type_items[100].setCheckState(0, Qt.Unchecked)
    assert _category(window, "Ships").checkState(0) == Qt.PartiallyChecked
    assert window._selected_type_ids() == {101, 200, 502, 503, 504}


def test_unchecking_a_category_clears_its_children_only(window) -> None:
    _category(window, "Ships").setCheckState(0, Qt.Unchecked)
    assert window._selected_type_ids() == {200, 502, 503, 504}


def test_a_category_of_only_blocked_types_reads_unchecked(window) -> None:
    assert _category(window, "Structures").checkState(0) == Qt.Unchecked


def test_a_module_reports_the_hull_it_follows(window) -> None:
    assert "Follows 100" in window.module_items[500].text(4)


def test_a_module_reports_being_dropped(window) -> None:
    window.type_items[101].setCheckState(0, Qt.Unchecked)
    assert "Dropped" in window.module_items[501].text(4)
    assert "Follows 100" in window.module_items[500].text(4)


def test_a_hull_restricted_module_is_not_selectable(window) -> None:
    assert set(window.module_items) == {500, 501}
    for item in window.module_items.values():
        assert not item.flags() & Qt.ItemIsUserCheckable


def test_modules_and_charges_get_their_own_sections(window) -> None:
    labels = {
        window.tree.topLevelItem(index).text(0).split("  —  ")[0]
        for index in range(window.tree.topLevelItemCount())
    }
    assert {"Modules", "Charges"} <= labels
    assert _category(window, "Modules").childCount() == 2
    assert _category(window, "Charges").childCount() == 1


def test_a_seeded_module_is_a_checkbox(window) -> None:
    for type_id in (502, 503, 504):
        item = window.selectable_module_items[type_id]
        assert item.flags() & Qt.ItemIsUserCheckable
        assert item.checkState(0) == Qt.Checked


def test_unchecking_a_charge_drops_only_it(window) -> None:
    window.selectable_module_items[503].setCheckState(0, Qt.Unchecked)
    assert window._selected_type_ids() == {100, 101, 200, 502, 504}
    assert "Not selected" in window.selectable_module_items[503].text(4)


def test_unchecking_a_charge_section_clears_its_children_only(window) -> None:
    _category(window, "Charges").setCheckState(0, Qt.Unchecked)
    assert 503 not in window._selected_type_ids()
    assert 502 in window._selected_type_ids()


def test_a_dual_origin_module_still_follows_its_hull_when_unticked(
    window,
) -> None:
    # Unticking it does not remove it while its hull is selected, and the row
    # says which ground it is in on rather than reporting it dropped.
    window.selectable_module_items[504].setCheckState(0, Qt.Unchecked)
    assert "Follows 100" in window.selectable_module_items[504].text(4)


def test_a_seeded_module_panel_says_it_is_a_choice(window) -> None:
    text = _panel(window, window.selectable_module_items[502])
    assert "Selectable in its own right" in text


def test_server_code_patches_are_listed_with_live_status(window) -> None:
    section = _category(window, "Server code patches")
    assert section.childCount() == 3
    assert not section.flags() & Qt.ItemIsSelectable
    assert not section.flags() & Qt.ItemIsUserCheckable
    assert window.server_patch_items["turret-fitting"].text(4) == "Applied"
    assert (
        window.server_patch_items["stellian-drone-cap"].text(4)
        == "Not applied yet"
    )
    assert (
        window.server_patch_items["off-grid-drone-cap"].text(4)
        == "Not needed by this EveJS version"
    )
    for item in window.server_patch_items.values():
        assert not item.flags() & Qt.ItemIsSelectable
        assert not item.flags() & Qt.ItemIsUserCheckable


def test_the_patch_button_offers_only_what_is_missing(window) -> None:
    assert window.patch_button.text() == "Apply missing server patches"
    assert window.patch_button.isEnabled()
    tooltip = window.patch_button.toolTip()
    assert "Stellian active-drone cap" in tooltip
    # Applied, and not needed by this version, are not offers.
    assert "Colossus turret fitting" not in tooltip
    assert "Off-grid mining-drone cap" not in tooltip


def test_the_patch_button_goes_quiet_with_nothing_to_apply(
    window, monkeypatch
) -> None:
    monkeypatch.setattr(
        app_module,
        "fitting_runtime_status",
        lambda _server_root: [
            {
                "key": "turret-fitting",
                "name": "Colossus turret fitting",
                "file": "src/services/fitting/liveFittingState.js",
                "status": "Applied",
            },
            {
                "key": "stellian-drone-cap",
                "name": "Stellian active-drone cap",
                "file": "src/services/fitting/liveFittingState.js",
                # A mixed hook state, which the adapter refuses to guess at.
                # Offering to apply it would be offering a button that fails.
                "status": "Incomplete",
            },
        ],
    )
    window._refresh_installation_status()
    assert not window.patch_button.isEnabled()


def test_the_summary_counts_types_and_modules(window) -> None:
    # Hull B goes, so module 501 goes with it. 500 still follows Hull A, and
    # the three seeded ones answer for themselves.
    window.type_items[101].setCheckState(0, Qt.Unchecked)
    text = window.selection_label.text()
    assert "2 of 4 types" in text
    assert "4 of 5 modules" in text


def test_filtering_hides_rows_without_changing_the_selection(window) -> None:
    """A filter is a view. It must never quietly narrow what a build carries."""

    before = window._selected_type_ids()
    window._apply_filter("Drone")
    assert window.type_items[100].isHidden()
    assert not window.type_items[200].isHidden()
    assert window._selected_type_ids() == before
    window._apply_filter("")
    assert not window.type_items[100].isHidden()


def test_filtering_matches_a_type_id(window) -> None:
    window._apply_filter("101")
    assert not window.type_items[101].isHidden()
    assert window.type_items[100].isHidden()


def test_the_build_button_needs_something_selected(window) -> None:
    window._select_none()
    assert not window.build_button.isEnabled()
    window._select_all()
    assert window.build_button.isEnabled()


def _panel(window, item) -> str:
    window.tree.setCurrentItem(item)
    return window.details.toPlainText()


def test_the_panel_shows_the_client_description(window, audit) -> None:
    audit.modelled[0].description = "A hull with <b>a blurb</b>."
    assert "A hull with a blurb." in _panel(window, window.type_items[100])


def test_the_panel_trusts_no_markup_but_bold_and_italic(window, audit) -> None:
    """Escaped, then two tags handed back. A tag the client adds later shows
    as its own text rather than as markup this panel did not intend."""

    audit.modelled[0].description = "<i>Fast</i> <color=red>and loud</color>"
    text = _panel(window, window.type_items[100])
    assert "Fast <color=red>and loud</color>" in text


def test_a_blocked_type_says_why_in_the_panel(window) -> None:
    text = _panel(window, window.type_items[300])
    assert "Blocked" in text
    assert "missing icon" in text


def test_a_module_panel_says_it_is_not_selectable(window) -> None:
    text = _panel(window, window.module_items[500])
    assert "Not selectable" in text
    assert "fits 100" in text


def _patch_layer_owner() -> dict[str, str]:
    return {
        "application": "Elysian Serenity Importer",
        "projectId": app_module.SERVER_PATCH_PROJECT_ID,
        "bundleId": "an-installed-patch-layer",
        "state": "active",
    }


def _statuses(structure_status: str) -> list[dict[str, str]]:
    return [
        {
            "key": "turret-fitting",
            "name": "Colossus turret fitting",
            "file": "src/services/fitting/liveFittingState.js",
            "status": "Applied",
        },
        {
            "key": "structure-catalogue",
            "name": "Structure deployment catalogue",
            "file": "src/services/structure/structureState.js",
            "status": structure_status,
        },
    ]


def test_a_patch_layer_missing_a_new_patch_offers_to_update(
    window, monkeypatch
) -> None:
    """The upgrade path has to be visible, not just reachable.

    A tool that learns a patch after someone applied this layer used to leave
    them with a row reading *Not applied yet* beside a button that only offered
    to remove things. Applying now replaces the layer in place.
    """
    monkeypatch.setattr(
        app_module, "active_owner", lambda _key: _patch_layer_owner()
    )
    monkeypatch.setattr(
        app_module,
        "fitting_runtime_status",
        lambda _server_root: _statuses("Not applied yet"),
    )
    window._refresh_installation_status()

    assert window._patch_action == "apply"
    assert window.patch_button.text() == "Update server patches"
    assert window.patch_button.isEnabled()
    assert "Structure deployment catalogue" in window.patch_button.toolTip()


def test_a_complete_patch_layer_still_only_offers_removal(
    window, monkeypatch
) -> None:
    monkeypatch.setattr(
        app_module, "active_owner", lambda _key: _patch_layer_owner()
    )
    monkeypatch.setattr(
        app_module,
        "fitting_runtime_status",
        lambda _server_root: _statuses("Applied"),
    )
    window._refresh_installation_status()

    assert window._patch_action == "remove"
    assert window.patch_button.text() == "Remove server patches"
    assert window.patch_button.isEnabled()


def _import_layer_owner() -> dict[str, str]:
    return {
        "application": "Elysian Serenity Importer",
        "projectId": "serenity-3416949-native-ships",
        "bundleId": "an-installed-import",
        "state": "active",
    }


def test_a_target_this_folder_does_not_own_offers_the_other_folder(
    window, monkeypatch
) -> None:
    """The button exists for exactly the case Remove cannot serve."""

    monkeypatch.setattr(app_module, "active_owner", lambda _key: None)
    window._refresh_installation_status()

    assert not window.remove_button.isEnabled()
    assert window.foreign_button.isEnabled()


def test_a_layer_this_folder_owns_is_removed_by_its_own_button(
    window, monkeypatch
) -> None:
    """Never both: which record is authoritative is not a choice to offer."""

    monkeypatch.setattr(
        app_module, "active_owner", lambda _key: _import_layer_owner()
    )
    window._refresh_installation_status()

    assert window.remove_button.isEnabled()
    assert not window.foreign_button.isEnabled()


def test_a_full_audit_says_nothing_about_another_folder(window) -> None:
    window._refresh_summary()

    assert "another EveJS folder" not in window.summary.text()


def test_an_empty_audit_names_its_own_likeliest_cause(window, audit) -> None:
    """Nothing to import is impossible against a clean target, so say why.

    Every seed category has Serenity-exclusive published content, and a type
    only drops out of the audit because the target already holds its ID. An
    empty tree therefore reports a target that already has it all -- which,
    on a folder that never imported anything, is a client shared with one
    that did.
    """

    window.audit = dataclasses.replace(audit, modelled=[])
    window._refresh_summary()

    text = window.summary.text()
    assert "0 published Serenity-only types" in text
    assert "another EveJS folder" in text
    assert "Remove a layer from another folder" in text


def test_the_summary_is_silent_about_skins_when_there_are_none(window) -> None:
    # Most bundles carry none, and a line reading "0 SKINs" in every one of
    # them is noise rather than information.
    window._refresh_summary()

    assert "SKIN" not in window.summary.text()


def test_the_summary_reports_skins_as_a_consequence_not_a_choice(
    window, audit
) -> None:
    """A skin follows its hull, so the window reports it and offers nothing.

    The count that matters is how many hulls are dressed, not how many were
    selected -- a partial import narrows both, and the two are not the same
    number.
    """
    from serenity_importer.models import SkinAudit

    window.audit = dataclasses.replace(
        audit,
        skins=[
            SkinAudit(
                skin_id=10,
                internal_name="Hull A Midnight",
                skin_material_id=1,
                material_set_id=900,
                ship_type_ids=[100],
                origins=["imported-hull"],
                license_type_ids=[4001, 4002],
            ),
            SkinAudit(
                skin_id=11,
                internal_name="Hull A Gold",
                skin_material_id=2,
                material_set_id=901,
                ship_type_ids=[100],
                origins=["imported-hull"],
                license_type_ids=[4003],
            ),
        ],
    )
    window._refresh_summary()

    text = window.summary.text()
    assert "2 SKINs for 1 of these hulls, with 3 licences." in text
    assert "default livery" not in text


def test_a_skin_whose_livery_the_target_lacks_is_called_out(window, audit) -> None:
    # A warning, not a refusal: the hull still flies, it just wears its own
    # paint. Saying so is what stops it reading as a broken import.
    from serenity_importer.models import SkinAudit

    window.audit = dataclasses.replace(
        audit,
        skins=[
            SkinAudit(
                skin_id=10,
                internal_name="Hull A Midnight",
                skin_material_id=1,
                material_set_id=900,
                ship_type_ids=[100],
                origins=["imported-hull"],
                license_type_ids=[4001],
                sof_faction_name="icecream",
                sof_faction_resolved=False,
            )
        ],
    )
    window._refresh_summary()

    text = window.summary.text()
    assert "1 SKINs for 1 of these hulls, with 1 licences." in text
    assert "1 will render in the hull's default livery" in text


def _skin(skin_id, hulls, name, *, resolved=True):
    from serenity_importer.models import SkinAudit

    return SkinAudit(
        skin_id=skin_id,
        internal_name=name,
        skin_material_id=skin_id,
        material_set_id=900 + skin_id,
        ship_type_ids=list(hulls),
        origins=["imported-hull"],
        license_type_ids=[4000 + skin_id],
        sof_faction_name="icecream" if not resolved else "carthum",
        sof_faction_resolved=resolved,
        warnings=[] if resolved else ["SOF faction 'icecream' does not resolve"],
    )


def _skin_section(window):
    for index in range(window.tree.topLevelItemCount()):
        item = window.tree.topLevelItem(index)
        if item.data(0, app_module.KIND_ROLE) == "skins":
            return item
    return None


def test_no_skin_section_appears_when_there_are_none(window) -> None:
    assert _skin_section(window) is None


def test_skins_are_grouped_under_the_hull_they_dress(window, audit) -> None:
    """The question this section answers is per hull, not per skin.

    "Which 38 skins" is not what anyone asks of it; "does Hull A get its
    paint" is, and only 10 of the 32 Serenity hulls have any at all.
    """
    window.audit = dataclasses.replace(
        audit,
        skins=[
            _skin(10, [100], "Hull A Midnight"),
            _skin(11, [100], "Hull A Gold"),
            _skin(12, [101], "Hull B Quafe"),
        ],
    )
    window._populate_tree(window.audit)

    section = _skin_section(window)
    assert section is not None
    assert section.childCount() == 2
    hulls = {
        section.child(i).data(0, app_module.TYPE_ROLE): section.child(i).childCount()
        for i in range(section.childCount())
    }
    assert hulls == {100: 2, 101: 1}


def test_nothing_in_the_skin_section_can_be_checked(window, audit) -> None:
    # A skin is a consequence, not a choice: no rule seeds one, so there is
    # nothing here for a selection to name.
    window.audit = dataclasses.replace(
        audit, skins=[_skin(10, [100], "Hull A Midnight")]
    )
    window._populate_tree(window.audit)

    section = _skin_section(window)
    hull_item = section.child(0)
    assert not (hull_item.flags() & Qt.ItemIsUserCheckable)
    assert not (hull_item.child(0).flags() & Qt.ItemIsUserCheckable)


def test_only_a_livery_the_import_cannot_supply_is_marked(window, audit) -> None:
    """`sof_faction_resolved` is about the applied target, not today's.

    A faction the target lacks and the source stages is not a fallback, so
    the row says nothing. Marking those would warn about the thing the
    import just fixed.
    """
    window.audit = dataclasses.replace(
        audit,
        skins=[
            _skin(10, [100], "Hull A Midnight"),
            _skin(11, [100], "Hull A Unpaintable", resolved=False),
        ],
    )
    window._populate_tree(window.audit)

    hull_item = _skin_section(window).child(0)
    labels = {
        hull_item.child(i).text(0): hull_item.child(i).text(1)
        for i in range(hull_item.childCount())
    }
    assert labels["Hull A Midnight"] == ""
    assert labels["Hull A Unpaintable"] == "default livery"


def test_the_hull_row_counts_its_skins(window, audit) -> None:
    window.audit = dataclasses.replace(
        audit,
        skins=[_skin(10, [100], "One"), _skin(11, [100], "Two")],
    )
    window._populate_tree(window.audit)

    assert _skin_section(window).child(0).text(1) == "2 SKINs"


def _target_hull_skin(skin_id, hulls, name, *, structure=False):
    """A livery for a hull the target already flies.

    No `ship_type_ids` at all: nothing this import installs put it in the
    plan, which is the whole reason it needed a switch rather than a hull.
    """
    from serenity_importer.models import SkinAudit

    return SkinAudit(
        skin_id=skin_id,
        internal_name=name,
        skin_material_id=skin_id,
        material_set_id=900 + skin_id,
        target_hull_type_ids=list(hulls),
        target_hull_names={hull: f"Target {hull}" for hull in hulls},
        origins=["target-hull"],
        is_structure_skin=structure,
        license_type_ids=[4000 + skin_id],
    )


def _livery_section(window):
    for index in range(window.tree.topLevelItemCount()):
        item = window.tree.topLevelItem(index)
        if item.data(0, app_module.KIND_ROLE) == "target-hull-skins":
            return item
    return None


def _with_liveries(window, audit, *skins):
    window.audit = dataclasses.replace(audit, skins=list(skins))
    window._populate_tree(window.audit)
    return _livery_section(window)


def test_no_livery_section_appears_when_there_are_none(window) -> None:
    assert _livery_section(window) is None


def test_the_liveries_are_their_own_section(window, audit) -> None:
    """Two sections because they answer two questions.

    The SKINs section says what follows the hulls you picked. This one is the
    one choice in the tree that is not a type at all.
    """
    section = _with_liveries(
        window,
        audit,
        _skin(10, [100], "Hull A Midnight"),
        _target_hull_skin(20, [28606], "Orca Christmas"),
    )

    assert section is not None
    assert _skin_section(window) is not None
    assert [
        _skin_section(window).child(i).data(0, app_module.TYPE_ROLE)
        for i in range(_skin_section(window).childCount())
    ] == [100]
    assert section.child(0).data(0, app_module.TYPE_ROLE) == 28606


def test_the_switch_starts_off(window, audit) -> None:
    """Everything else in the tree starts checked; this starts clear.

    A build carrying none of these is the build every earlier version made,
    and that has to be what an operator gets by doing nothing.
    """
    section = _with_liveries(
        window, audit, _target_hull_skin(20, [28606], "Orca Christmas")
    )

    assert section.checkState(0) == Qt.Unchecked
    assert not window._target_hull_liveries()


def test_the_switch_is_all_or_nothing(window, audit) -> None:
    # Per-skin selection would need `restrict_to` to narrow a set it only
    # filters, so the header carries the box and nothing under it does.
    section = _with_liveries(
        window,
        audit,
        _target_hull_skin(20, [28606], "Orca Christmas"),
        _target_hull_skin(21, [28606], "Orca Quafe"),
    )

    assert section.flags() & Qt.ItemIsUserCheckable
    hull_item = section.child(0)
    assert not (hull_item.flags() & Qt.ItemIsUserCheckable)
    assert not (hull_item.child(0).flags() & Qt.ItemIsUserCheckable)


def test_checking_the_header_turns_the_switch_on(window, audit) -> None:
    section = _with_liveries(
        window, audit, _target_hull_skin(20, [28606], "Orca Christmas")
    )
    section.setCheckState(0, Qt.Checked)

    assert window._target_hull_liveries()


def test_the_liveries_are_not_types_a_selection_names(window, audit) -> None:
    """A target hull ID in `typeIDs` would be refused by `restrict_to`."""
    section = _with_liveries(
        window, audit, _target_hull_skin(20, [28606], "Orca Christmas")
    )
    before = window._selected_type_ids()
    section.setCheckState(0, Qt.Checked)

    assert window._selected_type_ids() == before
    assert 28606 not in window._selected_type_ids()


def test_select_all_and_none_leave_the_switch_alone(window, audit) -> None:
    # "Select all types" is about types. The liveries are a separate answer
    # and flipping them from a button labelled for something else would be a
    # build the operator did not ask for.
    section = _with_liveries(
        window, audit, _target_hull_skin(20, [28606], "Orca Christmas")
    )
    section.setCheckState(0, Qt.Checked)
    window._select_all()
    assert window._target_hull_liveries()
    window._select_none()
    assert window._target_hull_liveries()


def test_the_hulls_are_named_from_the_targets_own_table(window, audit) -> None:
    # The audit has no `ModelledTypeAudit` for a hull it is not importing, so
    # the name rides on the skin or the row reads as a bare ID.
    section = _with_liveries(
        window, audit, _target_hull_skin(20, [28606], "Orca Christmas")
    )

    assert section.child(0).text(0) == "Target 28606"


def test_a_structure_livery_says_it_cannot_be_worn(window, audit) -> None:
    """Said on the row, not only in the release note.

    These install exactly like a ship livery and nothing in EveJS is known to
    apply one. An operator finding that out afterwards is what this avoids.
    """
    section = _with_liveries(
        window,
        audit,
        _target_hull_skin(20, [28606], "Orca Christmas"),
        _target_hull_skin(21, [35834], "Keepstar Dragon", structure=True),
    )
    rows = {
        section.child(i).child(0).text(0): section.child(i).child(0).text(1)
        for i in range(section.childCount())
    }

    assert rows["Orca Christmas"] == ""
    assert rows["Keepstar Dragon"] == "structure livery, cannot be worn"


def test_the_header_counts_the_structure_liveries_apart(window, audit) -> None:
    section = _with_liveries(
        window,
        audit,
        _target_hull_skin(20, [28606], "Orca Christmas"),
        _target_hull_skin(21, [35834], "Keepstar Dragon", structure=True),
    )

    assert "2 SKINs across 2 hulls, 1 of them structure liveries" in section.text(1)


def test_the_summary_line_counts_them_only_once_taken(window, audit) -> None:
    section = _with_liveries(
        window, audit, _target_hull_skin(20, [28606], "Orca Christmas")
    )
    window._update_selection_summary()
    assert "for your own hulls" not in window.selection_label.text()

    section.setCheckState(0, Qt.Checked)
    assert "1 SKINs for your own hulls" in window.selection_label.text()


def test_the_summary_paragraph_ignores_them(window, audit) -> None:
    """That sentence is about the hulls this import installs.

    Folding a switch into a line describing consequences would report a
    choice nobody made as something that follows.
    """
    window.audit = dataclasses.replace(
        audit, skins=[_target_hull_skin(20, [28606], "Orca Christmas")]
    )
    window._refresh_summary()

    assert "of these hulls" not in window.summary.text()
