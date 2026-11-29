"""Expose local Heavy Creation modules to the native fitting client."""

from collections import ChainMap
import logging
from types import SimpleNamespace


_heavy_creation_log = logging.getLogger(__name__)


class _HeavyCreationRow:
    def __init__(self, donor, **attributes):
        self._donor = donor
        self.__dict__.update(attributes)

    def __getattr__(self, attribute):
        return getattr(self._donor, attribute)


def _evejs_heavy_data_loader(loader, modules, make_row):
    stock_get_data = loader.GetData
    previous = None
    overlay = None

    def get_data():
        nonlocal previous, overlay
        stock = stock_get_data()
        if stock is previous:
            return overlay
        additions = {}
        for module in modules:
            try:
                type_id = module["typeID"]
                if type_id not in stock:
                    additions[type_id] = make_row(stock[module["sourceTypeID"]], module)
            except Exception:
                _heavy_creation_log.exception("Could not load Heavy Creation module %r", module)
        previous = stock
        overlay = ChainMap(additions, stock) if additions else stock
        return overlay

    loader.GetData = staticmethod(get_data)


def _evejs_heavy_inventory_row(donor, module):
    return _HeavyCreationRow(
        donor, typeID=module["typeID"], graphicID=module["graphicID"], iconID=module["iconID"],
        mass=module["mass"], volume=module["volume"], published=False, marketGroupID=None,
    )


def _evejs_heavy_creation_row(donor, module):
    return _HeavyCreationRow(donor, occupancy=SimpleNamespace(**module["occupancy"]))


def _evejs_install_heavy_creation_types(namespace, modules):
    try:
        _evejs_heavy_data_loader(namespace["Types"], modules, _evejs_heavy_inventory_row)
    except Exception:
        _heavy_creation_log.exception("Could not install Heavy Creation inventory types")
        return

    local_types = {}
    for module in modules:
        try:
            local_types[module["typeID"]] = (module["name"], module["description"])
        except (KeyError, TypeError):
            _heavy_creation_log.exception("Could not load Heavy Creation module labels for %r", module)
    stock_get_name = namespace["GetName"]
    stock_get_description = namespace["GetDescription"]
    creation_installed = False

    def install_creation():
        nonlocal creation_installed
        if creation_installed:
            return
        try:
            from frontier.creation.common.data_loader import CreationModulesLoader

            # Legacy ship fitting wraps the public accessor over this same loader.
            _evejs_heavy_data_loader(CreationModulesLoader, modules, _evejs_heavy_creation_row)
        except Exception:
            _heavy_creation_log.exception("Could not install Heavy Creation fitting data")
        else:
            creation_installed = True

    def local_type(type_id):
        try:
            return local_types.get(int(type_id))
        except (TypeError, ValueError):
            return None

    def get_name(typeID, *args, **kwargs):
        labels = local_type(typeID)
        if labels is not None:
            install_creation()
            return labels[0]
        return stock_get_name(typeID, *args, **kwargs)

    def get_description(typeID, *args, **kwargs):
        labels = local_type(typeID)
        if labels is not None:
            return labels[1]
        return stock_get_description(typeID, *args, **kwargs)

    namespace.update(GetName=get_name, GetDescription=get_description)
    install_creation()


def _evejs_install_creation_item_types(namespace, modules):
    _evejs_install_cycle_controller_type(namespace)
    _evejs_install_heavy_creation_types(namespace, modules)


def _evejs_heavy_dogma_row(donor, module):
    # Attribute 30 is fitting power grid. Keep the native CPU and online effect rows.
    attributes = [
        _HeavyCreationRow(attribute, value=module["powerGrid"]) if attribute.attributeID == 30 else attribute
        for attribute in donor.dogmaAttributes
    ]
    return _HeavyCreationRow(donor, typeID=module["typeID"], dogmaAttributes=attributes)


def _evejs_install_heavy_creation_dogma(namespace, modules):
    try:
        _evejs_heavy_data_loader(namespace["TypeDogma"], modules, _evejs_heavy_dogma_row)
    except Exception:
        _heavy_creation_log.exception("Could not install Heavy Creation Dogma data")
