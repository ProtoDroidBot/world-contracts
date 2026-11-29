const path = require("path");
const { createHash, randomUUID } = require("crypto");

const config = require(path.join(__dirname, "../../config"));
const itemStore = require(path.join(__dirname, "../inventory/itemStore"));
const { usesStructuredCreationLayout } = require("./creationCompatibility");
const {
  commitResolvedCreationState,
  CREATION_FITTING_FLAG_ID,
  ensureCreationState,
  getCreationCpuBudgetFailure,
  getCreationCpuState,
  getCreationStateCapacities,
  validateCreationModuleRemoval,
} = require(path.join(__dirname, "./creationRuntime"));
const {
  getCreationPartCatalogID,
  moduleCells369,
  validateCreationLayout,
} = require(path.join(__dirname, "./creationLayoutValidation"));
const {
  getCreationHardpointType,
  getCreationModule,
  getCreationModuleForTemplate,
  getCreationPart,
  getCreationTemplateForComposition,
} = require(path.join(__dirname, "./creationStaticData"));
const {
  getRevisionOneTurretBoxModule,
  isLegacyCreationTurretType,
  LEGACY_CREATION_BOX_MESH_TYPE_ID,
} = require("./legacyCreationBoxes3712181");
const {
  CREATION_WEAPON_RECEIVER_TYPE_ID,
  isLegacyShipCreationType,
  supportsLegacyShipCreationFitting,
} = require("./reflexCreationCandidate");
const {
  CREATION_PRESET_SCHEMA_VERSION,
  createCreationPreset,
  deleteCreationPreset,
  getCreationPreset,
  listCreationPresets: listStoredCreationPresets,
  updateCreationPresetMetadata,
} = require(path.join(__dirname, "./creationPresetStore"));

const PREVIEW_TOKEN_TTL_MS = 60_000;
const POSITION_TOLERANCE_SQ = 1.0e-6;
const QUATERNION_TOLERANCE_SQ = 1.0e-8;
const previewTokens = new Map<string, any>();

function toInt(value, fallback = 0) {
  const numeric = Number(value);
  return Number.isFinite(numeric) ? Math.trunc(numeric) : fallback;
}

function toFinite(value, fallback = 0) {
  const numeric = Number(value);
  return Number.isFinite(numeric) ? numeric : fallback;
}

function cloneValue(value) {
  return value == null ? value : JSON.parse(JSON.stringify(value));
}

function canonicalize(value) {
  if (Array.isArray(value)) {
    return value.map(canonicalize);
  }
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.keys(value).sort().map((key) => [key, canonicalize(value[key])]),
    );
  }
  return value;
}

function canonicalJson(value) {
  return JSON.stringify(canonicalize(value));
}

function hashValue(value) {
  return createHash("sha256").update(canonicalJson(value)).digest("hex");
}

function diagnostic(code, params: Record<string, any> = {}, moduleItemID = null) {
  return {
    code,
    severity: "blocker",
    moduleItemID: toInt(moduleItemID, 0) || null,
    changeOp: null,
    retryAt: null,
    params,
  };
}

function locatorAt(template, partID, locatorSet, locatorIndex) {
  const part = getCreationPart(getCreationPartCatalogID(template, partID));
  const locations = part && part.hardpoints && Array.isArray(part.hardpoints[locatorSet])
    ? part.hardpoints[locatorSet]
    : [];
  const location = locations[toInt(locatorIndex, -1)];
  const position = location && Array.isArray(location.position)
    ? location.position
    : null;
  const rotation = location && Array.isArray(location.rotation)
    ? location.rotation
    : null;
  if (!position || position.length < 3 || !rotation || rotation.length < 4) {
    return null;
  }
  return {
    position: position.slice(0, 3).map((entry) => toFinite(entry, 0)),
    rotation: rotation.slice(0, 4).map((entry, index) =>
      toFinite(entry, index === 3 ? 1 : 0)),
  };
}

function matchLocatorIdentity(template, hardpoint, getPart = getCreationPart) {
  const partID = toInt(hardpoint && hardpoint.partID, 0);
  const part = getPart(getCreationPartCatalogID(template, partID));
  const hardpoints = part && part.hardpoints && typeof part.hardpoints === "object"
    ? part.hardpoints
    : {};
  const x = toFinite(hardpoint && hardpoint.x, NaN);
  const y = toFinite(hardpoint && hardpoint.y, NaN);
  const z = toFinite(hardpoint && hardpoint.z, NaN);
  for (const locatorSet of Object.keys(hardpoints).sort()) {
    const locations = Array.isArray(hardpoints[locatorSet]) ? hardpoints[locatorSet] : [];
    for (let locatorIndex = 0; locatorIndex < locations.length; locatorIndex += 1) {
      const position = locations[locatorIndex] && locations[locatorIndex].position;
      if (!Array.isArray(position) || position.length < 3) {
        continue;
      }
      const dx = toFinite(position[0], 0) - x;
      const dy = toFinite(position[1], 0) - y;
      const dz = toFinite(position[2], 0) - z;
      if ((dx * dx) + (dy * dy) + (dz * dz) <= POSITION_TOLERANCE_SQ) {
        return { locatorSet, locatorIndex };
      }
    }
  }
  return null;
}

function compareInterior(left, right) {
  const leftPlacement = left.placement;
  const rightPlacement = right.placement;
  for (const key of [
    "partID", "x", "y", "z", "rotationX", "rotationY", "rotationZ",
    "typeID", "itemID",
  ]) {
    const difference = toFinite(leftPlacement[key] ?? left[key], 0) -
      toFinite(rightPlacement[key] ?? right[key], 0);
    if (difference !== 0) {
      return difference;
    }
  }
  return 0;
}

