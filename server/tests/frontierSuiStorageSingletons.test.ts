import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import test from "node:test";
import { SuiGrpcClient } from "@mysten/sui/grpc";
import { Ed25519Keypair } from "@mysten/sui/keypairs/ed25519";
import { fromBase58, toHex } from "@mysten/sui/utils";
import type { StorageSingletonAssembly, SuiStorageSingletonDeployment } from "../src/services/frontier/suiStorageSingletons";

const { createSuiStorageSingletons } = require("../src/services/frontier/suiStorageSingletons");
const configuration = process.env.EVEJS_SINGLETON_TEST_CONFIG;
const ownerId = 140000001;

function assemblyFixture(itemId: string): StorageSingletonAssembly {
  return { itemId, typeId: 87172, ownerId, status: 2, storageCapacity: "1000000000", singletons: [] };
}

test("rejects duplicate persistent item IDs before any singleton reconciliation RPC", async () => {
  const assembly = assemblyFixture("9988499900001");
  const item = { ownerId, itemId: "9988499900101", typeId: 98197, variantId: "701",
    unitVolume: "12345", properties: { 142: 42 } };
  assembly.singletons = [item, { ...item, ownerId: ownerId + 1 }];
  const bridge = createSuiStorageSingletons({
    client: { getObject: () => assert.fail("duplicate item reached Sui") },
    deployment: {},
    adminAddress: "0x123",
    execute: () => assert.fail("duplicate item reached the executor"),
  });
  await assert.rejects(bridge.sync(assembly), /Duplicate local singleton storage item/);
  assert.equal(bridge.isReady(Number(assembly.itemId), ownerId), false);
});

// Opt in with a separately provisioned throwaway localnet. The active game
// chain's port is prohibited and the actual chain identifier must match.
test("modular singleton bridge confirms stats, exact item identity and retirement on localnet",
  { skip: !configuration }, async () => {
    const { rpcUrl, chainId, privateKey, deployment } = JSON.parse(configuration) as {
      rpcUrl: string; chainId: string; privateKey: string; deployment: SuiStorageSingletonDeployment;
    };
    const target = new URL(rpcUrl);
    assert.equal(target.protocol, "http:");
    assert.equal(target.hostname, "127.0.0.1");
    assert.ok(Number(target.port) > 1024 && target.port !== "9000", "Requires an isolated test localnet port");
    const client = new SuiGrpcClient({ network: "localnet", baseUrl: rpcUrl });
    const { chainIdentifier } = await client.getChainIdentifier();
    const actual = /^[0-9a-f]{8}$/i.test(chainIdentifier)
      ? chainIdentifier.toLowerCase() : toHex(fromBase58(chainIdentifier).subarray(0, 4));
    assert.equal(actual, chainId);
    const signer = Ed25519Keypair.fromSecretKey(privateKey);
    const submitted: string[] = [];
    const options = {
      client, deployment, adminAddress: signer.toSuiAddress(),
      async execute(label, transaction) {
        const result = await client.signAndExecuteTransaction({ transaction, signer, include: { events: true } });
        assert.equal(result.$kind, "Transaction", result.FailedTransaction?.status.error?.message);
        assert.equal(result.Transaction.status.success, true);
        submitted.push(label);
        await client.waitForTransaction({ digest: result.Transaction.digest });
      },
    };

    const id = 9988500000000n + BigInt(randomBytes(4).readUInt32BE()) * 10n;
    const assembly = assemblyFixture(id.toString());
    const bridge = createSuiStorageSingletons(options);
    assert.equal(bridge.isReady(Number(id), ownerId), false);
    await bridge.sync(assembly);
    assert.equal(bridge.isReady(Number(id), ownerId), true);
    const before = await bridge.readStatus(assembly);
    assert.ok(before.companionObjectId);
    assert.equal(before.synchronized, true);
    assert.deepEqual(before.partitions[0].items, []);
    const visitor = await bridge.readStatus(assembly, ownerId + 1);
    assert.equal(visitor.synchronized, true);
    assert.equal(visitor.partitions[0].powered, false);

    const first = { ownerId, itemId: (id + 1n).toString(), typeId: 98197,
      variantId: (id + 1n).toString(), unitVolume: "12345", properties: { 4: 3210, 142: 42 } };
    const second = { ...first, itemId: (id + 2n).toString(), variantId: (id + 2n).toString(),
      properties: { ...first.properties, 142: 43.25 } };
    assembly.singletons = [first, second];
    await bridge.sync(assembly);
    const project = ({ itemId, typeId, variantId, unitVolume }) => ({ itemId, typeId: String(typeId), variantId, unitVolume });
    const read = async (service = bridge) => (await service.readStatus(assembly, ownerId)).partitions[0];
    assert.deepEqual((await read()).items.sort((a, b) => a.itemId.localeCompare(b.itemId)), [project(first), project(second)]);
    assert.equal((await read()).used, "24690");
    const reopened = createSuiStorageSingletons(options);
    const transactionsBeforeReopen = submitted.length;
    await reopened.sync(assembly);
    assert.equal(submitted.length, transactionsBeforeReopen);
    assert.equal(reopened.isReady(Number(id), ownerId), true);
    assert.equal((await read(reopened)).synchronized, true);
    assembly.singletons = [{ ...first, properties: { ...first.properties, 142: 99 } }, second];
    await assert.rejects(reopened.readStatus(assembly), /Immutable modular variant/);
    assert.equal(reopened.isReady(Number(id), ownerId), false);

    assembly.singletons = [second];
    await reopened.sync(assembly);
    assert.deepEqual((await read(reopened)).items, [project(second)]);
    assert.equal((await read(reopened)).used, "12345");
    assembly.status = 1;
    assembly.singletons = [];
    await reopened.sync(assembly);
    assert.deepEqual((await read(reopened)).items, []);
    assert.equal((await read(reopened)).used, "0");
    assert.equal(reopened.isReady(Number(id), ownerId), false);
  });
