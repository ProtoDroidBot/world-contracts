import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { parse, stringify } from "@iarna/toml";
import { bcs } from "@mysten/sui/bcs";
import { SuiGrpcClient } from "@mysten/sui/grpc";
import { fromBase58, normalizeStructTag, normalizeSuiAddress } from "@mysten/sui/utils";
import type { ExtractedObjectIds } from "./config";
import { findCreatedObjectId, getPublishedPackageId, readPublishOutputFile, typeName } from "./helper";
import { findUpgradeCapId } from "./update-feature-deployment";

type Publication = {
    source: { local: string };
    "original-id": string;
    "published-at": string;
    "upgrade-capability": string;
    version: number;
};
type PackageName = "world" | "world_gate" | "world_turret" | "world_catapult";
type LivePackage = NonNullable<Awaited<ReturnType<SuiGrpcClient["movePackageService"]["getPackage"]>>["response"]["package"]>;

const root = process.cwd();
const directory = path.join(root, "deployments", "localnet");
const publicationPath = path.join(root, "contracts", "world", "Pub.localnet.toml");
const extractedPath = path.join(directory, "extracted-object-ids.json");
const manifestPath = path.join(directory, "world-features.v1.json");
const cli = ["client", "--client.env", "localnet"];
const client = new SuiGrpcClient({ baseUrl: "http://127.0.0.1:9000", network: "localnet" });

function address(raw: unknown, label: string): string {
    if (typeof raw !== "string" || !/^0x[0-9a-f]{1,64}$/i.test(raw) || BigInt(raw) === 0n) {
        throw new Error(`Invalid ${label} address`);
    }
    return normalizeSuiAddress(raw);
}

function chainIdentifier(value: string): string {
    if (/^[a-f0-9]{8}$/i.test(value)) return value.toLowerCase();
    const bytes = fromBase58(value);
    if (bytes.length !== 32) throw new Error("Invalid Localnet chain identifier");
    return Buffer.from(bytes.subarray(0, 4)).toString("hex");
}

function readJson(file: string) {
    return JSON.parse(fs.readFileSync(file, "utf8"));
}

function atomicWrite(file: string, data: string) {
    if (fs.readFileSync(file, "utf8") === data) return;
    const temporary = `${file}.travel-${process.pid}.tmp`;
    fs.writeFileSync(temporary, data, { encoding: "utf8", flag: "wx" });
    fs.renameSync(temporary, file);
}

function readPublication() {
    const publication = parse(fs.readFileSync(publicationPath, "utf8"));
    if (publication["build-env"] !== "testnet" || typeof publication["chain-id"] !== "string" ||
        !Array.isArray(publication.published)) throw new Error("Invalid Localnet ephemeral publication");
    return publication;
}

function locatePublication(publication: ReturnType<typeof readPublication>, name: PackageName,
    originalId: string, capId: string): Publication {
    const entries = (publication.published as unknown as Publication[]).filter(entry =>
        typeof entry.source?.local === "string" && path.resolve(root, entry.source.local) === path.join(root, "contracts", name));
    const [entry] = entries;
    if (entries.length !== 1 || address(entry["original-id"], `${name} original package`) !== originalId ||
        address(entry["upgrade-capability"], `${name} publication UpgradeCap`) !== capId) {
        throw new Error(`${name} ephemeral publication does not match its original publish receipt`);
    }
    return entry;
}

async function readPackage(packageId: string, originalId: string): Promise<LivePackage> {
    const [description, stored] = await Promise.all([
        client.movePackageService.getPackage({ packageId }),
        client.ledgerService.getObject({ objectId: packageId, readMask: { paths: ["bcs"] } }),
    ]);
    const live = description.response.package;
    if (!live || address(live.storageId, "package storage ID") !== packageId ||
        address(live.originalId, "package original ID") !== originalId) {
        throw new Error(`Package ${packageId} is outside the existing ${originalId} upgrade lineage`);
    }
    // Localnet's normalized module response can omit the package linkage and type origins.
    const bytes = stored.response.object?.bcs?.value;
    const data = bytes ? bcs.Object.parse(bytes).data : null;
    if (data?.$kind !== "Package" || address(data.Package.id, "stored package ID") !== packageId ||
        BigInt(data.Package.version) !== live.version) {
        throw new Error(`Package ${packageId} does not match its stored object`);
    }
    return {
        ...live,
        typeOrigins: data.Package.typeOriginTable.map(entry => ({
            moduleName: entry.moduleName, datatypeName: entry.datatypeName, packageId: entry.package,
        })),
        linkage: Array.from(data.Package.linkageTable, ([originalId, entry]) => ({
            originalId, upgradedId: entry.upgradedId, upgradedVersion: BigInt(entry.upgradedVersion),
        })),
    };
}

