import assert = require("node:assert/strict");
import test = require("node:test");

const { MACHONETMSG_TYPE } = require("../src/common/packetTypes");
const { decodePacket, encodePacketTuple } = require("../src/common/pyPacket");
const PacketDispatcher = require("../src/network/packetDispatcher");
const { marshalDecode, marshalEncode } = require("../src/network/tcp/utils/marshal");
const DistroMgrService = require("../src/services/frontier/distroMgrService");
const StatusEffectMgrService = require("../src/services/frontier/statusEffectMgrService");
const ServiceManager = require("../src/services/serviceManager");
const log = require("../src/utils/logger");

const cases = [
  {
    service: new DistroMgrService(),
    serviceName: "distroMgr",
    method: "GetDeployedDistributionsForQA",
    expected: { type: "list", items: [] },
  },
  {
    service: new StatusEffectMgrService(),
    serviceName: "statusEffectMgr",
    method: "get_temporal_drift_map_data",
    expected: { type: "dict", entries: [] },
  },
];

for (const { service, serviceName, method, expected } of cases) {
  test(`${serviceName}.${method} sends the expected collection without warnings`, async (t) => {
    const manager = new ServiceManager();
    manager.register(service);
    const dispatcher = new PacketDispatcher(manager);
    const warn = t.mock.method(log, "warn", () => {});
    const packetError = t.mock.method(log, "pktErr", () => {});
    const replies = [];
    const callID = 345;

    const request = encodePacketTuple({
      type: MACHONETMSG_TYPE.CALL_REQ,
      source: { type: "client", clientID: 1, callID },
      dest: { type: "any", service: serviceName },
      payload: [[0, { type: "substream", value: [1, method, [], null] }]],
    });

    assert.equal(await dispatcher.dispatch(marshalDecode(marshalEncode(request)), {
      sendPacket(packet) {
        replies.push(decodePacket(marshalDecode(marshalEncode(packet))));
      },
    }), true);
    assert.equal(warn.mock.callCount(), 0);
    assert.equal(packetError.mock.callCount(), 0);
    assert.equal(replies.length, 1);
    const [reply] = replies;
    assert.equal(reply.type, MACHONETMSG_TYPE.CALL_RSP);
    assert.equal(reply.source.service, serviceName);
    assert.equal(reply.dest.callID, callID);
    assert.deepEqual(reply.payload[0].value, expected);
  });
}
