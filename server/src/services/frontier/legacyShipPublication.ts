const targetPublication = require("./data/legacyShipPublication3767371.json") as {
  publishedShipTypeIDs: number[];
};

const targetShipTypeIDs: ReadonlySet<number> = new Set(targetPublication.publishedShipTypeIDs);
let donorShipTypeIDs: ReadonlySet<number>;

export function getLegacyShipPublicationTypeIDs(): ReadonlySet<number> | undefined {
  const config = require("../../config");
  if (config.clientCompatibilityProfile !== "frontier") return undefined;

  switch (Number(config.clientBuild)) {
    case 3712181:
      return donorShipTypeIDs ??= new Set(
        Object.keys(require("./data/unpublishedLegacyShipCreations3712181.json").ships).map(Number),
      );
    case 3767371:
      return targetShipTypeIDs;
  }
}
