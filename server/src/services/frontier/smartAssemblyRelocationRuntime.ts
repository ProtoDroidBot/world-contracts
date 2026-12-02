import {
  ASSEMBLY_RELOCATION_KEY,
  getAssemblyRelocationState,
  normalizeAssemblyRelocationCallPackageID,
  resumeAnchoredAssemblyWork,
  type RelocationState,
} from "./smartAssemblyRelocationState";
import {
  RELOCATION_RANGE_METERS,
  validateSmartAssemblyRelocationGeometry,
} from "../../space/smartAssemblyRelocationGeometry";

const { randomUUID } = require("node:crypto");
const itemStore = require("../inventory/itemStore");
const deployment = require("./deploymentRuntime");
const log = require("../../utils/logger");
const { resolveSessionCharacterID } = require("./creationCompatibility");
const propulsion = require("./smartAssemblyPropulsionRuntime");

const NETWORK_NODE_TYPE_ID = 88_092;
const SETTLED_SPEED_METERS_PER_SECOND = 0.1;
const STOPPED_VELOCITY = Object.freeze({ x: 0, y: 0, z: 0 });
const DISABLED_TYPES = new Set(String(process.env.EVEJS_ASSEMBLY_RELOCATION_DISABLED_TYPES || "")
  .split(",").map(Number).filter(id => Number.isSafeInteger(id) && id > 0));

function isRelocationEnabled(definition) {
  return !DISABLED_TYPES.has(definition.assemblyTypeID) &&
    (!definition.createOnChain || require("./suiAssemblySync")
      .isSuiAssemblyRelocationSupported(definition.assemblyTypeID));
}

export function getAssemblyRelocationProtocol(session) {
  const ids = new Set<number>(deployment.listAssemblyDefinitions()
    .filter(isRelocationEnabled).map(definition => definition.assemblyTypeID));
  const ownerID = Number(session?.characterID || session?.charid);
  if (Number.isSafeInteger(ownerID) && ownerID > 0) {
    for (const item of itemStore.listOwnedItems(ownerID)) {
      if (getAssemblyRelocationState(item).phase !== "anchored") ids.add(item.typeID);
    }
  }
  return {
    version: 1,
    position_frame: "world",
    input_rotation_units: "radians",
    output_rotation_units: "degrees",
    relocatable_type_ids: [...ids].sort((left, right) => left - right),
    maximum_displacement_m: RELOCATION_RANGE_METERS,
    interaction_range_m: RELOCATION_RANGE_METERS,
    large_hulls_use_surface_range: true,
  };
}

function fail(errorMsg: string) {
  return { success: false as const, errorMsg };
}

function readLivePose(scene, item, entity = scene?.getEntityByID(item.itemID)) {
  const relocation = getAssemblyRelocationState(item);
  if (relocation.phase === "unanchored" && entity?.assemblyRelocationRevision === relocation.revision) {
    return scene.getSmartAssemblyScenePose?.(item.itemID) ?? {
      position: entity.position, rotation: entity.dunRotation, direction: entity.direction,
      velocity: entity.velocity ?? STOPPED_VELOCITY, throttle: 0,
    };
  }
  return { position: item.spaceState.position, rotation: item.dunRotation, direction: item.spaceState.direction,
    velocity: relocation.phase === "unanchored" ? item.spaceState.velocity ?? STOPPED_VELOCITY : STOPPED_VELOCITY,
    throttle: 0 };
}

function poseSpeed(pose) {
  return Math.hypot(pose.velocity.x, pose.velocity.y, pose.velocity.z);
}

function activeCargoShip(session, item) {
  const ship = itemStore.getActiveShipItem(item.ownerID);
  return ship?.categoryID === 6 && ship.locationID === item.locationID &&
    ship.itemID === Number(session?._space?.shipID) && !session?.stationid && !session?.stationid2 ? ship : null;
}

