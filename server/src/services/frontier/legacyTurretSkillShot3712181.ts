import { isLegacyCreationTurretType } from "./legacyCreationBoxes3712181";

const catalog = require("./data/legacyCreationBoxes3712181.json") as {
  build: number;
  legacy_mining_turret_type_ids: number[];
  legacy_ammoless_mining_turret_type_ids: number[];
  legacy_disintegrator_turret_type_ids: number[];
};

const miningTurretTypeIDs = new Set(catalog.legacy_mining_turret_type_ids);
const ammolessMiningTypeIDs = new Set(catalog.legacy_ammoless_mining_turret_type_ids);
const disintegratorTurretTypeIDs = new Set(catalog.legacy_disintegrator_turret_type_ids);
const legacySingleShotEffects = new Set([10, 34, 8037]);
const MINING_LASER_EFFECT_ID = 67;
const DISINTEGRATOR_EFFECT_ID = 6995;

export function getLegacyTurretSkillShotProfile(typeID: number) {
  if (!isLegacyCreationTurretType(typeID)) return null;
  const config = require("../../config");
  if (Number(config.clientBuild) !== catalog.build || config.clientCompatibilityProfile !== "frontier") return null;

  const { getTypeEffectRecords } = require("../fitting/liveFittingState");
  const mining = miningTurretTypeIDs.has(typeID);
  const disintegrator = disintegratorTurretTypeIDs.has(typeID);
  const heldEffectID = mining ? MINING_LASER_EFFECT_ID : disintegrator ? DISINTEGRATOR_EFFECT_ID : 0;
  const effect = getTypeEffectRecords(typeID).find(record => heldEffectID
    ? record.effectID === heldEffectID : legacySingleShotEffects.has(record.effectID));
  if (!effect) return null;

  return {
    legacy: true,
    mining,
    disintegrator,
    requiresCharge: !ammolessMiningTypeIDs.has(typeID),
    mode: heldEffectID ? "held_beam" : "single_shot",
    fireDelayMs: 0,
    spoolUpMs: 0,
    activationEffectID: effect.effectID,
  };
}
