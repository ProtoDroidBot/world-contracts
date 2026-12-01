import { composeLocalChemistryCatalog } from "./digitalChemistry3712181Catalog";

const retailCatalog = require("./data/chemistry3767371.json");

const composed = composeLocalChemistryCatalog(retailCatalog);
export const chemistry3767371Catalog = composed.catalog;
export const plainConvertedInputs3767371 = composed.plainConvertedInputs;