function describe(item, replayed = false, session = null) {
  const { phase, revision, lastChainError, retainedPowerNodeID } = getAssemblyRelocationState(item);
  const scene = require("../../space/runtime").scenes.get(item.locationID);
  const pose = readLivePose(scene, item);
  const speed = poseSpeed(pose);
  const profile = propulsion.readSmartAssemblyPropulsion(item);
  let mobility;
  if (profile) {
    const ship = phase === "anchored" && profile.fuelCapacity > 0 &&
      deployment.readConstructionState(item).assemblyStatus === deployment.ASSEMBLY_STATUS_OFFLINE
      ? activeCargoShip(session, item) : null;
    mobility = { ready: propulsion.hasSmartAssemblyPropulsionFuel(item, profile),
      fuelQuantity: profile.fuelQuantity, fuelCapacity: profile.fuelCapacity, throttle: pose.throttle, speed,
      fuelSources: ship ? propulsion.listSmartAssemblyFuelSources(ship.itemID, item.ownerID) : [] };
  }
  return {
    itemID: item.itemID,
    phase,
    revision,
    position: pose.position,
    rotation: pose.rotation ?? [0, 0, 0],
    speed,
    powerRetained: Boolean(retainedPowerNodeID),
    ...(mobility ? { mobility } : {}),
    ...(lastChainError ? { error: lastChainError } : {}),
    ...(replayed ? { replayed: true } : {}),
  };
}

function resolveOwnedAssembly(session, rawItemID, npcActor = null) {
  const itemID = Number(rawItemID);
  const item = Number.isSafeInteger(itemID) && itemID > 0 && itemStore.findItemById(itemID);
  const construction = deployment.readConstructionState(item);
  if (!construction) return fail("ASSEMBLY_NOT_FOUND");
  const characterID = Number(npcActor?.actorID || session?.characterID || session?.charid);
  if (npcActor) {
    const authority = deployment.validateNpcAssemblyControl(npcActor, itemID, null, { relocationOnly: true });
    if (!authority.success) return authority;
  } else if (!Number.isSafeInteger(characterID) || characterID <= 0 || characterID !== item.ownerID) {
    return fail("ASSEMBLY_ACCESS_DENIED");
  }
  const definition = deployment.getBuildDefinition(construction.assemblyTypeID);
  if (!definition || construction.constructionKind === "creation-ship" ||
      (!getAssemblyRelocationState(item).revision && !isRelocationEnabled(definition))) {
    return fail("ASSEMBLY_RELOCATION_UNSUPPORTED_TYPE");
  }
  if (![deployment.ASSEMBLY_STATUS_OFFLINE, deployment.ASSEMBLY_STATUS_ONLINE].includes(construction.assemblyStatus) ||
      item.typeID !== construction.assemblyTypeID || !item.spaceState?.position ||
      item.flagID !== 0 || item.locationID !== construction.solarSystemID) {
    return fail("ASSEMBLY_RELOCATION_NOT_IN_SPACE");
  }
  if (deployment.isAssemblyActivationPending(item)) return fail("ASSEMBLY_ACTIVATING");
  return { success: true as const, characterID, item, construction, definition, npcActor };
}

function readPose(rawPosition, rawRotation, item) {
  const position = deployment.sequenceItems(rawPosition) || [rawPosition?.x, rawPosition?.y, rawPosition?.z];
  if (position.length !== 3 || !position.every(Number.isFinite)) return null;
  const previousRotation = item.dunRotation ?? [0, 0, 0];
  if (rawRotation === undefined) {
    return { position: deployment.normalizeWorldVector(position), rotation: previousRotation };
  }
  const angles = deployment.sequenceItems(rawRotation) || [rawRotation?.yaw, rawRotation?.pitch, rawRotation?.roll];
  if (angles.length !== 3 || !angles.every(Number.isFinite)) return null;
  return {
    position: deployment.normalizeWorldVector(position),
    rotation: deployment.normalizeRotationDegrees(angles.map(angle => angle % (2 * Math.PI))),
  };
}