function buildCanonicalComposition(state, template, getPart = getCreationPart) {
  const modulesByID = new Map<number, any>(
    (Array.isArray(state && state.modules) ? state.modules : [])
      .map((module) => [toInt(module && module.itemID, 0), module]),
  );
  const interiors = (Array.isArray(state && state.interiorPlacements)
    ? state.interiorPlacements
    : [])
    .map((placement) => {
      const itemID = toInt(placement && placement.itemID, 0);
      const module = modulesByID.get(itemID);
      return module ? {
        itemID,
        typeID: toInt(module.typeID, 0),
        placement: {
          partID: toInt(placement.partID, 0),
          x: toFinite(placement.x, 0),
          y: toFinite(placement.y, 0),
          z: toFinite(placement.z, 0),
          rotationX: toFinite(placement.rotation && placement.rotation.x, 0),
          rotationY: toFinite(placement.rotation && placement.rotation.y, 0),
          rotationZ: toFinite(placement.rotation && placement.rotation.z, 0),
        },
      } : null;
    })
    .filter(Boolean)
    .sort(compareInterior);
  const nodeByItemID = new Map<number, string>();
  const interiorModules = interiors.map((entry, index) => {
    const nodeID = `m${index + 1}`;
    nodeByItemID.set(entry.itemID, nodeID);
    return {
      nodeID,
      typeID: entry.typeID,
      partID: entry.placement.partID,
      x: entry.placement.x,
      y: entry.placement.y,
      z: entry.placement.z,
      rotationX: entry.placement.rotationX,
      rotationY: entry.placement.rotationY,
      rotationZ: entry.placement.rotationZ,
    };
  });
  const hardpoints: any[] = [];
  for (const hardpoint of Array.isArray(state && state.hardpoints)
    ? state.hardpoints
    : []) {
    const providerNodeID = nodeByItemID.get(toInt(hardpoint.interiorItemID, 0));
    const identity = matchLocatorIdentity(template, hardpoint, getPart);
    if (!providerNodeID || !identity) {
      return {
        success: false as const,
        diagnostics: [diagnostic("invalid_placement", {
          reason: "HARDPOINT_LOCATION_NOT_IN_SDE",
          part_id: toInt(hardpoint.partID, 0),
        }, hardpoint.interiorItemID)],
      };
    }
    const attached = hardpoint.attachedItemID == null
      ? null
      : modulesByID.get(toInt(hardpoint.attachedItemID, 0));
    hardpoints.push({
      providerNodeID,
      providerIndex: Math.max(0, toInt(hardpoint.hardpointIndex, 0)),
      partID: toInt(hardpoint.partID, 0),
      locatorSet: identity.locatorSet,
      locatorIndex: identity.locatorIndex,
      attachedExteriorTypeID: attached ? toInt(attached.typeID, 0) : null,
    });
  }
  hardpoints.sort((left, right) => (
    left.providerNodeID.localeCompare(right.providerNodeID, undefined, { numeric: true }) ||
    left.providerIndex - right.providerIndex
  ));
  return {
    success: true as const,
    data: { interiorModules, hardpoints },
  };
}

function collectCompositionTypeIDs(composition) {
  return [...new Set([
    ...(Array.isArray(composition && composition.interiorModules)
      ? composition.interiorModules.map((entry) => toInt(entry && entry.typeID, 0))
      : []),
    ...(Array.isArray(composition && composition.hardpoints)
      ? composition.hardpoints.map((entry) =>
          toInt(entry && entry.attachedExteriorTypeID, 0))
      : []),
  ].filter((typeID) => typeID > 0))].sort((left, right) => left - right);
}

function buildSdeFingerprint(creationTypeID, composition, getModule = getCreationModuleForTemplate) {
  const template = getCreationTemplateForComposition(creationTypeID);
  if (!template) {
    return "";
  }
  const partCatalogIDs = Object.keys(template.parts || {})
    .map((partID) => getCreationPartCatalogID(template, partID))
    .filter((partCatalogID) => partCatalogID > 0)
    .sort((left, right) => left - right);
  const hardpointTypes = new Set<string>();
  const modules = collectCompositionTypeIDs(composition).map((typeID) => {
    const definition = getModule(typeID, creationTypeID);
    const declared = definition && definition.placement &&
      Array.isArray(definition.placement.hardpoints)
      ? definition.placement.hardpoints
      : [];
    declared.forEach((entry) => hardpointTypes.add(String(entry)));
    return [typeID, definition];
  });
  return hashValue({
    template,
    modules,
    parts: partCatalogIDs.map((partCatalogID) => [partCatalogID, getCreationPart(partCatalogID)]),
    hardpointTypes: [...hardpointTypes].sort()
      .map((name) => [name, getCreationHardpointType(name)]),
  });
}

