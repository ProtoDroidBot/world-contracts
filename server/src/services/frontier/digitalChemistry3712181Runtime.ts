"use strict";

import { createHmac, randomBytes } from "node:crypto";
import type { FittedChemistryHost } from "./digitalChemistry3712181Access";
import { chemistry3712181Catalog } from "./digitalChemistry3712181Catalog";
import { chemistry3767371Catalog } from "./digitalChemistry3767371Catalog";
import { isLocalShipyardPolicyType, localShipyardProductionEnabled } from "./localShipyard3712181";
import { isRaspBerth3767371Profile, RASP_BERTH_BUILD } from "./raspBerth3767371";

const TABLE = "digitalChemistryState";
const FILETIME_EPOCH = 116444736000000000n;
const RUNNING = 1, DISCONTINUING = 2, COMPLETING = 3, STOPPED = 4;
const MAX_JOB_LANES = 16;
const HARDPOINT_QUOTE_LIFETIME_MS = 5 * 60 * 1000;
const {
  preparePlan, recipesAtFacility, getChemistryMaterialFacts, isNeotype, quantityKind, roundDiscrete, floorToRealUnits, chemistryVariantID,
  optionalInputStackQuantity, optionalInputMaterial, readOptionalInputSlots,
} = require("./digitalChemistry3712181Plan");
const { getOptionalProductionDefinition } = require("./optionalProductionInputs");
const { runWithSuiAssemblyStates } = require("./suiAssemblyState");
const { SMART_STORAGE_FLAG, checkChainStorageCapacity, storageInventoryRow } = require("./smartStorageUnitRuntime");
const { isStorageModuleSingleton } = require("./suiStorageSingletonState");
const { hasFacilityChemistryMode } = require("./industryBlueprints");

function fail(code: string, details?: { required: number; free: number }): never {
  throw Object.assign(new Error(code), { code, details });
}
function timeStamp(ms: number): string {
  return (FILETIME_EPOCH + BigInt(Math.round(ms)) * 10000n).toString();
}
function wallTime(stamp: string): number {
  return Number((BigInt(stamp) - FILETIME_EPOCH) / 10000n);
}
function parseLaneID(requestedLaneID, maxLanes: number): number {
  const value = requestedLaneID ?? 1;
  const laneID = typeof value === "number" || typeof value === "bigint" ? Number(value) : NaN;
  if (!Number.isSafeInteger(laneID) || laneID < 1 || laneID > maxLanes) {
    fail("DigitalChemistryFacilityError_InvalidJobLane");
  }
  return laneID;
}
function hasPendingJob(job): boolean {
  return Boolean(job && job.state !== STOPPED);
}
function jobStoreKey(prefix: string, facilityID: number, laneID = 1) {
  // Lane 1 keeps its original key, including jobs persisted before extra lanes.
  return prefix + "facility:" + facilityID + (laneID === 1 ? "" : ":lane:" + laneID);
}
function readJobRecord(repo, key: string) {
  const result = repo.read(TABLE, "/" + key);
  if (!result.success && result.errorMsg !== "ENTRY_NOT_FOUND") fail("CHEMISTRY_STORE_UNAVAILABLE");
  return result.data ?? null;
}
function admits3767371Work(facilityTypeID: number, facility = null, config = require("../../config")) {
  return isRaspBerth3767371Profile(config) && (isLocalShipyardPolicyType(facilityTypeID)
    ? config.frontierLocalShipyardEnabled === true
    : config.frontier3767371RetailChemistryEnabled === true || hasFacilityChemistryMode(facility));
}
function clientJob(job) {
  const { extraLaneModuleID, optionalProduction, relocationDelayMs, chemistryHardpoint, overclockerWork,
    settlementTypes, mapStorageSourceIDs, ...visible } = job;
  return structuredClone(visible);
}
function isPlainStorageStack(item): boolean {
  return item.flagID === SMART_STORAGE_FLAG && !item.singleton && !item.chemistryVariant;
}

