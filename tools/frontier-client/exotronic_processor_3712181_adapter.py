"""Expose the Exotronic Processor's authored Dogma in the native fitting client."""


def _evejs_exotronic_processor_dogma_row(donor, processor):
    attributes = [
        SimpleNamespace(attributeID=int(attribute_id), value=value)
        for attribute_id, value in processor["attributes"].items()
    ]
    effects = [
        SimpleNamespace(effectID=entry["effectID"], isDefault=bool(entry["isDefault"]))
        for entry in processor["effectEntries"]
    ]
    return _HeavyCreationRow(donor, typeID=processor["typeID"],
                             dogmaAttributes=attributes, dogmaEffects=effects)


def _evejs_install_3712181_creation_dogma(namespace, config):
    _evejs_install_heavy_creation_dogma(namespace, config["heavy_modules"])
    try:
        _evejs_heavy_data_loader(namespace["TypeDogma"], (config["exotronic_processor"],),
                                 _evejs_exotronic_processor_dogma_row)
    except Exception:
        _heavy_creation_log.exception("Could not install Exotronic Processor Dogma data")
