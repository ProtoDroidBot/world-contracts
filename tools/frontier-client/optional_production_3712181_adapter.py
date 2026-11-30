"""Native 3712181 controls for optional materials in Digital Chemistry and Industry."""

import logging
import math
import re
from collections.abc import Mapping


_optional_logger = logging.getLogger(__name__)
_STANDARD_OPTION = ("Standard production", 0)
_HARDPOINT_FACILITY_TYPES = (95302, 95486, 97517, 97518, 190000002, 190000003)


def _overclocker_power_denial(error):
    if error is None:
        return None
    reason = getattr(error, "msg", None) or (error.args[0] if error.args else None)
    if reason == "DigitalChemistryFacilityError_OverclockerPowerRequired":
        return "The Overclocker needs a powered ship in space, spare generator capacity and fuel."
    return None


def _evejs_install_optional_production(namespace, member):
    try:
        if member == "chemistry":
            from frontier.digitalchemistry.client.controller import RecipePageController
            from frontier.digitalchemistry.client.ui import active_recipe_panel
            _patch_optional_chemistry(RecipePageController, vars(active_recipe_panel))
        else:
            _patch_optional_industry(namespace)
    except Exception:
        _optional_logger.exception("Unable to install optional production controls")


def _lane(strategy):
    return getattr(strategy, "_evejs_chemistry_lane_id", getattr(strategy, "_evejs_industry_lane_id", 1))


def _fitted_call(strategy, ability, **params):
    creation_id = getattr(strategy, "creation_id", getattr(strategy, "_creation_id", None))
    return strategy._creation_service.activate_ability(creation_id, strategy.facility_id, ability, **params)


def _type_label(type_id):
    try:
        import evetypes
        return evetypes.GetName(type_id)
    except Exception:
        return "Item type {}".format(type_id)


def _ignore_optional_error(message, action, *args):
    try:
        return action(*args)
    except Exception:
        _optional_logger.debug(message, exc_info=True)


def _notify_job_started(facility_id, blueprint=None):
    from carbon.common.script.sys.serviceManager import ServiceManager
    ServiceManager.Instance().ScatterEvent("OnIndustryProductionStarted", facility_id, blueprint)


class _OptionalMaterials:
    def __init__(self, namespace, parent, scope, list_materials, plan_key, preview, note):
        self.scope = scope
        self.list_materials = list_materials
        self.plan_key = plan_key
        self.preview = preview
        self.note = note
        self.current_scope = None
        self.revision = 0
        self.selected = 0
        self.verified = None
        self.catalog = None
        self._refreshing = False
        self._refresh_pending = False
        self._changing_options = False
        eveui, align = namespace["eveui"], namespace["Align"]
        self.box = eveui.ContainerAutoSize(parent=parent, align=align.TOTOP,
                                          alignMode=align.TOTOP, padTop=8)
        self.box.Hide()
        try:
            eveui.EveLabelSmallBold(parent=self.box, align=align.TOTOP, text="Optional inputs")
            self.combo = eveui.Combo(parent=self.box, align=align.TOTOP, padTop=4,
                                     options=[_STANDARD_OPTION], callback=self._pick)
            eveui.Button(parent=self.box, align=align.TOTOP, padTop=4,
                         label="Refresh optional inputs", func=self._refresh_button)
            self.status = eveui.EveLabelSmall(parent=self.box, align=align.TOTOP, padTop=4, text=note)
        except Exception:
            self.box.Close()
            raise

    def close(self):
        self.revision += 1
        self.box.Close()

    def update(self, force=False):
        if self.box.destroyed:
            return
        scope = self.scope()
        if scope != self.current_scope:
            self.current_scope = scope
            self.revision += 1
            self.selected = 0
            self.verified = None
            self.catalog = None
            self.box.Hide()
            force = True
        if force and scope is not None and self._refreshing:
            self._refresh_pending = True
        if scope is None or not force or self._refreshing:
            if self.selected and self.verified != self.signature():
                self.status.text = "Job setup changed. Refresh optional inputs to update the preview."
            return

        self._refreshing = True
        revision = self.revision
        try:
            catalog = self.list_materials()
            if self.box.destroyed or revision != self.revision or scope != self.scope():
                return
            if not isinstance(catalog, Mapping):
                self.catalog = None
                self.clear()
                self.box.Hide()
                return
            self.catalog = catalog
            options = [_STANDARD_OPTION]
            for choice in catalog.get("choices", ()):
                try:
                    name = _type_label(int(choice["type_id"]))
                    amount, bonus = choice["quantity_per_run"], choice["bonus_percent"]
                    for item in choice["items"]:
                        try:
                            item_id = int(item["item_id"])
                            label = "{} · {:g}/run · {:+g}% · {:g} held · #{}".format(
                                name, amount, bonus, item["quantity"], str(item_id)[-5:],
                            )
                            options.append((label, item_id))
                        except (KeyError, ValueError, TypeError):
                            _optional_logger.debug("Unable to display an optional material stack", exc_info=True)
                except (KeyError, ValueError, TypeError):
                    _optional_logger.debug("Unable to display an optional material choice", exc_info=True)
            previous = self.selected
            self._changing_options = True
            try:
                self.selected = previous if any(item_id == previous for _, item_id in options) else 0
                self.combo.LoadOptions(options, select=self.selected)
            finally:
                self._changing_options = False
            self.verified = None
            self.box.Show()
            if self.selected:
                self.verify()
            elif previous:
                self.status.text = "Selected material is unavailable. Start normally or choose another stack."
            elif len(options) == 1:
                self.status.text = "No eligible stacks available. " + self.note
            else:
                self.status.text = self.note
        except Exception:
            if not self.box.destroyed:
                self.status.text = "Could not refresh optional inputs. Choose Standard production to start normally."
            _optional_logger.debug("Unable to read optional production materials", exc_info=True)
        finally:
            self._refreshing = False
            if self._refresh_pending:
                self._refresh_pending = False
                self.update(force=True)

    def _refresh_button(self, *_args):
        self.update(force=True)

    def _pick(self, _combo, _label, item_id):
        if self._changing_options or self.box.destroyed:
            return
        self.revision += 1
        self.selected = item_id
        self.verified = None
        if item_id:
            self.verify()
        else:
            self.status.text = self.note

    def clear(self):
        self.revision += 1
        self.selected = 0
        self.verified = None
        if not self.box.destroyed:
            self.combo.SelectItemByValue(0, triggerCallback=False)
            self.status.text = self.note

    def selection(self):
        if not self.selected or self.box.destroyed:
            return 0
        return self.selected if self.current_scope == self.scope() else 0

    def signature(self):
        return self.scope(), self.selected, self.plan_key()

    def verify(self):
        fingerprint = self.signature()
        if fingerprint[2] is None:
            self.status.text = "Add the required inputs to preview this selection."
            return False
        revision = self.revision
        try:
            result = self.preview(self.selected)
            if self.box.destroyed or self.revision != revision or self.signature() != fingerprint:
                return False
            optional = result["optional_input"]
            if optional["item_id"] != self.selected:
                raise ValueError("Preview returned a different optional material")
            stat = optional["stat"]
            self.status.text = "{}: {:g} → {:g} · uses {:g}".format(
                stat["name"], stat["base_value"], stat["value"], optional["quantity"],
            )
            self.verified = fingerprint
            return True
        except Exception:
            if not self.box.destroyed and revision == self.revision:
                self.verified = None
                self.status.text = "Optional preview unavailable. Refresh the stacks or choose Standard production."
            _optional_logger.debug("Unable to preview optional production material", exc_info=True)
            return False

    def ready_to_start(self):
        if self.verified == self.signature():
            return True
        # Require a second press after a newly refreshed delta is displayed.
        self.verify()
        return False

    def start_failed(self):
        self.verified = None
        if not self.box.destroyed:
            self.status.text = "Job did not start. Refresh the stacks or choose Standard production."


