const { validateCreationTemplateLayout } = require("./creationLayoutValidation");

type Placement = {
  part_id: number;
  position: [number, number, number];
  rotation: [number, number, number];
};

type InteriorModule = Placement & {
  type_id: number;
  hardpoints: unknown[];
};

const candidate = require("./data/reflexCreation3712181.json") as {
  build: number;
  revision: number;
  template: { _key: number; interior_modules: InteriorModule[] };
  parts: Record<number, unknown>;
  legacyLayout: {
    limits: Record<string, number>;
    repairerPlacement: Placement;
  };
};

export const REFLEX_CREATION_TYPE_ID = candidate.template._key;
export const REFLEX_CREATION_CANDIDATE_REVISION = candidate.revision;
export const REFLEX_CREATION_REPAIRER_TYPE_ID = 95316;

const validationProfile = {
  clientBuild: candidate.build,
  compatibilityProfile: "frontier",
};

export function supportsReflexCreationPreview() {
  const config = require("../../config");
  return Number(config.clientBuild) === validationProfile.clientBuild &&
    config.clientCompatibilityProfile === validationProfile.compatibilityProfile;
}

export function previewReflexCreationLayout(repairerItemID?: number) {
  const { limits, repairerPlacement } = candidate.legacyLayout;
  const template = structuredClone(candidate.template);
  const reusedModule = repairerItemID === undefined ? null : {
    ...structuredClone(repairerPlacement),
    itemID: repairerItemID,
    type_id: REFLEX_CREATION_REPAIRER_TYPE_ID,
  };
  if (reusedModule) {
    template.interior_modules.push({
      ...structuredClone(repairerPlacement),
      type_id: reusedModule.type_id,
      hardpoints: [],
    });
  }

  // Candidate parts are only visible to this preview. Global template lookups
  // can seed an unconverted ship, so they must not see the pilot template.
  const diagnostics = validateCreationTemplateLayout(template, {
    ...validationProfile,
    getPart: (typeID: number) => candidate.parts[typeID] ?? null,
  });
  return {
    build: candidate.build,
    revision: candidate.revision,
    status: "draft",
    template,
    reusedModule,
    limits: { ...limits },
    diagnostics,
  };
}
