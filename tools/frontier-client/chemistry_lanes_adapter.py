"""Route the 3712181 native Digital Chemistry page to the selected job lane."""


def _evejs_install_chemistry_lanes(namespace, member):
    if member == "facility":
        _evejs_patch_chemistry_facility(namespace["AssemblyClientFacility"])
    else:
        _evejs_patch_chemistry_page(namespace)


def _evejs_patch_chemistry_facility(facility_type):
    original_call = facility_type._call
    lane_methods = frozenset({
        "get_facility_job", "start", "discontinue", "complete", "jettison",
    })

    def call(self, method, error_header, *args, **kwargs):
        lane_id = getattr(self, "_evejs_chemistry_lane_id", 1)
        if method in lane_methods and lane_id != 1:
            args = (*args, lane_id)
        return original_call(self, method, error_header, *args, **kwargs)

    def get_job_lanes(self):
        return self._remote_service.get_job_lanes(self.facility_id)

    facility_type._call = call
    facility_type._evejs_get_chemistry_job_lanes = get_job_lanes


def _evejs_patch_chemistry_page(namespace):
    page_type = namespace["RecipePage"]
    original_build_body = page_type._build_body
    original_close = page_type.Close
    logger = namespace["logger"]

    def build_body(self):
        original_build_body(self)
        controller = self._controller
        facility = controller._facility
        get_job_lanes = getattr(facility, "_evejs_get_chemistry_job_lanes", None)
        if get_job_lanes is None:
            return

        def read_lanes():
            try:
                rows = get_job_lanes() or ()
            except Exception:
                logger.debug("Digital Chemistry lane discovery unavailable", exc_info=True)
                return {}
            if not isinstance(rows, (list, tuple)):
                return {}
            lanes = {}
            for row in rows:
                try:
                    lane_id = int(row["lane_id"])
                    if 1 <= lane_id <= 16 and (row.get("enabled") or row.get("occupied")):
                        lanes[lane_id] = row
                except (KeyError, TypeError, ValueError):
                    continue
            return lanes

        lanes = read_lanes()
        if list(lanes) in ([], [1]):
            return

        def label(lane_id, row):
            return "Lane {}{}".format(lane_id, " *" if row.get("occupied") else "")

        def can_select(row):
            # A disabled lane with the pilot's paid job can still be drained.
            return bool(row.get("can_use") or row.get("job"))

        switching = False
        buttons = {}

        def first_selectable():
            return next((lane_id for lane_id in buttons if can_select(lanes.get(lane_id, {}))), None)

        def refresh_buttons():
            latest = read_lanes()
            for lane_id, button in buttons.items():
                try:
                    row = latest.get(lane_id)
                    if row is not None:
                        lanes[lane_id] = row
                        button.SetText(label(lane_id, row))
                        button.isDisabled = not can_select(row)
                    elif latest:
                        lanes.pop(lane_id, None)
                        button.isDisabled = True
                except Exception:
                    logger.debug("Unable to refresh Digital Chemistry lane %s", lane_id, exc_info=True)
            current = getattr(facility, "_evejs_chemistry_lane_id", 1)
            if latest and not switching and not can_select(lanes.get(current, {})):
                selected = first_selectable()
                if selected is not None:
                    group.SelectByID(selected)

        def select_lane(lane_id, *_args, **_kwargs):
            nonlocal switching
            previous = getattr(facility, "_evejs_chemistry_lane_id", 1)
            if switching or lane_id == previous or not can_select(lanes.get(lane_id, {})):
                return
            switching = True
            facility._evejs_chemistry_lane_id = lane_id
            try:
                controller.refresh_jobs()
            except Exception:
                facility._evejs_chemistry_lane_id = previous
                logger.exception("Unable to load Digital Chemistry lane %s", lane_id)
                try:
                    group.SelectByID(previous)
                except Exception:
                    logger.debug("Unable to restore the previous Digital Chemistry lane", exc_info=True)
                return
            finally:
                switching = False
            try:
                self.step_back()
                recipe_id = controller.facility_job_recipe_id
                if recipe_id is not None and recipe_id != controller.recipe_id:
                    controller.select_recipe(recipe_id)
                else:
                    controller._slot_choices.clear()
                    controller._replan()
                if recipe_id is not None:
                    self._toggle.SelectByID(namespace["_PRODUCTION"])
            except Exception:
                logger.exception("Unable to refresh the Digital Chemistry recipe for lane %s", lane_id)

        try:
            group = namespace["FloatingToggleButtonGroup"](
                parent=self, align=namespace["Align"].CENTERTOP, top=36,
                width=max(280, 60 * len(lanes)), callback=select_lane,
            )
        except Exception:
            logger.exception("Unable to construct Digital Chemistry lane selector")
            return
        for lane_id, row in sorted(lanes.items()):
            try:
                buttons[lane_id] = group.AddButton(
                    lane_id, label(lane_id, row), isDisabled=not can_select(row),
                )
            except Exception:
                logger.debug("Unable to add Digital Chemistry lane %s", lane_id, exc_info=True)
        if not buttons:
            group.Close()
            return

        self._main.padTop += 40
        selected = getattr(facility, "_evejs_chemistry_lane_id", 1)
        if selected not in buttons or not can_select(lanes[selected]):
            selected = first_selectable()
        if selected is not None:
            group.SelectByID(selected)
        controller.on_jobs_changed.connect(refresh_buttons)
        self._evejs_refresh_chemistry_lane_buttons = refresh_buttons

    def close(self):
        refresh_buttons = getattr(self, "_evejs_refresh_chemistry_lane_buttons", None)
        if refresh_buttons is not None:
            try:
                self._controller.on_jobs_changed.disconnect(refresh_buttons)
            except Exception:
                logger.debug("Unable to disconnect Digital Chemistry lane selector", exc_info=True)
        return original_close(self)

    page_type._build_body = build_body
    page_type.Close = close
