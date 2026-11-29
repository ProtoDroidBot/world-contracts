import { randomUUID } from "node:crypto";
import {
  commitSmartAssemblyFittingDraft,
  planSmartAssemblyFittingDraft,
  resolveSmartAssemblyFittingHost,
  runWithSmartAssemblyFittingState,
} from "./smartAssemblyFittingRuntime";
import { getAssemblyRelocationState } from "./smartAssemblyRelocationState";
import {
  SMART_ASSEMBLY_MOBILITY_BOOSTER_LOCATOR_SET,
  SMART_ASSEMBLY_MOBILITY_ENGINE_TYPE_ID,
  SMART_ASSEMBLY_MOBILITY_THRUSTER_TYPE_ID,
} from "./smartAssemblyLayouts";

const inventory = require("../inventory/itemStore");
const { resolveSessionCharacterID } = require("./creationCompatibility");
const { moduleCells369 } = require("./creationLayoutValidation");
const { PREVIEW_TOKEN_TTL_MS, buildCanonicalComposition, buildModuleChanges, countTypes,
  hashValue, placementMatches, takeCandidate } = require("./creationPresetRuntime");
const { CREATION_PRESET_SCHEMA_VERSION, SMART_ASSEMBLY_PRESET_SCOPE, createCreationPreset,
  deleteCreationPreset, getCreationPreset, listCreationPresets, updateCreationPresetMetadata } =
  require("./creationPresetStore");

type FittingHost = Extract<ReturnType<typeof resolveSmartAssemblyFittingHost>, { success: true }>["data"];

type PresetPreview = {
  token: string;
  ownerID: number;
  presetID: string;
  presetRevision: number;
  revision: number;
  relocationRevision: number;
  planHash: string;
  draft: object[];
  expiresAtMs: number;
};

const previews = new Map<number, PresetPreview>();

function failure(reason: string, code = "invalid_post_commit_state") {
  return { success: false as const, diagnostics: [{ code, severity: "blocker", params: { reason },
    moduleItemID: null, changeOp: null }] };
}

function presetScope({ item }: FittingHost) {
  return { scope: SMART_ASSEMBLY_PRESET_SCOPE, creationTypeID: item.typeID };
}

function fingerprintMatches(preset, host: FittingHost) {
  return preset.sdeBuild === String(host.layout.build) && preset.sdeFingerprint === host.layout.fingerprint;
}

function summarizePreset(preset, host: FittingHost) {
  const modules = Array.isArray(preset.composition.interiorModules) ? preset.composition.interiorModules : [];
  const cellCount = modules.reduce((total, module) => total +
    (moduleCells369(host.layout.modules[module?.typeID])?.length ?? 0), 0);
  return { ...preset, summary: {
    moduleCount: modules.length +
      (preset.composition.hardpoints || []).filter(point => point.attachedExteriorTypeID != null).length,
    cellCount,
    sdeCompatible: fingerprintMatches(preset, host),
    schemaCompatible: preset.schemaVersion === CREATION_PRESET_SCHEMA_VERSION,
  } };
}

export function listSmartAssemblyPresets(session, assemblyID: number) {
  const host = resolveSmartAssemblyFittingHost(session, assemblyID);
  if (host.success === false) return failure(host.errorMsg, "item_unavailable");
  const presets = listCreationPresets(host.data.characterID, presetScope(host.data));
  return { success: true as const, diagnostics: [], data: {
    presets: presets.map(preset => summarizePreset(preset, host.data)),
  } };
}

export function saveSmartAssemblyPreset(session, assemblyID: number, name: string, description: string) {
  const host = resolveSmartAssemblyFittingHost(session, assemblyID);
  if (host.success === false) return failure(host.errorMsg, "item_unavailable");
  const { characterID, state, layout } = host.data;
  const composition = buildCanonicalComposition(state, layout.template, (graphicID: number) => layout.parts[graphicID]);
  if (!composition.success) return composition;
  const saved = createCreationPreset(characterID, {
    ...presetScope(host.data), name, description,
    schemaVersion: CREATION_PRESET_SCHEMA_VERSION,
    sdeBuild: String(layout.build), sdeFingerprint: layout.fingerprint,
    compositionHash: hashValue(composition.data), composition: composition.data,
  });
  return saved.success ? { success: true as const, diagnostics: [], data: summarizePreset(saved.data, host.data) }
    : failure(saved.errorMsg || "PRESET_SAVE_FAILED");
}

