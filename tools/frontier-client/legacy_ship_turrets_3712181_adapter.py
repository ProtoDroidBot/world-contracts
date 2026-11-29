"""Render authoritative Creation turret mounts on ordinary 3712181 ships."""

import builtins
from functools import wraps
import logging
from types import SimpleNamespace


_legacy_turret_log = logging.getLogger(__name__)
_LEGACY_TURRET_LOCATOR_PREFIX = "locator_turret_"
_LEGACY_TURRET_RENDER_REVISION = 1


def _evejs_install_legacy_turret_registration(namespace):
    import uthread2

    service_type = namespace["CreationService"]
    native_run = service_type.Run
    native_session_changed = service_type.OnSessionChanged

    def session_context():
        session = namespace.get("session", getattr(builtins, "session", None))
        character_id = getattr(session, "charid", None)
        if not character_id:
            return None, False
        key = (id(session), getattr(session, "sid", None), getattr(session, "clientID", None), character_id)
        in_space = bool(getattr(session, "solarsystemid", None)) and not getattr(session, "stationid", None)
        return key, in_space

    def register(service, state):
        delay = 1
        try:
            while service._evejs_turret_registration is state and session_context() == (state.key, True):
                try:
                    response = service._remote.enable_legacy_turret_rendering(_LEGACY_TURRET_RENDER_REVISION)
                    if response is True or (isinstance(response, dict) and response.get("success") is True):
                        if service._evejs_turret_registration is state and session_context()[0] == state.key:
                            state.enabled = True
                        return
                except Exception:
                    _legacy_turret_log.debug("Legacy turret rendering capability registration failed", exc_info=True)
                uthread2.sleep(delay)
                delay = min(delay * 2, 30)
        finally:
            state.pending = False

    def schedule(service):
        key, in_space = session_context()
        state = getattr(service, "_evejs_turret_registration", None)
        if key is None:
            service._evejs_turret_registration = None
            return
        if state is None or state.key != key:
            state = SimpleNamespace(key=key, enabled=False, pending=False)
            service._evejs_turret_registration = state
        if in_space and not state.enabled and not state.pending:
            state.pending = True
            try:
                uthread2.start_tasklet(register, service, state)
            except Exception:
                state.pending = False
                raise

    @wraps(native_run)
    def run(service, *args, **kwargs):
        result = native_run(service, *args, **kwargs)
        try:
            schedule(service)
        except Exception:
            _legacy_turret_log.debug("Could not schedule legacy turret rendering registration", exc_info=True)
        return result

    @wraps(native_session_changed)
    def session_changed(service, *args, **kwargs):
        result = native_session_changed(service, *args, **kwargs)
        try:
            schedule(service)
        except Exception:
            _legacy_turret_log.debug("Could not schedule legacy turret rendering registration", exc_info=True)
        return result

    service_type.Run = run
    service_type.OnSessionChanged = session_changed


def _evejs_install_legacy_ship_composition(namespace, catalog):
    native_ship = namespace["CRShip"]
    original_type = namespace["get_class_or_default"]
    ship_type_ids = frozenset(catalog["ship_type_ids"])
    supported_types = {}

    def extended_type(native):
        class LegacyShipCRData(native):
            __slots__ = ("_evejs_composition",)

            @property
            def composition(self):
                return getattr(self, "_evejs_composition", None)

            @composition.setter
            def composition(self, value):
                if value is None or isinstance(value, dict):
                    self._evejs_composition = value

        # CRBaseObject serializes its type with the registered properties.
        name = "Legacy{}Composition".format(native.__name__)
        LegacyShipCRData.__name__ = LegacyShipCRData.__qualname__ = name
        namespace[name] = LegacyShipCRData
        return LegacyShipCRData

    @wraps(original_type)
    def get_class_or_default(type_id, group_id=None, category_id=None):
        native = original_type(type_id, group_id, category_id)
        if type_id not in ship_type_ids or not issubclass(native, native_ship) or hasattr(native, "composition"):
            return native
        if native not in supported_types:
            supported_types[native] = extended_type(native)
        return supported_types[native]

    namespace["get_class_or_default"] = get_class_or_default


def _ship_turret_composition(ship):
    return getattr(getattr(ship, "typeData", {}).get("crData"), "composition", None)


def _ship_turret_released(ship):
    return ship.released or getattr(ship, "_evejs_turret_releasing", False)


def _forget_ship_turrets(ship):
    ship.modules = {key: value for key, value in ship.modules.items() if value not in ship.turrets}
    ship.turrets = []
    ship.fitted = False


