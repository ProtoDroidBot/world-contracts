import assert = require("node:assert/strict");
import test = require("node:test");

const config = require("../src/config");
const database = require("../src/gameStore");
const ConfigService = require("../src/services/config/configService");
const { clearReferenceCache } = require("../src/services/_shared/referenceData");
const { marshalEncode, marshalDecode } = require("../src/network/tcp/utils/marshal");

test("3712181 receives a station-ID indexed cache before character selection", t => {
  const priorBuild = config.clientBuild;
  t.after(() => {
    config.clientBuild = priorBuild;
    clearReferenceCache();
  });
  clearReferenceCache();
  const tableExists = database.tableExists.bind(database);
  t.mock.method(database, "tableExists", (name) => name === "stations" || tableExists(name));
  const read = database.read.bind(database);
  t.mock.method(database, "read", (table, key) => table === "stations" ? {
    success: true,
    data: { stations: [{ stationID: 64000001, stationName: "UR7-5FN P1 - Keep",
      position: { x: 10.5, y: -20.25, z: 30 }, stationTypeID: 85226,
      solarSystemID: 30000004, orbitID: 42000001, ownerID: 1000442 }] },
  } : read(table, key));

  const service = new ConfigService();
  config.clientBuild = 3712181;
  const wire = marshalDecode(marshalEncode(service.Handle_GetOldStationData([], {})));
  assert.equal(String(wire.name), "eve.common.script.sys.rowset.IndexRowset");
  const fields = new Map<string, any>(wire.args.entries.map(([key, value]) => [String(key), value]));
  assert.equal(String(fields.get("idName")), "stationID");
  assert.deepEqual(fields.get("columns").items.map(String), [
    "stationID", "stationName", "x", "y", "z", "stationTypeID",
    "solarSystemID", "orbitID", "ownerID",
  ]);
  const [[key, row]] = fields.get("items").entries;
  assert.equal(key, 64000001);
  assert.deepEqual(row.items.map(value => Buffer.isBuffer(value) ? value.toString() : value),
    [64000001, "UR7-5FN P1 - Keep", 10.5, -20.25, 30, 85226, 30000004, 42000001, 1000442]);

  config.clientBuild = 3693609;
  assert.deepEqual(service.Handle_GetOldStationData([], {}), { type: "list", items: [] });
});
