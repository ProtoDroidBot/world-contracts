const assert = require("node:assert/strict");
const test = require("node:test");
const protobuf = require("protobufjs");
const profile = require("../src/_secondary/express/gatewayServices/frontierContracts3693609.json");
const baseline = require("../src/_secondary/express/gatewayServices/frontierContracts3640684.json");
const stillnessReceipt = require("../../docs/client-builds/E6C7mc-Stillness-3712181/contract-receipt.json");
const stillness3767371Evidence = require("../../docs/FRONTIER_BUILD_3767371_COMPARISON_EVIDENCE.json").builds[3767371];
const { applyFrontierSharedContractProfile, validateFrontierNoticeTarget, shouldDeliverFrontierNotice } = require("../src/_secondary/express/gatewayServices/frontierContractProfile");
const { getServerBuildFeatures } = require("../src/config/clientBuildProfiles");

test("3693609 selects its own pinned, dependency-closed shared descriptor subset", () => {
  assert.equal(profile.profile, "3693609-shared-gateway-v1");
  assert.equal(profile.sourceBuild, 3693609);
  assert.equal(profile.sourceCodeSha256, "8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512");
  assert.equal(profile.sourcePublicDescriptorsSha256, "821a04e124fa60605a1216a8390a9b47b588ea8492114b4b5aa89b9d76ca46ac");
  assert.equal(Object.keys(profile.types).length, 21);
  const differences = Object.keys(profile.types).filter(name => JSON.stringify(profile.types[name]) !== JSON.stringify(baseline.types[name]));
  assert.deepEqual(differences, ["eve_public.Notice.TargetGroup"]);
  const root = applyFrontierSharedContractProfile(new protobuf.Root(), 3693609).resolveAll();
  const target = root.lookupType("eve_public.Notice.TargetGroup");
  assert.deepEqual(target.fields.tenant_wide.type, "bool");
  assert.equal(target.fields.tenant_wide.id, 7);
  assert.equal(target.fields.bubble_instance_uuid, undefined);
  assert.equal(Buffer.from(target.encode({ user: 42 }).finish()).toString("hex"), "1854");
  const user = root.lookupType("eve_public.user.Identifier");
  assert.equal(Buffer.from(user.encode({ sequential: 42 }).finish()).toString("hex"), "0854");
  for (const name of ["solarsystem", "skilltype", "faction", "inventory.genericitemtype"]) {
    const type = root.lookupType(`eve_public.${name}.Identifier`);
    const value = "9007199254740993";
    assert.equal(type.decode(type.encode(type.fromObject({ sequential: value })).finish()).sequential.toString(), value);
  }
});

test("3712181 and 3767371 reuse the identical public descriptor export and keep economy gated", () => {
  assert.equal(stillnessReceipt.source.build, 3712181);
  assert.equal(stillnessReceipt.outputs["frontier-public-protos.json"].sha256, profile.sourcePublicDescriptorsSha256);
  assert.equal(stillness3767371Evidence.protobuf.publicWithDependenciesSHA256,
    stillnessReceipt.outputs["frontier-public-protos.pb"].sha256);
  const previous = applyFrontierSharedContractProfile(new protobuf.Root(), 3693609).resolveAll();
  for (const build of [3712181, 3767371]) {
    assert.deepEqual(getServerBuildFeatures(build), { publicGatewayContracts: true, economy: false, voxelMining: false, progression: false });
    const target = applyFrontierSharedContractProfile(new protobuf.Root(), build).resolveAll();
    assert.deepEqual(target.toJSON(), previous.toJSON());
  }
});

test("3693609 shared wire support leaves domain capabilities disabled and unsupported notice scopes closed", () => {
  assert.deepEqual(getServerBuildFeatures(3693609), { publicGatewayContracts: true, economy: false, voxelMining: false, progression: false });
  for (const build of [3693608, 3693610, 3551616, 3767370, 3767372]) {
    assert.equal(getServerBuildFeatures(build).publicGatewayContracts, false);
    const root = new protobuf.Root();
    assert.equal(applyFrontierSharedContractProfile(root, build), root);
    assert.equal(root.lookup("eve_public.Request"), null);
  }
  const state = { authenticated: true, userID: 42, activeCharacterID: 123 };
  for (const target of [{ tenant_wide: true }, { tenant_wide: false }, {}, { character: 123, user: 42 }, { user: 0 }, { user: 2147483648 }]) {
    assert.equal(validateFrontierNoticeTarget(target), false);
    assert.equal(shouldDeliverFrontierNotice(state, { target_group: target }), false);
  }
  assert.equal(shouldDeliverFrontierNotice(state, { target_group: { user: 42 } }), true);
  assert.equal(shouldDeliverFrontierNotice({ ...state, authenticated: false }, { target_group: { user: 42 } }), false);
});
