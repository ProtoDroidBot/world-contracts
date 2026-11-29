#!/usr/bin/env node
import { writeAssemblyLayouts, type AssemblyBay } from "./derive-assembly-layouts-3712181.mjs";

// Each origin is an even coordinate in X, fore/aft, up order. The larger
// production frames allow full-cell clearance around these compact bays.
// The detailed Field Storage and Relay meshes have smaller usable interiors.
const BAYS: Record<number, AssemblyBay> = {
  87120: { graphicID: 28048, origin: [-8, -8, 32], size: [8, 7, 7], clearance: 3,
    moduleTypeID: 97517, moduleSize: [6, 4, 3], rotateZ: 0 },
  87566: { graphicID: 27959, origin: [-4, -4, -14], size: [4, 4, 4], clearance: 0,
    moduleTypeID: 95302, moduleSize: [3, 1, 3], rotateZ: 0 },
  88063: { graphicID: 28052, origin: [-8, -6, 14], size: [7, 6, 6], clearance: 2,
    moduleTypeID: 97518, moduleSize: [5, 2, 4], rotateZ: 0 },
  88064: { graphicID: 28051, origin: [-8, -6, 24], size: [7, 6, 6], clearance: 3,
    moduleTypeID: 97518, moduleSize: [5, 2, 4], rotateZ: 0 },
  88067: { graphicID: 28049, origin: [-8, -8, 10], size: [8, 7, 7], clearance: 2,
    moduleTypeID: 97517, moduleSize: [6, 4, 3], rotateZ: 0 },
  90184: { graphicID: 28941, origin: [-2, -28, 24], size: [2, 3, 3], clearance: 0,
    moduleTypeID: 95302, moduleSize: [3, 1, 3], rotateZ: 90 },
};

writeAssemblyLayouts(BAYS, "derive-wave2-assembly-layouts.mjs");
