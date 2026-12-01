import {
  readRealizedSmartAssembly,
  readRealizedSmartAssemblyFittedItems,
} from "./smartAssemblyFittingRuntime";
import { readInstalledCycleController } from "./digitalChemistry3712181Hardpoints";
import { isAssemblyRelocationSuspended } from "./smartAssemblyRelocationState";
import { readSmartAssemblyProductionActivity } from "./smartAssemblyProductionActivity";

const config = require("../../config");
const inventory = require("../inventory/itemStore");
const deployment = require("./deploymentRuntime");
const fitting = require("../fitting/liveFittingState");
const smartTurretRuntime = require("./smartTurretRuntime");
const {
  buildCreationShipAttributeModifierEntries,
  CREATION_ONLINE_EFFECT_ID,
  isCreationModuleOnline,
} = require("./creationRuntime");

const ATTRIBUTE_MASS = 4;
const ATTRIBUTE_SIGNATURE_EM = 6094;
const ATTRIBUTE_ONLINE_EM = 6127;
const ATTRIBUTE_RUNNING_EM = 6128;
const SPECIFICATION_ONLINE_EM = 118;
const SPECIFICATION_RUNNING_EM = 119;
const DOGMA_MOD_ADD = 2;
const DEFAULT_SIGNATURE_EM = 100;
// In 6094 units. One percent of the neutral EM signature.
const MINIMUM_ONLINE_SIGNATURE_EM = 1;
const TURRET_TRACKING_SIGNATURE_EM = 10;
const TURRET_TRACKING_HEAT_RATE = 10;
const TURRET_FIRING_HEAT_RATE = 20;

function readMassKg(item, attributes) {
  const mass = attributes[ATTRIBUTE_MASS];
  if (Number.isFinite(mass) && mass > 0) return mass;
  const authoredMass = inventory.getItemMetadata(item.typeID).mass;
  return Number.isFinite(authoredMass) && authoredMass > 0 ? authoredMass : 0;
}

function fittedModuleEmBonus(moduleItem, attributes, running: boolean) {
  const properties = moduleItem.chemistryVariant?.properties;
  const bonus = properties?.[SPECIFICATION_ONLINE_EM] ?? attributes[ATTRIBUTE_ONLINE_EM];
  if (!Number.isFinite(bonus) || bonus <= 0) return 0;
  const multiplier = properties?.[SPECIFICATION_RUNNING_EM] ?? attributes[ATTRIBUTE_RUNNING_EM];
  return running && Number.isFinite(multiplier) && multiplier > 0 ? bonus * multiplier : bonus;
}

export function resolveSmartAssemblySignatureInputs(entity, wallNowMs = Date.now(), simNowMs = wallNowMs) {
  if (entity?.kind !== "deployable" || entity.assembly_status === undefined ||
      config.clientCompatibilityProfile !== "frontier" || ![3712181, 3767371].includes(Number(config.clientBuild))) return null;
  const item = inventory.findItemById(entity.itemID);
  if (!item || item.typeID !== entity.typeID || item.locationID !== entity.systemID) return null;
  const construction = readRealizedSmartAssembly(item);
  if (!construction || deployment.getBuildDefinition(item.typeID)?.assemblyTypeID !== item.typeID) return null;

  const online = construction.assemblyStatus === deployment.ASSEMBLY_STATUS_ONLINE &&
    construction.activationCompleteAtMs === 0;
  const modules = readRealizedSmartAssemblyFittedItems(item);
  const activity = readSmartAssemblyProductionActivity(item, modules, online, wallNowMs);
  const turretActivity = online && !isAssemblyRelocationSuspended(item)
    ? smartTurretRuntime.readSmartTurretSignatureActivity(entity, simNowMs)
    : null;
  const hullAttributes = fitting.buildEffectiveItemAttributeMap(item);
  const signatureEm = hullAttributes[ATTRIBUTE_SIGNATURE_EM];
  const attributes = {
    [ATTRIBUTE_MASS]: readMassKg(item, hullAttributes),
    [ATTRIBUTE_SIGNATURE_EM]: Number.isFinite(signatureEm) ? signatureEm : DEFAULT_SIGNATURE_EM,
  };
  const modifierSources = online ? modules : modules.filter(moduleItem =>
    !fitting.getTypeDogmaEffects(moduleItem.typeID).has(CREATION_ONLINE_EFFECT_ID));
  const modifiers = buildCreationShipAttributeModifierEntries(modifierSources).filter(entry =>
    entry.modifiedAttributeID === ATTRIBUTE_MASS ||
    (online && entry.modifiedAttributeID === ATTRIBUTE_SIGNATURE_EM));
  for (const moduleItem of modules) {
    const moduleAttributes = fitting.buildEffectiveItemAttributeMap(moduleItem);
    attributes[ATTRIBUTE_MASS] += readMassKg(moduleItem, moduleAttributes);
    const controller = readInstalledCycleController(moduleItem);
    if (controller) {
      attributes[ATTRIBUTE_MASS] += readMassKg(controller, fitting.buildEffectiveItemAttributeMap(controller));
    }
    if (!online || !isCreationModuleOnline(moduleItem)) continue;
    const bonus = fittedModuleEmBonus(moduleItem, moduleAttributes, activity.activeModuleIDs.has(moduleItem.itemID));
    if (bonus > 0) {
      modifiers.push({
        modifiedAttributeID: ATTRIBUTE_SIGNATURE_EM,
        operation: DOGMA_MOD_ADD,
        value: bonus,
        stackingPenalized: false,
      });
    }
  }
  fitting.applyModifierGroups(attributes, modifiers);
  const tracking = turretActivity?.tracking === true;
  const firing = turretActivity?.firing === true;
  return {
    online,
    massKg: Math.max(0, attributes[ATTRIBUTE_MASS]),
    signatureEm: Math.max(online ? MINIMUM_ONLINE_SIGNATURE_EM : 0, attributes[ATTRIBUTE_SIGNATURE_EM]) +
      (tracking ? TURRET_TRACKING_SIGNATURE_EM : 0),
    continuousHeat: activity.continuousHeat +
      (tracking ? TURRET_TRACKING_HEAT_RATE : 0) +
      (firing ? TURRET_FIRING_HEAT_RATE : 0),
  };
}
