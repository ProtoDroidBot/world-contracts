"""The language selector, and the two promises it makes.

One: English is not a translation. Every English string the window shows is
the source text itself, so choosing English can never render differently from
the window before this feature existed -- which is what the rest of
`test_selection_ui.py` is asserting when it matches on English literals.

Two: a key the catalogue does not have is a string that stays English forever,
silently. `_recording_translator` catches that by watching every key the
window actually asks for while it is driven through its own code paths.
"""

from __future__ import annotations

import os

import pytest

pytest.importorskip("PySide6")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402

from serenity_importer.i18n import (  # noqa: E402
    NAME_LANGUAGES,
    TRANSLATIONS,
    UI_LANGUAGES,
    Translator,
    ui_language,
)
from serenity_importer.ui import app as app_module  # noqa: E402

from test_selection_ui import (  # noqa: E402,F401
    audit,
    config,
    qt_app,
    window,
)


@pytest.fixture
def gui(window):  # noqa: F811
    """The real window, started in English on an isolated suite config."""

    return window


def test_english_is_the_source_text_not_a_lookup() -> None:
    english = Translator("en")
    for key in TRANSLATIONS:
        assert english(key) == key


def test_an_unknown_language_falls_back_to_english() -> None:
    assert Translator("kr-hangul").code == "en"
    assert ui_language("nonsense").name_language is None


def test_every_string_is_translated_into_every_language() -> None:
    """A half-filled catalogue is a window in two languages at once."""

    codes = [language.code for language in UI_LANGUAGES if language.code != "en"]
    missing = sorted(
        f"{key!r} -> {code}"
        for key, values in TRANSLATIONS.items()
        for code in codes
        if not values.get(code)
    )
    assert not missing


def test_placeholders_survive_translation() -> None:
    """A dropped `{name}` renders a sentence with a hole in it."""

    import re

    for key, values in TRANSLATIONS.items():
        expected = set(re.findall(r"\{(\w+)\}", key))
        for code, text in values.items():
            assert set(re.findall(r"\{(\w+)\}", text)) == expected, (
                f"{key!r} -> {code}"
            )


def test_russian_shows_english_names_and_chinese_does_not() -> None:
    """The two halves of the request, stated as the table that decides them."""

    assert ui_language("ru").name_language is None
    assert ui_language("zh").name_language == "zh"
    # And the auditor is told to carry exactly what the table asks for.
    assert NAME_LANGUAGES == ("zh",)


class _Recorder:
    """A `Translator` that notes every key asked of it."""

    def __init__(self, code: str) -> None:
        self.inner = Translator(code)
        self.keys: set[str] = set()

    language = property(lambda self: self.inner.language)
    code = property(lambda self: self.inner.code)
    name_language = property(lambda self: self.inner.name_language)

    def __call__(self, text: str, **values: object) -> str:
        self.keys.add(text)
        return self.inner(text, **values)


def _drive(gui) -> set[str]:
    """Every string the window renders, across the states it can be in."""

    recorder = _Recorder(gui._translator.code)
    gui._translator = recorder
    gui._retranslate()
    # Both detail panels, and both statuses each of them can report.
    for item in list(gui.type_items.values()):
        gui.tree.setCurrentItem(item)
    for item in list(gui.module_items.values()):
        gui.tree.setCurrentItem(item)
    gui._select_none()
    gui._select_all()
    return recorder.keys


def test_every_key_the_window_asks_for_is_in_the_catalogue(gui) -> None:
    unknown = sorted(_drive(gui) - set(TRANSLATIONS))
    assert not unknown


def _choose(gui, code: str) -> None:
    gui.language_box.setCurrentIndex(gui.language_box.findData(code))


def test_the_window_starts_in_english(gui) -> None:
    assert gui._translator.code == "en"
    assert gui.build_button.text() == "Build verified Serenity pack"


def test_switching_language_translates_the_chrome(gui) -> None:
    english = gui.build_button.text()
    _choose(gui, "ru")
    assert gui.build_button.text() == TRANSLATIONS[english]["ru"]
    assert gui.tree.headerItem().text(0) == TRANSLATIONS["Type"]["ru"]
    assert gui.patch_button.text() == TRANSLATIONS[
        "Apply missing server patches"
    ]["ru"]


def test_switching_language_relabels_the_sections(gui) -> None:
    _choose(gui, "zh")
    labels = {
        gui.tree.topLevelItem(index).text(0)
        for index in range(gui.tree.topLevelItemCount())
    }
    assert any(TRANSLATIONS["Ships"]["zh"] in label for label in labels)
    assert TRANSLATIONS["Server code patches"]["zh"] in labels


def test_switching_language_keeps_the_selection(gui) -> None:
    """A language is a view. It must never change what a build carries."""

    gui.type_items[101].setCheckState(0, Qt.Unchecked)
    before = gui._selected_type_ids()
    _choose(gui, "zh")
    assert gui._selected_type_ids() == before
    _choose(gui, "en")
    assert gui._selected_type_ids() == before


def test_a_blocked_type_stays_unselectable_in_every_language(gui) -> None:
    for code in ("ru", "zh", "en"):
        _choose(gui, code)
        assert not gui.type_items[300].flags() & Qt.ItemIsUserCheckable


def test_chinese_shows_the_client_name_and_english_fills_the_gaps(
    gui, audit  # noqa: F811
) -> None:
    """Per field, not per type: a Chinese name with no Chinese blurb is both."""

    entry = audit.modelled[0]
    entry.localized = {"zh": {"name": "莫氏", "groupName": "护卫舰"}}
    entry.description = "An English blurb."
    _choose(gui, "zh")
    assert gui.type_items[100].text(0) == "莫氏"
    assert gui.type_items[100].text(1) == "护卫舰"
    gui.tree.setCurrentItem(gui.type_items[100])
    assert "An English blurb." in gui.details.toPlainText()


def test_russian_leaves_the_names_alone(gui, audit) -> None:  # noqa: F811
    audit.modelled[0].localized = {"zh": {"name": "莫氏"}}
    _choose(gui, "ru")
    assert gui.type_items[100].text(0) == audit.modelled[0].name


def test_the_audit_itself_stays_english(gui, audit) -> None:  # noqa: F811
    """The window's language must not reach anything a build reads."""

    audit.modelled[0].localized = {"zh": {"name": "莫氏"}}
    _choose(gui, "zh")
    assert audit.modelled[0].name == "Hull A"
    assert audit.to_dict()["modelled"][0]["name"] == "Hull A"


def test_the_language_choice_is_remembered(gui, config) -> None:
    _choose(gui, "zh")
    assert config == {"uiLanguage": "zh"}


def test_an_unwritable_config_still_switches_the_language(
    gui, monkeypatch
) -> None:
    def _refuse(_root, _values):
        raise OSError("read-only")

    monkeypatch.setattr(app_module, "save_suite_config", _refuse)
    _choose(gui, "ru")
    assert gui._translator.code == "ru"