function createFacilityChemistryRuntime(options: Record<string, any>, target3767371: boolean) {
  const prefix = `${target3767371 ? RASP_BERTH_BUILD : 3712181}:`;
  const maxLanes = MAX_JOB_LANES;
  const profileCatalog = target3767371 ? chemistry3767371Catalog : options.catalog || chemistry3712181Catalog;
  const repo = options.repo || require("../../gameStore/tableRepository")
    .createTableRepository("service:frontier-economy", { strict: true });
  const inventory = options.inventory || require("../inventory/itemStore");
  const now = options.now || Date.now;
  const quoteKey = randomBytes(32);
  const timers = new Map<string, ReturnType<typeof setTimeout>>();
  const jobKey = (facilityID: number, laneID = 1) => jobStoreKey(prefix, facilityID, laneID);
  if (options.initializeTable !== false && repo.ensureTable(TABLE)?.success === false) fail("CHEMISTRY_STORE_UNAVAILABLE");

  const read = (key: string) => readJobRecord(repo, key);
  const write = (key, value) => repo.prepareAtomicRowWrite(TABLE, key, value);
  function checkCommit(result) {
    if (!result?.success) {
      const code = result?.errorMsg || "CHEMISTRY_STORE_UNAVAILABLE";
      fail(code, code === "NOT_ENOUGH_CARGO_SPACE" ? result.params : undefined);
    }
  }
  function cancelTimer(key: string) {
    clearTimeout(timers.get(key));
    timers.delete(key);
  }
  function publish(operation: () => void) {
    // Changes are already committed. Reconnect and get_facility_job recover
    // their authoritative state if a client disconnects during notification.
    try { operation(); }
    catch (err) { require("../../utils/logger").warn("[DigitalChemistry] notification failed: " + err.message); }
  }
  function expired(job) {
    if (options.onExpired) return options.onExpired(clientJob(job));
    for (const session of require("../chat/sessionRegistry").getSessions()) {
      if (Number(session.characterID || session.charid) === job.character_id) {
        session.sendNotification("OnRecipeJobTimerExpiredNotice", "clientID", [job.recipe_job_id]);
      }
    }
  }
  function isOverclockerPowered(host, characterID, facilityID) {
    const { getCreationOverclockerPowerState } = require("./creationRuntime");
    const power = getCreationOverclockerPowerState(host, characterID);
    return power?.powered && power.overclockerModuleIDs.includes(facilityID);
  }
  function jobClock(job, at, readOnly = false) {
    if (job.overclockerWork) {
      // Count only power actually supplied by the generator tick. This keeps a
      // paid job's clock recoverable across disconnects, outages and restart.
      const { shipID, startedPoweredMs } = job.overclockerWork;
      const host = inventory.findItemById?.(shipID, { readOnly });
      const { getCreationOverclockerWorkMs } = require("./creationRuntime");
      const suppliedMs = Math.max(0, Math.floor(getCreationOverclockerWorkMs(host, job.facility_id) - startedPoweredMs));
      const startMs = at - suppliedMs;
      const endMs = startMs + job.run_seconds * 1000 * (job.runs_produced ?? job.multiplier);
      return {
        paused: endMs > at && !isOverclockerPowered(host, job.character_id, job.facility_id),
        job: { ...job, start_time: timeStamp(startMs), end_time: timeStamp(endMs) },
      };
    }
    const facility = inventory.findItemById?.(Number(job.facility_id), { readOnly });
    const clock = require("./smartAssemblyRelocationState").getAssemblyWorkClock(facility, at, { readOnly });
    const shift = Math.max(0, clock.delayMs - (job.relocationDelayMs ?? 0));
    return {
      paused: clock.paused || (clock.suspended && !clock.retainedPower),
      job: shift ? {
        ...job,
        relocationDelayMs: clock.delayMs,
        start_time: timeStamp(wallTime(job.start_time) + shift),
        end_time: timeStamp(wallTime(job.end_time) + shift),
      } : job,
    };
  }
  function advance(key: string, job) {
    if (!job || (job.state !== RUNNING && job.state !== DISCONTINUING)) return job;
    const at = now();
    const clock = jobClock(job, at);
    if (clock.paused || wallTime(clock.job.end_time) > at) return clock.job;
    const next = { ...clock.job, state: COMPLETING };
    checkCommit(repo.commitAtomicRowWrites([write(key, next)]));
    cancelTimer(key);
    publish(() => expired(next));
    return next;
  }
  function arm(key: string, job, retryDelay = 0) {
    if (options.timers === false || (job.state !== RUNNING && job.state !== DISCONTINUING)) return;
    cancelTimer(key);
    const at = now();
    const clock = jobClock(job, at);
    const delay = Math.min(0x7fffffff,
      Math.max(retryDelay, clock.paused ? 1000 : Math.max(1, wallTime(clock.job.end_time) - at)));
    const timer = setTimeout(() => {
      timers.delete(key);
      try {
        const current = read(key);
        if (current?.recipe_job_id === job.recipe_job_id) arm(key, advance(key, current));
      } catch (err) {
        require("../../utils/logger").warn("[DigitalChemistry] retrying job timer: " + err.message);
        arm(key, job, 1000);
      }
    }, delay);
    timer.unref();
    timers.set(key, timer);
  }
  if (options.timers !== false) {
    for (const [key, job] of Object.entries<any>(read("") || {})) {
      if (key.startsWith(prefix + "facility:") && job) arm(key, job);
    }
  }

  function sendInventory(session, changes) {
    if (!changes?.length) return;
    // OnItemsChanged applies one previous-value dictionary to every row.
    // Selected stacks can have different old quantities, flags and locations.
    for (const change of changes) {
      publish(() => (options.onInventoryChanged || require("../character/characterState").emitItemsChangedBatchForSession)(session, [change]));
    }
  }

  function sendStorageDebits(characterID, changes) {
    for (const { previousData: item, removed, item: remainder } of changes || []) {
      if (item?.flagID !== SMART_STORAGE_FLAG) continue;
      const quantity = item.singleton ? 1 : item.stacksize - (removed ? 0 : remainder.stacksize);
      publish(() => require("../../_secondary/express/gatewayServices/assemblyStorageUnitGatewayService")
        .publishStorageWithdrawal(item.locationID, characterID, {
          itemID: item.itemID, typeID: item.typeID, quantity, unitVolume: inventory.getInventoryItemUnitVolume(item),
        }));
    }
  }
  function forFacility(session, facilityID, fittedHost: FittedChemistryHost = null, requestedLaneID = 1) {
    const laneID = parseLaneID(requestedLaneID, maxLanes);
    const assemblyHostID = typeof fittedHost === "object" ? fittedHost?.assemblyID : null;
    const resolve = options.resolveAccess || require("./digitalChemistry3712181Access")[target3767371
      ? "resolveChemistry3767371Access" : "resolveChemistryAccess"];
    const access = resolve(session, facilityID, fittedHost);
    const catalog = profileCatalog;
    const suiAssemblyHostID = assemblyHostID &&
      require("./smartAssemblyFittingRuntime").smartAssemblyFittingUsesSui(assemblyHostID) ? assemblyHostID : null;
    function admitsNewWork() {
      if (target3767371) return admits3767371Work(Number(access.facilityTypeID),
        inventory.findItemById?.(access.facilityID, { readOnly: true }));
      return !isLocalShipyardPolicyType(Number(access.facilityTypeID)) || localShipyardProductionEnabled();
    }
    function assertCanBeginWork() {
      if (!admitsNewWork()) fail("DigitalChemistryFacilityError_FacilityOffline");
    }
    function laneCapacity(currentAccess) {
      const configured = Number(currentAccess.laneCount);
      const base = fittedHost === null && Number.isSafeInteger(configured) &&
        configured >= 1 && configured <= MAX_JOB_LANES ? configured : 1;
      const moduleID = fittedHost === null && base < MAX_JOB_LANES
        ? currentAccess.assemblyLaneEffect?.moduleItemID : null;
      return { count: moduleID ? base + 1 : base, extraLaneModuleID: laneID === base + 1 ? moduleID : null };
    }
    const key = jobKey(access.facilityID, laneID);
    if (target3767371 && laneID > laneCapacity(access).count && !hasPendingJob(read(key))) {
      fail("DigitalChemistryFacilityError_InvalidJobLane");
    }
    function currentJob() {
      const job = advance(key, read(key));
      if (job && job.character_id !== access.characterID) {
        if (job.state === STOPPED) return null;
        fail("DigitalChemistryFacilityError_FacilityBusy");
      }
      return job;
    }
    function getJobLanes() {
      const count = admitsNewWork() ? laneCapacity(access).count : 0;
      const lanes = [];
      for (let id = 1; id <= maxLanes; id += 1) {
        const key = jobKey(access.facilityID, id);
        const job = advance(key, read(key));
        const occupied = hasPendingJob(job);
        const enabled = id <= count;
        if (!enabled && !occupied) continue;
        const ownJob = occupied && job.character_id === access.characterID;
        lanes.push({ lane_id: id, enabled, occupied, can_use: enabled && (!occupied || ownJob),
          job: ownJob ? clientJob(job) : null });
      }
      return lanes;
    }
    function listRecipes() {
      const recipes = recipesAtFacility(catalog, access.facilityTypeID);
      const newWork = admitsNewWork();
      const recoveryIDs = catalog.paidRecipeRecovery?.[access.facilityTypeID];
      if (newWork && !recoveryIDs?.length) return recipes.map(({ recipe_id, name }) => ({ recipe_id, name }));

      // A paid job still needs its display entry even when its facility no
      // longer accepts new work for that recipe.
      const paidRecipes = new Set(getJobLanes().map(lane => lane.job?.recipe_id));
      const visible = newWork ? recipes : recipes.filter(recipe => paidRecipes.has(recipe.recipe_id));
      if (recoveryIDs?.length) {
        visible.push(...catalog.recipes.filter(recipe => recoveryIDs.includes(recipe.recipe_id) && paidRecipes.has(recipe.recipe_id)));
      }
      return visible.map(({ recipe_id, name }) => ({ recipe_id, name }));
    }
    function resolveItem(itemID, currentAccess = access, refreshingStatus = false) {
      const item = inventory.findItemById(itemID);
      if (!item) fail("DigitalChemistryInputError_ItemNotFound");
      if (!currentAccess.canReadItem(item, refreshingStatus)) fail("DigitalChemistryInputError_AccessDenied");
      return { item };
    }
    function optionalCargoSource(currentAccess) {
      return {
        locationID: currentAccess.onboardCargo?.location_id ?? currentAccess.shipID,
        flagID: currentAccess.onboardCargo?.flag_id ?? inventory.ITEM_FLAGS.CARGO_HOLD,
      };
    }
    function listOptionalInputs(recipeID) {
      const definition = getOptionalProductionDefinition("chemistry", Number(recipeID));
      if (!access.optionalInputModuleIDs?.length || !definition || !admitsNewWork() ||
          !recipesAtFacility(catalog, access.facilityTypeID).some(recipe => recipe.recipe_id === Number(recipeID))) {
        return null;
      }
      const { locationID, flagID } = optionalCargoSource(access);
      const cargo = inventory.listContainerItems(access.characterID, locationID, flagID);
      return { slot_id: definition.slot_id, stat_name: definition.stat_name,
        choices: definition.choices.map(choice => ({ ...choice, items: cargo.flatMap(item => {
          if (item.typeID !== choice.type_id) return [];
          const quantity = optionalInputStackQuantity(catalog, item);
          return quantity && access.canReadItem(item) ? [{ item_id: item.itemID, quantity }] : [];
        }) })) };
    }
    function listOptionalInputSlots(recipeID) {
      const moduleIDs = access.optionalInputModuleIDs;
      if (!moduleIDs?.length || !admitsNewWork() || laneID > laneCapacity(access).count ||
          !recipesAtFacility(catalog, access.facilityTypeID).some(recipe => recipe.recipe_id === Number(recipeID))) return null;
      const { locationID, flagID } = optionalCargoSource(access);
      const items = inventory.listContainerItems(access.characterID, locationID, flagID).flatMap(item => {
        const material = optionalInputMaterial(catalog, item);
        if (!material || !access.canReadItem(item)) return [];
        const { type_id, quantity, quantity_kind } = material;
        return [{ item_id: item.itemID, type_id, quantity, quantity_kind }];
      });
      return { slots: moduleIDs.map(module_item_id => ({ module_item_id })), items };
    }
    function prepare(recipeID, inputs, multiplier, optionalInputItemID, readItem = resolveItem, currentAccess = access,
      optionalInputSlots = null) {
      const optionalInputModuleIDs = currentAccess.optionalInputModuleIDs ?? [];
      if (optionalInputItemID != null && !optionalInputModuleIDs.length) fail("DigitalChemistryInputError_SlotMismatch");
      const prepared = preparePlan(catalog, { recipeID, facilityTypeID: currentAccess.facilityTypeID, inputs, multiplier,
        resolveItem: readItem, wholeUnitStack: isPlainStorageStack, optionalInputItemID, optionalInputSlots, optionalInputModuleIDs,
        resolveOptionalItem(itemID) {
          const result = readItem(itemID);
          const { locationID, flagID } = optionalCargoSource(currentAccess);
          if (result.item.locationID !== locationID || result.item.flagID !== flagID) {
            fail("DigitalChemistryInputError_AccessDenied");
          }
          return result;
        } });
      if (typeof fittedHost !== "number") return prepared;
      const { readChemistryHardpointForJob } = require("./digitalChemistry3712181Hardpoints");
      const hardpoint = readChemistryHardpointForJob(currentAccess.facilityID, fittedHost,
        currentAccess.characterID, prepared.plan.recipe_id);
      if (!hardpoint) return prepared;
      if (hardpoint.kind === "overclocker" && !isOverclockerPowered(inventory.findItemById?.(fittedHost),
        currentAccess.characterID, currentAccess.facilityID)) {
        fail("DigitalChemistryFacilityError_OverclockerPowerRequired");
      }
      const baseRunSeconds = prepared.plan.duration / prepared.plan.multiplier;
      const runSeconds = Math.max(1, Math.ceil(baseRunSeconds * hardpoint.durationFactorBps / 10000));
      return { ...prepared, plan: { ...prepared.plan, duration: runSeconds * prepared.plan.multiplier },
        chemistryHardpoint: { ...hardpoint, baseRunSeconds, runSeconds } };
    }
    function signHardpointQuote(expiresAt, currentAccess, prepared, inputs) {
      const signature = createHmac("sha256", quoteKey)
        .update(JSON.stringify([expiresAt, currentAccess.characterID, fittedHost, currentAccess.facilityID,
          prepared.chemistryHardpoint, prepared.plan, prepared.consumptions, inputs],
        (_key, value) => typeof value === "bigint" ? value.toString() : value))
        .digest("base64url");
      return `${expiresAt}.${signature}`;
    }
    function preview(recipeID, inputs, multiplier = null, optionalInputItemID = null) {
      assertCanBeginWork();
      return prepare(recipeID, inputs, multiplier, optionalInputItemID).plan;
    }
    function previewWithOptionalInputSlots(recipeID, inputs, multiplier = null, optionalInputSlots = null) {
      assertCanBeginWork();
      return prepare(recipeID, inputs, multiplier, null, resolveItem, access, optionalInputSlots).plan;
    }
    function previewFitted(recipeID, inputs, multiplier = null, optionalInputItemID = null, optionalInputSlots = null) {
      assertCanBeginWork();
      const prepared = prepare(recipeID, inputs, multiplier, optionalInputItemID, resolveItem, access, optionalInputSlots);
      const { plan, chemistryHardpoint } = prepared;
      if (!chemistryHardpoint) return { plan };
      return { plan, hardpoint: {
        quote: signHardpointQuote(now() + HARDPOINT_QUOTE_LIFETIME_MS, access, prepared, inputs),
        base_run_seconds: chemistryHardpoint.baseRunSeconds,
        run_seconds: chemistryHardpoint.runSeconds,
        ...(chemistryHardpoint.name ? { type_id: chemistryHardpoint.typeID, name: chemistryHardpoint.name } : {}),
        ...(chemistryHardpoint.powerGridMw ? { power_grid_mw: chemistryHardpoint.powerGridMw } : {}),
      } };
    }
    function assertLaneAvailable(currentAccess, readOnly = false) {
      const capacity = laneCapacity(currentAccess);
      if (laneID > capacity.count) fail("DigitalChemistryFacilityError_InvalidJobLane");
      const previous = readOnly ? read(key) : currentJob();
      if (hasPendingJob(previous)) fail("DigitalChemistryFacilityError_FacilityBusy");
      return capacity;
    }
    function previewReviewedStart(recipeID, inputs, multiplier, optionalInputSlots = null) {
      assertCanBeginWork();
      assertLaneAvailable(access, true);
      const { plan, consumptions, optionalProduction } =
        prepare(recipeID, inputs, multiplier, null, resolveItem, access, optionalInputSlots);
      return { plan, consumptions, optionalProduction };
    }
    function getStorageInventory(rawStorageID) {
      const storageID = ["number", "bigint"].includes(typeof rawStorageID) ? Number(rawStorageID) : NaN;
      if (!Number.isSafeInteger(storageID) || storageID <= 0 || typeof access.resolveStorageSource !== "function") {
        fail("DigitalChemistryInputError_AccessDenied");
      }
      access.resolveStorageSource(storageID, true);
      const authorityIDs = assemblyHostID ? [assemblyHostID, storageID] : [storageID];
      return runWithSuiAssemblyStates(authorityIDs, () => {
        const currentAccess = resolve(session, facilityID, fittedHost);
        const source = currentAccess.resolveStorageSource(storageID);
        let used = 0;
        const items = inventory.listContainerItems(currentAccess.characterID, storageID, SMART_STORAGE_FLAG).map(item => {
          const { itemID, typeID, ownerID, locationID, flagID, quantity, stacksize, groupID, categoryID, customInfo, singleton } = item;
          const unitVolume = inventory.getInventoryItemUnitVolume(item);
          used += unitVolume * Number(singleton ? 1 : stacksize);
          const material = getChemistryMaterialFacts(catalog, item);
          return { itemID, typeID, ownerID, locationID, flagID, quantity, stacksize, groupID, categoryID, customInfo, singleton,
            unitVolume, ...(material ? { variantID: chemistryVariantID(material), variantQuantity: material.quantity } : {}) };
        });
        return { capacity: source.capacity, used, items };
      });
    }
    function start(recipeID, inputs, multiplier = null, destinationID = null, destinationFlagID = null,
      optionalInputItemID = null, hardpointQuote = null, requestedOptionalSlots = null,
      validateReview?: (prepared: { plan: unknown; consumptions: unknown; optionalProduction?: unknown }) => void) {
      assertCanBeginWork();
      const optionalInputSlots = readOptionalInputSlots(requestedOptionalSlots);
      const hasOptionalSelection = optionalInputItemID != null || optionalInputSlots.length > 0;
      const startAccess = hasOptionalSelection ? resolve(session, facilityID, fittedHost) : access;
      if (startAccess.characterID !== access.characterID) fail("DigitalChemistryInputError_AccessDenied");
      const capacity = assertLaneAvailable(startAccess);
      function commitQuotedStart(currentAccess, prepared) {
        if (hardpointQuote !== null || prepared.chemistryHardpoint) {
          const match = typeof hardpointQuote === "string" && /^(\d{1,16})\.[\w-]{43}$/.exec(hardpointQuote);
          const expiresAt = match ? Number(match[1]) : 0;
          if (!prepared.chemistryHardpoint || expiresAt <= now() ||
              hardpointQuote !== signHardpointQuote(expiresAt, currentAccess, prepared, inputs)) {
            fail("DigitalChemistryPlanError_HardpointPreviewRequired");
          }
        }
        validateReview?.(prepared);
        return commitStart(currentAccess, prepared, destinationID, destinationFlagID);
      }
      const selected = new Map<number, { locationID: number; flagID: number }>();
      const planned = prepare(recipeID, inputs, multiplier, optionalInputItemID, itemID => {
        const resolved = resolveItem(itemID, startAccess, true);
        const { locationID, flagID } = resolved.item;
        selected.set(itemID, { locationID, flagID });
        return resolved;
      }, startAccess, optionalInputSlots);
      const storageIDs = [...new Set([...selected.values()].filter(source => source.flagID === SMART_STORAGE_FLAG)
        .map(source => source.locationID))];
      if (assemblyHostID && Number(destinationFlagID) === SMART_STORAGE_FLAG) {
        const storageID = Number(destinationID);
        if (!Number.isSafeInteger(storageID) || storageID <= 0) fail("DigitalChemistryJobError_DestinationNotFound");
        startAccess.resolveStorageDestination(storageID, true);
        storageIDs.push(storageID);
      }
      const optionalAssemblyHostID = hasOptionalSelection && fittedHost === null &&
        require("./smartAssemblyFittingRuntime").smartAssemblyFittingUsesSui(startAccess.facilityID) ? startAccess.facilityID : null;
      const authorityID = suiAssemblyHostID ?? optionalAssemblyHostID ??
        (capacity.extraLaneModuleID ? startAccess.assemblyLaneEffect.assemblyID : null);
      const authorityIDs = authorityID ? [authorityID, ...storageIDs] : storageIDs;
      if (!authorityIDs.length) return commitQuotedStart(startAccess, planned);
      return runWithSuiAssemblyStates(authorityIDs, () => {
        const currentAccess = resolve(session, facilityID, fittedHost);
        if (currentAccess.characterID !== access.characterID) fail("DigitalChemistryInputError_AccessDenied");
        const currentCapacity = assertLaneAvailable(currentAccess);
        // Configuration may change while an ordinary storage-backed lane waits.
        // Retry instead of admitting a new bonus job without its host refresh.
        if (currentCapacity.extraLaneModuleID && !authorityID) {
          fail("DigitalChemistryFacilityError_InvalidJobLane");
        }
        const refreshed = prepare(recipeID, inputs, multiplier, optionalInputItemID, itemID => {
          const item = inventory.findItemById(itemID);
          const original = selected.get(itemID);
          if (!item || !original || item.locationID !== original.locationID || item.flagID !== original.flagID) {
            fail("DigitalChemistryInputError_MaterialChanged");
          }
          return resolveItem(itemID, currentAccess);
        }, currentAccess, optionalInputSlots);
        return commitQuotedStart(currentAccess, refreshed);
      });
    }
    function commitStart(currentAccess, { plan, consumptions, optionalProduction, chemistryHardpoint }, destinationID, destinationFlagID) {
      assertCanBeginWork();
      if (destinationID != null || destinationFlagID != null) {
        currentAccess.validateDestination(destinationID, destinationFlagID, Object.values(plan.outputs));
      }
      const sequenceKey = prefix + "sequence";
      const jobID = read(sequenceKey)?.nextID ?? 1;
      if (!Number.isSafeInteger(jobID) || jobID <= 0 || !Number.isSafeInteger(jobID + 1)) fail("INVALID_JOB_SEQUENCE");
      const startMs = now(), endMs = startMs + plan.duration * 1000;
      if (!Number.isSafeInteger(Math.round(endMs)) || endMs < startMs) fail("DigitalChemistryJobError_DurationTooLong");
      const { delayMs: relocationDelayMs } = require("./smartAssemblyRelocationState")
        .getAssemblyWorkClock(inventory.findItemById?.(Number(currentAccess.facilityID)), startMs);
      const { extraLaneModuleID } = laneCapacity(currentAccess);
      const overclockerWork = chemistryHardpoint?.kind === "overclocker" ? {
        shipID: fittedHost,
        startedPoweredMs: require("./creationRuntime").getCreationOverclockerWorkMs(
          inventory.findItemById?.(fittedHost), currentAccess.facilityID, true),
      } : null;
      const settlementTypes = target3767371 ? Object.fromEntries(
        [...Object.values<any>(plan.inputs), ...Object.values<any>(plan.outputs)].map(({ type_id: typeID }) =>
          [typeID, { quantityKind: quantityKind(catalog, typeID), neotype: isNeotype(catalog, typeID) }]),
      ) : null;
      const job = {
        recipe_job_id: jobID, recipe_id: plan.recipe_id, character_id: access.characterID,
        location_id: access.locationID, facility_id: access.facilityID,
        destination_id: destinationID == null ? null : Number(destinationID),
        destination_flag_id: destinationFlagID == null ? null : Number(destinationFlagID),
        multiplier: plan.multiplier, run_seconds: chemistryHardpoint?.runSeconds ?? plan.duration / plan.multiplier,
        start_time: timeStamp(startMs), end_time: timeStamp(endMs),
        state: RUNNING, frozen_plan: plan, completed_time: null, discontinued_time: null,
        runs_produced: null, minted_item_ids: null, refunded_item_ids: null,
        ...(relocationDelayMs ? { relocationDelayMs } : {}),
        ...(extraLaneModuleID ? { extraLaneModuleID } : {}),
        ...(optionalProduction ? { optionalProduction } : {}),
        ...(chemistryHardpoint ? { chemistryHardpoint } : {}),
        ...(overclockerWork ? { overclockerWork } : {}),
        ...(settlementTypes ? { settlementTypes } : {}),
      };
      const preserveBerthStacks = target3767371 && isLocalShipyardPolicyType(Number(currentAccess.facilityTypeID));
      const mapStorageSourceIDs = new Set<number>();
      const debits = consumptions.map(entry => {
        const item = resolveItem(entry.itemID, currentAccess).item;
        const facts = getChemistryMaterialFacts(catalog, item);
        const storage = item.flagID === SMART_STORAGE_FLAG;
        // The deployed inventory mirror stores plain SSU stacks as whole
        // units. A partial debit must not convert them to a variant singleton.
        const plainStorageStack = isPlainStorageStack(item);
        // Berth materials are discrete. Retain ordinary cargo stacks after a partial debit.
        const plainBerthStack = preserveBerthStacks && !item.singleton && !item.chemistryVariant &&
          Number.isSafeInteger(entry.quantity);
        if (storage && (plainStorageStack ? !Number.isSafeInteger(entry.quantity) : entry.quantity !== facts?.quantity)) {
          fail("DigitalChemistryInputError_SlotMismatch");
        }
        if (storage) mapStorageSourceIDs.add(item.locationID);
        return { itemID: item.itemID, typeID: entry.typeID, quantity: entry.quantity,
          expected: { ...entry.expected, ownerID: item.ownerID },
          ...(entry.allowSingleton ? { allowSingleton: true } : {}),
          ...(facts && !plainStorageStack && !plainBerthStack && !entry.plainStack
            ? { chemistryDebit: { availableQuantity: facts.quantity, properties: facts.properties } } : {}) };
      });
      const result = inventory.applyInventoryTransactionWithAtomicRows({ ...currentAccess, consumptions: debits },
        [write(sequenceKey, { nextID: jobID + 1 }), write(key, mapStorageSourceIDs.size > 0
          ? { ...job, mapStorageSourceIDs: [...mapStorageSourceIDs] } : job)]);
      checkCommit(result);
      arm(key, job);
      sendInventory(session, result.data.changes);
      sendStorageDebits(currentAccess.characterID, result.data.changes);
      return clientJob(job);
    }
    function discontinue() {
      const job = currentJob();
      if (!job || job.state === STOPPED) fail("DigitalChemistryJobError_JobNotFound");
      if (job.state !== RUNNING) return clientJob(job);
      const at = now();
      // A paid run in progress finishes. The rest of the batch is available
      // for refund together with the produced outputs at withdrawal.
      const startMs = wallTime(job.start_time), runMs = job.run_seconds * 1000;
      const runs = Math.min(job.multiplier, Math.floor(Math.max(0, at - startMs) / runMs) + 1);
      const next = { ...job, state: DISCONTINUING, runs_produced: runs,
        discontinued_time: timeStamp(at), end_time: timeStamp(startMs + runs * runMs) };
      checkCommit(repo.commitAtomicRowWrites([write(key, next)]));
      arm(key, next);
      return clientJob(next);
    }
    function readyJob() {
      const job = currentJob();
      if (!job || job.state === STOPPED) fail("DigitalChemistryJobError_NothingToComplete");
      if (job.state !== COMPLETING) fail("DigitalChemistryJobError_TimerNotReached");
      return job;
    }
    function completeLocal(destinationID, flagID, deliveryAccess, storageDelivery = false) {
      const job = readyJob();
      const fraction = job.runs_produced == null ? 1 : job.runs_produced / job.multiplier;
      const deliveries = [];
      function deliverSlot(index, typeID, properties, rawQuantity, refund) {
        const kind = job.settlementTypes?.[typeID]?.quantityKind ?? quantityKind(catalog, typeID);
        const continuous = kind === "continuous";
        const quantity = continuous ? floorToRealUnits(rawQuantity) :
          refund ? Math.floor(rawQuantity + 1e-6) : roundDiscrete(rawQuantity);
        if (quantity > 0) deliveries.push({ index, typeID, properties, quantity, refund });
      }
      for (const [index, slot] of Object.entries<any>(job.frozen_plan.outputs)) {
        deliverSlot(index, slot.type_id, slot.properties, slot.quantity * fraction, false);
      }
      if (fraction < 1) {
        for (const [index, slot] of Object.entries<any>(job.frozen_plan.inputs)) {
          deliverSlot(index, slot.type_id, slot.properties, slot.consumed * (1 - fraction), true);
        }
        if (job.optionalProduction?.debits) {
          for (const debit of job.optionalProduction.debits) {
            const scale = debit.quantityKind === "continuous" ? 10000 : 1;
            const unused = Number.isSafeInteger(job.multiplier) && Number.isSafeInteger(job.runs_produced)
              ? Number(BigInt(debit.steps) * BigInt(job.multiplier - job.runs_produced) / BigInt(job.multiplier))
              : Math.floor(debit.steps * (1 - fraction));
            if (!unused) continue;
            const quantity = unused / scale;
            deliveries.push({ index: `optional:${debit.itemID}`, typeID: debit.typeID, quantity, refund: true,
              properties: debit.properties, refundSingleton: debit.singleton, refundVariant: debit.variant ??
                (Number.isSafeInteger(quantity) ? null : { properties: debit.properties }) });
          }
        } else if (job.optionalProduction) {
          const optional = job.frozen_plan.optional_input;
          const consumed = Math.ceil(job.optionalProduction.quantityPerRun * job.runs_produced);
          deliverSlot("optional", optional.type_id, {}, optional.quantity - consumed, true);
        }
      }
      deliveryAccess.validateDestination(destinationID, flagID, deliveries, storageDelivery);
      // The action bar reads ammunition stacksize directly. Focused Repair
      // Charges have one fixed property (mass 1), recoverable by GetVariantDetails.
      const deliveriesToGrant = deliveries.map(output => {
        const { typeID, quantity, properties } = output;
        const optionalRefund = output.index === "optional" || output.index.startsWith("optional:");
        if (output.refundSingleton) {
          if (storageDelivery) fail("DigitalChemistryJobError_DestinationRefused");
          return { output, grant: { ...output.refundSingleton, typeID, quantity, singleton: true }, count: 1 };
        }
        const neotype = job.settlementTypes?.[typeID]?.neotype ?? isNeotype(catalog, typeID);
        if (!output.refundVariant && (optionalRefund || typeID === 98325 || !neotype)) {
          return { output, grant: { typeID, quantity, singleton: false, forceNewStack: true }, count: 1 };
        }
        const grant = { typeID, quantity: 1, singleton: true, chemistryVariant: {
          ...output.refundVariant, quantity: storageDelivery ? 1 : quantity, properties,
          ...(!output.refund && job.optionalProduction?.outputIndex === Number(output.index) ? { optionalProduction: true } : {}),
        } };
        if (storageDelivery && ((job.settlementTypes?.[typeID]?.quantityKind ?? quantityKind(catalog, typeID)) !== "discrete" ||
            !Number.isSafeInteger(quantity) ||
            !isStorageModuleSingleton({ ...inventory.getItemMetadata(typeID), ...grant }))) {
          fail("DigitalChemistryJobError_DestinationRefused");
        }
        return { output, grant, count: storageDelivery ? quantity : 1 };
      });
      const destination = { locationID: Number(destinationID), flagID: Number(flagID) };
      if (storageDelivery) {
        const existing = inventory.listContainerItems(deliveryAccess.characterID, destination.locationID, destination.flagID);
        const required = deliveriesToGrant.map(({ grant, count }) => ({
          ...grant, quantity: grant.singleton ? count : grant.quantity,
          ...(grant.singleton ? { unitVolume: inventory.getInventoryItemUnitVolume(grant) } : {}),
        }));
        const capacity = deliveryAccess.getDestinationCapacity(destination);
        const error = checkChainStorageCapacity(existing, required, capacity);
        if (error) fail("DigitalChemistryJobError_DestinationRefused");
      }
      const grants = deliveriesToGrant.flatMap(({ grant, count }) => Array.from({ length: count }, () => grant));
      let stopped;
      const result = inventory.applyInventoryTransactionWithAtomicRows({ ...deliveryAccess,
        destinationLocationID: destination.locationID, destinationFlagID: destination.flagID, grants }, staged => {
        if (staged.grantedItems.length !== grants.length) fail("CHEMISTRY_OUTPUT_STACK_LIMIT");
        const minted = {}, refunded = {};
        let offset = 0;
        for (const { output, count } of deliveriesToGrant) {
          (output.refund ? refunded : minted)[output.index] = staged.grantedItems[offset].itemID;
          offset += count;
        }
        stopped = { ...job, destination_id: Number(destinationID), destination_flag_id: Number(flagID), state: STOPPED,
          completed_time: timeStamp(now()), minted_item_ids: minted, refunded_item_ids: refunded };
        return [write(key, stopped)];
      });
      checkCommit(result);
      sendInventory(session, result.data.changes);
      if (storageDelivery) publish(() => {
        const { publishStorageDeposit } = require("../../_secondary/express/gatewayServices/assemblyStorageUnitGatewayService");
        for (const item of result.data.grantedItems) publishStorageDeposit(destination.locationID, deliveryAccess.characterID, storageInventoryRow(item));
      });
      const visibleJob = clientJob(stopped);
      publish(() => {
        if (options.onCompleted) return options.onCompleted(session, visibleJob);
        const service = require("./digitalChemistryService");
        const native = target3767371 ? service.nativeChemistry3767371Value : service.nativeChemistry3712181Value;
        session.sendNotification("OnRecipeJobCompletedNotice", "clientID", [native(visibleJob), native(visibleJob.minted_item_ids)]);
      });
      return visibleJob;
    }
    function complete(destinationID, flagID) {
      const storageDelivery = (fittedHost === null || assemblyHostID) && Number(flagID) === SMART_STORAGE_FLAG;
      if (!storageDelivery && !suiAssemblyHostID) return completeLocal(destinationID, flagID, access);
      const authorityIDs = suiAssemblyHostID ? [suiAssemblyHostID] : [];
      readyJob();
      if (storageDelivery) {
        const storageID = Number(destinationID);
        if (!Number.isSafeInteger(storageID) || storageID <= 0) fail("DigitalChemistryJobError_DestinationNotFound");
        access.resolveStorageDestination(storageID, true);
        authorityIDs.push(storageID);
      }
      return runWithSuiAssemblyStates(authorityIDs, () => completeLocal(destinationID, flagID,
        resolve(session, facilityID, fittedHost), storageDelivery));
    }
    function jettison() {
      readyJob();
      const withCan = options.withJettison || require("./digitalChemistry3712181Access").withChemistryJettison;
      return withCan(session, access, completeLocal);
    }
    return {
      listRecipes,
      preview, previewFitted, previewReviewedStart,
      startReviewed: (recipeID, inputs, multiplier, validateReview, optionalInputSlots = null) =>
        start(recipeID, inputs, multiplier, null, null, null, null, optionalInputSlots, validateReview),
      previewWithOptionalInputs: preview,
      startWithOptionalInputs: (recipeID, inputs, multiplier, optionalInputItemID) => start(recipeID, inputs, multiplier, null, null, optionalInputItemID),
      previewWithOptionalInputSlots,
      startWithOptionalInputSlots: (recipeID, inputs, multiplier, optionalInputSlots) =>
        start(recipeID, inputs, multiplier, null, null, null, null, optionalInputSlots),
      getFacilityJob: () => { const job = currentJob(); return !job || job.state === STOPPED ? null : clientJob(job); },
      getJobLanes, getStorageInventory, listOptionalInputs, listOptionalInputSlots, start, discontinue, complete, jettison,
    };
  }
  function getActiveJob(facilityID: number, extraLaneModuleID?: number) {
    for (let laneID = 1; laneID <= maxLanes; laneID += 1) {
      const job = read(jobKey(facilityID, laneID));
      if (hasPendingJob(job) && (extraLaneModuleID === undefined || job.extraLaneModuleID === extraLaneModuleID)) {
        return { laneID, jobID: job.recipe_job_id, state: job.state };
      }
    }
    return null;
  }
  // Scans observe committed work without advancing jobs or publishing completion.
  function getExecutingWork(facilityID: number, laneID: number, at: number, overclockedOnly = false, readOnly = false,
    saved = read(jobKey(facilityID, laneID))) {
    if (!saved || (saved.state !== RUNNING && saved.state !== DISCONTINUING) ||
        (overclockedOnly && !saved.overclockerWork)) return null;
    const { paused, job } = jobClock(saved, at, readOnly);
    const startMs = wallTime(job.start_time);
    const endMs = wallTime(job.end_time);
    return !paused && startMs <= at && at < endMs ? { saved, startMs, endMs } : null;
  }
  function getActiveFittedWorkStart(facilityID: number, at = now()) {
    return getExecutingWork(facilityID, 1, at)?.startMs ?? null;
  }
  function hasPoweredOverclockedWork(facilityID: number, at = now()) {
    return getExecutingWork(facilityID, 1, at, true) !== null;
  }
  function getExecutingWorkLanes(facilityID: number, fitted: boolean, at: number, readOnly = false) {
    const lanes: Array<{ extraLaneModuleID?: number; endMs: number }> = [];
    const laneLimit = fitted ? 1 : maxLanes;
    for (let laneID = 1; laneID <= laneLimit; laneID += 1) {
      const executing = getExecutingWork(facilityID, laneID, at, false, readOnly);
      if (Number(executing?.saved.facility_id) === facilityID) {
        lanes.push({ extraLaneModuleID: executing.saved.extraLaneModuleID, endMs: executing.endMs });
      }
    }
    return lanes;
  }
  function readMapStorageAssignments(facilityID: number, fitted: boolean, characterID: number, at: number) {
    const assignments: Array<{ sourceIDs: number[]; destinationID: number | null; active: boolean; extraLaneModuleID?: number }> = [];
    const laneLimit = fitted ? 1 : maxLanes;
    for (let laneID = 1; laneID <= laneLimit; laneID += 1) {
      const job = read(jobKey(facilityID, laneID));
      if (!hasPendingJob(job) || job.facility_id !== facilityID || job.character_id !== characterID) continue;
      assignments.push({
        sourceIDs: Array.isArray(job.mapStorageSourceIDs) ? job.mapStorageSourceIDs : [],
        destinationID: job.destination_flag_id === SMART_STORAGE_FLAG ? job.destination_id : null,
        active: Boolean(getExecutingWork(facilityID, laneID, at, false, true, job)),
        extraLaneModuleID: job.extraLaneModuleID,
      });
    }
    return assignments;
  }
  return { forFacility, getActiveJob, getActiveFittedWorkStart, getExecutingWorkLanes, hasPoweredOverclockedWork,
    readMapStorageAssignments };
}