function resolveGeometry(session, assembly, destination?, action?: "move" | "anchor") {
  const { characterID, item, construction, definition, npcActor } = assembly;
  const space = require("../../space/runtime");
  const scene = npcActor ? space.scenes.get(npcActor.solarSystemID) : space.getSceneForSession(session);
  const ship = npcActor ? scene?.getEntityByID(npcActor.shipID) : scene?.getShipEntityForSession(session);
  const entity = scene?.getEntityByID(item.itemID);
  const relocation = getAssemblyRelocationState(item);
  if (!scene || scene.systemID !== construction.solarSystemID ||
      ship?.kind !== "ship" || (npcActor ? Boolean(ship.session) : ship.ownerID !== characterID) ||
      entity?.kind !== "deployable" || (entity.mode !== "STOP" && !(relocation.phase === "unanchored" && entity.mode === "GOTO"))) {
    return fail("ASSEMBLY_RELOCATION_NOT_IN_SPACE");
  }
  if ((entity.assemblyRelocationRevision ?? 0) !== relocation.revision) {
    return fail("ASSEMBLY_RELOCATION_STALE");
  }
  const pose = readLivePose(scene, item, entity);
  const speed = poseSpeed(pose);
  if (action && (pose.throttle > 0 || !Number.isFinite(speed) || speed > SETTLED_SPEED_METERS_PER_SECOND)) {
    return fail("ASSEMBLY_RELOCATION_IN_MOTION");
  }
  if (action === "anchor") destination = pose.position;
  const validation = validateSmartAssemblyRelocationGeometry(
    scene, ship, entity, destination, deployment.getFrontierAssemblyFootprintRadius(definition),
  );
  if (!validation.success) return validation;
  if (destination) {
    const clearance = deployment.validateFrontierAssemblyClearance(
      construction.solarSystemID, definition, destination,
      { ignoredItemID: item.itemID, footprintRadius: validation.data.footprintRadius },
    );
    if (!clearance.success) return clearance;
    if (definition.createOnChain) {
      const binding = require("./suiAssemblySync").validateSuiAssemblyRelocationDestination(item.itemID, destination);
      if (!binding.success) return binding;
    }
  }
  return { success: true as const, scene, ship, pose, destination };
}

function projectRelocation(scene, itemID, replacePose = false, retry = true) {
  try {
    scene?.applySmartAssemblyRelocation(itemID, { replacePose });
    const entity = scene?.getEntityByID(itemID);
    if (entity?.assemblyRelocationSuspended) {
      require("./smartTurretRuntime").quiesceSmartTurretForRelocation(scene, entity);
    }
  } catch (error) {
    log.warn(`[SmartAssemblyRelocation] Scene refresh failed for item ${itemID}: ${error.message}`);
    if (retry) {
      setTimeout(() => {
        if (require("../../space/runtime").scenes.get(scene.systemID) === scene) {
          projectRelocation(scene, itemID, false, false);
        }
      }, 250).unref();
    }
  }
}

function notifyOwnerRelocation(item, session = null) {
  const ownerID = Number(item.ownerID);
  if (!Number.isSafeInteger(ownerID) || ownerID <= 0) return;
  const { phase, revision } = getAssemblyRelocationState(item);
  const sessions = new Set<any>(require("../chat/sessionRegistry").getSessions());
  if (session) sessions.add(session);
  for (const connected of sessions) {
    if (resolveSessionCharacterID(connected) !== ownerID || connected._characterControlDisconnected === true ||
        connected.socket?.destroyed === true ||
        typeof connected.sendNotification !== "function") continue;
    try {
      connected.sendNotification("OnSmartAssemblyRelocationChanged", "clientID", [item.itemID, phase, revision]);
    } catch (error) {
      log.warn(`[SmartAssemblyRelocation] Owner notification failed for item ${item.itemID}: ${error.message}`);
    }
  }
}

function notifyRelocation(scene, item, session = null, replacePose = false) {
  const { itemID, locationID: systemID } = item;
  projectRelocation(scene, itemID, replacePose);
  notifyOwnerRelocation(item, session);
  try {
    deployment.refreshRetainedAssemblyTravelRoutes(itemID);
  } catch (error) {
    log.warn(`[SmartAssemblyRelocation] Travel refresh failed for item ${itemID}: ${error.message}`);
  }
  try {
    require("./systemScanIndex").markSystemDirty(systemID);
    require("./iffAbilityHandlers").notifyIffStateChanged(systemID, "assembly-relocation");
  } catch (error) {
    log.warn(`[SmartAssemblyRelocation] IFF refresh failed for item ${itemID}: ${error.message}`);
  }
}

