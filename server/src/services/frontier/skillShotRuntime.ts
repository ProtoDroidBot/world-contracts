"use strict";

/**
 * Server authority for Frontier manually aimed weapons.
 *
 * The client only sends a fitted module ID and a world-space aim direction.
 * It never sends a target ID, and a skill shot must therefore remain usable
 * without a target lock.  This runtime resolves the first physical ballpark
 * intersection and only then delegates damage, persistence, aggression, and
 * combat reveal to the shared space-runtime weapon path.
 */

const path = require("path");

const log = require(path.join(__dirname, "../../utils/logger"));
const { buildDict } = require(path.join(__dirname, "../_shared/serviceHelpers"));
const {
  canEntitiesCollide,
  findSweptEntityCollision,
  getEntityCollisionRadius,
  getSceneCollisionCandidates,
} = require(path.join(__dirname, "../../space/destiny/simulation/collisions"));
const creationControlAuthority = require(path.join(
  __dirname,
  "./creationControlAuthority",
));
const physicsGunPickup = require(path.join(__dirname, "../../space/physicsGunPickup"));
const physicsGunMovement = require(path.join(__dirname, "../../space/dungeonPropMovement"));
const { canEntitiesInteractLocally } = require("../../space/destiny/identity/interactionScope");
const { hasDamageableHealth } = require("../../space/combat/damage");
const { isVortonArcTargetKind, resolveVortonArcShot, resolveVortonShot, selectVortonArcTargets } =
  require("../../space/combat/vortonProjectors");
const {
  advancePrecursorTurretSpool,
  applyPrecursorTurretSpoolToSnapshot,
  initializePrecursorTurretEffectState,
} = require("../../space/combat/precursorTurrets");
const { getLegacyTurretSkillShotProfile } = require("./legacyTurretSkillShot3712181");
const remoteRepair = require("./data/remoteRepair3712181.json");
const PHYSICS_GUN_TYPE_ID = 99999;

const SKILL_SHOT_EFFECT_GUID = "effects.SkillShotWeapon";
const SKILL_SHOT_BEAM_RADIUS_METERS = 50;
const SKILL_SHOT_AIM_GRACE_MS = 5_000;
const REMOTE_REPAIR_FX_LIFETIME_MS = 60 * 60 * 1_000;
const MAX_TURRET_STATES = 32;
// Added by the verified Python 3.12 client adapter only for shots originating
// from AutoCannonMode's toggle loop. Legacy/unpatched two-field turret states
// remain ordinary manual fire for backwards compatibility.
const AUTO_FIRE_CONTRACT_MARKER = "evejs.auto_fire.v1";
const AUTO_FIRE_TERMINATED_KEY = "AutoFireTerminated";
const ATTRIBUTE_DURATION = 73;
const ATTRIBUTE_REACTIVATION_DELAY = 669;
const ATTRIBUTE_HELD_BEAM_RAMP_MAX_MULTIPLIER = 6272;
const ATTRIBUTE_HELD_BEAM_RAMP_DURATION = 6273;

const SKILL_SHOT_PROFILES = new Map<number, Record<string, any>>([
  [94076, {
    mode: "single_shot",
    fireDelayMs: 500,
    spoolUpMs: 0,
    activationEffectID: 12886,
  }],
  [95753, {
    mode: "single_shot",
    fireDelayMs: 0,
    spoolUpMs: 0,
    activationEffectID: 12961,
  }],
  [95317, {
    mode: "held_beam",
    fireDelayMs: 0,
    spoolUpMs: 250,
    activationEffectID: 12887,
  }],
  [99999, {
    mode: "held_beam",
    fireDelayMs: 0,
    spoolUpMs: 250,
    activationEffectID: 12887,
  }],
  [95503, {
    mode: "held_beam",
    fireDelayMs: 0,
    spoolUpMs: 500,
    activationEffectID: 12887,
  }],
  [95778, {
    mode: "held_beam",
    fireDelayMs: 0,
    spoolUpMs: 250,
    activationEffectID: 12887,
  }],
  [remoteRepair.typeID, remoteRepair.profile],
]);

function toFiniteNumber(value, fallback = 0) {
  const numeric = Number(value);
  return Number.isFinite(numeric) ? numeric : fallback;
}

function toPositiveInt(value, fallback = 0) {
  const numeric = Math.trunc(toFiniteNumber(value, fallback));
  return numeric > 0 ? numeric : fallback;
}

function cloneVector(value, fallback: Record<string, any> = { x: 0, y: 0, z: 0 }) {
  const source = Array.isArray(value)
    ? { x: value[0], y: value[1], z: value[2] }
    : value && typeof value === "object"
      ? value
      : fallback;
  return {
    x: toFiniteNumber(source && source.x, fallback.x),
    y: toFiniteNumber(source && source.y, fallback.y),
    z: toFiniteNumber(source && source.z, fallback.z),
  };
}

function addVector(left, right) {
  return {
    x: left.x + right.x,
    y: left.y + right.y,
    z: left.z + right.z,
  };
}

function subtractVector(left, right) {
  return {
    x: left.x - right.x,
    y: left.y - right.y,
    z: left.z - right.z,
  };
}

function scaleVector(vector, scalar) {
  return {
    x: vector.x * scalar,
    y: vector.y * scalar,
    z: vector.z * scalar,
  };
}

function normalizeDirection(value) {
  const vector = cloneVector(value);
  const length = Math.hypot(vector.x, vector.y, vector.z);
  if (!Number.isFinite(length) || length <= 1e-9) {
    return null;
  }
  return scaleVector(vector, 1 / length);
}

function directionsApproximatelyEqual(left, right, epsilon = 1e-6) {
  return (
    Math.abs(left.x - right.x) <= epsilon &&
    Math.abs(left.y - right.y) <= epsilon &&
    Math.abs(left.z - right.z) <= epsilon
  );
}

function normalizeTurretStates(value) {
  if (!Array.isArray(value) || value.length <= 0 || value.length > MAX_TURRET_STATES) {
    return [];
  }

  const states: any[] = [];
  const seenModuleIDs = new Set<number>();
  for (const rawState of value) {
    const moduleID = toPositiveInt(
      Array.isArray(rawState)
        ? rawState[0]
        : rawState && (rawState.module_id ?? rawState.moduleID),
      0,
    );
    const direction = normalizeDirection(
      Array.isArray(rawState)
        ? rawState[1]
        : rawState && (
            rawState.aim_direction ??
            rawState.aimDirection ??
            rawState.direction
          ),
    );
    if (moduleID <= 0 || !direction || seenModuleIDs.has(moduleID)) {
      continue;
    }
    seenModuleIDs.add(moduleID);
    states.push({
      moduleID,
      direction,
      automatic: Boolean(
        Array.isArray(rawState) && rawState[2] === AUTO_FIRE_CONTRACT_MARKER,
      ),
    });
  }
  return states;
}

function hasAutoFireContractMarker(value) {
  return Boolean(
    Array.isArray(value) &&
    value.some((rawState) => (
      Array.isArray(rawState) && rawState[2] === AUTO_FIRE_CONTRACT_MARKER
    )),
  );
}

function getProfile(typeID) {
  const id = toPositiveInt(typeID, 0);
  if (id === remoteRepair.typeID) {
    const config = require("../../config");
    if (config.clientCompatibilityProfile !== "frontier" || Number(config.clientBuild) !== remoteRepair.build) return null;
  }
  const profile = SKILL_SHOT_PROFILES.get(id);
  return profile ? { ...profile } : getLegacyTurretSkillShotProfile(id);
}