function createDigitalChemistry3712181Runtime(options: Record<string, any> = {}) {
  return createFacilityChemistryRuntime(options, false);
}

function createDigitalChemistry3767371Runtime(options: Record<string, any> = {}) {
  return createFacilityChemistryRuntime(options, true);
}

let singleton;
function getDigitalChemistry3712181Runtime() {
  return singleton ??= createDigitalChemistry3712181Runtime();
}

let targetSingleton;
function getDigitalChemistry3767371Runtime() {
  return targetSingleton ??= createDigitalChemistry3767371Runtime();
}
function getConfiguredDigitalChemistryRuntime() {
  return isRaspBerth3767371Profile() ? getDigitalChemistry3767371Runtime() : getDigitalChemistry3712181Runtime();
}

function getActiveFittedChemistryWorkStart(facilityID: number, at: number) {
  return getConfiguredDigitalChemistryRuntime().getActiveFittedWorkStart(facilityID, at);
}
function hasPoweredOverclockedChemistryWork(facilityID: number, at: number) {
  try {
    return getConfiguredDigitalChemistryRuntime().hasPoweredOverclockedWork(facilityID, at);
  } catch {
    // A temperature sample must still process the base hull heat and cooling.
    return false;
  }
}

function listSmartAssemblyFittedChemistryStorage(session, assemblyID: number, moduleID: number, storageID: number) {
  return getConfiguredDigitalChemistryRuntime().forFacility(session, moduleID, { assemblyID })
    .getStorageInventory(storageID);
}
function configuredFacilityBuild(typeID: number) {
  const config = require("../../config");
  if (isRaspBerth3767371Profile(config)) {
    return Object.hasOwn(chemistry3767371Catalog.facilities, typeID) ? RASP_BERTH_BUILD : null;
  }
  if (config.clientCompatibilityProfile === "frontier" && Number(config.clientBuild) === 3712181 &&
      Object.hasOwn(chemistry3712181Catalog.facilities, typeID)) return 3712181;
  return null;
}
function isDigitalChemistryFacilityType(typeID: number) {
  return configuredFacilityBuild(typeID) !== null;
}
function configuredFacilityRuntime(typeID: number, readOnly = false) {
  const build = configuredFacilityBuild(typeID);
  if (build === null) return null;
  const target = build === RASP_BERTH_BUILD;
  if (!readOnly) return target ? getDigitalChemistry3767371Runtime() : getDigitalChemistry3712181Runtime();
  const runtime = target ? targetSingleton : singleton;
  if (runtime) return runtime;
  if (!require("../../gameStore").tableExists(TABLE)) return null;
  return target
    ? targetSingleton = createDigitalChemistry3767371Runtime({ initializeTable: false })
    : singleton = createDigitalChemistry3712181Runtime({ initializeTable: false });
}
function getActiveDigitalChemistryJobForFacility(item, extraLaneModuleID?: number, options: { readOnly?: boolean } = {}) {
  const facilityID = Number(item?.itemID);
  if (!Number.isSafeInteger(facilityID) || facilityID <= 0) return null;
  return configuredFacilityRuntime(Number(item.typeID), options.readOnly)?.getActiveJob(facilityID, extraLaneModuleID) ?? null;
}
function getExecutingDigitalChemistryLanes(item, at: number, readOnly = false) {
  const facilityID = Number(item?.itemID);
  if (!Number.isSafeInteger(facilityID) || facilityID <= 0) return [];
  return configuredFacilityRuntime(Number(item.typeID), readOnly)?.getExecutingWorkLanes(facilityID, Number(item.categoryID) === 7, at, readOnly) ?? [];
}
function readDigitalChemistryMapStorageAssignments(item, characterID: number, at: number) {
  const facilityID = Number(item?.itemID);
  if (!Number.isSafeInteger(facilityID) || facilityID <= 0) return [];
  return configuredFacilityRuntime(Number(item.typeID), true)?.readMapStorageAssignments(
    facilityID, Number(item.categoryID) === 7, characterID, at) ?? [];
}
const webJobStates = { [RUNNING]: "RUNNING", [DISCONTINUING]: "DISCONTINUING",
  [COMPLETING]: "AWAITING_COLLECTION", [STOPPED]: "SETTLED" };