def _chemistry_items(controller):
    return {index: assignment.item_ids for index, assignment in controller.assignments.items()}


def _chemistry_plan_key(controller):
    if controller.block_reason is not None or not controller.multiplier or not controller.assignments:
        return None
    return controller.multiplier, tuple(sorted((index, tuple(ids)) for index, ids in _chemistry_items(controller).items()))


def _chemistry_list(controller):
    facility = controller._facility
    if hasattr(facility, "_creation_service"):
        return _fitted_call(facility, "digital_chemistry_list_optional_inputs",
                            recipe_id=controller.recipe_id).get("optional_inputs")
    return facility._remote_service.list_optional_inputs(facility.facility_id, controller.recipe_id, _lane(facility))


def _chemistry_scope(controller):
    facility = controller._facility
    if controller.recipe_id is not None:
        return facility.facility_id, controller.recipe_id, _lane(facility)


def _chemistry_slot_catalog(controller):
    facility = controller._facility
    if hasattr(facility, "_creation_service"):
        result = _fitted_call(facility, "digital_chemistry_list_optional_input_slots", recipe_id=controller.recipe_id)
        if not isinstance(result, Mapping) or "optional_input_slots" not in result:
            raise ValueError("Missing optional input slots")
        return result["optional_input_slots"]
    return facility._remote_service.list_optional_input_slots(facility.facility_id, controller.recipe_id, _lane(facility))


def _chemistry_wire_slots(selection):
    return [{"module_item_id": module_id, "item_id": item_id, "quantity": quantity}
            for module_id, item_id, quantity in selection]


def _chemistry_selection_params(selection):
    if isinstance(selection, tuple):
        return {"optional_input_slots": _chemistry_wire_slots(selection)}
    return {"optional_input_item_id": selection or None}


def _chemistry_stat_lines(stats):
    lines = []
    for stat in stats:
        try:
            if stat["base_value"] != stat["value"]:
                lines.append("{}  {:g} → {:g}".format(stat["name"], stat["base_value"], stat["value"]))
        except (KeyError, TypeError, ValueError):
            _optional_logger.debug("Unable to display an optional Chemistry stat", exc_info=True)
    return lines