function findRelocationBlocker(assembly) {
  const { item, definition } = assembly;
  const energy = require("./networkNodeEnergyRuntime");
  if (energy.hasSupplementalNetworkBindingDependencies(item)) return "NETWORK_NODE_HAS_ADDITIONAL_BINDINGS";
  if (require("./storageNetworkBindingRuntime").isStorageNetworkBindingFenced(item.itemID) ||
      deployment.hasAssemblyOccupants(item, { preserveProduction: true }) ||
      deployment.hasPendingAssemblyStateTransition(item.itemID) ||
      (definition.createOnChain && require("./suiAssemblyState").readSuiAssemblyStatusIntent(item)) ||
      require("./assemblyCrossOwnerInventoryRuntime").hasPendingCrossOwnerAssemblyCustody(item.itemID) ||
      require("./smartAssemblyRequestRuntime").hasClaimedRequestForAssembly(item.itemID)) {
    return "ASSEMBLY_OCCUPIED";
  }
  if (item.typeID === NETWORK_NODE_TYPE_ID) {
    return energy.getNetworkNodeRelocationBlocker(item);
  }
  return null;
}

function retainedPowerForPose(item, relocation, canStart, position?) {
  if (!canStart && !relocation.retainedPowerNodeID) return 0;
  const { getRelocationPowerNodeID } = require("./networkNodeEnergyRuntime");
  const nodeID = getRelocationPowerNodeID(item);
  return nodeID && (!position || getRelocationPowerNodeID(item, position) === nodeID) ? nodeID : 0;
}