export function renameSmartAssemblyPreset(session, assemblyID: number, presetID: string, name: string, description?: string) {
  const host = resolveSmartAssemblyFittingHost(session, assemblyID);
  if (host.success === false) return failure(host.errorMsg, "item_unavailable");
  const changes = description === undefined ? { name } : { name, description };
  const result = updateCreationPresetMetadata(host.data.characterID, presetID, changes, presetScope(host.data));
  return result.success ? { success: true as const, diagnostics: [], data: summarizePreset(result.data, host.data) }
    : failure(result.errorMsg || "PRESET_RENAME_FAILED");
}

export function deleteSmartAssemblyPreset(session, assemblyID: number, presetID: string) {
  const host = resolveSmartAssemblyFittingHost(session, assemblyID);
  if (host.success === false) return failure(host.errorMsg, "item_unavailable");
  const result = deleteCreationPreset(host.data.characterID, presetID, presetScope(host.data));
  return result.success ? { success: true as const, diagnostics: [], data: result.data }
    : failure(result.errorMsg || "PRESET_DELETE_FAILED");
}

function draftPlacement(descriptor) {
  return { partID: descriptor.partID,
    position: { x: descriptor.x, y: descriptor.y, z: descriptor.z },
    rotation: { x: descriptor.rotationX, y: descriptor.rotationY, z: descriptor.rotationZ } };
}

function validPresetHardpoints(composition, layout) {
  const engines = composition.interiorModules.filter(entry => entry.typeID === SMART_ASSEMBLY_MOBILITY_ENGINE_TYPE_ID);
  if (!engines.length) return !composition.hardpoints.length;
  if (!layout.mobility || engines.length !== 1) return false;
  const provider = engines[0];
  const count = layout.modules[provider.typeID].placement.hardpoints.length;
  const points = composition.hardpoints;
  return points.length === count && new Set(points.map(point => point?.providerIndex)).size === count &&
    points.every(point => point?.providerNodeID === provider.nodeID &&
      Number.isSafeInteger(point.providerIndex) && point.providerIndex >= 0 && point.providerIndex < count &&
      point.partID === 0 && point.locatorSet === SMART_ASSEMBLY_MOBILITY_BOOSTER_LOCATOR_SET &&
      point.locatorIndex === point.providerIndex &&
      (point.attachedExteriorTypeID === null || point.attachedExteriorTypeID === SMART_ASSEMBLY_MOBILITY_THRUSTER_TYPE_ID));
}