class _ChemistryOptionalSlots:
    def __init__(self, namespace, parent, controller):
        self.controller = controller
        self.ui, self.align = namespace["eveui"], namespace["Align"]
        self.scope = None
        self.supported = False
        self.available = {}
        self.rows = {}
        self.verified = None
        self.refreshing = False
        self.previewing = False
        self.box = self._container(parent)
        self.box.Hide()
        try:
            self.ui.EveLabelSmallBold(parent=self.box, align=self.align.TOTOP, text="Optional inputs")
            self.rows_box = self._container(self.box)
            self.ui.Button(parent=self.box, align=self.align.TOTOP, padTop=4,
                           label="Refresh optional inputs", func=self.refresh)
            self.ui.Button(parent=self.box, align=self.align.TOTOP, padTop=4,
                           label="Preview optional inputs", func=self.verify)
            self.ui.Button(parent=self.box, align=self.align.TOTOP, padTop=4,
                           label="Clear optional inputs", func=self.clear)
            self.status = self.ui.EveLabelSmall(parent=self.box, align=self.align.TOTOP, padTop=4, text="")
        except Exception:
            self.box.Close()
            raise

    def _container(self, parent):
        return self.ui.ContainerAutoSize(parent=parent, align=self.align.TOTOP, alignMode=self.align.TOTOP)

    def refresh(self, *_args):
        self.update(force=True)

    def update(self, force=False):
        if self.box.destroyed or self.refreshing:
            return
        scope = _chemistry_scope(self.controller)
        if scope is None:
            self.scope = None
            self.box.Hide()
            return
        if scope == self.scope and not force:
            if self.rows:
                self.box.Show()
                if self.selection() and self.verified != self.signature():
                    self.status.text = "Preview the optional materials for this job setup."
            return
        if scope != self.scope:
            self.box.Hide()
        self.refreshing = True
        previous = self._draft() if scope == self.scope else {}
        try:
            catalog = _chemistry_slot_catalog(self.controller)
        except Exception:
            if scope != self.scope:
                self.supported = False
                self.box.Hide()
            elif self.rows:
                self.status.text = "Optional inputs could not refresh. Clear the selection to start standard production."
            _optional_logger.debug("Unable to read optional Chemistry slots", exc_info=True)
            return
        finally:
            self.refreshing = False
        if self.box.destroyed:
            return
        if scope != _chemistry_scope(self.controller):
            self.update(force=True)
            return
        self.supported = True
        self.scope = scope
        self.rows_box.Flush()
        self.rows.clear()
        self.available = {}
        self.verified = None
        if not isinstance(catalog, Mapping) or not catalog.get("slots"):
            self.box.Hide()
            return
        options = [("Empty", 0)]
        for item in catalog.get("items", ()):
            try:
                item_id, available = item["item_id"], item["quantity"]
                if item_id <= 0 or available <= 0 or not math.isfinite(available):
                    continue
                self.available[item_id] = (item["quantity_kind"], available)
                options.append(("{} · {:g} · #{}".format(_type_label(item["type_id"]), available, item_id), item_id))
            except (KeyError, TypeError, ValueError):
                _optional_logger.debug("Unable to display an optional Chemistry stack", exc_info=True)
        parent = self.rows_box
        slots = catalog["slots"]
        if len(slots) > 3:
            parent = self.ui.ScrollContainer(parent=parent, align=self.align.TOTOP, height=140).mainCont
        for slot in slots:
            try:
                module_id = slot["module_item_id"]
                if not isinstance(module_id, int) or module_id <= 0 or module_id in self.rows:
                    continue
                item_id, quantity = previous.get(module_id, (0, "1"))
                self._add_row(parent, module_id, options, item_id if item_id in self.available else 0, quantity)
            except Exception:
                _optional_logger.debug("Unable to display an optional Chemistry module slot", exc_info=True)
        if self.rows:
            self.status.text = "Enter total quantities for this batch. Empty slots use standard production."
            self.box.Show()

    def _add_row(self, parent, module_id, options, item_id, quantity):
        row = self._container(parent)
        try:
            self.ui.EveLabelSmall(parent=row, align=self.align.TOTOP, text="Module #{}".format(module_id))
            combo = self.ui.Combo(parent=row, align=self.align.TOTOP, options=options, select=item_id,
                                  callback=self._inputs_changed)
            edit = self.ui.SingleLineEditText(parent=row, align=self.align.TOTOP, height=25,
                                              setvalue=quantity, maxLength=20, hintText="Total batch quantity")
            edit.OnChange = self._inputs_changed
        except Exception:
            row.Close()
            raise
        self.rows[module_id] = combo, edit

    def _inputs_changed(self, *_args):
        if not self.box.destroyed:
            self.verified = None
            self.status.text = "Preview the optional materials for this job setup."

    def _draft(self):
        return {module_id: (combo.GetValue(), edit.GetValue(registerHistory=False))
                for module_id, (combo, edit) in self.rows.items()}

    def selection(self):
        if self.box.destroyed or not self.rows or self.scope != _chemistry_scope(self.controller):
            return ()
        selected = []
        for module_id, (item_id, entered) in self._draft().items():
            if not item_id:
                continue
            raw = str(entered).strip()
            kind, _available = self.available[item_id]
            quantity = None
            if re.fullmatch(r"\d+(?:\.\d{1,4})?" if kind == "continuous" else r"\d+", raw):
                quantity = float(raw) if kind == "continuous" else int(raw)
            selected.append((module_id, item_id, quantity))
        return tuple(selected)

    def signature(self):
        return self.scope, _chemistry_plan_key(self.controller), self.selection()

    def verify(self, *_args):
        if self.box.destroyed or self.previewing:
            return False
        self.verified = None
        signature = self.signature()
        selection = signature[2]
        if not selection:
            self.status.text = "Standard production selected."
            return True
        if signature[1] is None:
            self.status.text = "Add the required inputs to preview these optional materials."
            return False
        totals = {}
        for _module_id, item_id, quantity in selection:
            if quantity is None or quantity <= 0:
                self.status.text = "Enter a positive quantity for each selected material."
                return False
            totals[item_id] = totals.get(item_id, 0) + quantity
            if totals[item_id] - self.available[item_id][1] > 1e-7:
                self.status.text = "The selected stack does not have enough material for this batch."
                return False
        self.previewing = True
        try:
            plan = _chemistry_preview(self.controller, selection)
            if self.box.destroyed or signature != self.signature():
                return False
            accepted = [(row["module_item_id"], row["item_id"], row["quantity"]) for row in plan["optional_inputs"]]
            if sorted(accepted) != sorted(selection):
                raise ValueError("Preview returned a different optional selection")
            lines = _chemistry_stat_lines(plan["optional_stats"])
            self.status.text = "<br>".join(lines or ["No stat change"])
            self.verified = signature
            return True
        except Exception:
            if not self.box.destroyed and signature == self.signature():
                self.status.text = "Optional preview unavailable. Check the quantities or clear the selection."
            _optional_logger.debug("Unable to preview optional Chemistry slots", exc_info=True)
            return False
        finally:
            self.previewing = False

    def ready_to_start(self):
        if self.verified == self.signature():
            return True
        self.verify()
        return False

    def start_failed(self):
        self.verified = None
        if not self.box.destroyed:
            self.status.text = "Job did not start. Refresh optional inputs or clear them for standard production."

    def clear(self, *_args):
        if not self.box.destroyed:
            for combo, edit in self.rows.values():
                combo.SelectItemByValue(0, triggerCallback=False)
                edit.SetValue("1")
            self.verified = None
            self.status.text = "Standard production selected."


def _fitted_chemistry_preview(controller, selection):
    return _fitted_call(controller._facility, "digital_chemistry_preview", recipe_id=controller.recipe_id,
                        input_item_ids=_chemistry_items(controller), requested_multiplier=controller.multiplier,
                        **_chemistry_selection_params(selection))