function idValue(value: unknown): unknown {
    return typeof value === "object" && value ? (value as { id?: unknown; bytes?: unknown }).id ??
        (value as { bytes?: unknown }).bytes : value;
}

async function readUpgradeCap(capId: string, originalId: string) {
    const { object } = await client.getObject({ objectId: capId, include: { json: true } });
    if (normalizeStructTag(object.type) !== normalizeStructTag("0x2::package::UpgradeCap") || !object.json) {
        throw new Error(`Missing original UpgradeCap ${capId}`);
    }
    const packageId = address(idValue(object.json.package), "UpgradeCap package");
    const live = await readPackage(packageId, originalId);
    const version = Number(live.version);
    if (!Number.isSafeInteger(version) || version < 1 || Number(object.json.version) !== version) {
        throw new Error(`UpgradeCap ${capId} package version mismatch`);
    }
    const owner = object.owner?.$kind === "AddressOwner" ? object.owner.AddressOwner : null;
    return { live, packageId, version, owner };
}

function hasFunction(live: LivePackage, module: string, name: string): boolean {
    return live.modules.some(entry => entry.name === module && entry.functions.some(fn => fn.name === name));
}

function typeOrigin(live: LivePackage, module: string, name: string): string {
    const type = live.typeOrigins.find(entry => entry.moduleName === module && entry.datatypeName === name);
    return address(type?.packageId, `${module}::${name} defining package`);
}

