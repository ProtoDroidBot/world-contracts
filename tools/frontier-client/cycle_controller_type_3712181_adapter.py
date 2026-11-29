"""Present the local Cycle Controller in ordinary inventory on build 3712181."""

_EVEJS_CYCLE_CONTROLLER_TYPE_ID = 190000001
_EVEJS_CYCLE_CONTROLLER_DISPLAY_TYPE_ID = 11457


class _EvejsCycleControllerType:
    typeID = _EVEJS_CYCLE_CONTROLLER_TYPE_ID
    published = False
    volume = 0.1
    mass = 1.0
    capacity = 0.0
    portionSize = 1
    marketGroupID = None
    basePrice = 0.0

    def __init__(self, display_type):
        self._display_type = display_type

    def __getattr__(self, attribute):
        return getattr(self._display_type, attribute)


def _evejs_install_cycle_controller_type(namespace):
    stock_get_type = namespace["GetType"]
    stock_exists = namespace["Exists"]
    stock_raise_if_missing = namespace["RaiseIFNotExists"]
    stock_get_name = namespace["GetName"]
    stock_get_description = namespace["GetDescription"]

    def is_controller(type_id):
        return type_id in (_EVEJS_CYCLE_CONTROLLER_TYPE_ID, str(_EVEJS_CYCLE_CONTROLLER_TYPE_ID))

    def get_type(typeID):
        if is_controller(typeID):
            return _EvejsCycleControllerType(stock_get_type(_EVEJS_CYCLE_CONTROLLER_DISPLAY_TYPE_ID))
        return stock_get_type(typeID)

    def exists(typeID):
        return is_controller(typeID) or stock_exists(typeID)

    def raise_if_missing(typeID):
        if not is_controller(typeID):
            return stock_raise_if_missing(typeID)

    def get_name(typeID, *args, **kwargs):
        if is_controller(typeID):
            return "Cycle Controller I"
        return stock_get_name(typeID, *args, **kwargs)

    def get_description(typeID, *args, **kwargs):
        if is_controller(typeID):
            return "A development controller for fitted Emergency Printers. It shortens eligible Digital Chemistry runs."
        return stock_get_description(typeID, *args, **kwargs)

    namespace.update(GetType=get_type, Exists=exists, RaiseIFNotExists=raise_if_missing,
                     GetName=get_name, GetDescription=get_description)