class _ChemistryHardpointPreview:
    def __init__(self, namespace, parent, controller):
        self.controller = controller
        self.status = namespace["eveui"].EveLabelSmall(parent=parent, align=namespace["Align"].TOTOP,
                                                       padTop=4, text="")
        self.status.Hide()
        self.key = None
        self.quote = None
        self.blocked = False

    def selection(self):
        section = getattr(self.controller, "_evejs_optional_materials", None)
        return section.selection() if section is not None else 0

    def signature(self, item_id):
        controller, facility = self.controller, self.controller._facility
        if (getattr(controller, "_facility_type_id", None) not in _HARDPOINT_FACILITY_TYPES or
                controller.recipe_id is None or not hasattr(facility, "_creation_service")):
            return None
        plan = _chemistry_plan_key(controller)
        if plan is None:
            return None
        creation_id = getattr(facility, "creation_id", getattr(facility, "_creation_id", None))
        return (creation_id, facility.facility_id, controller.recipe_id, item_id, plan)

    def current(self, key):
        return key is not None and not self.status.destroyed and self.signature(self.selection()) == key

    def record(self, key, result):
        if not self.current(key):
            return
        self.blocked = False
        hardpoint = result.get("hardpoint")
        if hardpoint is None:
            self.quote = None
            self.status.Hide()
        else:
            quote = hardpoint["quote"]
            if not isinstance(quote, str) or not quote:
                raise ValueError("Production hardpoint preview requires a quote")
            name = hardpoint.get("name") or "Cycle Controller"
            self.status.text = "{}  ·  {:g} s → {:g} s per run  ·  {:g} s for this batch".format(
                name, hardpoint["base_run_seconds"], hardpoint["run_seconds"], result["plan"]["duration"],
            )
            grid = hardpoint.get("power_grid_mw")
            if grid:
                self.status.text += "<br>+{:g} MW · Builds thermal signature during jobs".format(grid)
            self.status.Show()
            self.quote = quote
        self.key = key

    def update(self, force=False):
        if self.status.destroyed:
            return
        item_id = self.selection()
        key = self.signature(item_id)
        if key == self.key and (not force or key is None):
            return
        previous_quote = self.quote
        self.key = None
        self.quote = None
        self.blocked = False
        self.status.Hide()
        if key is None:
            return
        try:
            self.record(key, _fitted_chemistry_preview(self.controller, item_id))
        except Exception as error:
            _optional_logger.debug("Unable to load the production hardpoint preview", exc_info=True)
            self.record_error(key, error, had_quote=previous_quote is not None)

    def record_error(self, key, error, had_quote=False):
        if self.current(key) and (had_quote or _overclocker_power_denial(error)):
            self.start_failed(error)

    def start_failed(self, error=None):
        self.key = None
        self.quote = None
        denial = _overclocker_power_denial(error)
        self.blocked = denial is not None
        if not self.status.destroyed:
            self.status.text = denial or "Job did not start. Preview the current duration and try again."
            self.status.Show()


def _chemistry_preview(controller, selection):
    facility = controller._facility
    if hasattr(facility, "_creation_service"):
        preview = getattr(controller, "_evejs_chemistry_hardpoint_preview", None)
        key = preview.signature(selection) if preview is not None else None
        try:
            result = _fitted_chemistry_preview(controller, selection)
        except Exception as error:
            if preview is not None:
                _ignore_optional_error("Unable to show the production hardpoint error", preview.record_error, key, error)
            raise
        if preview is not None:
            _ignore_optional_error("Unable to display the production hardpoint preview", preview.record, key, result)
        return result.get("plan")
    if isinstance(selection, tuple):
        return facility._remote_service.preview_with_optional_input_slots(
            facility.facility_id, controller.recipe_id, _chemistry_items(controller),
            controller.multiplier, _chemistry_wire_slots(selection), _lane(facility),
        )
    return facility._remote_service.preview_with_optional_inputs(
        facility.facility_id, controller.recipe_id, _chemistry_items(controller),
        controller.multiplier, selection, _lane(facility),
    )


def _chemistry_start(controller, inventory, selection, quote=None):
    facility = controller._facility
    inputs = _chemistry_items(controller)
    if hasattr(facility, "_creation_service"):
        extra = {"hardpoint_quote": quote} if quote is not None else {}
        return _fitted_call(facility, "digital_chemistry_start", recipe_id=controller.recipe_id,
                            input_item_ids=inputs, requested_multiplier=controller.multiplier,
                            destination_id=inventory.itemID, destination_flag_id=inventory.locationFlag,
                            **_chemistry_selection_params(selection), **extra)
    if isinstance(selection, tuple):
        return facility._remote_service.start_with_optional_input_slots(
            facility.facility_id, controller.recipe_id, inputs, controller.multiplier,
            _chemistry_wire_slots(selection), _lane(facility),
        )
    return facility._remote_service.start_with_optional_inputs(
        facility.facility_id, controller.recipe_id, inputs, controller.multiplier, selection, _lane(facility),
    )


def _refresh_chemistry_optional_controls(outcome):
    slots = getattr(outcome, "_evejs_optional_slots", None)
    legacy = getattr(outcome, "_evejs_legacy_optional_materials", None)
    summary = getattr(outcome, "_evejs_paid_optional_inputs", None)
    job = getattr(outcome, "_job", None)
    if job is not None:
        for section in (slots, legacy):
            if section is not None:
                section.box.Hide()
        if summary is not None:
            plan = getattr(job, "frozen_plan", {})
            materials = plan.get("optional_inputs") or ([plan["optional_input"]] if plan.get("optional_input") else [])
            stats = plan.get("optional_stats") or ([materials[0]["stat"]] if materials and "stat" in materials[0] else [])
            lines = []
            for material in materials:
                try:
                    label = "{} × {:g}".format(_type_label(material["type_id"]), material["quantity"])
                    if material.get("module_item_id"):
                        label = "Module #{} · {}".format(material["module_item_id"], label)
                    lines.append(label)
                except (KeyError, TypeError, ValueError):
                    _optional_logger.debug("Unable to display a paid Chemistry input", exc_info=True)
            stat_lines = _chemistry_stat_lines(stats)
            lines.extend(stat_lines or (["No stat change"] if materials else []))
            summary.text = "<br>".join(["Paid optional inputs", *lines]) if lines else ""
            (summary.Show if lines else summary.Hide)()
        return
    if summary is not None:
        summary.Hide()
    if slots is not None:
        _ignore_optional_error("Unable to refresh Chemistry optional slots", slots.update)
    if slots is not None and slots.supported:
        outcome._controller._evejs_optional_materials = slots
        if legacy is not None:
            legacy.box.Hide()
    elif legacy is not None:
        outcome._controller._evejs_optional_materials = legacy
        _ignore_optional_error("Unable to refresh prior Chemistry optional materials", legacy.update)
        if legacy.catalog is not None:
            legacy.box.Show()