function placePresetLegacyTurrets(composition, turrets) {
  const weapon = getCreationHardpointType("weapon");
  const locatorSet = weapon?.locator_set ?? weapon?.locatorSet;
  const receiverIDs = new Set(composition.interiorModules
    .filter(node => node?.typeID === CREATION_WEAPON_RECEIVER_TYPE_ID)
    .map(node => node.nodeID));
  const receiverPoints = composition.hardpoints
    .filter(point => point?.providerIndex === 0 && receiverIDs.has(point.providerNodeID));
  if (!locatorSet || new Set(receiverPoints.map(point => point.providerNodeID)).size !== receiverPoints.length) {
    return null;
  }
  const available = receiverPoints
    .filter(point => point.attachedExteriorTypeID === null && point.locatorSet === locatorSet)
    .sort((left, right) => String(left.providerNodeID).localeCompare(String(right.providerNodeID), undefined, { numeric: true }));
  if (available.length < turrets.length) return null;

  const ordered = [...turrets].sort((left, right) =>
    String(left.nodeID).localeCompare(String(right.nodeID), undefined, { numeric: true }));
  const attachments = new Map(ordered.map((turret, index) => [available[index], turret.typeID]));
  const removed = new Set(turrets);
  return {
    ...composition,
    interiorModules: composition.interiorModules.filter(node => !removed.has(node)),
    hardpoints: composition.hardpoints.map(point => attachments.has(point)
      ? { ...point, attachedExteriorTypeID: attachments.get(point) }
      : point),
  };
}

function resolvePresetComposition(preset) {
  const composition = preset?.composition;
  if (!Array.isArray(composition?.interiorModules) || !Array.isArray(composition.hardpoints) ||
      hashValue(composition) !== String(preset.compositionHash || "")) {
    return { composition: null, reason: "PRESET_COMPOSITION_CORRUPT" };
  }

  const creationTypeID = toInt(preset.creationTypeID, 0);
  const currentFingerprint = buildSdeFingerprint(creationTypeID, composition);
  if (currentFingerprint && currentFingerprint === preset.sdeFingerprint) return { composition };

  if (preset.sdeBuild === "3712181" && supportsLegacyShipCreationFitting() &&
      isLegacyShipCreationType(creationTypeID)) {
    const turrets = composition.interiorModules.filter(node => isLegacyCreationTurretType(node?.typeID));
    if (turrets.length > 0) {
      const capacitor = getCreationModule(LEGACY_CREATION_BOX_MESH_TYPE_ID);
      const oldFingerprint = buildSdeFingerprint(creationTypeID, composition, (typeID, templateTypeID) =>
        getCreationModule(typeID) || getRevisionOneTurretBoxModule(typeID, capacitor) ||
        getCreationModuleForTemplate(typeID, templateTypeID));
      if (oldFingerprint && oldFingerprint === preset.sdeFingerprint) {
        // Preview and apply share this derived composition. The stored hash and preset stay intact.
        const upgraded = placePresetLegacyTurrets(composition, turrets);
        return upgraded
          ? { composition: upgraded, upgraded: true }
          : { composition: null, reason: "PRESET_LEGACY_TURRET_HARDPOINT_UNAVAILABLE" };
      }
    }
  }
  return { composition: null, reason: "PRESET_SDE_STALE", currentFingerprint };
}

function summarizeCreationPreset(preset) {
  const compatible = resolvePresetComposition(preset);
  const composition = compatible.composition ?? preset?.composition ?? {};
  const creationTypeID = toInt(preset && preset.creationTypeID, 0);
  const interiorModules = Array.isArray(composition.interiorModules)
    ? composition.interiorModules
    : [];
  const hardpoints = Array.isArray(composition.hardpoints)
    ? composition.hardpoints
    : [];
  const exteriorModuleCount = hardpoints.filter((hardpoint) =>
    toInt(hardpoint && hardpoint.attachedExteriorTypeID, 0) > 0).length;
  const structuredLayout = usesStructuredCreationLayout();
  const cellCount = interiorModules.reduce((total, descriptor) => {
    const definition = getCreationModuleForTemplate(toInt(descriptor && descriptor.typeID, 0), creationTypeID);
    if (structuredLayout) {
      return total + (moduleCells369(definition)?.length ?? 0);
    }
    const cells = definition && definition.placement &&
      definition.placement.occupancy &&
      Array.isArray(definition.placement.occupancy.cells)
      ? definition.placement.occupancy.cells
      : [];
    return total + cells.length;
  }, 0);
  return {
    interiorModuleCount: interiorModules.length,
    exteriorModuleCount,
    moduleCount: interiorModules.length + exteriorModuleCount,
    cellCount,
    schemaCompatible: toInt(preset && preset.schemaVersion, 0) <=
      CREATION_PRESET_SCHEMA_VERSION,
    sdeCompatible: Boolean(compatible.composition),
  };
}

function listCreationPresets(ownerID) {
  return listStoredCreationPresets(ownerID).map((preset) => ({
    ...preset,
    summary: summarizeCreationPreset(preset),
  }));
}

function saveCreationPreset(item, characterID, name, description = "", options = {}) {
  const ensured = ensureCreationState(item, characterID);
  if (!ensured.success) {
    return {
      success: false as const,
      diagnostics: [diagnostic("invalid_post_commit_state", {
        reason: ensured.errorMsg || "CREATION_STATE_UNAVAILABLE",
      })],
    };
  }
  const layoutDiagnostics = validateCreationLayout(
    ensured.data.state,
    ensured.data.template,
  );
  if (layoutDiagnostics.length > 0) {
    return { success: false as const, diagnostics: layoutDiagnostics };
  }
  const compositionResult = buildCanonicalComposition(
    ensured.data.state,
    ensured.data.template,
  );
  if (!compositionResult.success) {
    return compositionResult;
  }
  const composition = compositionResult.data;
  const creationTypeID = toInt(ensured.data.item.typeID, 0);
  const storeResult = createCreationPreset(characterID, {
    name,
    description,
    creationTypeID,
    schemaVersion: CREATION_PRESET_SCHEMA_VERSION,
    sdeBuild: String(config.clientBuild || process.env.EVEJS_CLIENT_BUILD || "unknown"),
    sdeFingerprint: buildSdeFingerprint(creationTypeID, composition),
    compositionHash: hashValue(composition),
    composition,
  }, options);
  return storeResult.success
    ? { success: true as const, diagnostics: [], data: storeResult.data }
    : {
        success: false as const,
        diagnostics: [diagnostic("invalid_post_commit_state", {
          reason: storeResult.errorMsg || "PRESET_SAVE_FAILED",
        })],
      };
}