function applyRelocation(session, itemID, rawRevision, action: "unanchor" | "move" | "anchor", rawPosition?, rawRotation?, npcActor = null) {
  const assembly = resolveOwnedAssembly(session, itemID, npcActor);
  if (!assembly.success) return assembly;
  const { item, construction, definition } = assembly;
  const relocation = getAssemblyRelocationState(item);
  const expectedRevision = typeof rawRevision === "bigint" ? Number(rawRevision) : rawRevision;
  if (!Number.isSafeInteger(expectedRevision) || expectedRevision < 0) return fail("ASSEMBLY_RELOCATION_STALE");
  const pose = action === "move" ? readPose(rawPosition, rawRotation, item) : null;
  if (action === "move" && !pose) return fail("ASSEMBLY_RELOCATION_INVALID_POSE");
  const operation = JSON.stringify([action, pose]);
  if (expectedRevision !== relocation.revision) {
    if (expectedRevision === (relocation.lastExpectedRevision ?? relocation.revision - 1) &&
        relocation.lastOperation === operation) {
      const scene = require("../../space/runtime").scenes.get(construction.solarSystemID);
      projectRelocation(scene, item.itemID);
      notifyOwnerRelocation(item, session);
      return { success: true as const, data: describe(item, true, session) };
    }
    return fail("ASSEMBLY_RELOCATION_STALE");
  }
  if (relocation.pendingChain) return fail("ASSEMBLY_RELOCATION_CHAIN_PENDING");
  if (action === "unanchor" && !isRelocationEnabled(definition)) {
    return fail("ASSEMBLY_RELOCATION_UNSUPPORTED_TYPE");
  }
  if (action === "unanchor" ? relocation.phase !== "anchored" : relocation.phase !== "unanchored") {
    return fail(action === "unanchor" ? "ASSEMBLY_RELOCATION_ALREADY_UNANCHORED" : "ASSEMBLY_RELOCATION_NOT_UNANCHORED");
  }
  const validation = resolveGeometry(session, assembly, pose?.position, action === "unanchor" ? undefined : action);
  if (!validation.success) return validation;
  const { destination } = validation;
  const savedPose = pose ?? (action === "anchor" ? validation.pose : null);
  const blocker = findRelocationBlocker(assembly);
  if (blocker) return fail(blocker);

  const sui = definition.createOnChain ? require("./suiAssemblySync") : null;
  const deploymentKey = sui?.getSuiAssemblyRelocationDeploymentKey(item.typeID);
  const callPackageID = sui && action !== "move"
    ? normalizeAssemblyRelocationCallPackageID(sui.getSuiAssemblyRelocationCallPackageID(item.typeID)) : null;
  if (sui && (!deploymentKey || (action !== "move" && !callPackageID) ||
      (relocation.chainDeploymentKey && relocation.chainDeploymentKey !== deploymentKey))) {
    return fail("ASSEMBLY_RELOCATION_CHAIN_UNAVAILABLE");
  }
  const wasOnline = construction.assemblyStatus === deployment.ASSEMBLY_STATUS_ONLINE;
  if (sui && item.typeID === NETWORK_NODE_TYPE_ID && action === "unanchor" && wasOnline) {
    return fail("ASSEMBLY_MUST_BE_OFFLINE");
  }
  const retainedPowerNodeID = retainedPowerForPose(item, relocation, action === "unanchor" && wasOnline, destination);
  const resumeLocal = action === "anchor" && !sui &&
    relocation.previousStatus === deployment.ASSEMBLY_STATUS_ONLINE &&
    (Boolean(retainedPowerNodeID) || require("./networkNodeEnergyRuntime").canRestoreLocalAssemblyPower(item));
  const pendingChain = sui && action !== "move" ? {
    operationID: randomUUID(), action, expectedChainRevision: relocation.chainRevision ?? 0, deploymentKey, callPackageID,
    ...(action === "unanchor" && wasOnline ? { wasOnline: true } : {}),
  } : null;

  const nowMs = Date.now();
  const nextRevision = relocation.revision + 1;
  const result = itemStore.updateInventoryItem(item.itemID, (current) => {
    if (current.customInfo !== item.customInfo) return null;
    const info = JSON.parse(current.customInfo);
    const state = info[deployment.CONSTRUCTION_INFO_KEY];
    const publicationKey = require("./structurePublicationRuntime").KEY;
    const previousPublication = info[publicationKey];
    if (action === "unanchor") {
      delete info[publicationKey];
      if (sui) delete info.evejsSuiAssemblyStatusIntent;
    }
    state.assemblyStatus = resumeLocal || retainedPowerNodeID
      ? deployment.ASSEMBLY_STATUS_ONLINE : deployment.ASSEMBLY_STATUS_OFFLINE;
    const next: RelocationState = {
      phase: pendingChain ? (action === "anchor" ? "anchoring" : "unanchoring")
        : action === "anchor" ? "anchored" : "unanchored",
      revision: nextRevision,
      lastOperation: operation,
      lastExpectedRevision: expectedRevision,
      workDelayMs: relocation.workDelayMs,
      ...(!retainedPowerNodeID ? { workPausedAtMs: relocation.workPausedAtMs ?? nowMs }
        : { retainedPowerNodeID }),
      ...(sui ? { chainRevision: relocation.chainRevision ?? 0, chainDeploymentKey: deploymentKey } : {}),
      ...(pendingChain ? { pendingChain: { ...pendingChain,
        ...(action === "unanchor" && previousPublication !== undefined ? { previousPublication } : {}),
      } } : {}),
      ...(action === "anchor" && !pendingChain ? {} : {
        previousStatus: relocation.previousStatus ?? construction.assemblyStatus,
        lastAnchoredPosition: action === "unanchor" ? current.spaceState.position : relocation.lastAnchoredPosition,
      }),
    };
    info[ASSEMBLY_RELOCATION_KEY] = next;
    if (next.phase === "anchored" && state.assemblyStatus === deployment.ASSEMBLY_STATUS_ONLINE) {
      resumeAnchoredAssemblyWork(info, nowMs);
    }
    return {
      ...current,
      customInfo: JSON.stringify(info),
      ...(savedPose ? {
        dunRotation: savedPose.rotation ?? current.dunRotation,
        spaceState: { ...current.spaceState, position: savedPose.position, targetPoint: savedPose.position,
          direction: savedPose.direction ?? current.spaceState.direction, velocity: STOPPED_VELOCITY,
          speedFraction: 0, mode: "STOP" },
      } : {}),
    };
  }, { durable: true });
  if (!result.success) return fail("ASSEMBLY_RELOCATION_PERSIST_FAILED");

  notifyRelocation(validation.scene, result.data, session, Boolean(savedPose));
  if (pendingChain) sui.requestSuiAssemblyRelocationSync();
  return { success: true as const, data: describe(result.data, false, session) };
}