function resolveLegacyTurretAuthority(session, scene, entity, moduleItem) {
  const config = require("../../config");
  const characterID = toPositiveInt(session.characterID || session.charID || session.charid);
  if (!characterID || ![3712181, 3767371].includes(Number(session.clientBuild ?? config.clientBuild)) ||
    (session.compatibilityProfile ?? config.clientCompatibilityProfile) !== "frontier" ||
    session._characterControlDisconnected || session.socket?.destroyed ||
    session.stationid || session.stationid2 || entity.kind !== "ship" || entity.session !== session ||
    entity.conditionState?.damage >= 1 || entity.pendingDock || entity.mode === "WARP" || entity.pendingWarp ||
    entity.cloaked || entity.isCloaked > 0 || entity.cloakMode > 0 || entity.stargateJumpCloak) {
    return failure("LEGACY_TURRET_UNAVAILABLE");
  }
  const itemStore = require("../inventory/itemStore");
  const shipItem = itemStore.findShipItemById(entity.itemID, { readOnly: true });
  const turret = itemStore.findItemById(moduleItem.itemID);
  if (!shipItem || shipItem.ownerID !== characterID || !turret ||
    turret.ownerID !== characterID || turret.locationID !== shipItem.itemID ||
    turret.singleton !== 1 || turret.typeID !== moduleItem.typeID || turret.flagID !== moduleItem.flagID) {
    return failure("LEGACY_TURRET_UNAVAILABLE");
  }
  if (entity.activeModuleEffects?.has?.(turret.itemID)) {
    return failure("EFFECT_ALREADY_ACTIVE");
  }

  const { isLegacyShipCreationFitting } = require("./reflexCreationCandidate");
  const mounted = isLegacyShipCreationFitting(shipItem);
  if (mounted) {
    const creation = require("./creationRuntime");
    if (!creation.resolveMountedLegacyCreationTurret(shipItem, characterID, creation.readCreationState(shipItem), turret.itemID)) {
      return failure("LEGACY_TURRET_UNAVAILABLE");
    }
    const { getCreationLegacyTurretReadyAtMs } = require("./creationChargeRuntime");
    const remainingMs = getCreationLegacyTurretReadyAtMs(turret) - (scene.getCurrentSimTimeMs?.() ?? Date.now());
    if (remainingMs > 0) return failure("MODULE_REACTIVATING", { data: { remainingMs } });
  } else {
    const { getFittedModuleItems, getSlotFlagsForFamily } = require("../fitting/liveFittingState");
    const fitted = getFittedModuleItems(characterID, shipItem.itemID);
    if (!fitted.some(row => row.itemID === turret.itemID) ||
      !getSlotFlagsForFamily("high", shipItem.typeID, fitted, shipItem.itemID).includes(turret.flagID)) {
      return failure("LEGACY_TURRET_UNAVAILABLE");
    }
    if (require("../dogma/dogmaService").hasPendingLegacyTurretReload?.(turret.itemID)) {
      return failure("MODULE_REACTIVATING");
    }
  }
  return success({ shipItem, mounted });
}

function resolveLegacyTurretSnapshot(context) {
  const { profile, interop, scene, entity, shipItem, moduleItem, chargeItem } = context;
  if (!profile.mining) {
    const snapshot = interop.buildWeaponSnapshotForEntity?.(entity, moduleItem, chargeItem, { shipItem });
    return snapshot?.activationEffectID === profile.activationEffectID
      ? { ...snapshot, effectGUID: SKILL_SHOT_EFFECT_GUID, legacySkillShot: true }
      : null;
  }
  const { buildEntityMiningSnapshot } = require("../mining/miningRuntime");
  const { getEffectTypeRecord, getTypeAttributeValue } = require("../fitting/liveFittingState");
  const snapshot = buildEntityMiningSnapshot(entity, moduleItem, getEffectTypeRecord(profile.activationEffectID), {
    chargeItem, nowMs: scene.getCurrentSimTimeMs?.(),
  });
  if (!snapshot || !(snapshot.maxRangeMeters > 0)) return null;
  return {
    ...snapshot,
    effectGUID: SKILL_SHOT_EFFECT_GUID,
    legacySkillShot: true,
    optimalRange: snapshot.maxRangeMeters,
    chargeMode: !chargeItem ? "none" :
      getTypeAttributeValue(chargeItem.typeID, "crystalsGetDamaged") > 0 ? "crystal" : "stack",
  };
}

function resolveRemoteRepairSnapshot(interop, characterID, shipItem, moduleItem, chargeItem) {
  // Repair has its own assistance effect and does not belong to an offensive
  // turret family. Reuse the fitted-module Dogma resolver for charge modifiers.
  const attributes = interop.resolveGenericModuleAttributeOverrides(characterID, shipItem, moduleItem, chargeItem);
  if (!attributes || !(attributes[83] > 0) || !(attributes[54] > 0) ||
      !(attributes[73] > 0) || !Number.isFinite(attributes[6]) || attributes[6] < 0) return null;
  return {
    effectGUID: SKILL_SHOT_EFFECT_GUID,
    optimalRange: attributes[54],
    durationMs: attributes[73],
    capNeed: attributes[6],
    repairAmount: attributes[83],
    moduleAttributes: attributes,
    chargeMode: "ammo",
    chargeQuantity: Number(chargeItem.stacksize ?? chargeItem.quantity),
  };
}

function getModuleAttribute(snapshot, attributeID, fallback = 0) {
  const attributes = snapshot && snapshot.moduleAttributes;
  return toFiniteNumber(
    attributes && (attributes[attributeID] ?? attributes[String(attributeID)]),
    fallback,
  );
}

function resolveCycleDurationMs(snapshot) {
  if (snapshot?.legacySkillShot) return Math.max(1, toFiniteNumber(snapshot.durationMs, 1000));
  return Math.max(
    1,
    getModuleAttribute(
      snapshot,
      ATTRIBUTE_DURATION,
      toFiniteNumber(snapshot && snapshot.durationMs, 1_000),
    ),
  );
}

function resolveReactivationDelayMs(snapshot) {
  return Math.max(
    resolveCycleDurationMs(snapshot),
    getModuleAttribute(snapshot, ATTRIBUTE_REACTIVATION_DELAY, 0),
  );
}

function resolveHeldBeamRampDurationMs(snapshot) {
  return Math.max(
    0,
    getModuleAttribute(snapshot, ATTRIBUTE_HELD_BEAM_RAMP_DURATION, 0),
  );
}

function resolveHeldBeamDamageMultiplier(snapshot, rampStartedAtMs, nowMs) {
  const maximumMultiplier = Math.max(
    1,
    getModuleAttribute(snapshot, ATTRIBUTE_HELD_BEAM_RAMP_MAX_MULTIPLIER, 1),
  );
  const durationMs = resolveHeldBeamRampDurationMs(snapshot);
  if (maximumMultiplier <= 1 || durationMs <= 0) {
    return 1;
  }
  const fraction = Math.min(
    1,
    Math.max(0, (toFiniteNumber(nowMs, 0) - toFiniteNumber(rampStartedAtMs, 0)) / durationMs),
  );
  return 1 + ((maximumMultiplier - 1) * fraction);
}

function resolveActiveShipID(session) {
  return toPositiveInt(
    session && (
      session._space && session._space.shipID ||
      session.activeShipID ||
      session.shipID ||
      session.shipid
    ),
    0,
  );
}

function notifySkillShot(session, name, payload: any[] = []) {
  if (!session || session._characterControlDisconnected || session.socket?.destroyed ||
      typeof session.sendNotification !== "function") {
    return false;
  }
  try {
    session.sendNotification(name, "clientID", payload);
    return true;
  } catch (error) {
    log.warn(`[SkillShot] ${name} notification failed: ${error.message}`);
    return false;
  }
}