function sameEulerAngle(left, right) {
  return (toFinite(left, 0) - toFinite(right, 0)) % 360 === 0;
}

function placementMatches(placement, desired) {
  return Boolean(placement) &&
    toInt(placement.partID, 0) === toInt(desired.partID, 0) &&
    toFinite(placement.x, 0) === toFinite(desired.x, 0) &&
    toFinite(placement.y, 0) === toFinite(desired.y, 0) &&
    toFinite(placement.z, 0) === toFinite(desired.z, 0) &&
    sameEulerAngle(placement.rotation?.x, desired.rotationX) &&
    sameEulerAngle(placement.rotation?.y, desired.rotationY) &&
    sameEulerAngle(placement.rotation?.z, desired.rotationZ);
}

function takeCandidate(candidates, usedItemIDs, predicate) {
  const matches = candidates.filter((item) => (
    !usedItemIDs.has(toInt(item && item.itemID, 0)) && predicate(item)
  ));
  matches.sort((left, right) => toInt(left.itemID, 0) - toInt(right.itemID, 0));
  const selected = matches[0] || null;
  if (selected) {
    usedItemIDs.add(toInt(selected.itemID, 0));
  }
  return selected;
}

function reserveExactFittedItems(descriptors, fittedItems, usedItemIDs, matches) {
  const reserved = new Map();
  for (const descriptor of descriptors) {
    const selected = takeCandidate(fittedItems, usedItemIDs, (item) => matches(item, descriptor));
    if (selected) {
      reserved.set(descriptor, selected);
    }
  }
  return reserved;
}

function takeCargoUnit(
  candidates,
  remainingByItemID,
  usedItemIDs,
  typeID,
  virtualSequence,
) {
  const matches = candidates
    .filter((item) => (
      toInt(item && item.typeID, 0) === typeID &&
      (remainingByItemID.get(toInt(item && item.itemID, 0)) || 0) > 0
    ))
    .sort((left, right) => toInt(left.itemID, 0) - toInt(right.itemID, 0));
  const source = matches[0] || null;
  if (!source) {
    return null;
  }
  const sourceItemID = toInt(source.itemID, 0);
  const sourceQuantity = itemQuantity(source);
  remainingByItemID.set(
    sourceItemID,
    (remainingByItemID.get(sourceItemID) || 0) - 1,
  );
  if (sourceQuantity === 1) {
    usedItemIDs.add(sourceItemID);
    return { ...source, sourceItemID };
  }
  let virtualItemID = Number.MAX_SAFE_INTEGER - virtualSequence.value++;
  while (usedItemIDs.has(virtualItemID) || itemStore.findItemById(virtualItemID)) {
    virtualItemID = Number.MAX_SAFE_INTEGER - virtualSequence.value++;
  }
  usedItemIDs.add(virtualItemID);
  return {
    ...source,
    itemID: virtualItemID,
    sourceItemID,
    stacksize: 1,
    quantity: -1,
    singleton: 1,
  };
}

function countTypes(items, resolver = (entry) => entry && entry.typeID) {
  const counts = new Map<number, number>();
  for (const item of items) {
    const typeID = toInt(resolver(item), 0);
    if (typeID > 0) {
      counts.set(typeID, (counts.get(typeID) || 0) + 1);
    }
  }
  return [...counts.entries()]
    .sort(([left], [right]) => left - right)
    .map(([typeID, quantity]) => ({ typeID, quantity }));
}

function describePlacement(point, quaternion = false) {
  const { x, y, z } = point;
  const rotation = { x: point.rotation.x, y: point.rotation.y, z: point.rotation.z };
  return {
    partID: point.partID,
    position: { x, y, z },
    rotation: quaternion ? { ...rotation, w: point.rotation.w } : rotation,
  };
}

function describeModulePlacements(state, publicItemIDs) {
  const placements = new Map();
  const hardpointsByProvider = new Map();
  const typesByID = new Map(state.modules.map((module) => [module.itemID, module.typeID]));
  for (const point of state.hardpoints) {
    const slot = { hardpointIndex: point.hardpointIndex, ...describePlacement(point, true) };
    const providerSlots = hardpointsByProvider.get(point.interiorItemID) ?? [];
    providerSlots.push(slot);
    hardpointsByProvider.set(point.interiorItemID, providerSlots);
    if (point.attachedItemID != null) {
      placements.set(point.attachedItemID, {
        kind: "exterior",
        ...slot,
        providerItemID: publicItemIDs.has(point.interiorItemID) ? point.interiorItemID : null,
        providerTypeID: typesByID.get(point.interiorItemID) ?? null,
      });
    }
  }
  for (const point of state.interiorPlacements) {
    const hardpoints = hardpointsByProvider.get(point.itemID) ?? [];
    hardpoints.sort((left, right) => left.hardpointIndex - right.hardpointIndex);
    placements.set(point.itemID, { kind: "interior", ...describePlacement(point), hardpoints });
  }
  return placements;
}

