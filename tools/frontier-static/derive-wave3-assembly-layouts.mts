#!/usr/bin/env node
import { writeAssemblyLayouts, type AssemblyBay } from "./derive-assembly-layouts-3712181.mjs";

const emergencyPrinter = {
  moduleTypeID: 95302, moduleSize: [3, 1, 3], rotateZ: 0,
} satisfies Pick<AssemblyBay, "moduleTypeID" | "moduleSize" | "rotateZ">;

const BAYS: Record<number, AssemblyBay> = {
  77917: { ...emergencyPrinter, graphicID: 26307, origin: [104, -6, 74], size: [6, 5, 5], clearance: 3 },
  // The Refuge bay sits in the lateral hull outside the central approach.
  87160: { ...emergencyPrinter, graphicID: 28046, origin: [-102, -4, -4], size: [5, 4, 4], clearance: 1 },
  // The small warehouse uses the same stock mesh as Field Storage with a separate bay.
  88082: { ...emergencyPrinter, graphicID: 27959, origin: [-4, -2, -16], size: [4, 4, 4], clearance: 0 },
  88083: { ...emergencyPrinter, graphicID: 28063, origin: [28, -32, -70], size: [6, 5, 5], clearance: 2 },
  88092: { ...emergencyPrinter, graphicID: 28034, origin: [124, -6, 72], size: [6, 5, 5], clearance: 3 },
  91871: { ...emergencyPrinter, graphicID: 29353, origin: [30, 16, 50], size: [5, 4, 4], clearance: 2 },
};

writeAssemblyLayouts(BAYS, "derive-wave3-assembly-layouts.mjs");
