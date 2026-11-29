"""Expose approved Nebula inventory rows through the Stillness native loaders."""

from collections.abc import Mapping
import logging
from types import SimpleNamespace


_nebula_log = logging.getLogger(__name__)


class _NebulaAdditions(Mapping):
    def __init__(self, stock, additions):
        self.stock = stock
        self.additions = additions

    def __getitem__(self, key):
        try:
            return self.stock[key]
        except KeyError:
            return self.additions[key]

    def __iter__(self):
        yield from self.stock.keys()
        yield from (key for key in self.additions if key not in self.stock)

    def __len__(self):
        return len(self.stock) + sum(key not in self.stock for key in self.additions)


def _evejs_install_nebula_rows(loader, rows):
    stock_get_data = loader.GetData
    previous = None
    overlay = None

    def get_data():
        nonlocal previous, overlay
        stock = stock_get_data()
        if stock is previous:
            return overlay
        additions = {}
        for key, row in rows.items():
            try:
                if key not in stock:
                    additions[key] = SimpleNamespace(**row)
            except Exception:
                _nebula_log.exception("Cannot load Nebula row %s", key)
        previous = stock
        overlay = _NebulaAdditions(stock, additions) if additions else stock
        return overlay

    loader.GetData = staticmethod(get_data)


def _evejs_install_nebula_types(namespace, rows):
    for loader, additions in rows.items():
        if additions:
            _evejs_install_nebula_rows(namespace[loader], additions)


def _evejs_install_nebula_icons(namespace, rows):
    _evejs_install_nebula_rows(namespace["IconIDs"], rows)


def _evejs_install_nebula_labels(namespace, labels):
    def resolve(stock_lookup, additions):
        def lookup(messageID, *args, **kwargs):
            if type(messageID) is int and messageID in additions:
                return additions[messageID]
            return stock_lookup(messageID, *args, **kwargs)
        return lookup

    for lookup_name, additions in labels.items():
        if additions:
            namespace[lookup_name] = resolve(namespace[lookup_name], additions)


def _evejs_install_nebula_dogma(_namespace, rows):
    try:
        from dogma.data import TypeDogma

        entries = {}
        for type_id, attributes in rows.items():
            try:
                entries[type_id] = {"typeID": type_id, "dogmaEffects": (), "dogmaAttributes": tuple(
                    SimpleNamespace(**attribute) for attribute in attributes
                )}
            except Exception:
                _nebula_log.exception("Cannot prepare Nebula Dogma row %s", type_id)
        _evejs_install_nebula_rows(TypeDogma, entries)
    except Exception:
        _nebula_log.exception("Cannot install Nebula Dogma data")


def _evejs_install_nebula_recipes(_namespace, catalog):
    try:
        from neotype import data

        # This routine preserves existing recipe rows and merges facility assignments.
        data._evejs_install_legacy_chemistry(vars(data), catalog)
    except Exception:
        _nebula_log.exception("Cannot install Nebula manufacturing recipes")