export function completeSuiAssemblyRelocation(itemID, operationID, outcome: { chainRevision: number; errorMsg?: string }) {
  if (typeof operationID !== "string" || !operationID) return fail("ASSEMBLY_RELOCATION_STALE");
  const item = itemStore.findItemById(itemID);
  const relocation = getAssemblyRelocationState(item);
  if (relocation.lastChainOperationID === operationID) {
    projectRelocation(require("../../space/runtime").scenes.get(item.locationID), itemID);
    notifyOwnerRelocation(item);
    return { success: true as const };
  }
  const pending = relocation.pendingChain;
  if (!pending || pending.operationID !== operationID || !Number.isSafeInteger(outcome.chainRevision) ||
      outcome.chainRevision < pending.expectedChainRevision) return fail("ASSEMBLY_RELOCATION_STALE");
  const anchored = pending.action === "anchor" ? !outcome.errorMsg : Boolean(outcome.errorMsg);
  const failedRelease = pending.action === "unanchor" && Boolean(outcome.errorMsg);
  const retainedPowerNodeID = failedRelease ? 0 : retainedPowerForPose(item, relocation, false);
  const shouldRestorePower = anchored && Boolean(retainedPowerNodeID);
  const next: RelocationState = {
    phase: anchored ? "anchored" : "unanchored",
    revision: relocation.revision + 1,
    lastOperation: relocation.lastOperation,
    lastExpectedRevision: relocation.lastExpectedRevision,
    chainRevision: outcome.chainRevision,
    chainDeploymentKey: pending.deploymentKey,
    lastChainOperationID: operationID,
    workDelayMs: relocation.workDelayMs,
    ...(retainedPowerNodeID ? { retainedPowerNodeID }
      : { workPausedAtMs: relocation.workPausedAtMs ?? Date.now() }),
    ...(outcome.errorMsg ? { lastChainError: outcome.errorMsg } : {}),
    ...(anchored ? {} : {
      previousStatus: relocation.previousStatus,
      lastAnchoredPosition: relocation.lastAnchoredPosition,
    }),
  };
  const result = itemStore.updateInventoryItem(itemID, current => {
    if (current.customInfo !== item.customInfo) return null;
    const info = JSON.parse(current.customInfo);
    info[ASSEMBLY_RELOCATION_KEY] = next;
    if (anchored) {
      const state = info[deployment.CONSTRUCTION_INFO_KEY];
      state.assemblyStatus = failedRelease && pending.wasOnline
        ? deployment.ASSEMBLY_STATUS_ONLINE : deployment.ASSEMBLY_STATUS_OFFLINE;
      if (state.assemblyStatus === deployment.ASSEMBLY_STATUS_ONLINE) resumeAnchoredAssemblyWork(info);
      if (shouldRestorePower) {
        require("./suiAssemblyState").recordSuiAssemblyStatusIntent(info, deployment.ASSEMBLY_STATUS_ONLINE);
      }
    } else if (!retainedPowerNodeID) {
      info[deployment.CONSTRUCTION_INFO_KEY].assemblyStatus = deployment.ASSEMBLY_STATUS_OFFLINE;
    }
    if (outcome.errorMsg && pending.action === "unanchor" && pending.previousPublication !== undefined) {
      info[require("./structurePublicationRuntime").KEY] = pending.previousPublication;
    }
    return { ...current, customInfo: JSON.stringify(info) };
  }, { durable: true });
  if (!result.success) return fail("ASSEMBLY_RELOCATION_PERSIST_FAILED");
  if (pending.wasOnline && relocation.retainedPowerNodeID) {
    require("./networkNodeEnergyRuntime").clearSuiNetworkNodeEnergy(relocation.retainedPowerNodeID);
  }
  const systemID = item.locationID;
  notifyRelocation(require("../../space/runtime").scenes.get(systemID), result.data);
  return { success: true as const };
}