async function main(mode: string) {
    if (!["--plan", "--record", "--execute"].includes(mode)) throw new Error("Invalid Localnet travel rollout mode");
    const extracted = readJson(extractedPath);
    const manifest = readJson(manifestPath);
    const worldReceipt = readPublishOutputFile(path.join(directory, "world_package.json"));
    const catapultReceipt = readPublishOutputFile(path.join(directory, "world_catapult_package.json"));
    const worldOriginal = address(getPublishedPackageId(worldReceipt.objectChanges), "original world");
    const catapultOriginal = address(getPublishedPackageId(catapultReceipt.objectChanges), "original Catapult");
    const worldCap = findUpgradeCapId(worldReceipt);
    const catapultCap = findUpgradeCapId(catapultReceipt);
    const catapult = manifest.capabilities?.catapult;
    const extractedCatapult = extracted.features?.catapult;
    const publication = readPublication();
    const chainId = chainIdentifier(String(publication["chain-id"]));
    if (extracted.network !== "localnet" || manifest.format !== "eve-frontier-world-features" || manifest.schemaVersion !== 1 ||
        manifest.chainId !== chainId || manifest.world?.packageId !== worldOriginal || extracted.world?.packageId !== worldOriginal ||
        catapult?.status !== "deployed" || catapult.typeOrigin !== catapultOriginal || !extractedCatapult) {
        throw new Error("Localnet publication, original receipts and deployment metadata disagree");
    }
    const registry = (receipt: typeof worldReceipt, original: string, module: string, name: string) =>
        address(findCreatedObjectId(receipt.objectChanges, typeName(original, module, name)), name);
    const objectRegistry = registry(worldReceipt, worldOriginal, "object_registry", "ObjectRegistry");
    const adminAcl = registry(worldReceipt, worldOriginal, "access", "AdminACL");
    const catapultRegistry = registry(catapultReceipt, catapultOriginal, "catapult", "CatapultRegistry");
    if (extracted.world.objectRegistry !== objectRegistry || manifest.world.objectRegistryId !== objectRegistry ||
        extracted.world.adminAcl !== adminAcl || manifest.world.adminAclId !== adminAcl ||
        extractedCatapult.registryId !== catapultRegistry || catapult.registryId !== catapultRegistry) {
        throw new Error("Localnet registries or AdminACL differ from the original deployment");
    }
    locatePublication(publication, "world", worldOriginal, worldCap);
    locatePublication(publication, "world_catapult", catapultOriginal, catapultCap);
    function splitAssembly(module: "gate" | "turret") {
        const name = `world_${module}` as const;
        const config = extracted.world[module];
        const published = manifest.world[module];
        if (!config && !published) return undefined;
        if (!config || !published || config.typeOrigin !== published.typeOrigin ||
            config.packageId !== published.packageId) {
            throw new Error(`Extracted and public ${module} deployment records disagree`);
        }
        const receipt = readPublishOutputFile(path.join(directory, `${name}_package.json`));
        const original = address(getPublishedPackageId(receipt.objectChanges), `${module} original package`);
        const cap = findUpgradeCapId(receipt);
        if (address(config.typeOrigin, `${module} type origin`) !== original) {
            throw new Error(`${module} deployment does not match its original publish receipt`);
        }
        locatePublication(publication, name, original, cap);
        return { name, original, cap, packageId: address(config.packageId, `${module} call package`) };
    }
    const gate = splitAssembly("gate");
    const turret = splitAssembly("turret");
    function assertCliChain() {
        const actual = execFileSync("sui", [...cli, "chain-identifier", "--format", "hex"], { encoding: "utf8" }).trim();
        if (chainIdentifier(actual) !== chainId) throw new Error("Sui CLI is outside the recorded Localnet chain");
    }
    const { response: chainService } = await client.ledgerService.getServiceInfo({});
    if (!chainService.chainId || chainIdentifier(chainService.chainId) !== chainId) {
        throw new Error("The live node does not match the Localnet deployment");
    }
    assertCliChain();

    let [world, latestCatapult, latestGate, latestTurret] = await Promise.all([
        readUpgradeCap(worldCap, worldOriginal), readUpgradeCap(catapultCap, catapultOriginal),
        gate && readUpgradeCap(gate.cap, gate.original),
        turret && readUpgradeCap(turret.cap, turret.original),
    ]);
    for (const [assembly, latest] of [[gate, latestGate], [turret, latestTurret]] as const) {
        if (assembly && latest?.packageId !== assembly.packageId) {
            await readPackage(assembly.packageId, assembly.original);
        }
    }
    for (const id of new Set([catapult.packageId, extractedCatapult.packageId])) {
        const packageId = address(id, "recorded Catapult package");
        if (packageId !== latestCatapult.packageId) await readPackage(packageId, catapultOriginal);
    }
    const retirementReady = (live: LivePackage, kind: string) => hasFunction(live, kind, "retire_released") &&
        (kind === "network_node" || hasFunction(live, kind, "retire_released_with_node"));
    const gateReady = (live: LivePackage) => hasFunction(live, "gate", "release_for_travel_relocation") &&
        hasFunction(live, "gate", "anchor_after_travel_relocation") && hasFunction(live, "gate", "jump_with_permit_at_revisions") &&
        retirementReady(live, "gate");
    const worldReady = (live: LivePackage) => hasFunction(live, "location", "retired_relocation_revision") &&
        ["assembly", "storage_unit", "network_node"].every(kind => retirementReady(live, kind)) &&
        (gate || gateReady(live)) && (turret || retirementReady(live, "turret"));
    const links = (live: LivePackage, original: string, current: string) => live.linkage.some(link =>
        normalizeSuiAddress(link.originalId ?? "0x0") === original &&
        normalizeSuiAddress(link.upgradedId ?? "0x0") === current);
    const splitGateReady = () => !latestGate || gateReady(latestGate.live) && links(latestGate.live, worldOriginal, world.packageId);
    const splitTurretReady = () => !latestTurret || retirementReady(latestTurret.live, "turret") &&
        links(latestTurret.live, worldOriginal, world.packageId);
    const catapultReady = () => hasFunction(latestCatapult.live, "catapult", "jump_at_travel_revisions") &&
        links(latestCatapult.live, worldOriginal, world.packageId) &&
        (!gate || !!latestGate && links(latestCatapult.live, gate.original, latestGate.packageId));
    if (mode === "--plan") {
        console.log(`World ${world.packageId}: ${worldReady(world.live) ? "guarded" : "upgrade required"}`);
        if (latestGate) console.log(`Gate ${latestGate.packageId}: ${splitGateReady() ? "guarded" : "upgrade required"}`);
        if (latestTurret) console.log(`Turret ${latestTurret.packageId}: ${splitTurretReady() ? "guarded" : "upgrade required"}`);
        console.log(`Catapult ${latestCatapult.packageId}: ${catapultReady() ? "guarded with current world linkage" : "upgrade required"}`);
        return;
    }

    function savePublication() {
        const latest = readPublication();
        if (latest["chain-id"] !== publication["chain-id"]) throw new Error("Localnet publication changed during travel rollout");
        let changed = false;
        for (const [name, original, cap, state] of [
            ["world", worldOriginal, worldCap, world], ["world_catapult", catapultOriginal, catapultCap, latestCatapult],
            ...(gate && latestGate ? [[gate.name, gate.original, gate.cap, latestGate] as const] : []),
            ...(turret && latestTurret ? [[turret.name, turret.original, turret.cap, latestTurret] as const] : []),
        ] as const) {
            const entry = locatePublication(latest, name, original, cap);
            if (Number(entry.version) > state.version) throw new Error(`${name} publication advanced during travel rollout`);
            if (entry["published-at"] !== state.packageId || entry.version !== state.version) {
                entry["published-at"] = state.packageId;
                entry.version = state.version;
                changed = true;
            }
        }
        // The CLI may have submitted successfully before it could finish updating the pubfile.
        if (changed) atomicWrite(publicationPath, stringify(latest));
    }

    function upgrade(name: PackageName, capOwner: string | null, capId: string) {
        if (mode !== "--execute") throw new Error(`The guarded ${name} package is missing. Run with --execute to upgrade it.`);
        if (!gate || !turret) {
            throw new Error("A monolithic deployment requires the corresponding monolithic contract sources to upgrade.");
        }
        assertCliChain();
        const sender = address(capOwner, `${name} UpgradeCap owner`);
        savePublication();
        execFileSync("sui", [...cli, "test-upgrade", "--build-env", "testnet", "--pubfile-path", publicationPath,
            "--upgrade-capability", capId, "--sender", sender], {
            cwd: path.join(root, "contracts", name), stdio: "inherit",
        });
    }

    if (!worldReady(world.live)) {
        upgrade("world", world.owner, worldCap);
        world = await readUpgradeCap(worldCap, worldOriginal);
        if (!worldReady(world.live)) throw new Error("The world UpgradeCap has not advanced to the guarded package");
    }
    if (gate && latestGate && !splitGateReady()) {
        upgrade(gate.name, latestGate.owner, gate.cap);
        latestGate = await readUpgradeCap(gate.cap, gate.original);
        if (!splitGateReady()) throw new Error("The Gate UpgradeCap has not advanced to the guarded package");
    }
    if (turret && latestTurret && !splitTurretReady()) {
        upgrade(turret.name, latestTurret.owner, turret.cap);
        latestTurret = await readUpgradeCap(turret.cap, turret.original);
        if (!splitTurretReady()) throw new Error("The Turret UpgradeCap has not advanced to the guarded package");
    }
    if (!catapultReady()) {
        upgrade("world_catapult", latestCatapult.owner, catapultCap);
        latestCatapult = await readUpgradeCap(catapultCap, catapultOriginal);
        if (!catapultReady()) throw new Error("The Catapult UpgradeCap has not advanced to the guarded world linkage");
    }
    const liveGate = latestGate?.live ?? world.live;
    const travelTypeOrigin = typeOrigin(liveGate, "gate", "TravelStatusKey");
    if (typeOrigin(liveGate, "gate", "TravelRelocationKey") !== travelTypeOrigin) {
        throw new Error("Gate travel state keys use different defining packages");
    }
    const travelRelocation: NonNullable<ExtractedObjectIds["travelRelocation"]> = {
        packageId: world.packageId,
        ...(latestGate && { gatePackageId: latestGate.packageId }),
        typeOrigin: typeOrigin(world.live, "location", "RelocationKey"),
        travelTypeOrigin,
        gateRouteTypeOrigin: typeOrigin(liveGate, "gate", "GateRouteKey"),
        catapultPackageId: latestCatapult.packageId,
        catapultTravelTypeOrigin: typeOrigin(latestCatapult.live, "catapult", "CatapultGateRevisionKey"),
    };

    const [currentWorld, currentCatapult, currentGate, currentTurret] = await Promise.all([
        readUpgradeCap(worldCap, worldOriginal), readUpgradeCap(catapultCap, catapultOriginal),
        gate && readUpgradeCap(gate.cap, gate.original),
        turret && readUpgradeCap(turret.cap, turret.original),
    ]);
    assertCliChain();
    if (currentWorld.packageId !== world.packageId || currentCatapult.packageId !== latestCatapult.packageId ||
        currentGate?.packageId !== latestGate?.packageId || currentTurret?.packageId !== latestTurret?.packageId) {
        throw new Error("A package advanced during travel rollout. Rerun to publish the current upgrade state.");
    }
    if (JSON.stringify(readJson(extractedPath)) !== JSON.stringify(extracted) ||
        JSON.stringify(readJson(manifestPath)) !== JSON.stringify(manifest)) {
        throw new Error("Localnet artifact metadata changed during travel rollout. Rerun to merge the current state.");
    }
    savePublication();
    extractedCatapult.packageId = latestCatapult.packageId;
    extracted.travelRelocation = travelRelocation;
    catapult.packageId = latestCatapult.packageId;
    for (const [module, latest] of [["gate", latestGate], ["turret", latestTurret]] as const) {
        if (!latest) continue;
        extracted.world[module].packageId = latest.packageId;
        manifest.world[module].packageId = latest.packageId;
    }
    // Publish the manifest last so sync can reject a partially published pair.
    atomicWrite(extractedPath, `${JSON.stringify(extracted, null, 2)}\n`);
    atomicWrite(manifestPath, `${JSON.stringify(manifest, null, 2)}\n`);
    console.log(`Recorded guarded world ${world.packageId} and Catapult ${latestCatapult.packageId} for Localnet ${chainId}.`);
}

main(process.argv[2] ?? "--plan").catch(error => {
    console.error(error.message);
    process.exitCode = 1;
});
