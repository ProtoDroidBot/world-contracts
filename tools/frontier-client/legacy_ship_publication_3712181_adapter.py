"""Project local 3712181 hull publication onto native inventory types."""

from collections import ChainMap
import logging


_legacy_ship_publication_log = logging.getLogger(__name__)


class _PublishedLegacyShipRow:
    __slots__ = ("_source",)
    published = True

    def __init__(self, source):
        self._source = source

    def __getattr__(self, attribute):
        return getattr(self._source, attribute)


def _evejs_install_legacy_ship_publication(namespace, published_type_ids):
    try:
        loader = namespace["Types"]
        stock_get_data = loader.GetData
    except (KeyError, AttributeError):
        _legacy_ship_publication_log.exception("Could not install local hull publication")
        return

    previous, overlay = None, None

    def get_data():
        nonlocal previous, overlay
        stock = stock_get_data()
        if stock is previous:
            return overlay
        published = {}
        for type_id in published_type_ids:
            try:
                row = stock[type_id]
                if not row.published:
                    published[type_id] = _PublishedLegacyShipRow(row)
            except (KeyError, AttributeError, TypeError):
                _legacy_ship_publication_log.exception("Could not publish local legacy hull %s", type_id)
        previous = stock
        overlay = ChainMap(published, stock) if published else stock
        return overlay

    loader.GetData = staticmethod(get_data)


def _evejs_install_3712181_creation_item_types(namespace, config):
    _evejs_install_creation_item_types(namespace, config["creation_modules"])
    _evejs_install_legacy_ship_publication(namespace, config["published_ship_type_ids"])
