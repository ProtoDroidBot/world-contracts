import type { TestContext } from "node:test";

export const MINI_STORAGE_TYPE_ID = 88_082;
export const CONSTRUCTION_MATERIAL_TYPE_ID = 98_212;

type ItemType = { typeID: number; name: string; groupID: number; categoryID: number };

export function installMiniStorageFixture(t: TestContext, additionalItemTypes: ItemType[] = []) {
  const database = require("../../src/gameStore");
  const deployment = require("../../src/services/frontier/deploymentRuntime");
  const itemTypes = require("../../src/services/inventory/itemTypeRegistry");
  const { TABLE, clearReferenceCache } = require("../../src/services/_shared/referenceData");
  const componentTable = TABLE.SPACE_COMPONENTS_BY_TYPE;
  const component = {
    typeID: MINI_STORAGE_TYPE_ID,
    smartDeployable: { createOnChain: 1, constructionCost: { [CONSTRUCTION_MATERIAL_TYPE_ID]: 30 } },
    smartStorageUnit: { storageCapacity: 20_000 },
  };
  const tableExists = database.tableExists;
  const readTable = database.read;
  t.mock.method(database, "tableExists", table => table === componentTable || tableExists(table));
  t.mock.method(database, "read", (table, key) => table === componentTable && key === "/"
    ? { success: true, data: { types: [component] } }
    : readTable(table, key));
  clearReferenceCache(componentTable);
  deployment._testing.clearBuildDefinitionCache();
  itemTypes._setEntriesForTests([
    { typeID: MINI_STORAGE_TYPE_ID, name: "Mini Storage", groupID: 4849, categoryID: 22 },
    { typeID: CONSTRUCTION_MATERIAL_TYPE_ID, name: "Construction material", groupID: 18, categoryID: 4, volume: 1 },
    ...additionalItemTypes,
  ]);
  t.after(() => {
    itemTypes._setEntriesForTests();
    deployment._testing.clearBuildDefinitionCache();
    clearReferenceCache(componentTable);
  });
}