function mapFailureKey(errorMsg, options: Record<string, any> = {}) {
  switch (String(errorMsg || "")) {
    case "NO_AMMO":
    case "NO_CHARGE":
    case "CHARGE_NOT_FOUND":
    case "CRYSTAL_NOT_FOUND":
      return "NoCharges";
    case "NOT_ENOUGH_CAPACITOR":
      return "NotEnoughEnergy";
    case "MODULE_REACTIVATING":
      return "ModuleReactivationDelayed2";
    case "EFFECT_ALREADY_ACTIVE":
      return "EffectAlreadyActive2";
    case "AUTO_FIRE_CONTROLLER_OFFLINE":
      return "AutoFireControllerOffline";
    default:
      // Automatic fire treats every failure except the two transient module
      // states above as terminal. The client adapter consumes this dedicated
      // key and stops the toggle without opening one generic popup per poll.
      return options.automatic === true
        ? AUTO_FIRE_TERMINATED_KEY
        : "EffectAlreadyActive2";
  }
}

function failure(errorMsg, extra: Record<string, any> = {}): any {
  return {
    success: false,
    errorMsg,
    errorKey: mapFailureKey(errorMsg),
    ...extra,
  };
}

function success(data: Record<string, any> = {}): any {
  return { success: true, data };
}

function resolveUtilityConsequenceFailure(hitResult) {
  const utilityResult = hitResult && hitResult.utilityResult;
  if (
    !utilityResult ||
    utilityResult.matched !== true ||
    utilityResult.success === true
  ) {
    return null;
  }
  const stopReason = String(utilityResult.stopReason || "target");
  const errorKey = stopReason === "cargo"
    ? "NotEnoughCargoSpace"
    : stopReason === "charge"
      ? "CrystalRequired"
      : "InvalidTargetType";
  return failure(`UTILITY_${stopReason.toUpperCase()}`, {
    errorKey,
    utilityResult,
  });
}

function defaultSchedule(callback, delayMs) {
  const timer = setTimeout(callback, Math.max(0, delayMs));
  if (timer && typeof timer.unref === "function") {
    timer.unref();
  }
  return timer;
}

class SkillShotRuntime {
  declare _clearTimer: any;
  declare _collision: any;
  declare _cooldowns: Map<string, number>;
  declare _getSpaceRuntime: any;
  declare _heldSessions: WeakMap<any, Map<number, any>>;
  declare _now: any;
  declare _resolveCreationControlAuthority: any;
  declare _schedule: any;
  declare _singleSessions: WeakMap<any, any>;
  declare _physicsGun: any;

  constructor(dependencies: Record<string, any> = {}) {
    this._getSpaceRuntime = dependencies.getSpaceRuntime || (() =>
      require(path.join(__dirname, "../../space/runtime")));
    this._collision = dependencies.collision || {
      canEntitiesCollide,
      findSweptEntityCollision,
      getEntityCollisionRadius,
      getSceneCollisionCandidates,
    };
    this._now = dependencies.now || (() => Date.now());
    this._schedule = dependencies.schedule || defaultSchedule;
    this._clearTimer = dependencies.clearTimer || clearTimeout;
    this._resolveCreationControlAuthority =
      dependencies.resolveCreationControlAuthority ||
      creationControlAuthority.resolveCreationControlAuthority;
    this._physicsGun = dependencies.physicsGun || {
      pickup: physicsGunPickup.pickupPhysicsGunTarget,
      update: physicsGunMovement.updateDetachedPropTether,
      release: physicsGunMovement.releaseDetachedPropTether,
    };
    this._cooldowns = new Map();
    this._singleSessions = new WeakMap();
    this._heldSessions = new WeakMap();
  }

  _getSceneAndEntity(session) {
    const spaceRuntime = this._getSpaceRuntime();
    const shipID = resolveActiveShipID(session);
    if (!spaceRuntime || shipID <= 0 || !session || !session._space) {
      return failure("SHIP_NOT_IN_SPACE");
    }
    const scene = typeof spaceRuntime.getSceneForSession === "function"
      ? spaceRuntime.getSceneForSession(session)
      : null;
    const entity = typeof spaceRuntime.getEntity === "function"
      ? spaceRuntime.getEntity(session, shipID)
      : scene && typeof scene.getEntityByID === "function"
        ? scene.getEntityByID(shipID)
        : null;
    if (!scene || !entity || !entity.position) {
      return failure("SHIP_NOT_IN_SPACE");
    }
    return success({ spaceRuntime, interop: spaceRuntime.skillShotInterop || {}, scene, entity });
  }

  _enforceAutoFireAuthority(session, context, states: any[] = []) {
    if (!states.some((state) => state && state.automatic === true)) {
      return success();
    }
    const authorityState = this._resolveCreationControlAuthority(session, {
      shipItem: context && context.shipItem,
    });
    if (!authorityState || authorityState.authorityResolved !== true) {
      return failure("AUTO_FIRE_AUTHORITY_UNAVAILABLE");
    }
    if (
      authorityState.isCreation === true &&
      !creationControlAuthority.hasOnlineCreationControlModule(
        authorityState,
        creationControlAuthority.TYPE_CREATION_REPEATER,
      )
    ) {
      return failure("AUTO_FIRE_CONTROLLER_OFFLINE");
    }
    return success({
      isCreation: authorityState.isCreation === true,
      requiresCreationRepeater: authorityState.isCreation === true,
    });
  }

