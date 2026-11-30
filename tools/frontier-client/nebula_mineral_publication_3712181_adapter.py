"""Expose the approved mineral publication flag in the local type view."""

from collections import ChainMap


class _PublishedNebulaMineral:
    __slots__ = ("_source",)
    published = True

    def __init__(self, source):
        self._source = source

    def __getattr__(self, attribute):
        return getattr(self._source, attribute)


def _evejs_install_nebula_published_types(namespace, config):
    _evejs_install_nebula_types(namespace, config["types"])
    try:
        loader = namespace["Types"]
        original = loader.GetData
    except (AttributeError, KeyError):
        _nebula_log.exception("Cannot install Nebula mineral publication")
        return

    previous, overlay = None, None

    def get_data():
        nonlocal previous, overlay
        stock = original()
        if stock is previous:
            return overlay
        published = {}
        for type_id, icon_id in config["mineralIcons"].items():
            try:
                row = stock[type_id]
                if row.typeID != type_id or row.groupID != 18 or row.iconID != icon_id:
                    raise ValueError("The native mineral row differs from its receipt")
                if row.published is False:
                    published[type_id] = _PublishedNebulaMineral(row)
            except (AttributeError, KeyError, TypeError, ValueError):
                _nebula_log.exception("Cannot publish Nebula mineral %s", type_id)
        previous = stock
        overlay = ChainMap(published, stock) if published else stock
        return overlay

    loader.GetData = staticmethod(get_data)
