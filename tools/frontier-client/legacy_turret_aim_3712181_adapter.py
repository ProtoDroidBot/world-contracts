"""Route audited legacy turret types through the retail 3712181 Skillshot HUD."""

import builtins
from functools import wraps
import logging


_aim_log = logging.getLogger(__name__)
_HIGH_SLOT_FLAGS = range(27, 35)
_CREATION_FITTING_FLAG = 183


def _evejs_register_legacy_turret_aim_profiles(namespace, catalog):
    profiles = namespace["_PROFILES"]
    mining = frozenset(catalog["legacy_mining_turret_type_ids"])
    disintegrators = frozenset(catalog["legacy_disintegrator_turret_type_ids"])
    for type_id in catalog["legacy_turret_type_ids"]:
        if type_id in profiles:
            continue
        donor_name = "TYPE_AUTOCANNON"
        if type_id in mining:
            donor_name = "TYPE_CRUDE_EXTRACTOR"
        elif type_id in disintegrators:
            donor_name = "TYPE_SMALL_COMBAT_LASER"
        try:
            profiles.setdefault(type_id, profiles[namespace[donor_name]])
        except Exception:
            _aim_log.exception("Could not register Skillshot aiming for legacy turret %s", type_id)


def _evejs_route_legacy_turret_godma_activation(namespace, catalog):
    manager_type = namespace["StateManager"]
    original = manager_type.Activate
    turret_types = frozenset(catalog["legacy_turret_type_ids"])

    @wraps(original)
    def activate(manager, itemID, effectName, target, repeat):
        try:
            session = namespace.get("session", getattr(builtins, "session", None))
            ship_id = getattr(session, "shipid", None)
            if effectName != "online" and ship_id and getattr(session, "solarsystemid", None):
                module = manager.invitems.get(itemID)
                if (module is not None and module.typeID in turret_types and module.locationID == ship_id
                        and module.flagID in _HIGH_SLOT_FLAGS
                        and effectName == manager.GetDefaultEffect(module.typeID).effectName):
                    from frontier.skillshot.beta import skill_shot_enabled
                    from frontier.skillshot.client.mode import get_skill_shot_mode_key

                    if skill_shot_enabled.is_enabled():
                        mode_key = get_skill_shot_mode_key(module.typeID)
                        services = namespace.get("sm", getattr(builtins, "sm", None))
                        system = services.GetService("frontierHud").get_skill_shot_system()
                        if mode_key is not None and system.can_activate(mode_key):
                            if system.active_mode_key == mode_key and system.focused_module_id == itemID:
                                system.toggle_focused_fire()
                            else:
                                system.activate(mode_key, focused_module_id=itemID)
                            return None
        except Exception:
            _aim_log.exception("Could not select the native aim mode for legacy turret %s", itemID)
        return original(manager, itemID, effectName, target, repeat)

    manager_type.Activate = activate


def _evejs_handle_legacy_held_beam_charge(namespace, catalog):
    fire_unit_type = namespace["HeldBeamFireUnit"]
    original = fire_unit_type._has_loaded_charge
    held_beams = frozenset(catalog["legacy_mining_turret_type_ids"]) | frozenset(
        catalog["legacy_disintegrator_turret_type_ids"]
    )
    ammoless = frozenset(catalog["legacy_ammoless_mining_turret_type_ids"])

    @wraps(original)
    def has_loaded_charge(unit):
        try:
            module = unit._godma.GetItem(unit.module_id)
            ship_id = getattr(unit._session, "shipid", None)
            if module is not None and ship_id and module.locationID == ship_id and module.typeID in held_beams:
                if (module.typeID in ammoless
                        and (module.flagID == _CREATION_FITTING_FLAG or module.flagID in _HIGH_SLOT_FLAGS)):
                    return True
                if module.flagID in _HIGH_SLOT_FLAGS:
                    charge = unit._godma.GetStateManager().GetSubLocation(ship_id, module.flagID)
                    return charge is not None and charge.quantity > 0
        except Exception:
            _aim_log.debug("Could not inspect the legacy held beam's charge", exc_info=True)
        return original(unit)

    fire_unit_type._has_loaded_charge = has_loaded_charge