  _resolveModuleContext(session, state, expectedMode, options: Record<string, any> = {}) {
    const sceneResult = this._getSceneAndEntity(session);
    if (!sceneResult.success) {
      return sceneResult;
    }
    const { spaceRuntime, interop, scene, entity } = sceneResult.data;
    const moduleItem = typeof interop.getEntityRuntimeModuleItem === "function"
      ? interop.getEntityRuntimeModuleItem(entity, state.moduleID, 0)
      : null;
    const profile = getProfile(moduleItem && moduleItem.typeID);
    if (!moduleItem || !profile || profile.mode !== expectedMode) {
      return failure("UNSUPPORTED_SKILL_SHOT");
    }
    if (profile.legacy && state.legacyScene &&
        (state.legacyScene !== scene || state.legacyShipID !== entity.itemID)) {
      return failure("LEGACY_TURRET_UNAVAILABLE");
    }
    const repair = moduleItem.typeID === remoteRepair.typeID;
    const characterID = toPositiveInt(session.characterID || session.charID || session.charid);
    if (repair && (!characterID || session._characterControlDisconnected || session.socket?.destroyed ||
      session.stationid || session.stationid2 || entity.kind !== "ship" || entity.session !== session ||
      entity.conditionState?.damage >= 1 || entity.pendingDock || entity.mode === "WARP" || entity.pendingWarp ||
      entity.cloaked || entity.isCloaked > 0 || entity.cloakMode > 0 || entity.stargateJumpCloak ||
      moduleItem.flagID !== require("./creationRuntime").CREATION_FITTING_FLAG_ID ||
      moduleItem.ownerID !== characterID || moduleItem.locationID !== entity.itemID ||
      (state.repairScene && (state.repairScene !== scene || state.repairShipID !== entity.itemID)))) {
      return failure("REPAIR_MODULE_UNAVAILABLE");
    }
    const legacy = profile.legacy ? resolveLegacyTurretAuthority(session, scene, entity, moduleItem) : null;
    if (legacy && !legacy.success) return legacy;
    if (
      typeof interop.isEffectivelyOnlineModule === "function" &&
      interop.isEffectivelyOnlineModule(moduleItem) !== true
    ) {
      return failure("MODULE_OFFLINE");
    }
    const requiresCharge = !profile.legacy || profile.requiresCharge;
    const chargeItem = requiresCharge && typeof interop.getEntityRuntimeLoadedCharge === "function"
      ? interop.getEntityRuntimeLoadedCharge(entity, moduleItem, moduleItem.flagID)
      : null;
    if (requiresCharge && (!chargeItem || toPositiveInt(chargeItem.typeID, 0) <= 0)) {
      return failure("NO_CHARGE");
    }
    if (repair && (chargeItem.typeID !== remoteRepair.charge.typeID || chargeItem.ownerID !== characterID ||
      chargeItem.locationID !== moduleItem.itemID || chargeItem.flagID !== require("./creationChargeRuntime").CREATION_MODULE_CHARGE_FLAG_ID)) {
      return failure("NO_CHARGE");
    }
    if (legacy && chargeItem) {
      const { evaluateModuleChargeCompatibility } = require("../fitting/liveFittingState");
      const chargeFlag = legacy.data.mounted
        ? require("./creationChargeRuntime").CREATION_MODULE_CHARGE_FLAG_ID : moduleItem.flagID;
      const chargeLocation = legacy.data.mounted ? moduleItem.itemID : entity.itemID;
      const compatibility = evaluateModuleChargeCompatibility(moduleItem.typeID, chargeItem.typeID);
      const quantity = Number(chargeItem.stacksize ?? chargeItem.quantity);
      if (chargeItem.ownerID !== characterID || chargeItem.locationID !== chargeLocation ||
        chargeItem.flagID !== chargeFlag || chargeItem.categoryID !== 8 ||
        !compatibility.accepted || compatibility.capacityConstraint !== "fits" ||
        !Number.isSafeInteger(quantity) || quantity <= 0 || quantity > compatibility.maximumQuantity) {
        return failure("NO_CHARGE");
      }
    }
    const shipItem = legacy ? legacy.data.shipItem : typeof interop.getEntityRuntimeShipItem === "function"
      ? interop.getEntityRuntimeShipItem(entity)
      : null;
    const weaponSnapshot = repair
      ? resolveRemoteRepairSnapshot(interop, characterID, shipItem, moduleItem, chargeItem)
      : legacy ? resolveLegacyTurretSnapshot({ profile, interop, scene, entity, shipItem, moduleItem, chargeItem })
      : interop.buildWeaponSnapshotForEntity?.(entity, moduleItem, chargeItem, { shipItem });
    if (!weaponSnapshot) {
      return failure("UNSUPPORTED_SKILL_SHOT");
    }

    const nowMs = legacy ? (scene.getCurrentSimTimeMs?.() ?? this._now()) : this._now();
    const cooldownKey = `${toPositiveInt(entity.itemID, 0)}:${state.moduleID}`;
    const cooldownUntilMs = toFiniteNumber(this._cooldowns.get(cooldownKey), 0);
    if (options.checkCooldown !== false && cooldownUntilMs > nowMs) {
      return failure("MODULE_REACTIVATING", {
        data: { remainingMs: cooldownUntilMs - nowMs },
      });
    }
    if (cooldownUntilMs > 0 && cooldownUntilMs <= nowMs) {
      this._cooldowns.delete(cooldownKey);
    }
    const capacitorAmount = typeof interop.getEntityCapacitorAmount === "function"
      ? interop.getEntityCapacitorAmount(entity)
      : Number.POSITIVE_INFINITY;
    if (toFiniteNumber(weaponSnapshot.capNeed, 0) > capacitorAmount + 1e-6) {
      return failure("NOT_ENOUGH_CAPACITOR");
    }
    if (
      requiresCharge && weaponSnapshot.chargeMode !== "crystal" &&
      toPositiveInt(weaponSnapshot.chargeQuantity, 0) <= 0
    ) {
      return failure("NO_AMMO");
    }
    return success({
      spaceRuntime,
      interop,
      scene,
      entity,
      moduleItem,
      chargeItem,
      shipItem,
      profile,
      weaponSnapshot,
      cooldownKey,
    });
  }

  _traceShot(scene, sourceEntity, direction, maxRange, localScopeOnly = false) {
    const normalizedDirection = normalizeDirection(direction);
    const sourcePosition = cloneVector(sourceEntity && sourceEntity.position);
    const range = Math.max(0, toFiniteNumber(maxRange, 0));
    if (!normalizedDirection || range <= 0) {
      return {
        entity: null,
        endpoint: sourcePosition,
        direction: normalizedDirection,
        distance: 0,
      };
    }

    const sourceRadius = Math.max(
      0,
      toFiniteNumber(this._collision.getEntityCollisionRadius(sourceEntity), 0),
    );
    const start = addVector(
      sourcePosition,
      scaleVector(normalizedDirection, sourceRadius + 0.01),
    );
    const end = addVector(start, scaleVector(normalizedDirection, range));
    let earliest = null;
    for (const candidate of this._collision.getSceneCollisionCandidates(scene)) {
      if (!this._collision.canEntitiesCollide(sourceEntity, candidate) ||
          (localScopeOnly && !canEntitiesInteractLocally(sourceEntity, candidate))) {
        continue;
      }
      const candidatePosition = cloneVector(candidate && candidate.position);
      const collision = this._collision.findSweptEntityCollision(
        sourceEntity,
        candidate,
        start,
        end,
        candidatePosition,
        candidatePosition,
        { movingRadius: SKILL_SHOT_BEAM_RADIUS_METERS },
      );
      if (
        collision &&
        (
          !earliest ||
          collision.fraction < earliest.collision.fraction - 1e-12
        )
      ) {
        earliest = { candidate, collision };
      }
    }

    if (!earliest) {
      return { entity: null, endpoint: end, direction: normalizedDirection, distance: range };
    }
    const fraction = Math.min(1, Math.max(0, toFiniteNumber(earliest.collision.fraction, 0)));
    const endpoint = addVector(start, scaleVector(subtractVector(end, start), fraction));
    const contactNormal = earliest.collision.startedOverlapping
      ? null : normalizeDirection(earliest.collision.normal);
    const contactPoint = contactNormal
      ? subtractVector(endpoint, scaleVector(contactNormal, SKILL_SHOT_BEAM_RADIUS_METERS))
      : endpoint;
    return {
      entity: earliest.candidate,
      endpoint,
      contactPoint,
      direction: normalizedDirection,
      distance: range * fraction,
      collision: earliest.collision,
    };
  }

  _buildFxOptions(context, trace, active, heldBeam = false) {
    const { entity, moduleItem, chargeItem, weaponSnapshot } = context;
    const repair = moduleItem.typeID === remoteRepair.typeID;
    const targetID = toPositiveInt(trace && trace.entity && trace.entity.itemID, 0) || null;
    const endpoint = cloneVector(trace && trace.endpoint, entity.position);
    const offset = subtractVector(endpoint, cloneVector(entity.position));
    const duration = resolveCycleDurationMs(weaponSnapshot);
    return {
      moduleID: toPositiveInt(moduleItem.itemID, 0),
      moduleTypeID: toPositiveInt(moduleItem.typeID, 0),
      // FxSequencer includes the wire target in its activation key. Repair
      // keeps one activation and changes its endpoint through graphicInfo.
      targetID: repair ? null : targetID,
      chargeTypeID: toPositiveInt(chargeItem && chargeItem.typeID, 0) || null,
      isOffensive: !repair && context.profile?.mining !== true,
      start: active === true,
      active: active === true,
      duration,
      // The client expires a held effect with repeat=0 after one cycle.
      // Keep the activation alive until EndHeldBeam or server-side cleanup.
      repeat: repair ? Math.ceil(REMOTE_REPAIR_FX_LIFETIME_MS / duration) : heldBeam ? 0 : 1,
      graphicInfo: {
        targetOffset: [offset.x, offset.y, offset.z],
        targetBallID: targetID,
        resolvedTargetBallID: targetID,
        endpointMode: targetID ? "hit" : "miss",
        ...(repair ? {
          aimDirection: [trace.direction.x, trace.direction.y, trace.direction.z],
        } : {}),
        ...(heldBeam ? { beamStateID: toPositiveInt(moduleItem.itemID, 0) } : {}),
      },
    };
  }