function changedPlacementFields(before, after) {
  const fields: string[] = [];
  if (before.partID !== after.partID) {
    fields.push("part");
  }
  const axes = ["x", "y", "z"];
  const quaternion = before.rotation.w != null && after.rotation.w != null;
  const displacement = axes.reduce((sum, axis) => sum + (before.position[axis] - after.position[axis]) ** 2, 0);
  if (displacement > (quaternion ? POSITION_TOLERANCE_SQ : 0)) {
    fields.push("position");
  }
  if (!samePlacementRotation(before.rotation, after.rotation, quaternion)) {
    fields.push("rotation");
  }
  return fields;
}

function samePlacementRotation(before, after, quaternion) {
  const axes = ["x", "y", "z"];
  if (!quaternion) {
    return axes.every((axis) => sameEulerAngle(before[axis], after[axis]));
  }
  axes.push("w");
  const distance = (sign) => axes.reduce((sum, axis) => sum + (before[axis] - sign * after[axis]) ** 2, 0);
  // The authored template and locator can differ by a rounding error, and
  // quaternion q and -q express the same orientation.
  return Math.min(distance(1), distance(-1)) <= QUATERNION_TOLERANCE_SQ;
}

function buildModuleChanges(currentState, desiredState, fittedItems, addedItems, removedItems) {
  const currentItemIDs = new Set(fittedItems.map((candidate) => candidate.itemID));
  const desiredPublicIDs = new Set(desiredState.modules.filter((module) =>
    module.itemID === module.sourceItemID).map((module) => module.itemID));
  const current = describeModulePlacements(currentState, currentItemIDs);
  const desired = describeModulePlacements(desiredState, desiredPublicIDs);
  const changes: any[] = [];

  for (const candidate of addedItems) {
    const after = desired.get(candidate.itemID) ?? null;
    changes.push({ action: "added", kind: after?.kind ?? null, typeID: candidate.typeID,
      itemID: desiredPublicIDs.has(candidate.itemID) ? candidate.itemID : null,
      sourceItemID: candidate.sourceItemID, fields: [], before: null, after });
  }
  for (const candidate of removedItems) {
    const before = current.get(candidate.itemID) ?? null;
    changes.push({ action: "removed", kind: before?.kind ?? null, typeID: candidate.typeID,
      itemID: candidate.itemID, sourceItemID: null, fields: [], before, after: null });
  }
  for (const module of desiredState.modules) {
    if (!currentItemIDs.has(module.itemID)) {
      continue;
    }
    const before = current.get(module.itemID);
    const after = desired.get(module.itemID);
    if (!before || !after) {
      continue;
    }
    const fields = changedPlacementFields(before, after);
    if (after.kind === "exterior" && (before.providerItemID !== after.providerItemID ||
      before.hardpointIndex !== after.hardpointIndex)) {
      fields.push("slot");
    }
    if (after.kind === "interior" && (before.hardpoints.length !== after.hardpoints.length ||
      before.hardpoints.some((point, index) => point.hardpointIndex !== after.hardpoints[index].hardpointIndex ||
        changedPlacementFields(point, after.hardpoints[index]).length > 0))) {
      fields.push("hardpoints");
    }
    if (fields.length > 0) {
      changes.push({ action: "modified", kind: after.kind, typeID: module.typeID,
        itemID: module.itemID, sourceItemID: null, fields, before, after });
    }
  }
  return changes;
}

function itemQuantity(item) {
  return toInt(item && item.singleton, 0) === 1
    ? 1
    : Math.max(1, toInt(item && (item.stacksize ?? item.quantity), 1));
}

function buildShipStateHash(state, creationID, characterID) {
  const itemSummaries = itemStore.listContainerItems(characterID, creationID, null)
    .filter((item) => [itemStore.ITEM_FLAGS.CARGO_HOLD, CREATION_FITTING_FLAG_ID]
      .includes(toInt(item && item.flagID, -1)))
    .map((item) => ({
      itemID: toInt(item.itemID, 0),
      typeID: toInt(item.typeID, 0),
      locationID: toInt(item.locationID, 0),
      flagID: toInt(item.flagID, 0),
      singleton: toInt(item.singleton, 0),
      stacksize: itemQuantity(item),
    }))
    .sort((left, right) => left.itemID - right.itemID);
  return hashValue({ state, itemSummaries });
}

function cargoUsedVolume(characterID, creationID) {
  return itemStore.listContainerItems(
    characterID,
    creationID,
    itemStore.ITEM_FLAGS.CARGO_HOLD,
  ).reduce((total, item) => total +
    Math.max(0, itemStore.getInventoryItemUnitVolume(item)) * itemQuantity(item), 0);
}

