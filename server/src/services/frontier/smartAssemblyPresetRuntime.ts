import { randomUUID } from "node:crypto";
import {
  commitSmartAssemblyFittingDraft,
  planSmartAssemblyFittingDraft,
  resolveSmartAssemblyFittingHost,
} from "./smartAssemblyFittingRuntime";
import { runWithSuiAssemblyState } from "./suiAssemblyState";
import { getAssemblyRelocationState } from "./smartAssemblyRelocationState";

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
    moduleCount: modules.length,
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
  const composition = buildCanonicalComposition(state, layout.template);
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

function buildPresetPlan(host: FittingHost, preset) {
  if (!preset) return failure("PRESET_NOT_FOUND", "item_unavailable");
  if (!fingerprintMatches(preset, host)) return failure("PRESET_SDE_STALE");
  const { composition } = preset;
  if (preset.schemaVersion !== CREATION_PRESET_SCHEMA_VERSION ||
    preset.compositionHash !== hashValue(composition) ||
    !Array.isArray(composition.interiorModules) || !Array.isArray(composition.hardpoints) ||
    composition.hardpoints.length > 0 || composition.interiorModules.some(descriptor =>
      !descriptor || !Object.hasOwn(host.layout.modules, descriptor.typeID) ||
      ![descriptor.typeID, descriptor.partID, descriptor.x, descriptor.y, descriptor.z,
        descriptor.rotationX, descriptor.rotationY, descriptor.rotationZ].every(Number.isSafeInteger))) {
    return failure("PRESET_INVALID");
  }

  const { characterID, item, ship, state } = host;
  const cargo = inventory.listContainerItems(characterID, ship.itemID, inventory.ITEM_FLAGS.CARGO_HOLD);
  const cargoModules = cargo.filter(candidate => candidate.categoryID === 7 &&
    (candidate.chemistryVariant == null || Number.isSafeInteger(candidate.chemistryVariant.quantity) &&
      candidate.chemistryVariant.quantity > 0));
  const positions = new Map(state.interiorPlacements.map(point => [point.itemID, point]));
  const used = new Set<number>();
  const descriptors = composition.interiorModules;
  const exact = descriptors.map(descriptor => takeCandidate(state.modules, used, candidate =>
    candidate.typeID === descriptor.typeID && placementMatches(positions.get(candidate.itemID), descriptor)));
  const additions = [];
  const placements = [];
  const missing = [];
  descriptors.forEach((descriptor, index) => {
    if (exact[index]) return;
    const fitted = takeCandidate(state.modules, used, candidate => candidate.typeID === descriptor.typeID);
    if (fitted) {
      placements.push({ op: "move", itemID: fitted.itemID, ...draftPlacement(descriptor) });
      return;
    }
    const candidate = takeCandidate(cargoModules, used, item => item.typeID === descriptor.typeID);
    if (candidate) {
      additions.push({ itemID: candidate.itemID, sourceItemID: candidate.itemID, typeID: candidate.typeID });
      placements.push({ op: "add", itemID: candidate.itemID, typeID: candidate.typeID, ...draftPlacement(descriptor) });
    } else {
      missing.push({ typeID: descriptor.typeID });
    }
  });
  const removals = state.modules.filter(module => !used.has(module.itemID));
  const draft = [...removals.map(({ itemID }) => ({ op: "remove", itemID })), ...placements];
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
  const planHash = hashValue({ shipID: ship.itemID, assemblyID: item.itemID, revision: state.revision,
    relocationRevision: getAssemblyRelocationState(item).revision,
    fingerprint: host.layout.fingerprint, presetRevision: preset.revision, compositionHash: preset.compositionHash,
    state, draft, cargoState });
  return { success: true as const, diagnostics: [], data, draft, planHash };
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
    return await runWithSuiAssemblyState(assemblyID, () => {
      const host = resolveSmartAssemblyFittingHost(session, assemblyID, { requireOffline: true });
      if (host.success === false) return failure(host.errorMsg, "item_unavailable");
      const preset = getCreationPreset(ownerID, presetID, presetScope(host.data));
      const plan = buildPresetPlan(host.data, preset);
      if (plan.success === false) return plan;
      const token = randomUUID();
      const expiresAtMs = expiryTime();
      previews.set(assemblyID, { token, expiresAtMs, ownerID, presetID, presetRevision: preset.revision,
        revision: plan.data.revision, draft: plan.draft, planHash: plan.planHash });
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
  const result = await commitSmartAssemblyFittingDraft(session, assemblyID, preview.draft, preview.revision, host => {
    if (preview.expiresAtMs <= Date.now()) return failure("PRESET_PREVIEW_TOKEN_INVALID");
    preset = getCreationPreset(ownerID, presetID, presetScope(host));
    if (!preset || preset.revision !== preview.presetRevision) return failure("PRESET_REVISION_CHANGED");
    const plan = buildPresetPlan(host, preset);
    return plan.success && plan.planHash === preview.planHash ? null : failure("PRESET_PREVIEW_STALE");
  });
  return result.success ? { ...result, data: { ...result.data, preset, changed: preview.draft.length > 0 } } : result;
}