  _broadcastEffect(context, trace, active, heldBeam = false) {
    const { scene, entity, weaponSnapshot } = context;
    if (!scene || typeof scene.broadcastSpecialFx !== "function") {
      return null;
    }
    try {
      return scene.broadcastSpecialFx(
        entity.itemID,
        String(weaponSnapshot.effectGUID || SKILL_SHOT_EFFECT_GUID),
        this._buildFxOptions(context, trace, active, heldBeam),
        entity,
      );
    } catch (error) {
      log.warn(`[SkillShot] FX broadcast for module ${context.moduleItem.itemID} failed: ${error.message}`);
      return null;
    }
  }

  _consumeShotResources(context, nowMs) {
    const { entity, moduleItem, chargeItem, weaponSnapshot, interop } = context;
    if (moduleItem.typeID === remoteRepair.typeID) {
      const result = interop.consumeRemoteRepairResources(entity, moduleItem, chargeItem, weaponSnapshot.capNeed, nowMs);
      return result.success ? result : failure(result.errorMsg);
    }
    if (context.profile.legacy && weaponSnapshot.chargeMode === "stack") {
      const result = interop.consumeLegacyTurretResources(entity, moduleItem, chargeItem, weaponSnapshot.capNeed, nowMs);
      return result.success ? result : failure(result.errorMsg);
    }
    const previousCapacitorAmount = typeof interop.getEntityCapacitorAmount === "function"
      ? interop.getEntityCapacitorAmount(entity)
      : null;
    if (
      typeof interop.consumeEntityCapacitor === "function" &&
      interop.consumeEntityCapacitor(entity, weaponSnapshot.capNeed) !== true
    ) {
      return failure("NOT_ENOUGH_CAPACITOR");
    }
    if (typeof interop.notifyCapacitorChangeToSession === "function") {
      interop.notifyCapacitorChangeToSession(
        entity.session || null,
        entity,
        nowMs,
        previousCapacitorAmount,
      );
    }

    if (weaponSnapshot.chargeMode === "none") return success();
    const chargeResult = weaponSnapshot.chargeMode === "crystal"
      ? typeof interop.applyCrystalVolatilityDamage === "function"
        ? interop.applyCrystalVolatilityDamage(
            context.scene,
            entity,
            moduleItem,
            chargeItem,
            nowMs,
          )
        : { success: true }
      : typeof interop.consumeTurretAmmoCharge === "function"
        ? interop.consumeTurretAmmoCharge(entity, moduleItem, chargeItem, nowMs, 1)
        : { success: true };
    if (!chargeResult || chargeResult.success !== true) {
      return failure(chargeResult && chargeResult.errorMsg || "NO_AMMO");
    }
    return success({ chargeResult });
  }

  _applyWeaponDamage(context, targetEntity, shotDamage, nowMs, skipWeaponOcclusion = true) {
    const { scene, entity, moduleItem, chargeItem, weaponSnapshot, interop } = context;
    if (typeof interop.applyWeaponDamageToTarget !== "function") {
      return { damageResult: null, destroyResult: null };
    }
    const result = interop.applyWeaponDamageToTarget(
      scene, entity, targetEntity, shotDamage, nowMs, { skipWeaponOcclusion },
    ) || {};
    const damageTarget = result.impactTargetEntity || targetEntity;
    const appliedDamage = interop.getAppliedDamageAmount?.(result.damageResult) ?? 0;
    if (appliedDamage > 0) {
      interop.noteKillmailDamage?.(entity, damageTarget, appliedDamage, {
        whenMs: nowMs, weaponSnapshot, moduleItem, chargeItem,
      });
    }
    if (result.destroyResult?.success === true) {
      interop.recordKillmailFromDestruction?.(damageTarget, result.destroyResult, {
        attackerEntity: entity, victimSession: result.victimSession,
        whenMs: nowMs, weaponSnapshot, moduleItem, chargeItem,
      });
    }
    if (!result.occlusion || result.damageResult) {
      interop.notifyWeaponDamageMessages?.(
        entity, damageTarget, moduleItem, shotDamage, appliedDamage,
        interop.getCombatMessageHitQuality?.({ hit: true, quality: 1 }) ?? 4,
      );
    }
    return result;
  }

  _applyVortonHit(context, targetEntity, nowMs) {
    const { scene, entity, weaponSnapshot } = context;
    const primary = resolveVortonShot({ attackerEntity: entity, targetEntity, weaponSnapshot });
    if (!primary.hit || !hasDamageableHealth(targetEntity)) return { damageResult: null, destroyResult: null };
    const result = this._applyWeaponDamage(context, targetEntity, primary.shotDamage, nowMs);
    const candidates = this._collision.getSceneCollisionCandidates(scene).filter(candidate =>
      isVortonArcTargetKind(candidate.kind) && hasDamageableHealth(candidate) &&
      canEntitiesInteractLocally(entity, candidate));
    const chain = selectVortonArcTargets({
      attackerEntity: entity, primaryTargetEntity: targetEntity, candidateEntities: candidates, weaponSnapshot,
    });
    const vortonArcResults = chain.flatMap(link => {
      const shot = resolveVortonArcShot({ targetEntity: link.entity, weaponSnapshot });
      return shot.hit ? [this._applyWeaponDamage(context, link.entity, shot.shotDamage, nowMs, false)] : [];
    });
    return { ...result, vortonArcResults };
  }

  _applyHit(context, trace, nowMs, options: Record<string, any> = {}) {
    const { scene, entity, moduleItem, chargeItem, weaponSnapshot, interop } = context;
    const targetEntity = trace && trace.entity;
    if (moduleItem.typeID === remoteRepair.typeID) {
      const requestedHP = weaponSnapshot.repairAmount * options.damageMultiplier;
      const appliedHP = targetEntity ? interop.applyRemoteHullRepair(scene, entity, targetEntity, requestedHP, nowMs) : 0;
      // The HUD scales share by 100. A partially damaged or repair-impeded
      // receiver can accept less than the amount the source generated.
      const share = appliedHP > 0 ? Math.min(1, appliedHP / requestedHP) : null;
      notifySkillShot(options.session, "OnRemoteRepairBeamTick", [moduleItem.itemID,
        share === null ? null : targetEntity.itemID, share === null ? null : { type: "real", value: share }]);
      return { appliedHP };
    }
    if (moduleItem.typeID === PHYSICS_GUN_TYPE_ID) {
      if (!targetEntity) return { damageResult: null, destroyResult: null };
      const contactPoint = cloneVector(trace.contactPoint || trace.endpoint);
      const contactOffset = subtractVector(contactPoint, cloneVector(targetEntity.position));
      let pickup;
      try {
        pickup = this._physicsGun.pickup(
          scene, options.session, targetEntity, moduleItem.itemID,
          options.heldState.direction, { nowMs, contactPoint },
        );
      } catch (error) {
        log.warn(`[SkillShot] Physics Gun pickup failed: ${error.message}`);
        pickup = { success: false, errorMsg: "PHYSICS_GUN_PICKUP_FAILED" };
      }
      if (pickup?.success) {
        options.heldState.grabbedWorldEntityID = pickup.data.worldEntityID;
        options.heldState.grabbedContactOffset = pickup.data.contactOffset
          ? cloneVector(pickup.data.contactOffset) : contactOffset;
        trace.entity = scene.getEntityByID?.(pickup.data.worldEntityID) ||
          scene.dynamicEntities?.get(pickup.data.worldEntityID) || targetEntity;
        trace.endpoint = addVector(cloneVector(trace.entity.position),
          options.heldState.grabbedContactOffset);
        trace.contactPoint = { ...trace.endpoint };
      }
      return {
        damageResult: null,
        destroyResult: null,
        utilityResult: {
          matched: true,
          success: pickup?.success === true,
          blockCombatDamage: true,
          stopReason: "target",
          errorMsg: pickup?.errorMsg,
        },
      };
    }
    if (!targetEntity) {
      return { damageResult: null, destroyResult: null };
    }
    const damageMultiplier = Math.max(
      0,
      toFiniteNumber(options.damageMultiplier, 1),
    );
    const utilityResult =
      typeof interop.applySkillShotUtilityHit === "function"
        ? interop.applySkillShotUtilityHit({
            scene,
            sourceEntity: entity,
            targetEntity,
            moduleItem,
            chargeItem,
            weaponSnapshot,
            nowMs,
            rampMultiplier: damageMultiplier,
            contactPoint: trace.contactPoint || trace.endpoint,
            rayDirection: options.heldState?.direction,
          })
        : null;
    if (
      utilityResult &&
      (
        utilityResult.matched === true ||
        utilityResult.blockCombatDamage === true
      )
    ) {
      return {
        damageResult: null,
        destroyResult: null,
        utilityResult,
      };
    }
    if (context.profile.legacy && weaponSnapshot.family === "vortonProjector") {
      return { ...this._applyVortonHit(context, targetEntity, nowMs), utilityResult };
    }
    const shotDamage = Object.fromEntries(
      Object.entries<any>(weaponSnapshot.rawShotDamage || {}).map(([key, value]) => [
        key,
        toFiniteNumber(value, 0) * damageMultiplier,
      ]),
    );
    return { ...this._applyWeaponDamage(context, targetEntity, shotDamage, nowMs), utilityResult };
  }

