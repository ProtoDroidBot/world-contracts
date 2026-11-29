"""Expose authored local module Dogma in the native fitting client."""


def _evejs_authored_module_dogma_row(donor, module):
    attributes = [
        SimpleNamespace(attributeID=int(attribute_id), value=value)
        for attribute_id, value in module["attributes"].items()
    ]
    effects = [
        SimpleNamespace(effectID=entry["effectID"], isDefault=bool(entry["isDefault"]))
        for entry in module["effectEntries"]
    ]
    return _HeavyCreationRow(donor, typeID=module["typeID"],
                             dogmaAttributes=attributes, dogmaEffects=effects)


def _evejs_install_3712181_creation_dogma(namespace, config):
    _evejs_install_heavy_creation_dogma(namespace, config["heavy_modules"])
    try:
        modules = [config["exotronic_processor"]]
        if config.get("optional_input_module"):
            modules.append(config["optional_input_module"])
        _evejs_heavy_data_loader(namespace["TypeDogma"], modules, _evejs_authored_module_dogma_row)
    except Exception:
        _heavy_creation_log.exception("Could not install authored local module Dogma data")