function buildPresetPlan(item, characterID, preset) {
  const ensured = ensureCreationState(item, characterID);
  if (!ensured.success) {
    return {
      success: false as const,
      diagnostics: [diagnostic("invalid_post_commit_state", {
        reason: ensured.errorMsg || "CREATION_STATE_UNAVAILABLE",
      })],
    };
  }
  const creationID = toInt(ensured.data.item.itemID, 0);
  const creationTypeID = toInt(ensured.data.item.typeID, 0);
  if (!preset || toInt(preset.ownerID, 0) !== toInt(characterID, 0)) {
    return { success: false as const, diagnostics: [diagnostic("item_unavailable", {
      reason: "PRESET_NOT_FOUND",
    })] };
  }
  if (toInt(preset.creationTypeID, 0) !== creationTypeID) {
    return { success: false as const, diagnostics: [diagnostic("invalid_post_commit_state", {
      reason: "PRESET_HULL_MISMATCH",
      expected_type_id: preset.creationTypeID,
      actual_type_id: creationTypeID,
    })] };
  }
  const resolved = resolvePresetComposition(preset);
  const { composition } = resolved;
  if (!composition) {
    return { success: false as const, diagnostics: [diagnostic("invalid_post_commit_state", {
      reason: resolved.reason,
      ...(resolved.reason === "PRESET_SDE_STALE" ? {
        saved_fingerprint: preset.sdeFingerprint,
        current_fingerprint: resolved.currentFingerprint,
      } : {}),
    })] };
  }

  const currentState = ensured.data.state;
  const currentPlacementsByID = new Map(
    currentState.interiorPlacements.map((placement) => [toInt(placement.itemID, 0), placement]),
  );
  const currentAttachedByID = new Map<number, any>();
  for (const hardpoint of currentState.hardpoints) {
    const attachedItemID = toInt(hardpoint && hardpoint.attachedItemID, 0);
    if (attachedItemID > 0) {
      currentAttachedByID.set(attachedItemID, hardpoint);
    }
  }
  const fittedItems = currentState.modules.flatMap((module) => {
    const fitted = itemStore.findItemById(toInt(module.itemID, 0));
    return fitted && toInt(fitted.ownerID, 0) === toInt(characterID, 0) &&
      toInt(fitted.locationID, 0) === creationID &&
      toInt(fitted.flagID, 0) === CREATION_FITTING_FLAG_ID &&
      toInt(fitted.typeID, 0) === toInt(module.typeID, 0) ? [fitted] : [];
  });
  const cargoItems = itemStore.listContainerItems(
    characterID,
    creationID,
    itemStore.ITEM_FLAGS.CARGO_HOLD,
  );
  const cargoRemainingByItemID = new Map<number, number>(
    cargoItems.map((candidate) => [
      toInt(candidate && candidate.itemID, 0),
      itemQuantity(candidate),
    ]),
  );
  const virtualSequence = { value: 0 };
  const usedItemIDs = new Set<number>();
  const selectedUnits: any[] = [];
  const physicalItemByNode = new Map<string, any>();
  const missingTypeIDs: number[] = [];
  const desiredModules: any[] = [];
  const desiredPlacements: any[] = [];

  const descriptors = [...composition.interiorModules].sort((left, right) =>
    String(left.nodeID).localeCompare(String(right.nodeID), undefined, { numeric: true }));
  const reservedInteriors = reserveExactFittedItems(descriptors, fittedItems, usedItemIDs,
    (candidate, descriptor) => toInt(candidate.typeID, 0) === toInt(descriptor.typeID, 0) &&
      placementMatches(currentPlacementsByID.get(toInt(candidate.itemID, 0)), descriptor));
  for (const descriptor of descriptors) {
    const typeID = toInt(descriptor && descriptor.typeID, 0);
    const fromFitted = reservedInteriors.get(descriptor) ?? takeCandidate(
      fittedItems,
      usedItemIDs,
      (candidate) => (
        toInt(candidate.typeID, 0) === typeID &&
        currentPlacementsByID.has(toInt(candidate.itemID, 0))
      ),
    );
    const selected = fromFitted || takeCargoUnit(
      cargoItems,
      cargoRemainingByItemID,
      usedItemIDs,
      typeID,
      virtualSequence,
    );
    if (!selected) {
      missingTypeIDs.push(typeID);
      continue;
    }
    const nodeID = String(descriptor.nodeID || "");
    physicalItemByNode.set(nodeID, selected);
    selectedUnits.push(selected);
    desiredModules.push({
      itemID: selected.itemID,
      sourceItemID: toInt(selected.sourceItemID, toInt(selected.itemID, 0)),
      typeID,
    });
    desiredPlacements.push({
      itemID: selected.itemID,
      partID: toInt(descriptor.partID, 0),
      x: toFinite(descriptor.x, 0),
      y: toFinite(descriptor.y, 0),
      z: toFinite(descriptor.z, 0),
      rotation: {
        x: toFinite(descriptor.rotationX, 0),
        y: toFinite(descriptor.rotationY, 0),
        z: toFinite(descriptor.rotationZ, 0),
      },
    });
  }

  const desiredHardpoints: any[] = [];
  const exteriorSlots: any[] = [];
  const hardpointDescriptors = [...composition.hardpoints].sort((left, right) => (
    String(left.providerNodeID).localeCompare(
      String(right.providerNodeID),
      undefined,
      { numeric: true },
    ) || toInt(left.providerIndex, 0) - toInt(right.providerIndex, 0)
  ));
  for (const descriptor of hardpointDescriptors) {
    const provider = physicalItemByNode.get(String(descriptor.providerNodeID || ""));
    const locator = locatorAt(
      ensured.data.template,
      toInt(descriptor.partID, 0),
      String(descriptor.locatorSet || ""),
      toInt(descriptor.locatorIndex, -1),
    );
    if (!provider) {
      // The missing component is already reported by type below. Keep
      // resolving the rest of the preset so preview can return the complete
      // shopping list in one response.
      continue;
    }
    if (!locator) {
      return { success: false as const, diagnostics: [diagnostic("invalid_placement", {
        reason: "PRESET_LOCATOR_MISSING",
        provider_node_id: descriptor.providerNodeID,
      })] };
    }
    const hardpoint = {
      interiorItemID: provider.itemID,
      hardpointIndex: Math.max(0, toInt(descriptor.providerIndex, 0)),
      creationID,
      partID: toInt(descriptor.partID, 0),
      x: locator.position[0],
      y: locator.position[1],
      z: locator.position[2],
      rotation: {
        x: locator.rotation[0],
        y: locator.rotation[1],
        z: locator.rotation[2],
        w: locator.rotation[3],
      },
      attachedItemID: null,
    };
    desiredHardpoints.push(hardpoint);
    const exteriorTypeID = toInt(descriptor.attachedExteriorTypeID, 0);
    if (exteriorTypeID > 0) {
      exteriorSlots.push({ hardpoint, typeID: exteriorTypeID });
    }
  }

  const reservedExteriors = reserveExactFittedItems(exteriorSlots, fittedItems, usedItemIDs,
    (candidate, { hardpoint, typeID }) => {
      const current = currentAttachedByID.get(toInt(candidate.itemID, 0));
      return toInt(candidate.typeID, 0) === typeID && current &&
        current.interiorItemID === hardpoint.interiorItemID && current.hardpointIndex === hardpoint.hardpointIndex;
    });
  for (const slot of exteriorSlots) {
    const { hardpoint, typeID } = slot;
    const fromFitted = reservedExteriors.get(slot) ?? takeCandidate(
      fittedItems,
      usedItemIDs,
      (candidate) => toInt(candidate.typeID, 0) === typeID && (
        currentAttachedByID.has(toInt(candidate.itemID, 0)) ||
        (resolved.upgraded && isLegacyCreationTurretType(typeID) && currentPlacementsByID.has(toInt(candidate.itemID, 0)))
      ),
    );
    const selected = fromFitted || takeCargoUnit(cargoItems, cargoRemainingByItemID, usedItemIDs, typeID, virtualSequence);
    if (!selected) {
      missingTypeIDs.push(typeID);
      continue;
    }
    hardpoint.attachedItemID = selected.itemID;
    selectedUnits.push(selected);
    desiredModules.push({
      itemID: selected.itemID,
      sourceItemID: toInt(selected.sourceItemID, toInt(selected.itemID, 0)),
      typeID,
    });
  }

  const diagnostics: any[] = [];
  if (missingTypeIDs.length > 0) {
    diagnostics.push(diagnostic("item_unavailable", {
      reason: "PRESET_COMPONENTS_MISSING",
      missing: countTypes(missingTypeIDs, (typeID) => typeID),
    }));
  }
  const desiredState = {
    version: 1,
    templateTypeID: creationTypeID,
    poweredOff: currentState.poweredOff === true,
    modules: desiredModules,
    interiorPlacements: desiredPlacements,
    hardpoints: desiredHardpoints,
  };
  if (missingTypeIDs.length === 0) {
    diagnostics.push(...validateCreationLayout(desiredState, ensured.data.template));
  }
  const currentCpu = getCreationCpuState(ensured.data.item, characterID, currentState);
  const nextCpu = missingTypeIDs.length === 0
    ? getCreationCpuState(ensured.data.item, characterID, desiredState, {
        projectedSources: new Map(selectedUnits.map((source) => [source.itemID, source])),
      })
    : currentCpu;
  const cpuFailure = getCreationCpuBudgetFailure(currentCpu, nextCpu);
  if (cpuFailure) {
    diagnostics.push(diagnostic("invalid_post_commit_state", {
      reason: cpuFailure.errorMsg,
      ...cpuFailure.data,
    }));
  }

  const removedItems = fittedItems.filter((candidate) =>
    !usedItemIDs.has(toInt(candidate.itemID, 0)));
  for (const removed of removedItems) {
    const removalDiagnostic = validateCreationModuleRemoval(removed, {
      op: "remove",
      itemID: removed.itemID,
    });
    if (removalDiagnostic) {
      diagnostics.push(removalDiagnostic);
    }
  }
  const addedItems = selectedUnits.filter((candidate) =>
    toInt(candidate.flagID, -1) === itemStore.ITEM_FLAGS.CARGO_HOLD);

  const currentCapacities = getCreationStateCapacities(
    ensured.data.item,
    characterID,
    currentState,
  ) || { cargoCapacity: 0, fuelCapacity: 0, capacitorCapacity: 0 };
  const nextCapacities = missingTypeIDs.length === 0
    ? getCreationStateCapacities(
        ensured.data.item,
        characterID,
        desiredState,
      ) || { cargoCapacity: 0, fuelCapacity: 0, capacitorCapacity: 0 }
    : currentCapacities;
  const currentCargoUsed = cargoUsedVolume(characterID, creationID);
  const outgoingVolume = addedItems.reduce((total, candidate) => total +
    Math.max(0, itemStore.getInventoryItemUnitVolume(candidate)), 0);
  const incomingVolume = removedItems.reduce((total, candidate) => total +
    Math.max(0, itemStore.getInventoryItemUnitVolume(candidate)), 0);
  const nextCargoUsed = Math.max(0, currentCargoUsed - outgoingVolume + incomingVolume);
  if (
    missingTypeIDs.length === 0 &&
    nextCargoUsed > nextCapacities.cargoCapacity + 1.0e-6
  ) {
    diagnostics.push(diagnostic("invalid_post_commit_state", {
      reason: "CREATION_CARGO_CAPACITY_EXCEEDED",
      capacity: nextCapacities.cargoCapacity,
      required: nextCargoUsed,
      used: currentCargoUsed,
    }));
  }

  const shipStateHash = buildShipStateHash(currentState, creationID, characterID);
  const planHash = hashValue({
    presetID: preset.presetID,
    presetRevision: preset.revision,
    shipStateHash,
    desiredState,
    ...(nextCpu ? { currentCpu, nextCpu } : {}),
    selectedItemIDs: [...usedItemIDs].sort((left, right) => left - right),
    moduleSources: desiredModules
      .map((module) => [module.itemID, module.sourceItemID])
      .sort(([left], [right]) => left - right),
    removedItemIDs: removedItems.map((entry) => toInt(entry.itemID, 0)).sort((a, b) => a - b),
  });
  return {
    success: diagnostics.length === 0,
    diagnostics,
    data: {
      creationID,
      preset,
      desiredState,
      shipStateHash,
      planHash,
      additions: countTypes(addedItems),
      removals: countTypes(removedItems),
      missing: countTypes(missingTypeIDs, (typeID) => typeID),
      ...(missingTypeIDs.length === 0 ? {
        moduleChanges: buildModuleChanges(currentState, desiredState, fittedItems, addedItems, removedItems),
      } : {}),
      selectedItemIDs: [...usedItemIDs].sort((left, right) => left - right),
      moduleSources: Object.fromEntries(desiredModules
        .map((module) => [String(module.itemID), module.sourceItemID])),
      capacities: {
        cargo: {
          before: currentCapacities.cargoCapacity,
          after: nextCapacities.cargoCapacity,
          usedBefore: currentCargoUsed,
          usedAfter: nextCargoUsed,
        },
        fuel: {
          before: currentCapacities.fuelCapacity,
          after: nextCapacities.fuelCapacity,
        },
        capacitor: {
          before: currentCapacities.capacitorCapacity,
          after: nextCapacities.capacitorCapacity,
        },
        ...(currentCpu && nextCpu ? { cpu: { before: currentCpu, after: nextCpu } } : {}),
      },
    },
  };
}