def _patch_optional_chemistry(controller_type, namespace):
    outcome_type = namespace["OutcomePanel"]
    panel_type = namespace["ActiveRecipePanel"]
    original_build = outcome_type._build_action
    original_close = outcome_type.Close
    original_refresh_job = getattr(outcome_type, "refresh_job", None)
    original_start = controller_type.start

    def build_action(self):
        original_build(self)
        controller = self._controller
        controller._evejs_optional_outcome = self
        try:
            self._evejs_optional_slots = _ChemistryOptionalSlots(namespace, self._action_box, controller)
            self._evejs_paid_optional_inputs = namespace["eveui"].EveLabelSmall(
                parent=self._action_box, align=namespace["Align"].TOTOP, padTop=4, text="",
            )
            self._evejs_paid_optional_inputs.Hide()
        except Exception:
            _optional_logger.debug("Unable to build Chemistry optional slots", exc_info=True)
        try:
            if (getattr(controller, "_facility_type_id", None) in _HARDPOINT_FACILITY_TYPES and
                    hasattr(controller._facility, "_creation_service")):
                hardpoint = _ChemistryHardpointPreview(namespace, self._action_box, controller)
                self._evejs_chemistry_hardpoint_preview = hardpoint
                controller._evejs_chemistry_hardpoint_preview = hardpoint
                hardpoint.update()
        except Exception:
            _optional_logger.debug("Unable to build the production hardpoint preview", exc_info=True)
        try:
            section = _OptionalMaterials(
                namespace, self._action_box,
                lambda: _chemistry_scope(controller),
                lambda: _chemistry_list(controller), lambda: _chemistry_plan_key(controller),
                lambda item_id: _chemistry_preview(controller, item_id),
                "Optional materials apply to every run in this batch.",
            )
            self._evejs_legacy_optional_materials = section
        except Exception:
            _optional_logger.debug("Unable to build Digital Chemistry optional inputs", exc_info=True)
        _ignore_optional_error("Unable to initialize Chemistry optional inputs", _refresh_chemistry_optional_controls, self)

    def close(self):
        hardpoint = getattr(self, "_evejs_chemistry_hardpoint_preview", None)
        if hardpoint is not None and getattr(self._controller, "_evejs_chemistry_hardpoint_preview", None) is hardpoint:
            self._controller._evejs_chemistry_hardpoint_preview = None
        if getattr(self._controller, "_evejs_optional_outcome", None) is self:
            self._controller._evejs_optional_outcome = None
            self._controller._evejs_optional_materials = None
        legacy = getattr(self, "_evejs_legacy_optional_materials", None)
        if legacy is not None:
            _ignore_optional_error("Unable to close prior optional materials", legacy.close)
        return original_close(self)

    def start(self, inventory):
        section = getattr(self, "_evejs_optional_materials", None)
        selection = section.selection() if section is not None else 0
        if selection and (self.block_reason is not None or not section.ready_to_start()):
            return False
        hardpoint = getattr(self, "_evejs_chemistry_hardpoint_preview", None)
        quote = None
        if hardpoint is not None:
            key = hardpoint.signature(selection)
            if key is not None:
                if key != hardpoint.key or hardpoint.quote is None:
                    hardpoint.update(force=True)
                    if hardpoint.quote is not None:
                        # Let the player see a newly quoted duration before paying.
                        return False
                if hardpoint.blocked:
                    return False
                quote = hardpoint.quote
        if not selection and quote is None:
            return original_start(self, inventory)
        start_error = None
        try:
            started = _chemistry_start(self, inventory, selection, quote)
        except Exception as error:
            _optional_logger.debug("Digital Chemistry start with an extension failed", exc_info=True)
            start_error = error
            started = None
        if started is None:
            if quote is not None:
                hardpoint.start_failed(start_error)
            if selection:
                section.start_failed()
            return False
        if selection:
            _ignore_optional_error("Unable to clear paid Digital Chemistry selection", section.clear)
        self._slot_choices = {}
        self._assignments = {}
        _ignore_optional_error("Unable to update paid Digital Chemistry input plan", self._rederive)
        _ignore_optional_error("Unable to refresh paid Digital Chemistry job", self.refresh_jobs)
        _ignore_optional_error("Unable to signal paid Digital Chemistry input change", self.on_plan_changed)
        _ignore_optional_error("Unable to signal paid Digital Chemistry job", _notify_job_started, self._facility_id)
        return True

    def after_refresh(original):
        def refresh(self, *args, **kwargs):
            result = original(self, *args, **kwargs)
            outcome = getattr(self._controller, "_evejs_optional_outcome", None)
            if outcome is not None:
                _ignore_optional_error("Unable to update Chemistry optional materials", _refresh_chemistry_optional_controls, outcome)
            hardpoint = getattr(self._controller, "_evejs_chemistry_hardpoint_preview", None)
            if hardpoint is not None:
                _ignore_optional_error("Unable to refresh the production hardpoint preview", hardpoint.update)
            return result
        return refresh

    def refresh_job(self):
        result = original_refresh_job(self)
        _ignore_optional_error("Unable to display the paid Chemistry choices", _refresh_chemistry_optional_controls, self)
        return result

    outcome_type._build_action = build_action
    outcome_type.Close = close
    if original_refresh_job is not None:
        outcome_type.refresh_job = refresh_job
    controller_type.start = start
    for name in ("_on_recipe_changed", "_on_plan_changed", "_on_runs_changed", "_on_jobs_changed"):
        setattr(panel_type, name, after_refresh(getattr(panel_type, name)))