export function dropRelocationPower(itemID: number, expectedRevision: number) {
  const item = itemStore.findItemById(itemID);
  const relocation = getAssemblyRelocationState(item);
  if (!relocation.retainedPowerNodeID || relocation.revision !== expectedRevision) return fail("ASSEMBLY_RELOCATION_STALE");
  const result = itemStore.updateInventoryItem(itemID, current => {
    if (current.customInfo !== item.customInfo) return null;
    const info = JSON.parse(current.customInfo);
    const next = { ...relocation, revision: relocation.revision + 1,
      workPausedAtMs: relocation.workPausedAtMs ?? Date.now() };
    delete next.retainedPowerNodeID;
    info[ASSEMBLY_RELOCATION_KEY] = next;
    delete info.evejsSuiAssemblyStatusIntent;
    info[deployment.CONSTRUCTION_INFO_KEY].assemblyStatus = deployment.ASSEMBLY_STATUS_OFFLINE;
    return { ...current, customInfo: JSON.stringify(info) };
  }, { durable: true });
  if (!result.success) return fail("ASSEMBLY_RELOCATION_PERSIST_FAILED");
  notifyRelocation(require("../../space/runtime").scenes.get(item.locationID), result.data);
  return { success: true as const };
}

export function getAssemblyRelocation(session, itemID) {
  const assembly = resolveOwnedAssembly(session, itemID);
  if (!assembly.success) return assembly;
  return { success: true as const, data: describe(assembly.item, false, session) };
}

export function getAssemblyRelocationAvailability(session, itemID) {
  const assembly = resolveOwnedAssembly(session, itemID);
  if (!assembly.success || !session?._space?.shipID ||
      Number(session._space.systemID ?? session.solarsystemid2 ?? session.solarsystemid) !== assembly.construction.solarSystemID) {
    return null;
  }
  const { phase, revision } = getAssemblyRelocationState(assembly.item);
  // An in-flight relocation can still recover after an operator disables new moves.
  return phase !== "anchored" || isRelocationEnabled(assembly.definition) ? { phase, revision } : null;
}

export function previewAssemblyMove(session, itemID, rawPosition, rawRotation?) {
  const assembly = resolveOwnedAssembly(session, itemID);
  if (!assembly.success) return assembly;
  if (getAssemblyRelocationState(assembly.item).phase !== "unanchored") {
    return fail("ASSEMBLY_RELOCATION_NOT_UNANCHORED");
  }
  const pose = readPose(rawPosition, rawRotation, assembly.item);
  if (!pose) return fail("ASSEMBLY_RELOCATION_INVALID_POSE");
  const validation = resolveGeometry(session, assembly, pose.position);
  if (!validation.success) return validation;
  return { success: true as const, data: { ...describe(assembly.item, false, session), ...pose } };
}

export function unanchorAssembly(session, itemID, expectedRevision) {
  return applyRelocation(session, itemID, expectedRevision, "unanchor");
}

export function moveAssembly(session, itemID, expectedRevision, position, rotation?) {
  return applyRelocation(session, itemID, expectedRevision, "move", position, rotation);
}

export function anchorAssembly(session, itemID, expectedRevision) {
  return applyRelocation(session, itemID, expectedRevision, "anchor");
}

function resolveRelocationControl(session, itemID, rawRevision, phase: "anchored" | "unanchored") {
  const assembly = resolveOwnedAssembly(session, itemID);
  if (!assembly.success) return assembly;
  const relocation = getAssemblyRelocationState(assembly.item);
  const expectedRevision = typeof rawRevision === "bigint" ? Number(rawRevision) : rawRevision;
  if (expectedRevision !== relocation.revision) return fail("ASSEMBLY_RELOCATION_STALE");
  if (relocation.pendingChain) return fail("ASSEMBLY_RELOCATION_CHAIN_PENDING");
  if (relocation.phase !== phase) {
    return fail(phase === "anchored" ? "ASSEMBLY_RELOCATION_NOT_ANCHORED" : "ASSEMBLY_RELOCATION_NOT_UNANCHORED");
  }
  const geometry = resolveGeometry(session, assembly);
  if (!geometry.success) return geometry;
  return { success: true as const, assembly, geometry, relocation };
}