def _restore_ship_turret_locators(state):
    from frontier.creation.client.turrets import clear_creation_turrets

    clear_creation_turrets(state.model)
    for locator in state.original_locators:
        state.model.locators.append(locator)
    state.model.RebuildTurretPositions()


def _evejs_install_legacy_ship_turrets(namespace):
    ship_type = namespace["Ship"]
    native_fit = ship_type._FitHardpoints
    native_update = ship_type.OnCRDataUpdated
    native_post_skin = ship_type.PostChangingSkin
    native_release = ship_type.Release

    @wraps(native_fit)
    def fit_hardpoints(ship, model=None):
        if _ship_turret_released(ship):
            return None
        composition = _ship_turret_composition(ship)
        state = getattr(ship, "_evejs_turret_fit", None)
        if composition is None and state is None:
            return native_fit(ship, model)

        model = ship.model if model is None else model
        if model is None or model is not ship.model:
            return None
        if composition is None:
            try:
                if state.model is model:
                    _restore_ship_turret_locators(state)
            except Exception:
                _legacy_turret_log.exception("Could not restore conventional turret locators")
            ship._evejs_turret_fit = None
            ship._composition = None
            _forget_ship_turrets(ship)
            return native_fit(ship, model)

        if state is not None and state.model is model and state.composition == composition and ship.fitted:
            return None
        try:
            from frontier.creation.client.turrets import fit_hardpoint_turrets
            from frontier.creation.common.composition import Composition

            parsed = Composition.from_dict(composition)
            if state is None or state.model is not model:
                state = SimpleNamespace(model=model, composition=None, original_locators=tuple(
                    locator for locator in model.locators if locator.name.startswith(_LEGACY_TURRET_LOCATOR_PREFIX)
                ))
                ship._evejs_turret_fit = state
            fitted = fit_hardpoint_turrets(model, parsed.hardpoints, ship.typeData.get("sofFactionName"))
        except Exception:
            _legacy_turret_log.exception("Could not render the ship's Creation turret attachments")
            if _ship_turret_released(ship) or ship.model is not model or _ship_turret_composition(ship) != composition:
                return None
            try:
                if state is not None and state.model is model:
                    _restore_ship_turret_locators(state)
            except Exception:
                _legacy_turret_log.exception("Could not restore conventional turret locators after a failed fit")
            ship._evejs_turret_fit = None
            ship._composition = None
            _forget_ship_turrets(ship)
            return native_fit(ship, model)

        # The native fitting tasklet can yield while prefetching resources.
        if _ship_turret_released(ship) or ship.model is not model or _ship_turret_composition(ship) != composition:
            return None
        _forget_ship_turrets(ship)
        ship.modules.update(fitted)
        ship.turrets = list(fitted.values())
        ship.fitted = True
        # The native SkillShotWeapon effect reads the composition for muzzle offsets.
        ship._composition = parsed
        state.composition = composition
        try:
            if ship.turrets and hasattr(model, "GetLocalBoundingBox"):
                namespace["setupTurretMovementAudio"](
                    [turret.GetTurretSet() for turret in ship.turrets], model.locators, model.GetLocalBoundingBox(),
                )
        except Exception:
            _legacy_turret_log.exception("Could not initialize movement audio for Creation turrets")
        return None

    @wraps(native_update)
    def on_cr_data_updated(ship, update):
        result = native_update(ship, update)
        try:
            if "composition" in update and ship.model is not None and not _ship_turret_released(ship):
                # The retail entry point cancels the previous fitting tasklet.
                ship.FitHardpoints()
        except Exception:
            _legacy_turret_log.exception("Could not refresh the ship's Creation turret attachments")
        return result

    @wraps(native_release)
    def release(ship, *args, **kwargs):
        try:
            if getattr(ship, "_evejs_turret_fit", None) is not None or _ship_turret_composition(ship) is not None:
                ship._evejs_turret_releasing = True
                fitting = getattr(ship, "fittingThread", None)
                if getattr(fitting, "alive", False):
                    fitting.kill()
                ship._evejs_turret_fit = None
                ship._composition = None
        except Exception:
            _legacy_turret_log.exception("Could not cancel a pending Creation turret fit")
        return native_release(ship, *args, **kwargs)

    @wraps(native_post_skin)
    def post_changing_skin(ship):
        result = native_post_skin(ship)
        try:
            if _ship_turret_composition(ship) is not None and not _ship_turret_released(ship):
                ship.FitHardpoints()
        except Exception:
            _legacy_turret_log.exception("Could not refit Creation turrets on the replacement hull model")
        return result

    ship_type._FitHardpoints = fit_hardpoints
    ship_type.OnCRDataUpdated = on_cr_data_updated
    ship_type.PostChangingSkin = post_changing_skin
    ship_type.Release = release
