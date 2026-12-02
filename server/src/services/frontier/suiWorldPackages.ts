export type SuiMovePackage = { packageId: string; typeOrigin: string };

export type SuiWorldPackages = {
  packageId: string;
  typeOrigin?: string;
  gate?: SuiMovePackage;
  turret?: SuiMovePackage;
};

export function worldModulePackage(world: SuiWorldPackages, module: string): SuiMovePackage {
  const split = module === "gate" ? world.gate : module === "turret" ? world.turret : undefined;
  return split ?? { packageId: world.packageId, typeOrigin: world.typeOrigin ?? world.packageId };
}