export function driveAssembly(session, itemID, expectedRevision, rawHeading, throttle) {
  const control = resolveRelocationControl(session, itemID, expectedRevision, "unanchored");
  if (!control.success) return control;
  const direction = deployment.sequenceItems(rawHeading) || [rawHeading?.x, rawHeading?.y, rawHeading?.z];
  if (direction.length !== 3 || !direction.every(Number.isFinite) ||
      !Number.isFinite(throttle) || throttle <= 0 || throttle > 1) return fail("ASSEMBLY_PROPULSION_INVALID_INPUT");
  const magnitude = Math.hypot(...direction);
  if (!Number.isFinite(magnitude) || magnitude <= 0) return fail("ASSEMBLY_PROPULSION_INVALID_INPUT");
  const { item, characterID } = control.assembly;
  const profile = propulsion.readSmartAssemblyPropulsion(item);
  if (!profile?.maxVelocity) return fail("ASSEMBLY_PROPULSION_FIT_REQUIRED");
  if (!propulsion.hasSmartAssemblyPropulsionFuel(item, profile)) return fail("ASSEMBLY_PROPULSION_FUEL_REQUIRED");
  if (!control.geometry.scene.setSmartAssemblyPropulsion?.(item.itemID, {
    ownerID: characterID, revision: control.relocation.revision, session, throttle, maxVelocity: profile.maxVelocity,
    heading: { x: direction[0] / magnitude, y: direction[1] / magnitude, z: direction[2] / magnitude },
  })) return fail("ASSEMBLY_RELOCATION_STALE");
  return { success: true as const, data: describe(item, false, session) };
}

export function stopAssembly(session, itemID, expectedRevision) {
  const control = resolveRelocationControl(session, itemID, expectedRevision, "unanchored");
  if (!control.success) return control;
  const { item, characterID } = control.assembly;
  if (!control.geometry.scene.setSmartAssemblyPropulsion?.(item.itemID, {
    ownerID: characterID, revision: control.relocation.revision, throttle: 0,
  })) return fail("ASSEMBLY_RELOCATION_STALE");
  return { success: true as const, data: describe(item, false, session) };
}

export function loadAssemblyFuel(session, itemID, expectedRevision, sourceID, quantity) {
  const control = resolveRelocationControl(session, itemID, expectedRevision, "anchored");
  if (!control.success) return control;
  const { item, construction } = control.assembly;
  if (construction.assemblyStatus !== deployment.ASSEMBLY_STATUS_OFFLINE) return fail("ASSEMBLY_MUST_BE_OFFLINE");
  const ship = activeCargoShip(session, item);
  if (!ship || ship.itemID !== control.geometry.ship.itemID) return fail("ASSEMBLY_RELOCATION_NOT_IN_SPACE");
  const result = propulsion.loadSmartAssemblyFuel(session, item, ship.itemID, Number(sourceID), Number(quantity));
  return result.success ? { success: true as const, data: describe(result.data.item, false, session) } : result;
}

export function relocateNpcAssembly(input: {
  entityID: number; assemblyID: number; expectedRevision: number;
  action: "unanchor" | "move" | "anchor"; position?: unknown; rotation?: unknown;
}) {
  if (input.action !== "unanchor" && input.action !== "move" && input.action !== "anchor") {
    return fail("ASSEMBLY_RELOCATION_INVALID_ACTION");
  }
  try {
    const entity = require("../../space/npc/nativeNpcStore").getNativeEntity(input.entityID);
    const actor = require("../../space/npc/npcAssemblyActorContext").createNpcAssemblyActorContext(entity);
    return applyRelocation(null, input.assemblyID, input.expectedRevision, input.action,
      input.position, input.rotation, actor);
  } catch (error) {
    return fail(error.code || "NPC_ASSEMBLY_ACTOR_INVALID");
  }
}
