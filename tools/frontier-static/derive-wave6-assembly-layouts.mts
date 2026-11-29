#!/usr/bin/env node
import { writeAssemblyLayouts, type AssemblyBay } from "./derive-assembly-layouts-3712181.mjs";

const structuralBrace = {
  moduleTypeID: 95759, moduleSize: [5, 1, 1], rotateZ: 0,
} satisfies Pick<AssemblyBay, "moduleTypeID" | "moduleSize" | "rotateZ">;

const BAYS: Record<number, AssemblyBay> = {
  87161: { graphicID: 28053, origin: [-6, -6, 14], size: [5, 5, 5], clearance: 2,
    moduleTypeID: 95486, moduleSize: [3, 3, 3], rotateZ: 0 },
  // Field Printer shares the Mini Printer stock mesh with a separate lateral bay.
  87162: { graphicID: 28050, origin: [-42, -10, 14], size: [5, 4, 4], clearance: 2,
    moduleTypeID: 95302, moduleSize: [3, 1, 3], rotateZ: 0 },
  88068: { ...structuralBrace, graphicID: 28033, origin: [-56, -16, -52], size: [6, 3, 3], clearance: 1 },
  // The shipyards use lateral supports outside the open center.
  88069: { ...structuralBrace, graphicID: 28056, origin: [78, -28, -22], size: [6, 3, 3], clearance: 1 },
  88070: { ...structuralBrace, graphicID: 28055, origin: [-158, -56, -10], size: [7, 4, 4], clearance: 2 },
  88071: { ...structuralBrace, graphicID: 28054, origin: [-294, -108, -40], size: [6, 3, 3], clearance: 1 },
  // Leave the center hangar volume clear by selecting a side member.
  88093: { ...structuralBrace, graphicID: 28045, origin: [274, 176, -90], size: [6, 3, 3], clearance: 1 },
  88094: { ...structuralBrace, graphicID: 28044, origin: [652, 32, -16], size: [7, 4, 4], clearance: 2 },
  91978: { ...structuralBrace, graphicID: 29354, origin: [32, -20, 38], size: [7, 5, 5], clearance: 3 },
};

writeAssemblyLayouts(BAYS, "derive-wave6-assembly-layouts.mjs");
