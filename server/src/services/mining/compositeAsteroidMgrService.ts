"use strict";

const BaseService = require("../baseService");
const { buildDict, buildList } = require("../_shared/serviceHelpers");

function recipeValue(value) {
  if (Array.isArray(value)) return buildList(value.map(recipeValue));
  if (value && typeof value === "object") {
    return buildDict(Object.entries(value).map(([key, child]) => [key, recipeValue(child)]));
  }
  return value;
}

function requestedItem(args): number | null {
  const value = args && args[0];
  const id = typeof value === "bigint" && value <= BigInt(Number.MAX_SAFE_INTEGER) ? Number(value) : value;
  return Number.isSafeInteger(id) && id > 0 ? id : null;
}

/** Resolve composite records by itemID in the client's current scene. */
class CompositeAsteroidMgrService extends BaseService {
  constructor() { super("compositeAsteroidMgr"); }

  Handle_GetCompositeRecipe(args, session) {
    const itemID = requestedItem(args);
    if (itemID === null) return null;
    // Keep scene/session authorization and durable replay in the mining runtime.
    const recipe = require("./voxelMiningRuntime").getCompositeRecipeForSession(session, itemID);
    return recipe === null || recipe === undefined ? null : recipeValue(recipe);
  }

  Handle_GetCompositeMinedSet(args, session) {
    const itemID = requestedItem(args);
    if (itemID === null) return null;
    return require("./voxelMiningRuntime").getCompositeMinedSetForSession(session, itemID);
  }

  Handle_GetCompositeState(args, session) {
    const itemID = requestedItem(args);
    if (itemID === null) return null;
    const state = require("./voxelMiningRuntime").getCompositeStateForSession(session, itemID);
    return state ? buildDict([["mined", state.mined], ["scars", state.scars]]) : null;
  }
}

module.exports = CompositeAsteroidMgrService;
