import assert from "node:assert/strict";
import { test } from "node:test";
import type { SuiClientTypes } from "@mysten/sui/client";
import { normalizeStructTag } from "@mysten/sui/utils";
import {
    buildIndustryTransaction,
    deriveIndustryId,
    deriveLaneProductionFieldId,
    deriveLaneStateFieldId,
    deriveProductionFieldId,
    objectId,
    readIndustry,
    resolveIndustryLaneStateTypeOrigin,
    type IndustryState,
} from "../ts-scripts/industry/client";
import { parseIndustrySnapshot, parseIndustryProduction, parseIndustryLaneStates, u64 } from "../ts-scripts/industry/snapshot";

const world = {
    packageId: "0x123",
    objectRegistry: "0x456",
    adminAcl: "0x789",
    industryRegistry: "0x654",
};
const assemblyId = objectId("0xabc");
const empty = {
    owner_id: "7",
    solar_system_id: "30000001",
    blueprint_id: "0",
    run_time: "0",
    inputs: [],
    outputs: [],
    blueprint_inputs: [],
    blueprint_outputs: [],
};
const previous: IndustryState = {
    objectId: deriveIndustryId(world, assemblyId),
    assemblyId,
    revision: "3",
    observedAtMs: "1000",
    syncedAtMs: "1001",
    assemblyStatus: 1,
    snapshot: empty,
    production: null,
    productionMirrored: false,
    productions: [{ lane_id: "1", production: null }],
    productionsMirrored: false,
    lanes: [{ lane_id: "1", snapshot: empty, production: null }],
    laneStatesMirrored: false,
};

type ReadObject = Pick<SuiClientTypes.Object<{ json: true }>, "json" | "owner" | "type">;

function industryObject(json: Record<string, unknown> = {}): ReadObject {
    return {
        owner: { $kind: "Shared", Shared: { initialSharedVersion: "1" } },
        type: `${objectId(world.packageId)}::smart_industry::SmartIndustry`,
        json: {
            assembly_id: assemblyId, revision: "3", observed_at_ms: "1000",
            synced_at_ms: "1001", assembly_status: 1, snapshot: empty, ...json,
        },
    };
}

function nativeReader(objects: Map<string, ReadObject | Error>) {
    return {
        getObject: async ({ objectId, include }: { objectId: string; include: unknown }) => {
            assert.deepEqual(include, { json: true });
            const object = objects.get(objectId);
            if (!object) throw new Error(`Object ${objectId} not found`);
            if (object instanceof Error) throw object;
            return { object: { ...object, type: normalizeStructTag(object.type) } };
        },
        ledgerService: {
            getObject: async ({ objectId, readMask }: { objectId: string; readMask: unknown }) => {
                assert.deepEqual(readMask, { paths: ["object_id"] });
                const object = objects.get(objectId);
                if (!object) throw Object.assign(new Error("Object not found"), { code: "NOT_FOUND" });
                if (object instanceof Error) throw object;
                return { response: { object: { objectId } } };
            },
        },
    } as unknown as Parameters<typeof readIndustry>[0];
}

test("snapshot keeps exact u64 values, canonical ordering and empty replacement", () => {
    const parsed = parseIndustrySnapshot({
        ...empty,
        inputs: [
            { type_id: 20, quantity: "18446744073709551615" },
            { type_id: "0010", quantity: 2 },
        ],
    });
    assert.deepEqual(parsed.inputs, [
        { type_id: "10", quantity: "2" },
        { type_id: "20", quantity: "18446744073709551615" },
    ]);
    assert.deepEqual(parseIndustrySnapshot(empty), empty);
    assert.throws(() => u64(Number.MAX_SAFE_INTEGER + 1, "id"), /exact/);
    assert.throws(() => u64("18446744073709551616", "id"), /range/);
});

test("rejects ambiguous, partial or unsupported facility observations", () => {
    for (const value of [
        { ...empty, inputs: undefined },
        { ...empty, owner_id: 0 },
        { ...empty, inputs: [{ type_id: 1, quantity: 0 }] },
        {
            ...empty,
            inputs: [
                { type_id: 1, quantity: 1 },
                { type_id: "01", quantity: 2 },
            ],
        },
        { ...empty, blueprint_id: 2 },
        { ...empty, run_time: 1 },
        { ...empty, production: { active: true } },
        {
            ...empty,
            blueprint_id: 2,
            run_time: 10,
            blueprint_inputs: [{ type_id: 1, quantity: 3, max_quantity: 2 }],
        },
        {
            ...empty,
            inputs: Array.from({ length: 257 }, (_, i) => ({ type_id: i + 1, quantity: 1 })),
        },
    ])
        assert.throws(() => parseIndustrySnapshot(value));
});

