"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

function fixture(build) {
  const config = { clientBuild: build };
  const endpoint = "127.0.0.1", domain = "3693609.frontier.localhost";
  const sandbox = { module: { exports: {} }, exports: {}, Buffer,
    require(name) {
      if (name === "../baseService") return class { constructor(name) {} };
      if (name === "../../utils/logger") return { debug() {} };
      if (name === "../../config") return config;
      if (name === "./xmppConfig") return { getXmppConnectHost: () => endpoint, getXmppDomain: () => domain };
      if (name === "./chatHub") return {};
      if (name === "../../_secondary/chat/chatRuntime") return {};
      if (name === "../../_secondary/chat/staticChannelContracts") return {};
      if (name === "../account/accountRoleProfiles") return {};
      throw new Error(`Unexpected dependency: ${name}`);
    } };
  vm.runInNewContext(fs.readFileSync(require.resolve("../src/services/chat/xmppChatMgrService"), "utf8"), sandbox);
  const Service = sandbox.module.exports as any;
  return { service: new Service(), config, endpoint, domain };
}

test("3693609 advertises the logical XMPP domain for native user and MUC room JIDs", () => {
  for (const build of [3693609, "3693609"]) {
    const { service, endpoint, domain } = fixture(build);
    const hostname = service.Handle_Hostname([], { charid: 140000001 });
    assert.equal(hostname, domain);
    assert.equal(`140000001@${hostname}`, "140000001@3693609.frontier.localhost");
    assert.equal(`local_30000004@conference.${hostname}/140000001`,
      "local_30000004@conference.3693609.frontier.localhost/140000001");
    assert.equal(service.Handle_GetDeprecatedPrefsFallback([], {}), endpoint);
  }
});

test("historical and unknown builds retain the existing Hostname transport address", () => {
  for (const build of [3396210, 3551616, 3572727, 3640684, 3693610, undefined, "invalid"]) {
    const { service, endpoint } = fixture(build);
    assert.equal(service.Handle_Hostname([], {}), endpoint);
    assert.equal(service.Handle_GetDeprecatedPrefsFallback([], {}), endpoint);
  }
});

test("domain correction neither uses client-supplied identity nor changes authentication handlers", () => {
  const { service, domain, endpoint } = fixture(3693609);
  assert.equal(service.Handle_Hostname(["other.example"], { charid: 999, hostname: "other.example" }), domain);
  assert.equal(service.Handle_GetDeprecatedPrefsFallback(["other.example"], {}), endpoint);
  assert.equal(service.Handle_GetAuthenticationToken, undefined);
});
