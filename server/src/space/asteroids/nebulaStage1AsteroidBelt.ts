const RESOURCE_FIELD_SOURCE = "nebulaStage1Voxel";

export function isNebulaStage1AsteroidBelt(belt): boolean {
  return belt?.resourceFieldSource === RESOURCE_FIELD_SOURCE;
}

export function stageVisibleAsteroidBelts<T>(belts: T[]): T[] {
  if (!belts.some(isNebulaStage1AsteroidBelt)) return belts;
  const { isNebulaStage1VoxelMiningEnabled } = require("../../services/mining/nebulaVoxelMining3712181");
  return isNebulaStage1VoxelMiningEnabled() ? belts : belts.filter(belt => !isNebulaStage1AsteroidBelt(belt));
}