test("sidecar derivation isolates registry and parent identity", () => {
    assert.equal(deriveIndustryId(world, "0xabc"), previous.objectId);
    assert.notEqual(deriveIndustryId(world, "0xabd"), previous.objectId);
    assert.notEqual(
        deriveIndustryId({ ...world, industryRegistry: "0x655" }, assemblyId),
        previous.objectId
    );
    assert.throws(() => objectId("0xinvalid"));
});

test("PTBs call constructors then atomic create or revision-checked sync", () => {
    const create = buildIndustryTransaction(world, assemblyId, empty, "1002", null).getData();
    const update = buildIndustryTransaction(world, assemblyId, empty, "1002", previous).getData();
    const calls = (data: typeof create) =>
        data.commands.filter((c) => c.$kind === "MoveCall").map((c) => c.MoveCall!.function);
    assert.deepEqual(calls(create), ["new_snapshot", "idle_production", "new_lane_state", "create_with_lane_states"]);
    assert.deepEqual(calls(update), ["new_snapshot", "idle_production", "new_lane_state", "sync_with_lane_states"]);
    for (const data of [create, update]) {
        const laneVector = data.commands.at(-2)!.MakeMoveVec!;
        assert.equal(laneVector.type, `${objectId(world.packageId)}::smart_industry::LaneState`);
        assert.equal(laneVector.elements.length, 1);
    }
    assert.throws(
        () => buildIndustryTransaction(world, assemblyId, empty, "1000", previous),
        /newer/
    );
    assert.throws(
        () => buildIndustryTransaction(world, "0xabd", empty, "1002", previous),
        /different facility/
    );
    const sync = update.commands.at(-1)!.MoveCall!;
    const revisionArg = sync.arguments[3];
    assert.equal(revisionArg.$kind, "Input");
    if (revisionArg.$kind === "Input")
        assert.deepEqual(update.inputs[revisionArg.Input].Pure, { bytes: "AwAAAAAAAAA=" });
});

test("read reports absence but propagates transport/type/parent failures", async () => {
    const objects = new Map<string, ReadObject | Error>();
    const client = nativeReader(objects);
    assert.equal(await readIndustry(client, world, assemblyId), null);
    for (const error of [new Error("Unexpected status code: 404"),
        Object.assign(new Error("Node unavailable"), { code: "UNAVAILABLE" })]) {
        objects.set(previous.objectId, error);
        await assert.rejects(readIndustry(client, world, assemblyId), (actual) => actual === error);
    }
    const value = industryObject();
    objects.set(previous.objectId, value);
    assert.deepEqual(await readIndustry(client, world, assemblyId), previous);
    value.type = "0x2::other::Object";
    await assert.rejects(readIndustry(client, world, assemblyId), /object type/);
    value.type = industryObject().type;
    value.json!.assembly_id = objectId("0x999");
    await assert.rejects(readIndustry(client, world, assemblyId), /parent mismatch/);
});

test("optional gRPC reads require NOT_FOUND confirmation and preserve original errors", async () => {
    const client = nativeReader(new Map([[previous.objectId, industryObject()]]));
    const original = new Error("Malformed object response");
    client.getObject = async () => { throw original; };
    await assert.rejects(readIndustry(client, world, assemblyId), (error) => error === original);
    client.getObject = async () => ({ object: undefined }) as any;
    await assert.rejects(readIndustry(client, world, assemblyId), /Missing object response/);
    const unavailable = new Error("Sidecar request failed");
    const objects = new Map<string, ReadObject | Error>([
        [previous.objectId, industryObject()],
        [deriveLaneStateFieldId(previous.objectId), unavailable],
    ]);
    await assert.rejects(readIndustry(nativeReader(objects), world, assemblyId), (error) => error === unavailable);
});

