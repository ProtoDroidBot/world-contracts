"""Show the development Overclocker in ordinary inventory."""


def _evejs_overclocker_inventory_row(donor, item):
    fields = {field: value for field, value in item.items() if field not in ("sourceTypeID", "name", "description")}
    return _HeavyCreationRow(donor, marketGroupID=None, **fields)


def _evejs_install_3712181_overclocker_inventory(namespace, config):
    _evejs_install_3712181_creation_item_types(namespace, config)
    try:
        item = {**config["overclocker"], "sourceTypeID": 11457}
        stock_get_name = namespace["GetName"]
        stock_get_description = namespace["GetDescription"]
        _evejs_heavy_data_loader(namespace["Types"], (item,), _evejs_overclocker_inventory_row)
    except (KeyError, AttributeError, TypeError):
        _heavy_creation_log.exception("Could not install the local Overclocker inventory type")
        return

    type_id = item["typeID"]

    def get_name(typeID, *args, **kwargs):
        if typeID in (type_id, str(type_id)):
            return item["name"]
        return stock_get_name(typeID, *args, **kwargs)

    def get_description(typeID, *args, **kwargs):
        if typeID in (type_id, str(type_id)):
            return item["description"]
        return stock_get_description(typeID, *args, **kwargs)

    namespace.update(GetName=get_name, GetDescription=get_description)
