"""Make the local Assembler and Nursery recipes available to the native UI."""

import logging
from types import SimpleNamespace


_legacy_chemistry_logger = logging.getLogger(__name__)


def _evejs_chemistry_table(original, additions):
    previous = None
    merged = None

    def get_data():
        nonlocal previous, merged
        stock = original()
        if stock is previous and merged is not None:
            return merged
        try:
            combined = {key: stock[key] for key in stock.keys()}
            for key, row in additions.items():
                combined.setdefault(key, row)
        except Exception:
            _legacy_chemistry_logger.exception("Could not load local Digital Chemistry data")
            return stock
        previous = stock
        merged = combined
        return combined

    return staticmethod(get_data)


def _evejs_install_legacy_chemistry(namespace, catalog):
    try:
        recipes = {}
        inputs = {}
        outputs = {}
        transforms = {}
        facility_rows = {}
        for facility_id, assignments in catalog.items():
            facility_entries = []
            for recipe_id, row in assignments.items():
                try:
                    header = SimpleNamespace(duration=row["duration"], nameID=row["nameID"],
                                             recipeType="manufacturing")
                    input_rows = [SimpleNamespace(inputIndex=slot, **item)
                                  for slot, item in enumerate(row["inputs"])]
                    output_rows = [SimpleNamespace(outputIndex=slot, **item)
                                   for slot, item in enumerate(row["outputs"])]
                    transform_rows = [SimpleNamespace(linearConstant=None, **transform)
                                      for transform in row["transforms"]]
                    entry = SimpleNamespace(recipeID=recipe_id, maxMultiplier=row["maxMultiplier"])
                except Exception:
                    _legacy_chemistry_logger.exception("Could not load local recipe %s", recipe_id)
                    continue
                recipes[recipe_id] = header
                inputs[recipe_id] = SimpleNamespace(inputs=input_rows)
                outputs[recipe_id] = SimpleNamespace(outputs=output_rows)
                if transform_rows:
                    transforms[recipe_id] = SimpleNamespace(transforms=transform_rows)
                facility_entries.append(entry)
            if facility_entries:
                facility_rows[facility_id] = SimpleNamespace(recipes=facility_entries)

        tables = (("RecipeData", recipes), ("RecipeInputData", inputs),
                  ("RecipeOutputData", outputs), ("RecipeOutputTransformData", transforms),
                  ("RecipeFacilitiesData", facility_rows))
        loaders = [(namespace[name], _evejs_chemistry_table(namespace[name].GetData, rows))
                   for name, rows in tables]
    except Exception:
        _legacy_chemistry_logger.exception("Could not install the local Digital Chemistry catalog")
        return

    for loader, get_data in loaders:
        loader.GetData = get_data
