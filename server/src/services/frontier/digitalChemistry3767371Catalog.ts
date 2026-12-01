import { raspBerth3767371Catalog } from "./raspBerth3767371";

const retailCatalog = require("./data/chemistry3767371.json");

export const chemistry3767371Catalog = {
  ...retailCatalog,
  recipes: [...retailCatalog.recipes, ...raspBerth3767371Catalog.recipes],
  facilities: {
    87119: retailCatalog.facilities[87119], // Mini Printer
    88067: retailCatalog.facilities[88067], // Printer
    ...raspBerth3767371Catalog.facilities,
  },
};