test("upgrades preserve snapshot origins and resolve the separately introduced LaneState", async () => {
    const upgraded = { ...world, industryPackageId: "0x222", industryTypeOrigin: "0x111" };
    const firstVersion = { ...world, industryPackageId: "0x111" };
    assert.equal(
        deriveIndustryId(upgraded, assemblyId),
        deriveIndustryId(firstVersion, assemblyId)
    );
    assert.notEqual(deriveIndustryId(upgraded, assemblyId), deriveIndustryId(world, assemblyId));
    assert.throws(() => buildIndustryTransaction(upgraded, assemblyId, empty, "1002", null),
        /LaneState type origin is required/);
    const laneStateSignature = {
        reference: null,
        body: {
            $kind: "datatype" as const,
            datatype: { typeName: "0x333::smart_industry::LaneState", typeParameters: [] },
        },
    };
    const abi = { async getMoveFunction(input: SuiClientTypes.GetMoveFunctionOptions) {
        assert.deepEqual(input, { packageId: objectId("0x222"), moduleName: "smart_industry", name: "new_lane_state" });
        return { function: { ...input, visibility: "public" as const, isEntry: false,
            typeParameters: [], parameters: [], returns: [laneStateSignature] } };
    } };
    const industryLaneStateTypeOrigin = await resolveIndustryLaneStateTypeOrigin(abi, upgraded.industryPackageId);
    const data = buildIndustryTransaction(
        { ...upgraded, industryLaneStateTypeOrigin },
        assemblyId,
        {
            ...empty,
            blueprint_id: "1007",
            run_time: "12",
            inputs: [{ type_id: "95345", quantity: "10" }],
            blueprint_inputs: [{ type_id: "95345", quantity: "1", max_quantity: "400" }],
            blueprint_outputs: [{ type_id: "83463", quantity: "1", max_quantity: "500" }],
        },
        "1002",
        null
    ).getData();
    const calls = data.commands.filter((c) => c.$kind === "MoveCall").map((c) => c.MoveCall!);
    assert.deepEqual(
        calls.map((c) => c.function),
        ["new_item_stack", "new_recipe_slot", "new_recipe_slot", "new_snapshot", "idle_production", "new_lane_state", "create_with_lane_states"]
    );
    assert.ok(calls.every((c) => c.package === objectId("0x222")));
    const vectors = data.commands
        .filter((c) => c.$kind === "MakeMoveVec")
        .map((c) => c.MakeMoveVec!);
    assert.deepEqual(vectors.map((v) => v.type), [
        ...["ItemStack", "ItemStack", "RecipeSlot", "RecipeSlot"].map((type) => `${objectId("0x111")}::smart_industry::${type}`),
        `${objectId("0x333")}::smart_industry::LaneState`,
    ]);
    laneStateSignature.body.datatype.typeName = "0x333::smart_industry::Snapshot";
    await assert.rejects(resolveIndustryLaneStateTypeOrigin(abi, upgraded.industryPackageId), /does not return a LaneState/);
});

test("production builds finite and continuous runs while rejecting inconsistent stopped jobs", () => {
    const production = { job_id: "7", state: "RUNNING", requested_runs: "3", completed_runs: "1",
        run_started_at_ms: "1000", run_end_at_ms: "13000", stop_reason: null };
    assert.deepEqual(parseIndustryProduction(production), production);
    assert.equal(parseIndustryProduction({ ...production, requested_runs: null })?.requested_runs, null);
    for (const change of [{ requested_runs: "0" }, { completed_runs: "3" }, { job_id: 0 },
        { run_end_at_ms: "1000" }, { state: "STOPPED" }, { state: "STOPPED", stop_reason: "COMPLETED" }]) {
        assert.throws(() => parseIndustryProduction({ ...production, ...change }));
    }
    const snapshot = { ...empty, blueprint_id: "1007", run_time: "12" };
    const data = buildIndustryTransaction(world, assemblyId, snapshot, "1002", previous, production).getData();
    const calls = data.commands.filter(c => c.$kind === "MoveCall").map(c => c.MoveCall!.function);
    assert.deepEqual(calls, ["new_snapshot", "new_production", "new_lane_state", "sync_with_lane_states"]);
    assert.throws(() => buildIndustryTransaction(world, assemblyId, empty, "1002", previous, production), /blueprint/);
});

test("lane-aware PTBs preserve sorted lane identities and reject gaps at lane one", () => {
    const snapshot = { ...empty, blueprint_id: "1007", run_time: "12" };
    const production = { job_id: "7", state: "RUNNING" as const, requested_runs: "3", completed_runs: "1",
        run_started_at_ms: "1000", run_end_at_ms: "13000", stop_reason: null };
    const data = buildIndustryTransaction(world, assemblyId, snapshot, "1002", previous, null, [
        { lane_id: "1", production: null },
        { lane_id: "2", production },
    ]).getData();
    const calls = data.commands.filter(c => c.$kind === "MoveCall").map(c => c.MoveCall!.function);
    assert.deepEqual(calls, ["new_snapshot", "idle_production", "new_lane_state",
        "new_snapshot", "new_production", "new_lane_state", "sync_with_lane_states"]);
    assert.throws(() => buildIndustryTransaction(world, assemblyId, snapshot, "1002", previous, null, [
        { lane_id: "2", production },
    ]), /lane one/i);
});