function buildPresetPlan(host: FittingHost, preset) {
  if (!preset) return failure("PRESET_NOT_FOUND", "item_unavailable");
  if (!fingerprintMatches(preset, host)) return failure("PRESET_SDE_STALE");
  const { composition } = preset;
  if (preset.schemaVersion !== CREATION_PRESET_SCHEMA_VERSION ||
    preset.compositionHash !== hashValue(composition) ||
    !Array.isArray(composition.interiorModules) || !Array.isArray(composition.hardpoints) ||
    composition.interiorModules.some(descriptor =>
      !descriptor || !Object.hasOwn(host.layout.modules, descriptor.typeID) ||
      host.layout.modules[descriptor.typeID].placement?.compatible_hardpoints ||
      ![descriptor.typeID, descriptor.partID, descriptor.x, descriptor.y, descriptor.z,
        descriptor.rotationX, descriptor.rotationY, descriptor.rotationZ].every(Number.isSafeInteger)) ||
    !validPresetHardpoints(composition, host.layout)) {
    return failure("PRESET_INVALID");
  }

  const { characterID, item, ship, state } = host;
  const cargo = inventory.listContainerItems(characterID, ship.itemID, inventory.ITEM_FLAGS.CARGO_HOLD);
  const cargoModules = cargo.filter(candidate => candidate.categoryID === 7 &&
    (candidate.chemistryVariant == null || Number.isSafeInteger(candidate.chemistryVariant.quantity) &&
      candidate.chemistryVariant.quantity > 0));
  const positions = new Map(state.interiorPlacements.map(point => [point.itemID, point]));
  const selectedByNode = new Map<string, number>();
  const used = new Set<number>();
  const descriptors = composition.interiorModules;
  const exact = descriptors.map(descriptor => takeCandidate(state.modules, used, candidate =>
    candidate.typeID === descriptor.typeID && placementMatches(positions.get(candidate.itemID), descriptor)));
  const additions = [];
  const placements = [];
  const missing = [];
  descriptors.forEach((descriptor, index) => {
    if (exact[index]) {
      selectedByNode.set(descriptor.nodeID, exact[index].itemID);
      return;
    }
    const fitted = takeCandidate(state.modules, used, candidate => candidate.typeID === descriptor.typeID);
    if (fitted) {
      selectedByNode.set(descriptor.nodeID, fitted.itemID);
      placements.push({ op: "move", itemID: fitted.itemID, ...draftPlacement(descriptor) });
      return;
    }
    const candidate = takeCandidate(cargoModules, used, item => item.typeID === descriptor.typeID);
    if (candidate) {
      selectedByNode.set(descriptor.nodeID, candidate.itemID);
      additions.push({ itemID: candidate.itemID, sourceItemID: candidate.itemID, typeID: candidate.typeID });
      placements.push({ op: "add", itemID: candidate.itemID, typeID: candidate.typeID, ...draftPlacement(descriptor) });
    } else {
      missing.push({ typeID: descriptor.typeID });
    }
  });
  const installedByID = new Map<number, any>(state.modules.map(module => [module.itemID, module]));
  const mounted = state.hardpoints.filter(point => point.attachedItemID != null);
  const wanted = composition.hardpoints.flatMap(point => {
    const provider = selectedByNode.get(point.providerNodeID);
    return provider && point.attachedExteriorTypeID != null ? [{
      interiorItemID: provider, hardpointIndex: point.providerIndex, typeID: point.attachedExteriorTypeID,
    }] : [];
  });
  const pending = wanted.filter(slot => {
    const current = mounted.find(point => point.interiorItemID === slot.interiorItemID &&
      point.hardpointIndex === slot.hardpointIndex);
    if (current && installedByID.get(current.attachedItemID)?.typeID === slot.typeID) {
      used.add(current.attachedItemID);
      return false;
    }
    return true;
  });
  const attachments = [];
  for (const slot of pending) {
    const recycled = mounted.find(point => !used.has(point.attachedItemID) &&
      installedByID.get(point.attachedItemID)?.typeID === slot.typeID);
    if (recycled) {
      used.add(recycled.attachedItemID);
      attachments.push({ op: "move_attach", attachedItemID: recycled.attachedItemID, ...slot });
      continue;
    }
    const candidate = takeCandidate(cargoModules, used, item => item.typeID === slot.typeID);
    if (candidate) {
      additions.push({ itemID: candidate.itemID, sourceItemID: candidate.itemID, typeID: candidate.typeID });
      attachments.push({ op: "attach", attachedItemID: candidate.itemID, ...slot });
    } else {
      missing.push({ typeID: slot.typeID });
    }
  }
  const removals = state.modules.filter(module => !used.has(module.itemID));
  const mountedIDs = new Set(mounted.map(point => point.attachedItemID));
  // Clear unused exterior modules before removing their providers.
  const draft = [
    ...removals.filter(({ itemID }) => mountedIDs.has(itemID)).map(({ itemID }) => ({ op: "detach", attachedItemID: itemID })),
    ...removals.filter(({ itemID }) => !mountedIDs.has(itemID)).map(({ itemID }) => ({ op: "remove", itemID })),
    ...placements,
    ...attachments,
  ];
  const data = { assemblyID: item.itemID, revision: state.revision, preset: summarizePreset(preset, host),
    additions: countTypes(additions), removals: countTypes(removals), missing: countTypes(missing), moduleChanges: [] };
  if (missing.length > 0) return { ...failure("PRESET_COMPONENTS_MISSING", "item_unavailable"), data };

  const planned = planSmartAssemblyFittingDraft(host, draft, state.revision);
  if (planned.success === false) return { ...planned, data };
  const desired = planned.data.staged.state;
  const desiredState = { ...desired, modules: desired.modules.map(module => ({ ...module, sourceItemID: module.itemID })) };
  data.moduleChanges = buildModuleChanges(state, desiredState, state.modules, additions, removals);

  // Bind the token to the same ship, fitted modules and cargo rows used in the preview.
  const cargoState = cargo.map(candidate => [candidate.itemID, candidate.typeID, candidate.singleton,
    candidate.stacksize, candidate.chemistryVariant ?? null]).sort(([left], [right]) => left - right);
  const relocationRevision = getAssemblyRelocationState(item).revision;
  const planHash = hashValue({ shipID: ship.itemID, assemblyID: item.itemID, revision: state.revision,
    relocationRevision,
    fingerprint: host.layout.fingerprint, presetRevision: preset.revision, compositionHash: preset.compositionHash,
    state, draft, cargoState });
  return { success: true as const, diagnostics: [], data, draft, planHash, relocationRevision };
}

