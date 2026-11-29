#!/usr/bin/env node
import { writeAssemblyLayouts, type AssemblyBay } from "./derive-assembly-layouts-3712181.mjs";

const structuralBrace = {
  moduleTypeID: 95759, moduleSize: [5, 1, 1], rotateZ: 0,
} satisfies Pick<AssemblyBay, "moduleTypeID" | "moduleSize" | "rotateZ">;

const BAYS: Record<number, AssemblyBay> = {
  // The monolith bays sit within their respective lower frames.
  88098: { ...structuralBrace, graphicID: 28058, origin: [-8, -6, -286], size: [7, 5, 5], clearance: 3 },
  88099: { ...structuralBrace, graphicID: 28059, origin: [-8, -6, -388], size: [7, 5, 5], clearance: 3 },
  // Place the wall bays inside the segment and away from its ends.
  88100: { ...structuralBrace, graphicID: 28060, origin: [-44, -4, -26], size: [7, 4, 3], clearance: 2 },
  88101: { ...structuralBrace, graphicID: 28061, origin: [34, -4, 20], size: [7, 4, 3], clearance: 2 },
  // SEER I has an open center. Its bay uses a separate support member.
  89775: { ...structuralBrace, graphicID: 28394, origin: [-468, -466, -1106], size: [7, 5, 5], clearance: 3 },
  89776: { ...structuralBrace, graphicID: 28395, origin: [-112, -148, -1112], size: [7, 5, 5], clearance: 3 },
  89777: { ...structuralBrace, graphicID: 28396, origin: [8, 18, -1120], size: [7, 4, 4], clearance: 2 },
  89778: { ...structuralBrace, graphicID: 28397, origin: [-6, 80, -634], size: [7, 5, 5], clearance: 3 },
  89779: { ...structuralBrace, graphicID: 28398, origin: [16, 20, -378], size: [6, 3, 3], clearance: 1 },
  89780: { ...structuralBrace, graphicID: 28399, origin: [-88, -52, -440], size: [7, 5, 5], clearance: 2 },
};

writeAssemblyLayouts(BAYS, "derive-wave5-assembly-layouts.mjs");