test("lane-aware PTBs keep distinct blueprints and escrow in the same revision", () => {
    const production = { job_id: "8", state: "RUNNING" as const, requested_runs: null, completed_runs: "2",
        run_started_at_ms: "2000", run_end_at_ms: "14000", stop_reason: null };
    const second = { ...empty, blueprint_id: "1026", run_time: "30",
        inputs: [{ type_id: "44", quantity: "9" }],
        outputs: [{ type_id: "55", quantity: "4" }],
        blueprint_inputs: [{ type_id: "44", quantity: "3", max_quantity: "300" }],
        blueprint_outputs: [{ type_id: "55", quantity: "2", max_quantity: "200" }] };
    const lanes = parseIndustryLaneStates([
        { lane_id: "1", snapshot: empty, production: null },
        { lane_id: "2", snapshot: second, production },
    ]);
    const data = buildIndustryTransaction(
        world, assemblyId, empty, "1002", previous, null, undefined, lanes,
    ).getData();
    const calls = data.commands.filter(c => c.$kind === "MoveCall").map(c => c.MoveCall!.function);
    assert.deepEqual(calls, ["new_snapshot", "idle_production", "new_lane_state",
        "new_item_stack", "new_item_stack", "new_recipe_slot", "new_recipe_slot", "new_snapshot",
        "new_production", "new_lane_state", "sync_with_lane_states"]);
    const vectors = data.commands.filter((c) => c.$kind === "MakeMoveVec").map((c) => c.MakeMoveVec!);
    assert.ok(vectors.every((vector) => vector.type !== null));
    assert.equal(vectors.at(-1)?.type, `${objectId(world.packageId)}::smart_industry::LaneState`);
    assert.equal(vectors.at(-1)?.elements.length, 2);
});

test("production reads require the sidecar owner and matching inventory revision", async () => {
    const production = { job_id: "7", state: 2, requested_runs: "3", completed_runs: "1",
        run_started_at_ms: "1000", run_end_at_ms: "13000", stop_reason: "" };
    const record = { revision: "3", production };
    const owner = { $kind: "ObjectOwner" as const, ObjectOwner: previous.objectId };
    const client = nativeReader(new Map([
        [deriveProductionFieldId(previous.objectId), {
            owner, type: `0x2::dynamic_field::Field<u8, ${objectId("0x555")}::smart_industry::ProductionRecord>`,
            json: { name: 0, value: record },
        }],
        [previous.objectId, industryObject({ assembly_status: 2,
            snapshot: { ...empty, blueprint_id: "1007", run_time: "12" } })],
    ]));
    const result = await readIndustry(client, world, assemblyId);
    assert.equal(result?.productionMirrored, true);
    assert.equal(result?.production?.state, "DISCONTINUING");
    record.revision = "4";
    await assert.rejects(readIndustry(client, world, assemblyId), /revision changed/);
    assert.equal((await readIndustry(client, world, assemblyId, true))?.productionMirrored, false);
    record.revision = "3";
    owner.ObjectOwner = objectId("0xdead");
    await assert.rejects(readIndustry(client, world, assemblyId), /production field/);
});

test("native gRPC lane records preserve current and legacy production projections", async () => {
    const idle = { job_id: "0", state: 0, requested_runs: "0", completed_runs: "0",
        run_started_at_ms: "0", run_end_at_ms: "0", stop_reason: "" };
    const record = { revision: "3", lanes: [{ lane_id: "1", snapshot: empty, production: idle }] };
    const field: ReadObject = {
        owner: { $kind: "ObjectOwner", ObjectOwner: previous.objectId },
        type: `0x2::dynamic_field::Field<u8, ${objectId("0x555")}::smart_industry::LaneStateRecord>`,
        json: { name: 2, value: record },
    };
    const objects = new Map([
        [previous.objectId, industryObject()],
        [deriveLaneStateFieldId(previous.objectId), field],
    ]);
    const client = nativeReader(objects);
    const current = await readIndustry(client, world, assemblyId);
    assert.equal(current?.laneStatesMirrored, true);
    assert.deepEqual(current?.lanes, previous.lanes);
    record.revision = "4";
    await assert.rejects(readIndustry(client, world, assemblyId), /Lane state revision changed/);
    assert.equal((await readIndustry(client, world, assemblyId, true))?.laneStatesMirrored, false);
    record.revision = "3";
    objects.delete(deriveLaneStateFieldId(previous.objectId));
    field.type = field.type.replace("LaneStateRecord", "LaneProductionRecord");
    field.json!.name = 1;
    objects.set(deriveLaneProductionFieldId(previous.objectId), field);
    const legacy = await readIndustry(client, world, assemblyId);
    assert.equal(legacy?.productionsMirrored, true);
    assert.equal(legacy?.laneStatesMirrored, false);
    assert.deepEqual(legacy?.productions, previous.productions);
});