function expiryTime() {
  const now = Date.now();
  for (const [assemblyID, preview] of previews) if (preview.expiresAtMs <= now) previews.delete(assemblyID);
  return now + PREVIEW_TOKEN_TTL_MS;
}

export async function previewSmartAssemblyPreset(session, assemblyID: number, presetID: string) {
  const ownerID = resolveSessionCharacterID(session);
  if (!ownerID || inventory.findItemById(assemblyID)?.ownerID !== ownerID) return failure("ASSEMBLY_ACCESS_DENIED", "item_unavailable");
  try {
    return await runWithSmartAssemblyFittingState(assemblyID, () => {
      const host = resolveSmartAssemblyFittingHost(session, assemblyID, { requireOffline: true });
      if (host.success === false) return failure(host.errorMsg, "item_unavailable");
      const preset = getCreationPreset(ownerID, presetID, presetScope(host.data));
      const plan = buildPresetPlan(host.data, preset);
      if (plan.success === false) return plan;
      const token = randomUUID();
      const expiresAtMs = expiryTime();
      previews.set(assemblyID, { token, expiresAtMs, ownerID, presetID, presetRevision: preset.revision,
        revision: plan.data.revision, relocationRevision: plan.relocationRevision, draft: plan.draft, planHash: plan.planHash });
      return { success: true as const, diagnostics: [], data: { ...plan.data, previewToken: token, expiresAtMs } };
    });
  } catch (error) {
    return failure(error.code || "ASSEMBLY_STATE_UNAVAILABLE");
  }
}

export async function applySmartAssemblyPreset(session, assemblyID: number, presetID: string, previewToken: string) {
  const ownerID = resolveSessionCharacterID(session);
  const preview = previews.get(assemblyID);
  if (!ownerID || !preview || preview.expiresAtMs <= Date.now() || preview.ownerID !== ownerID ||
      preview.presetID !== presetID || preview.token !== previewToken) return failure("PRESET_PREVIEW_TOKEN_INVALID");

  previews.delete(assemblyID);
  let preset;
  const result = await commitSmartAssemblyFittingDraft(
    session, assemblyID, preview.draft, preview.revision, preview.relocationRevision,
    host => {
      if (preview.expiresAtMs <= Date.now()) return failure("PRESET_PREVIEW_TOKEN_INVALID");
      preset = getCreationPreset(ownerID, presetID, presetScope(host));
      if (!preset || preset.revision !== preview.presetRevision) return failure("PRESET_REVISION_CHANGED");
      const plan = buildPresetPlan(host, preset);
      return plan.success && plan.planHash === preview.planHash ? null : failure("PRESET_PREVIEW_STALE");
    },
  );
  return result.success ? { ...result, data: { ...result.data, preset, changed: preview.draft.length > 0 } } : result;
}
