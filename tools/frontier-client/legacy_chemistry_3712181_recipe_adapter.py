"""Keep the converted Crude Extractor's standard stats in the native planner."""

import logging


_evejs_recipe_logger = logging.getLogger(__name__)
_evejs_retail_read_recipe_rows = read_recipe_rows
_evejs_crude_extractor_dogma_properties = frozenset((179, 180, 182, 183))


def read_recipe_rows(recipe_id):
    if recipe_id == 1115:
        try:
            rows = _evejs_crude_extractor_rows(recipe_id)
        except Exception:
            _evejs_recipe_logger.exception("Could not read standard stats for migrated recipe %s", recipe_id)
        else:
            if rows is not None:
                return rows
    return _evejs_retail_read_recipe_rows(recipe_id)


def _evejs_crude_extractor_rows(recipe_id):
    if not getattr(data.get_recipe(recipe_id), "evejsMigratedIndustry", False):
        return None

    rows = read_authored_recipe_rows(recipe_id)
    fixed_properties = {property_id for output, property_id, op, *_ in rows["transforms"]
                        if output == 0 and op == "fixed"}
    if (rows["inputs"] != [(0, 84180, 3), (1, 84210, 5)] or rows["outputs"] != [(0, 95503, 1)]
            or len(rows["transforms"]) != 5
            or fixed_properties != {142, *_evejs_crude_extractor_dogma_properties}):
        return None

    # The legacy ingredients do not carry the retail recipe's derivation traits.
    # Allow this recipe's authored defaults through normal expansion and validation.
    catalog = read_derivation_catalog(rows)
    catalog = dict(catalog, dogma_property_ids=(catalog["dogma_property_ids"]
                                               - _evejs_crude_extractor_dogma_properties))
    rows, _, errors = expand_derivations(rows, catalog)
    if errors:
        rows["derivation_errors"] = errors
    return rows