function prunePreviewTokens(nowMs = Date.now()) {
  for (const [token, record] of previewTokens.entries()) {
    if (!record || Number(record.expiresAtMs) <= nowMs) {
      previewTokens.delete(token);
    }
  }
}

function previewCreationPreset(
  item,
  characterID,
  presetID,
  options: Record<string, any> = {},
) {
  const preset = getCreationPreset(characterID, presetID);
  const plan = buildPresetPlan(item, characterID, preset);
  if (!plan.success) {
    return plan;
  }
  const nowMs = Math.max(0, Number(options.nowMs) || Date.now());
  prunePreviewTokens(nowMs);
  const token = String(options.token || randomUUID());
  const expiresAtMs = nowMs + PREVIEW_TOKEN_TTL_MS;
  previewTokens.set(token, {
    token,
    ownerID: toInt(characterID, 0),
    creationID: plan.data.creationID,
    presetID: preset.presetID,
    presetRevision: preset.revision,
    shipStateHash: plan.data.shipStateHash,
    planHash: plan.data.planHash,
    expiresAtMs,
  });
  return {
    ...plan,
    data: { ...plan.data, previewToken: token, expiresAtMs },
  };
}

function applyCreationPreset(item, characterID, presetID, previewToken, session = null) {
  const nowMs = Date.now();
  prunePreviewTokens(nowMs);
  const token = previewTokens.get(String(previewToken || ""));
  const numericCharacterID = toInt(characterID, 0);
  const creationID = toInt(item && item.itemID, 0);
  if (
    !token ||
    token.ownerID !== numericCharacterID ||
    token.creationID !== creationID ||
    token.presetID !== String(presetID || "") ||
    token.expiresAtMs <= nowMs
  ) {
    return { success: false as const, diagnostics: [diagnostic(
      "invalid_post_commit_state",
      { reason: "PRESET_PREVIEW_TOKEN_INVALID" },
    )] };
  }
  const preset = getCreationPreset(numericCharacterID, presetID);
  if (!preset || preset.revision !== token.presetRevision) {
    previewTokens.delete(token.token);
    return { success: false as const, diagnostics: [diagnostic(
      "invalid_post_commit_state",
      { reason: "PRESET_REVISION_CHANGED" },
    )] };
  }
  const plan = buildPresetPlan(item, numericCharacterID, preset);
  if (
    !plan.success ||
    plan.data.shipStateHash !== token.shipStateHash ||
    plan.data.planHash !== token.planHash
  ) {
    previewTokens.delete(token.token);
    return plan.success
      ? { success: false as const, diagnostics: [diagnostic(
          "invalid_post_commit_state",
          { reason: "PRESET_PREVIEW_STALE" },
        )] }
      : plan;
  }
  previewTokens.delete(token.token);
  const commit = commitResolvedCreationState(
    item,
    numericCharacterID,
    plan.data.desiredState,
    session,
    {
      reason: "preset_apply",
      presetID: preset.presetID,
      moduleSources: plan.data.moduleSources,
    },
  );
  return commit.success
    ? {
        success: true as const,
        diagnostics: [],
        data: { ...commit.data, preset, preview: plan.data },
      }
    : commit;
}

function resetCreationPresetPreviewTokensForTests() {
  previewTokens.clear();
}

module.exports = {
  PREVIEW_TOKEN_TTL_MS,
  _buildCanonicalCompositionForTests: buildCanonicalComposition,
  _buildPresetPlanForTests: buildPresetPlan,
  _buildSdeFingerprintForTests: buildSdeFingerprint,
  _hashValueForTests: hashValue,
  _resetCreationPresetPreviewTokensForTests: resetCreationPresetPreviewTokensForTests,
  applyCreationPreset,
  buildCanonicalComposition,
  buildModuleChanges,
  countTypes,
  deleteCreationPreset,
  getCreationPreset,
  hashValue,
  listCreationPresets,
  placementMatches,
  previewCreationPreset,
  saveCreationPreset,
  summarizeCreationPreset,
  takeCandidate,
  updateCreationPresetMetadata,
};
