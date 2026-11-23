"""Preset controls on the cycle-7 Creation management view's 3D scene."""

from functools import wraps


_EVEJS_MODULE_CHANGE_STYLES = {
    "added": ("Added", (0.46, 0.90, 0.54, 1.0)),
    "removed": ("Removed", (1.0, 0.47, 0.47, 1.0)),
    "modified": ("Modified", (1.0, 0.82, 0.29, 1.0)),
}


def _evejs_preset_module_name(type_id, lookup_type_name):
    if type_id is None:
        return "Unknown module"
    if lookup_type_name is not None:
        try:
            name = lookup_type_name(int(type_id))
            if name:
                return name
        except Exception:
            pass
    return "Type {}".format(type_id)


def _evejs_preset_point(point):
    values = [_evejs_value(point, axis) for axis in ("x", "y", "z", "w")]
    if any(value is None for value in values[:3]):
        return ""
    return "({})".format(", ".join(str(value) for value in values if value is not None))


def _evejs_preset_slot(placement, lookup_type_name):
    index = _evejs_value(placement, "hardpointIndex")
    if index is None:
        return ""
    provider = _evejs_value(placement, "providerTypeID")
    label = "Hardpoint {}".format(index + 1)
    if provider is not None:
        return "{} / {}".format(_evejs_preset_module_name(provider, lookup_type_name), label)
    return label


def _evejs_preset_module_change_details(change, action, lookup_type_name):
    before = _evejs_value(change, "before")
    after = _evejs_value(change, "after")
    if action != "modified":
        placement = after if action == "added" else before
        section = _evejs_value(placement, "partID")
        point = _evejs_preset_point(_evejs_value(placement, "position"))
        slot = _evejs_preset_slot(placement, lookup_type_name)
        return "  /  ".join(filter(None, (
            "Section #{}".format(section) if section is not None else "",
            slot,
            "Position {}".format(point) if point else "",
        )))

    details = []
    placement_fields = {
        "part": ("Section", lambda data: _evejs_value(data, "partID")),
        "position": ("Position", lambda data: _evejs_preset_point(_evejs_value(data, "position"))),
        "rotation": ("Rotation", lambda data: _evejs_preset_point(_evejs_value(data, "rotation"))),
        "slot": ("Mount", lambda data: _evejs_preset_slot(data, lookup_type_name)),
    }
    for field in _evejs_list(_evejs_value(change, "fields")):
        if field == "hardpoints":
            details.append("Hardpoint locators moved")
        elif field in placement_fields:
            label, format_value = placement_fields[field]
            previous, current = format_value(before), format_value(after)
            if previous != current and previous not in (None, "") and current not in (None, ""):
                if field == "part":
                    previous, current = "#{}".format(previous), "#{}".format(current)
                details.append("{}  {} → {}".format(label, previous, current))
            else:
                details.append("{} changed".format(label))
    return "\n".join(details)


class _EvejsCreationPresetService3712181:
    def __init__(self, service):
        self._service = service

    def list_creation_presets(self):
        return self._service._remote.list_presets()

    def save_creation_preset(self, creation_id, name, description):
        return self._service._remote.save_preset(creation_id, name, description)

    def rename_creation_preset(self, preset_id, name, description):
        return self._service._remote.rename_preset(preset_id, name, description)

    def delete_creation_preset(self, preset_id):
        return self._service._remote.delete_preset(preset_id)

    def preview_creation_preset(self, creation_id, preset_id):
        return self._service._remote.preview_preset(creation_id, preset_id)

    def apply_creation_preset(self, creation_id, preset_id, token):
        return self._service._remote.apply_preset(creation_id, preset_id, token)