function* read3767371WebJobLanes(facilityID: number) {
  const repo = require("../../gameStore").tableExists(TABLE) ? require("../../gameStore/tableRepository")
    .createTableRepository("service:frontier-economy", { strict: true }) : null;
  for (let id = 1; id <= MAX_JOB_LANES; id += 1) {
    yield { id, saved: repo && readJobRecord(repo, jobStoreKey(`${RASP_BERTH_BUILD}:`, facilityID, id)) };
  }
}

function isOwn3767371WebJob(saved, facilityID: number, characterID: number) {
  return saved?.character_id === characterID && saved?.facility_id === facilityID &&
    Number.isSafeInteger(saved.recipe_job_id) && saved.recipe_job_id > 0 &&
    Number.isSafeInteger(saved.recipe_id) && saved.recipe_id > 0 && Object.hasOwn(webJobStates, saved.state);
}

// Keep already recorded jobs discoverable after Chemistry admission is disabled.
function hasDigitalChemistry3767371Job(facilityID: number, characterID: number) {
  for (const { saved } of read3767371WebJobLanes(facilityID)) {
    if (isOwn3767371WebJob(saved, facilityID, characterID)) return true;
  }
  return false;
}

// Read persisted jobs without starting timers or advancing expired work.
function readDigitalChemistry3767371Facility(facility, characterID: number, online: boolean, shipID: number) {
  const catalog = chemistry3767371Catalog;
  const { itemID: facilityID, typeID } = facility;
  const assignments = catalog.facilities[typeID];
  if (!assignments) return null;

  const admissionEnabled = admits3767371Work(typeID, facility);
  const { isPortableAssemblyType } = require("./deploymentRuntime");
  const { configuredLaneCountForType } = require("./industryRuntime");
  const { readSmartAssemblyChemistryLaneEffect, readSmartAssemblyOptionalInputModuleIDs } = require("./smartAssemblyFittingRuntime");
  const baseCount = isPortableAssemblyType(typeID) ? 1 : configuredLaneCountForType(typeID);
  const extraLane = baseCount < MAX_JOB_LANES && Boolean(
    readSmartAssemblyChemistryLaneEffect(facility, { readOnly: true })?.moduleItemID,
  );
  const enabledCount = admissionEnabled ? baseCount + Number(extraLane) : 0;
  const projectMaterials = (rows, side: "consumed" | "quantity") => Object.entries<any>(rows || {})
    .flatMap(([index, row]) => Number.isSafeInteger(row?.type_id) && row.type_id > 0 &&
      Number.isFinite(row[side]) && row[side] >= 0 ? [{ index: Number(index), typeID: String(row.type_id),
        quantity: row[side] }] : []);
  const projectOptionalInputs = rows => Array.isArray(rows) ? rows.flatMap(row =>
    [row?.module_item_id, row?.item_id, row?.type_id].every(id => Number.isSafeInteger(id) && id > 0) &&
      Number.isFinite(row.quantity) && row.quantity > 0 ? [{
        moduleItemID: String(row.module_item_id), itemID: String(row.item_id),
        typeID: String(row.type_id), quantity: row.quantity,
      }] : []) : [];
  const lanes = [];
  const ownRecipeIDs = new Set<number>();
  for (const { id, saved } of read3767371WebJobLanes(facilityID)) {
    const own = isOwn3767371WebJob(saved, facilityID, characterID);
    if (own) ownRecipeIDs.add(saved.recipe_id);
    const enabled = id <= enabledCount;
    const occupied = hasPendingJob(saved);
    if (!enabled && !occupied && !own) continue;
    const plan = own ? saved.frozen_plan : null;
    const optionalInputs = projectOptionalInputs(plan?.optional_inputs);
    lanes.push({ lane_id: id, enabled, occupied, can_use: online && enabled && (!occupied || Boolean(own)),
      job: own ? { recipe_job_id: String(saved.recipe_job_id), recipe_id: String(saved.recipe_id),
        state: webJobStates[saved.state], start_time: saved.start_time, end_time: saved.end_time,
        completed_time: saved.completed_time ?? null, discontinued_time: saved.discontinued_time ?? null,
        inputs: projectMaterials(plan?.inputs, "consumed"),
        outputs: projectMaterials(plan?.outputs, "quantity"),
        ...(optionalInputs.length ? { optionalInputs,
          optionalStats: Array.isArray(plan.optional_stats) ? plan.optional_stats : [] } : {}),
      } : null });
  }
  if (!admissionEnabled && !lanes.length) return null;

  const projectSlot = ({ index, typeID, quantity }) => ({ index, typeID: typeID == null ? null : String(typeID), quantity });
  const recipes = catalog.recipes.filter(({ recipe_id }) =>
    (admissionEnabled && Object.hasOwn(assignments, recipe_id)) || ownRecipeIDs.has(recipe_id),
  ).map(recipe => ({ id: String(recipe.recipe_id), name: recipe.name, runTime: recipe.duration,
    maxMultiplier: assignments[recipe.recipe_id] ?? null,
    inputs: recipe.inputs.map(projectSlot), outputs: recipe.outputs.map(projectSlot),
  }));
  const optionalInputSlots = online && admissionEnabled
    ? readSmartAssemblyOptionalInputModuleIDs(facility, { readOnly: true }).map(id => ({ moduleItemID: String(id) }))
    : [];
  const inventory = require("../inventory/itemStore");
  const optionalInputItems = optionalInputSlots.length
    ? inventory.listContainerItems(characterID, shipID, inventory.ITEM_FLAGS.CARGO_HOLD, { readOnly: true }).flatMap(item => {
      const material = optionalInputMaterial(catalog, item);
      return material ? [{
        itemID: String(item.itemID), typeID: String(material.type_id),
        quantity: material.quantity, quantityKind: material.quantity_kind,
      }] : [];
    }) : [];
  return { admissionEnabled, lanes, recipes, optionalInputSlots, optionalInputItems };
}
module.exports = { createDigitalChemistry3712181Runtime, getDigitalChemistry3712181Runtime,
  createDigitalChemistry3767371Runtime, getDigitalChemistry3767371Runtime,
  getConfiguredDigitalChemistryRuntime, isDigitalChemistryFacilityType,
  getActiveDigitalChemistryJobForFacility, getActiveFittedChemistryWorkStart, getExecutingDigitalChemistryLanes,
  hasPoweredOverclockedChemistryWork, listSmartAssemblyFittedChemistryStorage, readDigitalChemistryMapStorageAssignments,
  admits3767371Work, hasDigitalChemistry3767371Job, readDigitalChemistry3767371Facility };