  _prepareLegacyPrecursorSpool(state, context, trace, nowMs) {
    const snapshot = context.weaponSnapshot;
    if (!context.profile.disintegrator || snapshot.family !== "precursorTurret") return null;
    const targetID = trace.entity?.itemID;
    if (!targetID || !hasDamageableHealth(trace.entity)) {
      state.precursorSpool = null;
      return null;
    }
    let spool = state.precursorSpool;
    if (!spool || spool.targetID !== targetID || spool.chargeItemID !== context.chargeItem.itemID ||
      spool.chargesRemaining !== snapshot.chargeQuantity) {
      spool = {
        weaponFamily: snapshot.family,
        targetID, chargeItemID: context.chargeItem.itemID,
      };
      initializePrecursorTurretEffectState(spool, snapshot, nowMs);
      state.precursorSpool = spool;
    }
    context.weaponSnapshot = applyPrecursorTurretSpoolToSnapshot(snapshot, spool);
    spool.chargesRemaining = snapshot.chargeQuantity - 1;
    return spool;
  }

  _executeShot(session, state, expectedMode, options: Record<string, any> = {}) {
    const contextResult = this._resolveModuleContext(
      session,
      state,
      expectedMode,
      { checkCooldown: options.checkCooldown !== false },
    );
    if (!contextResult.success) {
      return contextResult;
    }
    const context = contextResult.data;
    if (state && state.automatic === true) {
      // A delayed skill-shot must not rely on authority captured by BeginFire.
      // Re-resolve persisted effective Creation state immediately before any
      // capacitor/ammunition consumption, collision, damage, or presentation.
      const authorityResult = this._enforceAutoFireAuthority(
        session,
        context,
        [state],
      );
      if (!authorityResult.success) {
        return authorityResult;
      }
    }
    const nowMs = context.profile.legacy
      ? (context.scene.getCurrentSimTimeMs?.() ?? this._now()) : this._now();
    const resourceResult = this._consumeShotResources(context, nowMs);
    if (!resourceResult.success) {
      return resourceResult;
    }
    let trace;
    let hitResult;
    if (expectedMode === "held_beam" &&
        context.moduleItem.typeID === PHYSICS_GUN_TYPE_ID && state.grabbedWorldEntityID) {
      const grabbed = context.scene.dynamicEntities?.get(state.grabbedWorldEntityID);
      if (!grabbed || !this._physicsGun.update(
        context.scene, grabbed.itemID, session, state.moduleID, state.direction,
      )) return failure("PHYSICS_GUN_HOLD_LOST");
      trace = {
        entity: grabbed,
        endpoint: addVector(cloneVector(grabbed.position),
          cloneVector(state.grabbedContactOffset)),
        direction: state.direction,
      };
      trace.distance = Math.hypot(
        trace.endpoint.x - context.entity.position.x,
        trace.endpoint.y - context.entity.position.y,
        trace.endpoint.z - context.entity.position.z,
      );
      hitResult = { damageResult: null, destroyResult: null };
    } else {
      trace = this._traceShot(
        context.scene,
        context.entity,
        state.direction,
        context.weaponSnapshot.optimalRange,
        context.profile.legacy || context.moduleItem.typeID === remoteRepair.typeID,
      );
      const spool = this._prepareLegacyPrecursorSpool(state, context, trace, nowMs);
      hitResult = this._applyHit(context, trace, nowMs, {
        session,
        heldState: state,
        damageMultiplier: expectedMode === "held_beam"
          ? resolveHeldBeamDamageMultiplier(
              context.weaponSnapshot,
              options.rampStartedAtMs,
              nowMs,
            )
          : 1,
      });
      if (spool) {
        if (context.interop.getAppliedDamageAmount?.(hitResult.damageResult) > 0) {
          advancePrecursorTurretSpool(spool, context.weaponSnapshot, nowMs);
        } else {
          state.precursorSpool = null;
        }
      }
    }
    this._cooldowns.set(
      context.cooldownKey,
      nowMs + (
        expectedMode === "held_beam"
          ? resolveCycleDurationMs(context.weaponSnapshot)
          : resolveReactivationDelayMs(context.weaponSnapshot)
      ),
    );
    if (options.broadcast !== false) {
      if (expectedMode === "held_beam" && context.profile.legacy && state.lastEffect &&
          state.lastEffect.trace.entity?.itemID !== trace.entity?.itemID) {
        this._broadcastEffect(state.lastEffect.context, state.lastEffect.trace, false, true);
      }
      this._broadcastEffect(context, trace, true, expectedMode === "held_beam");
    }
    return success({
      context,
      trace,
      hitResult,
      nowMs,
      consequenceFailure: resolveUtilityConsequenceFailure(hitResult),
    });
  }

  _notifyFailure(session, result, options: Record<string, any> = {}) {
    notifySkillShot(
      session,
      "OnSkillShotFailed",
      [
        options.automatic === true
          ? mapFailureKey(result && result.errorMsg, options)
          : result && result.errorKey || mapFailureKey(
              result && result.errorMsg,
              options,
            ),
        // Notification arguments go through EVE marshal, which rejects raw {}.
        buildDict([]),
      ],
    );
  }

  _scheduleSingleEffectStop(executionResult) {
    const { context, trace } = executionResult.data;
    const timer = this._schedule(() => {
      try {
        this._broadcastEffect(context, trace, false, false);
      } catch (error) {
        log.warn(`[SkillShot] failed to stop single-shot effect: ${error.message}`);
      }
    }, resolveCycleDurationMs(context.weaponSnapshot));
    return timer;
  }