def _industry_strategy(controller):
    return controller._service.get_facility_strategy(controller._facility_id)


def _industry_list(controller):
    strategy = _industry_strategy(controller)
    blueprint_id = controller.active_blueprint.blueprint_id
    if hasattr(strategy, "_creation_service"):
        return _fitted_call(strategy, "industry_get_optional_inputs", blueprint_id=blueprint_id,
                            lane_id=_lane(strategy)).get("optional_inputs")
    return strategy._remote_service.get_optional_inputs(strategy.facility_id, blueprint_id, _lane(strategy))


def _industry_optional_job(controller, item_id, preview):
    strategy = _industry_strategy(controller)
    blueprint = controller.active_blueprint
    if hasattr(strategy, "_creation_service"):
        ability = "industry_preview_with_optional_inputs" if preview else "industry_start_production"
        return _fitted_call(strategy, ability, blueprint_id=blueprint.blueprint_id, blueprint_hash=blueprint.content_hash,
                            optional_input_item_id=item_id, lane_id=_lane(strategy))
    method = "preview_with_optional_inputs" if preview else "start_with_optional_inputs"
    return getattr(strategy._remote_service, method)(
        strategy.facility_id, blueprint.blueprint_id, blueprint.content_hash, None, item_id, _lane(strategy),
    )


def _industry_scope(controller):
    blueprint = controller.active_blueprint
    return (blueprint.blueprint_id, blueprint.content_hash, _lane(_industry_strategy(controller))) if blueprint else None


def _industry_optional_blueprints(strategy, lane_id):
    fitted = hasattr(strategy, "_creation_service")
    try:
        if fitted:
            result = _fitted_call(strategy, "industry_get_optional_blueprints", lane_id=lane_id)
            rows = result.get("blueprints") if isinstance(result, Mapping) else None
        else:
            rows = strategy._remote_service.get_optional_blueprints(strategy.facility_id, lane_id)
        if isinstance(rows, (list, tuple)):
            return rows
    except Exception:
        _optional_logger.debug("Industry optional blueprint list unavailable", exc_info=True)

    # Older servers publish the Hull Repairer alone through this endpoint.
    if fitted:
        result = _fitted_call(strategy, "industry_get_optional_pilot_blueprint", lane_id=lane_id)
        pilot = result.get("blueprint") if isinstance(result, Mapping) else None
    else:
        pilot = strategy._remote_service.get_optional_pilot_blueprint(strategy.facility_id, lane_id)
    return [pilot] if isinstance(pilot, Mapping) else []


def _emergency_industry_recovery(controller):
    return (getattr(controller, "_facility_type_id", None) in (95302, 95486)
            and hasattr(getattr(controller, "_strategy", None), "_creation_service"))


def _patch_optional_industry_blueprints(controller_type):
    from types import SimpleNamespace
    from frontier.industry.client import utility
    from frontier.industry.common.model import FacilityBlueprint

    native_available = controller_type.available_blueprints
    native_data = utility.get_blueprint_data
    optional_display_data = {}

    def get_display_data(blueprint_id):
        try:
            return native_data(blueprint_id)
        except KeyError:
            if blueprint_id in optional_display_data:
                return optional_display_data[blueprint_id]
            try:
                from neotype import data as chemistry

                recipe = chemistry.get_recipe(blueprint_id)
                if getattr(recipe, "evejsMigratedIndustry", False):
                    return SimpleNamespace(primaryTypeID=recipe.primaryTypeID, name=recipe.nameID, icon=None)
            except Exception:
                _optional_logger.debug("Unable to read legacy Industry recovery display data", exc_info=True)
            raise

    def available_blueprints(self):
        if _emergency_industry_recovery(self):
            return []
        native = native_available.fget(self)
        try:
            strategy = _industry_strategy(self)
            lane_id = _lane(strategy)
            cached = getattr(self, "_evejs_optional_blueprints", None)
            if cached is None or cached[0] != lane_id:
                optional_blueprints = {}
                rows = _industry_optional_blueprints(strategy, lane_id)
                if lane_id != _lane(_industry_strategy(self)):
                    return native
                for data in rows:
                    try:
                        blueprint = FacilityBlueprint.from_dict(data)
                        primary_type_id = data.get("primary_type_id")
                        if primary_type_id not in blueprint.outputs:
                            primary_type_id = next(iter(blueprint.outputs))
                        optional_display_data[blueprint.blueprint_id] = SimpleNamespace(
                            primaryTypeID=primary_type_id, name=None, icon=None,
                        )
                        optional_blueprints[blueprint.blueprint_id] = blueprint
                    except (AttributeError, KeyError, TypeError, ValueError, StopIteration):
                        _optional_logger.debug("Unable to display an optional Industry blueprint", exc_info=True)
                self._evejs_optional_blueprints = (lane_id, optional_blueprints)
            else:
                optional_blueprints = cached[1]
            native_ids = {blueprint.blueprint_id for blueprint in native}
            return [*native, *(blueprint for blueprint_id, blueprint in optional_blueprints.items()
                               if blueprint_id not in native_ids)]
        except Exception:
            _optional_logger.debug("Unable to load the optional Industry blueprint", exc_info=True)
        return native

    utility.get_blueprint_data = get_display_data
    controller_type.available_blueprints = native_available.getter(available_blueprints)