def _evejs_install_3712181_creation_preset_view(namespace):
    logger = namespace["logger"]
    try:
        view_type = namespace["ManagementView"]
        if getattr(view_type.__init__, "_evejs_creation_presets_3712181", False):
            return
        from carbonui.control.button import Button
        from carbonui.control.scrollContainer import ScrollContainer
        from carbonui.control.singlelineedits.singleLineEditText import SingleLineEditText

        Align = namespace["Align"]
        Container = namespace["Container"]
        ContainerAutoSize = namespace["ContainerAutoSize"]
        Fill = namespace["Fill"]
        Text = namespace["graviton"].Text
        normal = namespace["UI_NORMAL"]
        panel_chrome = tuple(namespace["_PANEL_CHROME"])
        original_init = view_type.__init__
        original_global_keys = view_type._handle_global_key_events
    except Exception:
        logger.exception("Creation presets could not attach to the fitting window")
        return
    try:
        from evetypes import GetName as lookup_type_name
    except Exception:
        lookup_type_name = None

    def current_ship_id():
        return getattr(_evejs_runtime_global(namespace, "session"), "shipid", None)

    class PresetButton(Button):
        pass

    class PresetPanel(Container):
        def __init__(self, view):
            super().__init__(
                parent=view._panel_layer, align=Align.TOPRIGHT, idx=0,
                width=430, height=500, left=24, top=58, state=normal,
            )
            self.display = False
            self._view = view
            self._controller = view.controller
            self._presenter = None
            self._delete_id = None
            self._running = False
            self._preview_epoch = 0
            self._highlighted_preview = None
            self._preview_highlights = None
            self._preview_subscriptions = []
            self._notify_manager = None
            Fill(bgParent=self, color=(0.06, 0.06, 0.06, 0.96))
            controls = ContainerAutoSize(
                parent=self, align=Align.TOTOP, padding=(12, 12, 12, 0),
            )
            header = Container(parent=controls, align=Align.TOTOP, height=30)
            Text(parent=header, align=Align.CENTERLEFT, text="Creation presets")
            Button(parent=header, align=Align.TORIGHT, label="Close", func=self._hide)
            Button(parent=header, align=Align.TORIGHT, label="Refresh", func=self.refresh)
            self._name_edit = SingleLineEditText(
                parent=controls, align=Align.TOTOP, height=28, top=6,
                hintText="Preset name", maxLength=50,
            )
            self._description_edit = SingleLineEditText(
                parent=controls, align=Align.TOTOP, height=28, top=4,
                hintText="Description (optional)", maxLength=500,
            )
            edits = Container(parent=controls, align=Align.TOTOP, height=30, top=6)
            actions = Container(parent=controls, align=Align.TOTOP, height=30, top=4)
            self._action_buttons = []
            for parent, label, callback in (
                (edits, "Save", self._save),
                (edits, "Rename", self._rename),
                (edits, "Delete", self._delete),
                (actions, "Preview", self._preview),
                (actions, "Apply", self._apply),
            ):
                self._action_buttons.append(Button(
                    parent=parent, align=Align.TOLEFT, width=89, padRight=6,
                    label=label, func=callback,
                ))
            self._apply_button = self._action_buttons[-1]
            self._status = Text(parent=controls, align=Align.TOTOP, top=6, text="")
            self._list = ScrollContainer(parent=controls, align=Align.TOTOP, height=84, top=6)
            preview_scroll = ScrollContainer(parent=self, align=Align.TOALL, padding=(12, 8, 12, 12))
            self._details = Text(parent=preview_scroll, align=Align.TOTOP, text="")
            self._preview_details = Text(parent=preview_scroll, align=Align.TOTOP, top=4, text="")
            self._change_rows = ContainerAutoSize(parent=preview_scroll, align=Align.TOTOP, top=4)
            try:
                self._preview_highlights = _evejs_make_3712181_creation_preset_highlights(
                    view, {action: color for action, (_label, color) in _EVEJS_MODULE_CHANGE_STYLES.items()},
                )
            except Exception:
                logger.exception("Failed to initialize Creation preset ship highlights")
            self._watch_preview_signal(self._controller.modules_controller, "on_changed", self._on_draft_changed)
            scene = self._controller.scene_controller
            self._watch_preview_signal(scene, "on_armed_changed", self._on_draft_changed)
            self._watch_preview_signal(scene, "on_held_exterior_changed", self._on_draft_changed)

        def _hide(self, *_args):
            self.display = False
            self._delete_id = None
            self._discard_preview()
            try:
                registry = namespace["uicore"].registry
                focus = registry.GetFocus()
                if focus is not None and focus.IsUnder(self):
                    registry.SetFocus(self._view)
            except Exception:
                logger.exception("Failed to restore Creation fitting focus")

        def _draft_is_clean(self):
            modules = self._controller.modules_controller
            scene = self._controller.scene_controller
            return not (modules.has_pending_changes or modules.committing or modules.placing
                        or (scene is not None and scene.holds_module))

        def _watch_preview_signal(self, source, name, callback):
            try:
                signal = getattr(source, name, None)
                if signal is None or any(current is signal for current, _ in self._preview_subscriptions):
                    return
                signal.connect(callback)
                self._preview_subscriptions.append((signal, callback))
            except Exception:
                logger.exception("Failed to watch the Creation preset preview state")

        def _discard_preview(self, message=None):
            self._preview_epoch += 1
            presenter = self._presenter
            had_preview = presenter is not None and presenter.preview is not None
            if had_preview:
                presenter.preview = None
            self._clear_preview_highlights()
            if had_preview and message and self.display and not self.destroyed:
                presenter.status = message
                self._render()

        def _clear_preview_highlights(self):
            if self._highlighted_preview is None:
                return
            self._highlighted_preview = None
            try:
                self._preview_highlights.clear()
            except Exception:
                logger.exception("Failed to clear Creation preset ship highlights")

        def _update_preview_highlights(self):
            if self._preview_highlights is None:
                return
            preview = self._presenter.preview if self._presenter is not None and self.display else None
            if preview is self._highlighted_preview:
                return
            self._clear_preview_highlights()
            try:
                data = _evejs_value(preview, "data", {})
                changes = _evejs_value(data, "moduleChanges")
                if changes:
                    self._highlighted_preview = preview
                    self._preview_highlights.render(changes)
            except Exception:
                self._clear_preview_highlights()
                logger.exception("Failed to display Creation preset ship highlights")

        def _on_draft_changed(self, *_args):
            try:
                if not self._draft_is_clean():
                    self._discard_preview("Fitting changed. Preview again.")
            except Exception:
                logger.exception("Failed to invalidate the Creation preset preview for the fitting draft")

        def _on_creation_changed(self, creation_id):
            if self._presenter is not None and creation_id == self._presenter.creation_id:
                self._discard_preview("Fitting changed. Preview again.")

        def OnSessionChanged(self, _is_remote, _session, change):
            if any(key in change for key in ("shipid", "charid", "locationid", "solarsystemid", "stationid")):
                self._discard_preview("Session changed. Refresh presets.")

        def Close(self, *args, **kwargs):
            if hasattr(self, "_preview_epoch"):
                self._discard_preview()
                if self._preview_highlights is not None:
                    try:
                        self._preview_highlights.close()
                    except Exception:
                        logger.exception("Failed to close the Creation preset ship highlights")
                    finally:
                        self._preview_highlights = None
                for signal, callback in self._preview_subscriptions:
                    try:
                        signal.disconnect(callback)
                    except Exception:
                        logger.exception("Failed to disconnect a Creation preset preview watcher")
                self._preview_subscriptions.clear()
                if self._notify_manager is not None:
                    try:
                        self._notify_manager.UnregisterForNotifyEvent(self, "OnSessionChanged")
                    except Exception:
                        logger.exception("Failed to disconnect the Creation preset session watcher")
                    self._notify_manager = None
            return super().Close(*args, **kwargs)

        def refresh(self, *_args):
            if self._running:
                return
            self._delete_id = None
            self._discard_preview()
            try:
                ship_id = current_ship_id()
                manager = _evejs_runtime_global(namespace, "sm")
                service = manager.GetService("creation")
                creation = service.get_active_creation()
                if ship_id is None or getattr(creation, "item_id", None) != ship_id:
                    self._presenter = None
                    self._render("An active Creation ship is required")
                    return
                if self._presenter is None or self._presenter.creation_id != ship_id:
                    self._presenter = _EvejsCreationPresetPresenter(
                        _EvejsCreationPresetService3712181(service), ship_id,
                        creation.type_id,
                    )
            except Exception:
                self._presenter = None
                self._render("Creation preset service is unavailable")
                return
            self._watch_preview_signal(service, "on_active_creation_changed", self._on_creation_changed)
            if self._notify_manager is None:
                try:
                    manager.RegisterForNotifyEvent(self, "OnSessionChanged")
                    self._notify_manager = manager
                except Exception:
                    logger.exception("Failed to watch session changes for the Creation preset preview")
            self._run("Refresh", lambda presenter: presenter.refresh())

        def _run(self, action, callback, *, clean_draft=False):
            if self._running or self._presenter is None:
                return
            presenter = self._presenter
            self._running = True
            preview_epoch = self._preview_epoch
            try:
                if current_ship_id() != presenter.creation_id:
                    presenter.preview = None
                    presenter.status = "Active ship changed. Refresh presets."
                elif clean_draft and not self._draft_is_clean():
                    presenter.preview = None
                    presenter.status = "Finish or discard the fitting draft first"
                else:
                    callback(presenter)
                    if current_ship_id() != presenter.creation_id:
                        presenter.preview = None
                        presenter.status = "Active ship changed. Refresh presets."
                    elif self.destroyed or not self.display:
                        presenter.preview = None
                    elif presenter.preview is not None and self._preview_epoch != preview_epoch:
                        presenter.preview = None
                        presenter.status = "Fitting or session changed. Preview again."
                    elif clean_draft and presenter.preview is not None and not self._draft_is_clean():
                        presenter.preview = None
                        presenter.status = "Finish or discard the fitting draft first"
            except Exception:
                presenter.preview = None
                presenter.status = "{} failed. Try again.".format(action)
                logger.exception("Creation preset %s failed", action)
            finally:
                self._running = False
            self._render()

        def _render(self, message=None):
            if self.destroyed:
                return
            presenter = self._presenter
            self._status.text = message if message is not None else getattr(presenter, "status", "")
            for button in self._action_buttons:
                button.enabled = presenter is not None
            self._apply_button.enabled = presenter is not None and presenter.can_apply
            self._list.Flush()
            self._change_rows.Flush()
            self._details.text = ""
            self._preview_details.text = ""
            self._update_preview_highlights()
            if presenter is None:
                return
            try:
                self._details.text = presenter.selected_details()
            except Exception:
                self._details.text = "Preset details unavailable"
            try:
                self._preview_details.text = presenter.preview_details()
            except Exception:
                self._preview_details.text = "Preview details unavailable"
            try:
                data = _evejs_value(presenter.preview, "data", {})
                changes = _evejs_value(data, "moduleChanges")
                if changes is not None:
                    self._render_module_changes(changes)
            except Exception:
                logger.exception("Failed to display the Creation preset module changes")
            for row in presenter.presets:
                try:
                    preset_id = str(_evejs_value(row, "presetID", ""))
                    Button(
                        parent=self._list, align=Align.TOTOP, height=30,
                        label=_evejs_value(row, "name", "Unnamed"),
                        func=lambda *_, preset_id=preset_id: self._select(preset_id),
                    )
                except Exception:
                    logger.exception("Failed to display a Creation preset row")

        def _render_module_changes(self, changes):
            rows = _evejs_list(changes)
            Text(
                parent=self._change_rows, align=Align.TOTOP,
                text="Module changes" if rows else "No module changes",
            )
            for change in rows:
                try:
                    action = _evejs_value(change, "action")
                    label, color = _EVEJS_MODULE_CHANGE_STYLES[action]
                    if action == "modified" and any(
                        field in ("part", "position", "slot")
                        for field in _evejs_list(_evejs_value(change, "fields"))
                    ):
                        label = "Modified position"
                    name = _evejs_preset_module_name(_evejs_value(change, "typeID"), lookup_type_name)
                    row = ContainerAutoSize(parent=self._change_rows, align=Align.TOTOP, top=5)
                    Text(parent=row, align=Align.TOTOP, text="{}  /  {}".format(label, name), color=color)
                except Exception:
                    logger.exception("Failed to display a Creation preset module change")
                    continue
                try:
                    details = _evejs_preset_module_change_details(change, action, lookup_type_name)
                    if details:
                        Text(parent=row, align=Align.TOTOP, text=details)
                except Exception:
                    logger.exception("Failed to display Creation preset module placement details")

        def _select(self, preset_id):
            self._delete_id = None
            self._discard_preview()

            def select(presenter):
                row = presenter.select(preset_id)
                if row is not None:
                    self._name_edit.SetValue(_evejs_value(row, "name", ""))
                    self._description_edit.SetValue(_evejs_value(row, "description", ""))

            self._run("Select", select)

        def _save(self, *_args):
            self._delete_id = None
            self._run("Save", lambda presenter: presenter.save(
                self._name_edit.GetValue(registerHistory=False),
                self._description_edit.GetValue(registerHistory=False),
            ), clean_draft=True)

        def _rename(self, *_args):
            self._delete_id = None
            self._run("Rename", lambda presenter: presenter.rename(
                self._name_edit.GetValue(registerHistory=False),
                self._description_edit.GetValue(registerHistory=False),
            ))

        def _delete(self, *_args):
            def delete(presenter):
                preset_id = presenter.selected_id
                if preset_id is None:
                    presenter.status = "Select a preset first"
                elif self._delete_id != preset_id:
                    self._delete_id = preset_id
                    presenter.status = "Press Delete again to confirm"
                else:
                    self._delete_id = None
                    presenter.delete()

            self._run("Delete", delete)

        def _preview(self, *_args):
            self._delete_id = None
            self._discard_preview()
            self._run("Preview", lambda presenter: presenter.preview_selected(), clean_draft=True)

        def _apply(self, *_args):
            self._delete_id = None
            self._clear_preview_highlights()
            self._run("Apply", lambda presenter: presenter.apply_selected(), clean_draft=True)

    @wraps(original_init)
    def __init__(self, *args, **kwargs):
        original_init(self, *args, **kwargs)

        def toggle_presets(*_args):
            try:
                panel = getattr(self, "_evejs_3712181_preset_panel", None)
                if panel is not None and panel.display:
                    panel._hide()
                    return
                if panel is None or panel.destroyed:
                    panel = PresetPanel(self)
                    self._evejs_3712181_preset_panel = panel
                panel.display = True
                panel.refresh()
            except Exception:
                logger.exception("Failed to open the Creation preset panel")

        try:
            PresetButton(
                parent=self, align=Align.TOPRIGHT, idx=0,
                width=96, height=30, left=72, top=24,
                label="Presets", func=toggle_presets,
            )
        except Exception:
            logger.exception("Failed to add the Creation preset button")

    @wraps(original_global_keys)
    def _handle_global_key_events(self, target, event_id, args):
        panel = getattr(self, "_evejs_3712181_preset_panel", None)
        if panel is not None and panel.display:
            try:
                focus = namespace["uicore"].registry.GetFocus()
                if focus is not None and focus.IsUnder(panel):
                    return True
            except Exception:
                logger.exception("Failed to check Creation preset focus")
        return original_global_keys(self, target, event_id, args)

    __init__._evejs_creation_presets_3712181 = True
    namespace["_PANEL_CHROME"] = (*panel_chrome, PresetButton, PresetPanel)
    view_type.__init__ = __init__
    view_type._handle_global_key_events = _handle_global_key_events