  beginFire(session, rawStates) {
    const automaticRequest = hasAutoFireContractMarker(rawStates);
    const states = normalizeTurretStates(rawStates);
    // The client contract describes the firing session, not an individual
    // turret. Treat every accepted state as automatic when any raw tuple
    // carries the marker. Otherwise a malformed or mixed sibling tuple could
    // make the request pass through this branch while an unmarked delayed shot
    // escapes the per-shot Repeater revalidation below.
    if (automaticRequest) {
      for (const state of states) {
        state.automatic = true;
      }
    }
    if (states.length <= 0) {
      const result = failure("INVALID_TURRET_STATE");
      this._notifyFailure(session, result, { automatic: automaticRequest });
      return result;
    }
    if (this._singleSessions.has(session)) {
      const result = failure("EFFECT_ALREADY_ACTIVE");
      this._notifyFailure(session, result);
      return result;
    }

    if (states.some((state) => state.automatic === true)) {
      // Resolve the authoritative persisted Creation state before cooldown or
      // resource consumption. The explicit client contract, not retry timing,
      // distinguishes this request from an ordinary manual click.
      const authorityContextResult = this._resolveModuleContext(
        session,
        states[0],
        "single_shot",
        { checkCooldown: false },
      );
      if (!authorityContextResult.success) {
        this._notifyFailure(session, authorityContextResult, { automatic: true });
        return authorityContextResult;
      }
      const autoFireAuthorityResult = this._enforceAutoFireAuthority(
        session,
        authorityContextResult.data,
        states,
      );
      if (!autoFireAuthorityResult.success) {
        this._notifyFailure(session, autoFireAuthorityResult, { automatic: true });
        return autoFireAuthorityResult;
      }
    }

    const preparedStates: any[] = [];
    let firstCycleMs = this._now();
    for (const state of states) {
      const contextResult = this._resolveModuleContext(session, state, "single_shot");
      if (!contextResult.success) {
        this._notifyFailure(session, contextResult, {
          automatic: state.automatic === true,
        });
        return contextResult;
      }
      const fireAtMs = this._now() + contextResult.data.profile.fireDelayMs;
      firstCycleMs = Math.max(firstCycleMs, fireAtMs);
      preparedStates.push({
        ...state, fireAtMs, fired: false, timer: null,
        ...(contextResult.data.profile.legacy ? {
          legacyScene: contextResult.data.scene, legacyShipID: contextResult.data.entity.itemID,
        } : {}),
      });
    }

    const firingSession = {
      states: new Map(preparedStates.map((state) => [state.moduleID, state])),
      ended: false,
    };
    this._singleSessions.set(session, firingSession);

    for (const state of preparedStates) {
      const execute = () => {
        if (firingSession.ended || state.cancelled) {
          return;
        }
        state.fired = true;
        try {
          const result = this._executeShot(session, state, "single_shot");
          if (!result.success) {
            this._notifyFailure(session, result, {
              automatic: state.automatic === true,
            });
          } else {
            this._scheduleSingleEffectStop(result);
            if (result.data.consequenceFailure) {
              this._notifyFailure(session, result.data.consequenceFailure);
            } else {
              notifySkillShot(session, "OnSkillShotSucceeded", []);
            }
          }
        } finally {
          if ([...firingSession.states.values()].every((entry) => entry.fired)) {
            this._singleSessions.delete(session);
          }
        }
      };
      const delayMs = Math.max(0, state.fireAtMs - this._now());
      state.timer = delayMs <= 0 ? (execute(), null) : this._schedule(execute, delayMs);
    }

    return success({ tFirstCycleMs: firstCycleMs });
  }

  turretStateUpdate(session, rawStates) {
    const firingSession = this._singleSessions.get(session);
    if (!firingSession) {
      return success({ updated: 0 });
    }
    const states = normalizeTurretStates(rawStates);
    let updated = 0;
    for (const state of states) {
      const current = firingSession.states.get(state.moduleID);
      if (!current || current.fired) {
        continue;
      }
      current.direction = state.direction;
      updated += 1;
    }
    return success({ updated });
  }

  endFire(session) {
    const firingSession = this._singleSessions.get(session);
    if (firingSession) {
      firingSession.ended = true;
      for (const state of firingSession.states.values()) {
        if (state.fired || state.cancelled) {
          continue;
        }
        state.cancelled = true;
        if (state.timer) {
          this._clearTimer(state.timer);
          state.timer = null;
        }
      }
      this._singleSessions.delete(session);
    }
    return success({ ended: Boolean(firingSession) });
  }

  _getHeldMap(session, create = false) {
    let heldMap = this._heldSessions.get(session);
    if (!heldMap && create) {
      heldMap = new Map();
      this._heldSessions.set(session, heldMap);
    }
    return heldMap || null;
  }

  isModuleFiring(session, moduleID) {
    const single = this._singleSessions.get(session)?.states.get(moduleID);
    return Boolean((single && !single.fired && !single.cancelled) || this._getHeldMap(session)?.has(moduleID));
  }

  _stopHeldState(session, state, options: Record<string, any> = {}) {
    if (!state || state.stopped) {
      return false;
    }
    state.stopped = true;
    if (state.timer) {
      this._clearTimer(state.timer);
      state.timer = null;
    }
    if (state.lastEffect) {
      if (state.repairScene && state.succeeded) {
        const { cooldownKey, weaponSnapshot } = state.lastEffect.context;
        const reactivation = getModuleAttribute(weaponSnapshot, ATTRIBUTE_REACTIVATION_DELAY, 0);
        this._cooldowns.set(cooldownKey, Math.max(this._cooldowns.get(cooldownKey) || 0, this._now() + reactivation));
      }
      this._broadcastEffect(
        state.lastEffect.context,
        state.lastEffect.trace,
        false,
        true,
      );
      state.lastEffect = null;
    }
    if (state.repairScene && !session._characterControlDisconnected && !session.socket?.destroyed) {
      notifySkillShot(session, "OnRemoteRepairBeamTick", [state.moduleID, null, null]);
    }
    if (state.grabbedWorldEntityID) {
      try {
        const scene = this._getSceneAndEntity(session).data?.scene || state.grabbedScene;
        this._physicsGun.release(scene, state.grabbedWorldEntityID,
          session, state.moduleID, { nowMs: this._now() });
      } catch (error) {
        log.warn(`[SkillShot] Physics Gun release failed: ${error.message}`);
      }
      state.grabbedWorldEntityID = null;
    }
    const heldMap = this._getHeldMap(session, false);
    if (heldMap) {
      heldMap.delete(state.moduleID);
      if (heldMap.size === 0) {
        this._heldSessions.delete(session);
      }
    }
    if (options.failure) {
      this._notifyFailure(session, options.failure);
    }
    return true;
  }