def _patch_emergency_industry_recovery(namespace):
    from frontier.industry.common.model import ProductionState

    controller_type = namespace["FacilityPageController"]
    production_type = namespace["ProductionContainer"]
    panel_type = namespace["ActiveBlueprintPanel"]
    coupler_type = namespace["BlueprintCargoCoupler"]
    stock_slots = controller_type._update_slot_controllers
    stock_cta = production_type._update_cta_button
    stock_drop = panel_type._on_drop_input
    stock_deposit_types = coupler_type._input_type_ids

    def update_slots(self):
        stock_slots(self)
        if _emergency_industry_recovery(self):
            for slot in self.input_slots:
                slot._deposit = None

    def update_cta(self):
        stock_cta(self)
        if _emergency_industry_recovery(self._controller):
            self._cta_button.display = self._controller.facility_instance.production_state == ProductionState.RUNNING

    def drop_input(self, *args, **kwargs):
        if not _emergency_industry_recovery(self._controller):
            return stock_drop(self, *args, **kwargs)

    def deposit_types(self):
        if _emergency_industry_recovery(self._controller):
            return ()
        return stock_deposit_types(self)

    controller_type._update_slot_controllers = update_slots
    production_type._update_cta_button = update_cta
    panel_type._on_drop_input = drop_input
    coupler_type._input_type_ids = deposit_types


def _patch_optional_industry(namespace):
    production_type = namespace["ProductionContainer"]
    controller_type = namespace["FacilityPageController"]
    original_layout = production_type._layout
    original_close = production_type.Close
    original_start = controller_type.start_production
    _ignore_optional_error("Unable to extend the Industry blueprint picker", _patch_optional_industry_blueprints, controller_type)
    _ignore_optional_error("Unable to configure Industry recovery controls", _patch_emergency_industry_recovery, namespace)

    def layout(self):
        original_layout(self)
        controller = self._controller
        if not _emergency_industry_recovery(controller):
            try:
                section = _OptionalMaterials(
                    namespace, self, lambda: _industry_scope(controller), lambda: _industry_list(controller),
                    lambda: None if controller.get_start_errors() else _industry_scope(controller),
                    lambda item_id: _industry_optional_job(controller, item_id, True),
                    "Optional materials use extra lane stock and modify the first run only.",
                )
                self._evejs_optional_materials = section
                controller._evejs_optional_materials = section
                section.update()
                self._evejs_extra_materials = _IndustryExtraMaterials(namespace, section, controller)
            except Exception:
                _optional_logger.debug("Unable to build Industry optional inputs", exc_info=True)
        try:
            self._evejs_optional_outputs = _IndustryOptionalOutputs(namespace, self, controller)
        except Exception:
            _optional_logger.debug("Unable to build Industry modified outputs", exc_info=True)

    def close(self):
        section = getattr(self, "_evejs_optional_materials", None)
        if section is not None:
            if getattr(self._controller, "_evejs_optional_materials", None) is section:
                self._controller._evejs_optional_materials = None
            _ignore_optional_error("Unable to close optional materials", section.close)
        return original_close(self)

    def start(self):
        if _emergency_industry_recovery(self):
            return
        section = getattr(self, "_evejs_optional_materials", None)
        item_id = section.selection() if section is not None else 0
        if not item_id:
            return original_start(self)
        facility = self.facility_instance
        if facility.requesting or not self.check_start_errors() or not section.ready_to_start():
            return
        blueprint = self.active_blueprint
        facility.set_requesting(True)
        try:
            result = _industry_optional_job(self, item_id, False)
            if result is None or result is False:
                raise ValueError("Industry start returned no job")
        except Exception:
            _optional_logger.debug("Optional Industry start failed", exc_info=True)
            section.start_failed()
            return
        finally:
            facility.set_requesting(False)
        _ignore_optional_error("Unable to clear paid Industry selection", section.clear)
        try:
            from frontier.industry.common.model import ProductionState
            facility.update_production_state(ProductionState.RUNNING)
        except Exception:
            _optional_logger.debug("Unable to refresh paid Industry production", exc_info=True)
        _ignore_optional_error("Unable to signal paid Industry production", _notify_job_started, self._facility_id, blueprint)

    def after_refresh(original):
        def refresh(self, *args, **kwargs):
            result = original(self, *args, **kwargs)
            section = getattr(self, "_evejs_optional_materials", None)
            if section is not None:
                _ignore_optional_error("Unable to refresh Industry optional materials", section.update)
            return result
        return refresh

    production_type._layout = layout
    production_type.Close = close
    controller_type.start_production = start
    for name in ("_on_items_changed", "_on_production_changed"):
        setattr(production_type, name, after_refresh(getattr(production_type, name)))


