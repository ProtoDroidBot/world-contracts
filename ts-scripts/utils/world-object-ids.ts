import path from "node:path";
import type { SuiGrpcClient } from "@mysten/sui/grpc";
import { MODULES, WorldObjectIds } from "./config";
import {
    resolvePublishOutputPath,
    readPublishOutputFile,
    getPublishedPackageId,
    findCreatedObjectId,
    requireId,
    typeName,
} from "./helper";

export const EXTRACTED_OBJECT_IDS_FILENAME = "extracted-object-ids.json";

const cache = new Map<string, Promise<WorldObjectIds>>();

export function getExtractedObjectIdsPath(network: string): string {
    return path.resolve(process.cwd(), "deployments", network, EXTRACTED_OBJECT_IDS_FILENAME);
}

function getWorldPublishOutputPath(network: string): string {
    const pathOverride = process.env.WORLD_PUBLISH_OUTPUT;
    if (pathOverride) return pathOverride;
    return `./deployments/${network}/world_package.json`;
}

export function readWorldPublication(network: string) {
    const { objectChanges } = readPublishOutputFile(
        resolvePublishOutputPath(getWorldPublishOutputPath(network))
    );
    const packageId = getPublishedPackageId(objectChanges);
    const baseModules = objectChanges.find(change => change.type === "published")?.modules;
    const readSplitModule = (moduleName: "gate" | "turret", pathOverride: string | undefined) => {
        if (!Array.isArray(baseModules) || baseModules.includes(moduleName)) return undefined;

        const publishPath = resolvePublishOutputPath(
            pathOverride || `./deployments/${network}/world_${moduleName}_package.json`
        );
        const split = readPublishOutputFile(publishPath);
        const published = split.objectChanges.find(change => change.type === "published");
        const splitPackageId = getPublishedPackageId(split.objectChanges);
        if (splitPackageId === packageId || !Array.isArray(published?.modules) || !published.modules.includes(moduleName)) {
            throw new Error(`Invalid ${moduleName} publish output: ${publishPath}`);
        }
        return {
            package: { packageId: splitPackageId, typeOrigin: splitPackageId },
            objectChanges: split.objectChanges,
        };
    };
    return {
        packageId,
        objectChanges,
        gate: readSplitModule("gate", process.env.WORLD_GATE_PUBLISH_OUTPUT),
        turret: readSplitModule("turret", process.env.WORLD_TURRET_PUBLISH_OUTPUT),
    };
}

export function extractPublishedWorldIds(
    publication: ReturnType<typeof readWorldPublication>,
    governorAddress: string
): WorldObjectIds & { packageId: string } {
    const { packageId, objectChanges, gate, turret } = publication;
    return {
        packageId,
        governorCap: requireId(
            `GovernorCap (owner ${governorAddress})`,
            findCreatedObjectId(objectChanges, typeName(packageId, MODULES.WORLD, "GovernorCap"), {
                addressOwner: governorAddress,
            })
        ),
        serverAddressRegistry: requireId(
            "ServerAddressRegistry",
            findCreatedObjectId(objectChanges, typeName(packageId, MODULES.ACCESS, "ServerAddressRegistry"))
        ),
        adminAcl: requireId(
            "AdminACL",
            findCreatedObjectId(objectChanges, typeName(packageId, MODULES.ACCESS, "AdminACL"))
        ),
        objectRegistry: requireId(
            "ObjectRegistry",
            findCreatedObjectId(objectChanges, typeName(packageId, "object_registry", "ObjectRegistry"))
        ),
        energyConfig: requireId(
            "EnergyConfig",
            findCreatedObjectId(objectChanges, typeName(packageId, MODULES.ENERGY, "EnergyConfig"))
        ),
        fuelConfig: requireId(
            "FuelConfig",
            findCreatedObjectId(objectChanges, typeName(packageId, MODULES.FUEL, "FuelConfig"))
        ),
        gateConfig: requireId(
            "GateConfig",
            findCreatedObjectId(
                gate?.objectChanges ?? objectChanges,
                typeName(gate?.package.typeOrigin ?? packageId, MODULES.GATE, "GateConfig")
            )
        ),
        ...(gate && { gate: gate.package }),
        ...(turret && { turret: turret.package }),
    };
}

export async function resolveWorldObjectIds(
    _client: SuiGrpcClient,
    worldPackageId: string,
    governorAddress: string,
    network?: string
): Promise<WorldObjectIds> {
    const net = network ?? process.env.SUI_NETWORK ?? "localnet";
    const publication = readWorldPublication(net);
    const publishedWorldPackageId = publication.packageId;

    if (worldPackageId && publishedWorldPackageId !== worldPackageId) {
        throw new Error(
            [
                "WORLD_PACKAGE_ID does not match the publish output packageId.",
                `WORLD_PACKAGE_ID: ${worldPackageId}`,
                `publish output packageId: ${publishedWorldPackageId}`,
            ].join("\n")
        );
    }

    const key = `${publishedWorldPackageId}:${publication.gate?.package.packageId ?? ""}:${publication.turret?.package.packageId ?? ""}:${governorAddress}`;
    const cached = cache.get(key);
    if (cached) return await cached;

    const idsPromise = Promise.resolve().then(() => {
        const { packageId: _packageId, ...ids } = extractPublishedWorldIds(publication, governorAddress);
        return ids;
    });

    cache.set(key, idsPromise);
    return await idsPromise;
}