  _scheduleHeldTick(session, state, delayMs, cycleDueAtMs = null) {
    const legacyHeld = state.legacyScene !== undefined;
    const sceneNow = () => state.legacyScene?.getCurrentSimTimeMs?.() ?? this._now();
    const delayUntilCycle = Math.max(0, delayMs);
    const dueAtMs = cycleDueAtMs ?? (legacyHeld ? sceneNow() : this._now()) + delayUntilCycle;
    const waitMs = legacyHeld
      ? Math.max(0, Math.min(dueAtMs - sceneNow(), state.lastAimUpdateMs + SKILL_SHOT_AIM_GRACE_MS - this._now()))
      : delayUntilCycle;
    state.timer = this._schedule(() => {
      state.timer = null;
      if (state.stopped) {
        return;
      }
      // The client may keep a held beam active while the reticle is unchanged.
      // A carried prop still needs to follow ship movement in that case; the
      // module and ship are revalidated on every cycle and on every scene tick.
      const aimAgeMs = this._now() - state.lastAimUpdateMs;
      const aimExpired = legacyHeld ? aimAgeMs >= SKILL_SHOT_AIM_GRACE_MS : aimAgeMs > SKILL_SHOT_AIM_GRACE_MS;
      if (!state.grabbedWorldEntityID && aimExpired) {
        this._stopHeldState(session, state);
        return;
      }
      if (legacyHeld && sceneNow() < dueAtMs) {
        const contextResult = this._resolveModuleContext(session, state, "held_beam", { checkCooldown: false });
        if (!contextResult.success) this._stopHeldState(session, state, { failure: contextResult });
        else this._scheduleHeldTick(session, state, 0, dueAtMs);
        return;
      }
      let result;
      try {
        result = this._executeShot(session, state, "held_beam", {
          checkCooldown: false,
          broadcast: state.lastEffect === null || legacyHeld,
          rampStartedAtMs: state.rampStartedAtMs,
        });
      } catch (error) {
        log.warn(`[SkillShot] held cycle for module ${state.moduleID} failed: ${error.message}`);
        this._stopHeldState(session, state, { failure: failure("HELD_CYCLE_FAILED") });
        return;
      }
      if (!result.success) {
        this._stopHeldState(session, state, { failure: result });
        return;
      }
      if (state.repairScene && state.lastEffect) {
        // Refresh the endpoint for moving targets and observers who entered
        // visibility since the last cycle.
        this._broadcastEffect(result.data.context, result.data.trace, true, true);
      }
      state.lastEffect = {
        context: result.data.context,
        trace: result.data.trace,
      };
      if (state.grabbedWorldEntityID) state.grabbedScene = result.data.context.scene;
      if (result.data.consequenceFailure) {
        this._stopHeldState(session, state, {
          failure: result.data.consequenceFailure,
        });
        return;
      }
      if (!state.succeeded) {
        state.succeeded = true;
        notifySkillShot(session, "OnSkillShotSucceeded", []);
      }
      this._scheduleHeldTick(
        session,
        state,
        resolveCycleDurationMs(result.data.context.weaponSnapshot),
      );
    }, waitMs);
  }

  beginHeldBeam(session, rawStates) {
    const states = normalizeTurretStates(rawStates);
    if (states.length <= 0) {
      const result = failure("INVALID_TURRET_STATE");
      this._notifyFailure(session, result);
      return result;
    }
    const heldMap = this._getHeldMap(session, true);
    const preparedStates: any[] = [];
    let rampDurationMs = 0;
    for (const state of states) {
      if (heldMap.has(state.moduleID)) {
        const result = failure("EFFECT_ALREADY_ACTIVE");
        this._notifyFailure(session, result);
        return result;
      }
      const contextResult = this._resolveModuleContext(session, state, "held_beam");
      if (!contextResult.success) {
        this._notifyFailure(session, contextResult);
        return contextResult;
      }
      rampDurationMs = Math.max(
        rampDurationMs,
        resolveHeldBeamRampDurationMs(contextResult.data.weaponSnapshot),
      );
      const { profile, scene, entity, weaponSnapshot } = contextResult.data;
      preparedStates.push({
        ...state,
        ...(contextResult.data.moduleItem.typeID === remoteRepair.typeID
          ? { repairScene: contextResult.data.scene, repairShipID: contextResult.data.entity.itemID } : {}),
        ...(profile.legacy ? {
          legacyScene: scene, legacyShipID: entity.itemID,
          ...(profile.mining ? {
            miningFirstCycleMs: resolveCycleDurationMs(weaponSnapshot),
            initialContext: contextResult.data,
          } : {}),
        } : {}),
        lastAimUpdateMs: this._now(),
        rampStartedAtMs: 0,
        lastEffect: null,
        stopped: false,
        succeeded: false,
        timer: null,
      });
    }

    const rampStartedAtMs = this._now();
    for (const state of preparedStates) {
      state.rampStartedAtMs = rampStartedAtMs;
      heldMap.set(state.moduleID, state);
      if (state.initialContext) {
        const context = state.initialContext;
        const trace = this._traceShot(context.scene, context.entity, state.direction, context.weaponSnapshot.optimalRange, true);
        this._broadcastEffect(context, trace, true, true);
        state.lastEffect = { context, trace };
        delete state.initialContext;
      }
      // Legacy mining completes its first authored cycle before awarding yield.
      this._scheduleHeldTick(session, state, state.miningFirstCycleMs ?? 0);
    }
    return success({
      tFirstCycleMs: rampStartedAtMs + Math.min(...preparedStates.map(state => state.miningFirstCycleMs ?? 0)),
      rampStartedAtMs,
      rampCurveID: 0,
      rampDurationMs,
    });
  }

  heldBeamAimUpdate(session, rawStates) {
    const heldMap = this._getHeldMap(session, false);
    if (!heldMap) {
      return success({ updated: 0 });
    }
    let updated = 0;
    for (const state of normalizeTurretStates(rawStates)) {
      const current = heldMap.get(state.moduleID);
      if (!current || current.stopped) {
        continue;
      }
      const aimChanged = !directionsApproximatelyEqual(
        current.direction,
        state.direction,
      );
      current.direction = state.direction;
      current.lastAimUpdateMs = this._now();
      updated += 1;
      if (current.grabbedWorldEntityID) {
        this._physicsGun.update(current.grabbedScene,
          current.grabbedWorldEntityID, session, current.moduleID, state.direction);
        continue;
      }
      if (!aimChanged || (current.repairScene && !current.lastEffect)) {
        continue;
      }

      // Rebind the remote/bystander beam endpoint immediately when aim moves.
      // The firing client traces locally, but observers depend entirely on the
      // authoritative graphicInfo supplied by OnSpecialFX.
      const contextResult = this._resolveModuleContext(
        session,
        current,
        "held_beam",
        { checkCooldown: false },
      );
      if (contextResult.success) {
        const trace = this._traceShot(
          contextResult.data.scene,
          contextResult.data.entity,
          current.direction,
          contextResult.data.weaponSnapshot.optimalRange,
          contextResult.data.profile.legacy || current.repairScene != null,
        );
        if (current.precursorSpool && current.precursorSpool.targetID !== trace.entity?.itemID) {
          current.precursorSpool = null;
        }
        if (current.lastEffect && !current.repairScene) {
          this._broadcastEffect(
            current.lastEffect.context,
            current.lastEffect.trace,
            false,
            true,
          );
        }
        this._broadcastEffect(contextResult.data, trace, true, true);
        current.lastEffect = { context: contextResult.data, trace };
      } else {
        current.precursorSpool = null;
      }
    }
    return success({ updated });
  }

  endHeldBeam(session, moduleID) {
    const heldMap = this._getHeldMap(session, false);
    const normalizedModuleID = toPositiveInt(moduleID, 0);
    if (!heldMap || normalizedModuleID <= 0) {
      return success({ ended: false });
    }
    return success({ ended: this._stopHeldState(session, heldMap.get(normalizedModuleID)) });
  }
}

const runtime = new SkillShotRuntime();

module.exports = runtime;
module.exports.SkillShotRuntime = SkillShotRuntime;
module.exports.SKILL_SHOT_PROFILES = SKILL_SHOT_PROFILES;
module.exports.SKILL_SHOT_EFFECT_GUID = SKILL_SHOT_EFFECT_GUID;
module.exports.SKILL_SHOT_BEAM_RADIUS_METERS = SKILL_SHOT_BEAM_RADIUS_METERS;
module.exports.AUTO_FIRE_CONTRACT_MARKER = AUTO_FIRE_CONTRACT_MARKER;
module.exports.AUTO_FIRE_TERMINATED_KEY = AUTO_FIRE_TERMINATED_KEY;
module.exports.normalizeTurretStates = normalizeTurretStates;
module.exports.resolveCycleDurationMs = resolveCycleDurationMs;
