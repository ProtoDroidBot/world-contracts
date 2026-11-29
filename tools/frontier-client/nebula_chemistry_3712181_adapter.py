"""Merge the isolated Nebula recipe additions into the native Chemistry data."""

import logging
from types import SimpleNamespace


_logger = logging.getLogger(__name__)


def _evejs_install_nebula_recipes(_namespace, catalog):
    try:
        from neotype import data
        install_recipes = data._evejs_install_legacy_chemistry
    except Exception:
        _logger.exception("Cannot load Nebula manufacturing recipes")
        return

    trait_loader = getattr(data, "RecipeInputTraitData", None)
    trait_rows = {}
    ready = {}
    for facility, recipes in catalog.items():
        for recipe_id, row in recipes.items():
            try:
                if row.get("inputTraits"):
                    if trait_loader is None:
                        raise ValueError("The native input trait loader is missing")
                    traits = [SimpleNamespace(inputIndex=trait["inputIndex"], traitID=trait["traitID"])
                              for trait in row["inputTraits"]]
                    trait_rows[recipe_id] = SimpleNamespace(traits=traits)
                ready.setdefault(facility, {})[recipe_id] = row
            except Exception:
                _logger.exception("Cannot load Nebula recipe %s", recipe_id)

    if trait_rows:
        try:
            trait_loader.GetData = data._evejs_chemistry_table(trait_loader.GetData, trait_rows)
        except Exception:
            _logger.exception("Cannot install Nebula input traits")
            for recipes in ready.values():
                for recipe_id in trait_rows:
                    recipes.pop(recipe_id, None)

    try:
        install_recipes(vars(data), ready)
    except Exception:
        _logger.exception("Cannot install Nebula manufacturing recipes")