class _IndustryOptionalOutputs:
    def __init__(self, namespace, parent, controller):
        self.controller = controller
        eveui, align = namespace["eveui"], namespace["Align"]
        self.box = eveui.ContainerAutoSize(parent=parent, align=align.TOTOP,
                                          alignMode=align.TOTOP, padTop=8)
        try:
            eveui.Button(parent=self.box, align=align.TOTOP, label="Find modified outputs", func=self._find)
            self.outputs = eveui.Combo(parent=self.box, align=align.TOTOP, padTop=4,
                                       options=[("Choose modified output", 0)])
            self.destinations = eveui.Combo(parent=self.box, align=align.TOTOP, padTop=4,
                                            options=[("Choose destination", 0)])
            self.withdraw = eveui.Button(parent=self.box, align=align.TOTOP, padTop=4,
                                         label="Withdraw selected output", func=self._withdraw)
            self.status = eveui.EveLabelSmall(parent=self.box, align=align.TOTOP, padTop=4, text="")
            self._show_choices(False)
        except Exception:
            self.box.Close()
            raise

    def _show_choices(self, show):
        for widget in (self.outputs, self.destinations, self.withdraw):
            (widget.Show if show else widget.Hide)()

    def _find(self, *_args):
        try:
            strategy = _industry_strategy(self.controller)
            if hasattr(strategy, "_creation_service"):
                rows = _fitted_call(strategy, "industry_get_optional_output_items", lane_id=_lane(strategy))["items"]
            else:
                rows = strategy._remote_service.get_optional_output_items(strategy.facility_id, _lane(strategy))
            output_options = [("Choose modified output", 0)]
            for row in rows:
                try:
                    item_id = int(row["item_id"])
                    type_id = row["type_id"]
                    text = _type_label(type_id)
                    stat = row.get("stat")
                    if stat is None and type_id == 95316 and isinstance(row.get("properties"), Mapping):
                        stat = {"name": "Repair amount", "value": row["properties"].get(114)}
                    if isinstance(stat, Mapping):
                        name, value = stat.get("name"), stat.get("value")
                        if isinstance(name, str) and name and isinstance(value, (int, float)) and math.isfinite(value):
                            text += " · {} {:g}".format(name, value)
                    output_options.append(("{} · #{}".format(text, str(item_id)[-5:]), item_id))
                except (KeyError, TypeError, ValueError):
                    _optional_logger.debug("Unable to display modified output", exc_info=True)
            destinations = [("Choose destination", 0)]
            for inventory in self.controller.get_nearby_inventories():
                try:
                    destinations.append((inventory.GetName(), (inventory.itemID, inventory.locationFlag)))
                except Exception:
                    _optional_logger.debug("Unable to list modified output destination", exc_info=True)
            if self.box.destroyed:
                return
            self.outputs.LoadOptions(output_options, select=0)
            self.destinations.LoadOptions(destinations, select=0)
            self._show_choices(len(output_options) > 1)
            self.status.text = "" if len(output_options) > 1 else "No modified output in this lane."
        except Exception:
            if not self.box.destroyed:
                self.status.text = "Could not find modified output."
            _optional_logger.debug("Unable to find modified output", exc_info=True)

    def _withdraw(self, *_args):
        item_id, destination = self.outputs.GetValue(), self.destinations.GetValue()
        if not item_id or not destination:
            self.status.text = "Choose an output and a destination."
            return
        try:
            strategy = _industry_strategy(self.controller)
            inventory_id, flag_id = destination
            if hasattr(strategy, "_creation_service"):
                result = _fitted_call(strategy, "industry_withdraw_optional_output_items", items={item_id: 1},
                                      inventory_id=inventory_id, inventory_flag=flag_id, lane_id=_lane(strategy))
            else:
                result = strategy._remote_service.withdraw_optional_output_items(
                    strategy.facility_id, {item_id: 1}, inventory_id, flag_id, _lane(strategy),
                )
            if result is None or result is False:
                raise ValueError("Industry withdrawal returned no result")
        except Exception:
            if not self.box.destroyed:
                self.status.text = "Withdrawal failed. Check the destination and refresh modified outputs."
            _optional_logger.debug("Unable to withdraw modified output", exc_info=True)
            return
        if not self.box.destroyed:
            self._find()


class _IndustryExtraMaterials:
    def __init__(self, namespace, section, controller):
        self.section = section
        self.controller = controller
        self.rows = {}
        self.scope = None
        eveui, align = namespace["eveui"], namespace["Align"]
        self.box = eveui.ContainerAutoSize(parent=section.box, align=align.TOTOP, alignMode=align.TOTOP, padTop=4)
        try:
            eveui.Button(parent=self.box, align=align.TOTOP, label="Find extra materials", func=self._find)
            self.combo = eveui.Combo(parent=self.box, align=align.TOTOP, padTop=4,
                                     options=[("Choose cargo stack", 0)])
            self.deposit = eveui.Button(parent=self.box, align=align.TOTOP, padTop=4,
                                        label="Deposit selected material", func=self._deposit)
            self.combo.Hide()
            self.deposit.Hide()
        except Exception:
            self.box.Close()
            raise

    def _find(self, *_args):
        self.rows = {}
        self.scope = self.section.scope()
        try:
            choices = {choice["type_id"]: int(choice["quantity_per_run"])
                       for choice in (self.section.catalog or {}).get("choices", ())}
            options = [("Choose cargo stack", 0)]
            for inventory in self.controller.get_nearby_inventories():
                try:
                    items = inventory.GetItems()
                except Exception:
                    _optional_logger.debug("Unable to read an inventory for extra materials", exc_info=True)
                    continue
                for item in items:
                    try:
                        quantity = choices.get(item.typeID)
                        if quantity and not item.singleton and item.stacksize >= quantity and item.itemID not in self.rows:
                            self.rows[item.itemID] = item.typeID, quantity
                            options.append(("{} · deposit {} · #{}".format(
                                _type_label(item.typeID), quantity, str(item.itemID)[-5:]), item.itemID))
                    except Exception:
                        _optional_logger.debug("Unable to read an extra material stack", exc_info=True)
            if self.box.destroyed or self.scope != self.section.scope():
                return
            self.combo.LoadOptions(options, select=0)
            if self.rows:
                self.combo.Show()
                self.deposit.Show()
            else:
                self.combo.Hide()
                self.deposit.Hide()
                self.section.status.text = "No eligible extra materials in nearby cargo."
        except Exception:
            _optional_logger.debug("Unable to list extra Industry materials", exc_info=True)
            if not self.box.destroyed:
                self.section.status.text = "Could not list extra materials from nearby cargo."

    def _deposit(self, *_args):
        item_id = self.combo.GetValue()
        if not item_id or item_id not in self.rows or self.scope != self.section.scope():
            self.section.status.text = "Choose a cargo stack for this blueprint."
            return
        type_id, quantity = self.rows[item_id]
        try:
            strategy = _industry_strategy(self.controller)
            items = {item_id: quantity}
            if hasattr(strategy, "_creation_service"):
                moved, _ = strategy.deposit_input_items(items)
            else:
                moved, _ = strategy._remote_service.deposit_input_items(strategy.facility_id, items, _lane(strategy))
            if moved.get(type_id, 0) < quantity:
                raise ValueError("Extra material deposit was incomplete")
        except Exception:
            _optional_logger.debug("Unable to deposit extra Industry material", exc_info=True)
            if not self.box.destroyed:
                self.section.status.text = "Deposit failed. Check the stack and available lane storage."
            return
        if not self.box.destroyed:
            self.combo.Hide()
            self.deposit.Hide()
            self.section.update(force=True)
