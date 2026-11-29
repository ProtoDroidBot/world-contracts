#!/usr/bin/env node
import { writeAssemblyLayouts, type AssemblyBay } from "./derive-assembly-layouts-3712181.mjs";

const structuralBrace = {
  moduleTypeID: 95759, moduleSize: [5, 1, 1], rotateZ: 0,
} satisfies Pick<AssemblyBay, "moduleTypeID" | "moduleSize" | "rotateZ">;

const BAYS: Record<number, AssemblyBay> = {
  // Use opposite lateral structures for the Gate and Catapult of each size.
  // All four bays sit away from the stock jump-center axis.
  84955: { ...structuralBrace, graphicID: 26510, origin: [19792, -6, -6], size: [8, 5, 5], clearance: 4 },
  88086: { ...structuralBrace, graphicID: 28064, origin: [1022, 1094, -6], size: [8, 5, 5], clearance: 4 },
  95627: { ...structuralBrace, graphicID: 28064, origin: [-1038, 1244, -6], size: [8, 5, 5], clearance: 4 },
  95677: { ...structuralBrace, graphicID: 26510, origin: [-19808, -6, -6], size: [8, 5, 5], clearance: 4 },
  // Use the fixed central body or base, away from the authored turret locators.
  92279: { ...structuralBrace, graphicID: 28243, origin: [-6, -4, -14], size: [6, 3, 3], clearance: 2 },
  92401: { ...structuralBrace, graphicID: 28244, origin: [-8, -4, -30], size: [7, 4, 4], clearance: 2 },
  92404: { ...structuralBrace, graphicID: 28245, origin: [-8, -24, -54], size: [7, 4, 4], clearance: 2 },
};

writeAssemblyLayouts(BAYS, "derive-wave4-assembly-layouts.mjs");
