import type { Vector3 } from "./types";

const { canEntitiesInteractLocally } = require("./destiny/identity/interactionScope");
const {
  canEntitiesCollide,
  findSweptEntityCollision,
  getEntityCollisionBroadphaseRadius,
  getEntityCollisionRadius,
  getSceneCollisionCandidates,
} = require("./destiny/simulation/collisions");

export const RELOCATION_RANGE_METERS = 2_500;

function finiteVector(value: unknown): Vector3 | null {
  if (!value || typeof value !== "object") return null;
  const { x, y, z } = value as Vector3;
  return Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(z)
    ? { x, y, z }
    : null;
}

function distance(left: Vector3, right: Vector3): number {
  return Math.hypot(left.x - right.x, left.y - right.y, left.z - right.z);
}

export function validateSmartAssemblyRelocationFootprint(
  scene: any, assembly: any, source: Vector3, destination: Vector3, footprintRadius: number,
) {
  const movingRadius = Math.max(footprintRadius, getEntityCollisionRadius(assembly),
    getEntityCollisionBroadphaseRadius(assembly));
  if (!Number.isFinite(movingRadius) || movingRadius <= 0) {
    return { success: false as const, errorMsg: "ASSEMBLY_RELOCATION_INVALID_POSE" };
  }
  for (const candidate of getSceneCollisionCandidates(scene)) {
    if (!canEntitiesCollide(assembly, candidate, { ignoreBubble: true }) ||
        !canEntitiesInteractLocally(assembly, candidate)) continue;
    const obstacle = finiteVector(candidate.position);
    if (obstacle && findSweptEntityCollision(
      assembly, candidate, source, destination, obstacle, obstacle, { movingRadius },
    )) {
      return { success: false as const, errorMsg: "ASSEMBLY_PLACEMENT_OCCUPIED" };
    }
  }
  return { success: true as const, footprintRadius: movingRadius };
}

function validateSmartAssemblyRelocationGeometry(
  scene: any,
  ship: any,
  assembly: any,
  requestedDestination?: unknown,
  footprintRadius = 0,
) {
  if (typeof scene?.getPublicGridClusterKeyForPosition !== "function" ||
      !ship || !assembly || ship.mode === "WARP" || ship.pendingWarp || ship.pendingDock) {
    return { success: false as const, errorMsg: "ASSEMBLY_RELOCATION_NOT_IN_SPACE" };
  }

  const shipPosition = finiteVector(ship.position);
  const source = finiteVector(assembly.position);
  const destination = requestedDestination === undefined
    ? undefined
    : finiteVector(requestedDestination);
  if (!shipPosition || !source || destination === null) {
    return { success: false as const, errorMsg: "ASSEMBLY_RELOCATION_INVALID_POSE" };
  }

  // The bounding sphere also covers the envelope while yaw, pitch and roll change.
  const movingRadius = Math.max(footprintRadius, getEntityCollisionRadius(assembly),
    getEntityCollisionBroadphaseRadius(assembly));
  if (!Number.isFinite(movingRadius) || movingRadius <= 0) {
    return { success: false as const, errorMsg: "ASSEMBLY_RELOCATION_INVALID_POSE" };
  }

  const sourceGrid = scene.getPublicGridClusterKeyForPosition(source);
  if (!sourceGrid ||
      scene.getPublicGridClusterKeyForPosition(shipPosition) !== sourceGrid ||
      (destination && scene.getPublicGridClusterKeyForPosition(destination) !== sourceGrid) ||
      !canEntitiesInteractLocally(ship, assembly)) {
    return { success: false as const, errorMsg: "ASSEMBLY_RELOCATION_NOT_IN_GRID" };
  }

  // Large hulls use surface reach so the pilot can stay outside the collision envelope.
  const reach = RELOCATION_RANGE_METERS + (movingRadius >= RELOCATION_RANGE_METERS ? movingRadius : 0);
  if (distance(shipPosition, source) > reach ||
      (destination && (distance(shipPosition, destination) > reach ||
        distance(source, destination) > RELOCATION_RANGE_METERS))) {
    return { success: false as const, errorMsg: "ASSEMBLY_RELOCATION_OUT_OF_RANGE" };
  }

  if (destination) {
    const footprint = validateSmartAssemblyRelocationFootprint(scene, assembly, source, destination, movingRadius);
    if (footprint.success === false) return footprint;
  }

  return { success: true as const, data: { source, destination, footprintRadius: movingRadius } };
}

export { validateSmartAssemblyRelocationGeometry };
