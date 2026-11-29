"""Make local Digital Chemistry recipes available to the native UI."""

import logging
from types import SimpleNamespace


_legacy_chemistry_logger = logging.getLogger(__name__)


def _evejs_merge_chemistry_facilities(facility_id, *sources):
    entries = {}
    for source in sources:
        if source is None:
            continue
        try:
            recipes = source.recipes
        except Exception:
            _legacy_chemistry_logger.exception("Could not read recipes for facility %s", facility_id)
            continue
        for recipe in recipes:
            try:
                entries.setdefault(recipe.recipeID, recipe)
            except Exception:
                _legacy_chemistry_logger.exception("Could not copy a recipe for facility %s", facility_id)
    return SimpleNamespace(recipes=list(entries.values()))


def _evejs_chemistry_table(original, additions, facility_aliases=None):
    previous = None
    merged = None

    def get_data():
        nonlocal previous, merged
        stock = original()
        if stock is previous and merged is not None:
            return merged
        try:
            combined = {key: stock[key] for key in stock.keys()}
        except Exception:
            _legacy_chemistry_logger.exception("Could not load local Digital Chemistry data")
            return stock
        for key, row in additions.items():
            if facility_aliases is not None and key in combined:
                combined[key] = _evejs_merge_chemistry_facilities(key, combined[key], row)
            else:
                combined.setdefault(key, row)
        if facility_aliases:
            for target, source in facility_aliases.items():
                try:
                    native_facility = stock[source]
                except Exception:
                    _legacy_chemistry_logger.exception("Could not load native recipes for facility %s", source)
                    continue
                combined[target] = _evejs_merge_chemistry_facilities(target, combined.get(target), native_facility)
        previous = stock
        merged = combined
        return combined

    return staticmethod(get_data)


def _evejs_install_legacy_chemistry(namespace, catalog, facility_aliases=None):
    try:
        recipes = {}
        local_names = {}
        inputs = {}
        outputs = {}
        transforms = {}
        facility_rows = {}
        for facility_id, assignments in catalog.items():
            facility_entries = []
            for recipe_id, row in assignments.items():
                try:
                    header = SimpleNamespace(duration=row["duration"], nameID=row["nameID"],
                                             name=row.get("name", str(recipe_id)),
                                             recipeType=row["recipeType"])
                    if "primaryTypeID" in row:
                        header.primaryTypeID = row["primaryTypeID"]
                        header.evejsMigratedIndustry = True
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
                if header.nameID is None:
                    local_names[recipe_id] = header.name
                inputs[recipe_id] = SimpleNamespace(inputs=input_rows)
                outputs[recipe_id] = SimpleNamespace(outputs=output_rows)
                if transform_rows:
                    transforms[recipe_id] = SimpleNamespace(transforms=transform_rows)
                facility_entries.append(entry)
            if facility_entries:
                facility_rows[facility_id] = SimpleNamespace(recipes=facility_entries)

        tables = (("RecipeData", recipes), ("RecipeInputData", inputs),
                  ("RecipeOutputData", outputs), ("RecipeOutputTransformData", transforms))
        loaders = [(namespace[name], _evejs_chemistry_table(namespace[name].GetData, rows))
                   for name, rows in tables]
        facilities = namespace["RecipeFacilitiesData"]
        loaders.append((facilities, _evejs_chemistry_table(facilities.GetData, facility_rows, facility_aliases or {})))
    except Exception:
        _legacy_chemistry_logger.exception("Could not install the local Digital Chemistry catalog")
        return

    for loader, get_data in loaders:
        loader.GetData = get_data
    if local_names and (original_get_recipe_name := namespace.get("get_recipe_name")) is not None:
        def get_recipe_name(recipe_id):
            if recipe_id in local_names:
                return local_names[recipe_id]
            return original_get_recipe_name(recipe_id)

        namespace["get_recipe_name"] = get_recipe_name
