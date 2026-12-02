import { normalizeSuiAddress } from "@mysten/sui/utils";
import { TransactionDataBuilder } from "@mysten/sui/transactions";
import { NETWORK_NODE_RADIUS_METERS } from "./networkNodeEnergyConfig";
import { verifySponsoredAssemblySignature } from "./suiAssemblyAdmin";
import type { AssemblySnapshot } from "./suiAssemblySnapshot";
import { isDetachedNetworkBinding, networkBindingKindForAssembly, type AdditionalNetworkBindingOperation,
  type NetworkBindingAssemblyKind } from "./storageNetworkBindingState";
import { matchesAdditionalNetworkTopology, type SuiStorageNetworkBindingIntent } from "./suiStorageNetworkBinding";

export interface StorageNetworkBindingActor {
  characterID: number;
  walletAddress: string;
  session: any;
  reauthenticate(): void;
}

type StorageNetworkBindingReader = Omit<StorageNetworkBindingActor, "walletAddress">;
type NativePowerBindingAction = "link" | "delink";

export interface StorageNetworkBindingRequest {
  operationID: string;
  assemblyID: number;
  sourceNodeID: number | null;
  destinationNodeID: number | null;
  operationKind?: AdditionalNetworkBindingOperation;
}

export interface StorageNetworkBindingNodeCandidate {
  nodeID: number;
  name: string;
  ownerID: number;
  distanceMeters: number;
}

export interface StorageNetworkBindingCandidate {
  assemblyID: number;
  name: string;
  sourceNode: StorageNetworkBindingNodeCandidate | null;
  destinations: StorageNetworkBindingNodeCandidate[];
  additionalNodeIDs?: number[];
  additionalNodes?: StorageNetworkBindingNodeCandidate[];
  additionalDestinations?: StorageNetworkBindingNodeCandidate[];
}

export function storageBindingDistance(storage: Pick<AssemblySnapshot, "position">, node: Pick<AssemblySnapshot, "position">): number {
  return Math.hypot(storage.position.x - node.position.x, storage.position.y - node.position.y, storage.position.z - node.position.z);
}

/** Only the active owner's offline assemblies are selectable. Foreign nodes may be destinations. */
export function listStorageBindingCandidates(
  assemblies: AssemblySnapshot[], characterID: number, solarSystemID: number,
  isAvailable: (assembly: AssemblySnapshot) => boolean,
  kind: NetworkBindingAssemblyKind = "storage_unit",
  readAdditionalNodeIDs?: (assembly: AssemblySnapshot) => number[] | null,
): StorageNetworkBindingCandidate[] {
  const nearby = assemblies.filter(assembly => assembly.solarSystemId === solarSystemID &&
    Number.isSafeInteger(Number(assembly.itemId)));
  const nodes = nearby.filter(assembly => assembly.kind === "network_node" && isAvailable(assembly));
  const candidates = nearby.filter(assembly => networkBindingKindForAssembly(assembly) === kind && assembly.ownerId === characterID &&
    assembly.status === 1 && isAvailable(assembly));
  return candidates.flatMap(storage => {
    const inRange = nodes.map(node => ({ node, distanceMeters: storageBindingDistance(storage, node) }))
      .filter(({ distanceMeters }) => distanceMeters <= NETWORK_NODE_RADIUS_METERS);
    const project = ({ node, distanceMeters }: typeof inRange[number]): StorageNetworkBindingNodeCandidate => ({
      nodeID: Number(node.itemId), name: node.name, ownerID: node.ownerId, distanceMeters,
    });
    const source = inRange.find(({ node }) => node.itemId === storage.networkNodeId);
    if (storage.networkNodeId ? !source : !storage.networkBindingRevision) return [];
    const additionalNodeIDs = source && readAdditionalNodeIDs ? readAdditionalNodeIDs(storage) : undefined;
    if (additionalNodeIDs === null) return [];
    const candidates = inRange.filter(({ node }) => node.itemId !== storage.networkNodeId)
      .sort((a, b) => a.distanceMeters - b.distanceMeters || Number(a.node.itemId) - Number(b.node.itemId));
    const destinations = additionalNodeIDs?.length ? [] : candidates
      .filter(({ node }) => (storage.energyRequired ?? 0) <= Number(node.maxEnergy)).map(project);
    if (!source && !destinations.length) return [];
    return [{ assemblyID: Number(storage.itemId), name: storage.name, sourceNode: source ? project(source) : null, destinations,
      ...(additionalNodeIDs ? { additionalNodeIDs,
        additionalNodes: candidates.filter(({ node }) => additionalNodeIDs.includes(Number(node.itemId))).map(project),
        additionalDestinations: candidates.filter(({ node }) => !additionalNodeIDs.includes(Number(node.itemId))).map(project),
      } : {}),
    }];
  });
}

type GrantProof = { nodeItemId: string; digest: string; grantId: string; expiresAtMs: number };
interface BindingOperation extends StorageNetworkBindingRequest {
  deploymentKey: string;
  intent: SuiStorageNetworkBindingIntent;
  walletAddress: string;
  approvals: Record<string, GrantProof>;
  closed?: "declined" | "canceled";
  outcome?: { status: "confirmed" | "failed"; digest: string; revision?: number };
}

const OFFER_MS = 120_000;
const GRANT_MS = 600_000;
export const STORAGE_BINDING_TRANSACTION = "storage-network-binding";

export function bindingError(code: string, params?: Record<string, unknown>): never {
  throw Object.assign(new Error(code), { code, params });
}

function nodes(operation: BindingOperation) {
  return [operation.intent.source, operation.intent.destination].filter(node => node !== null);
}

function describes(operation: BindingOperation, request: StorageNetworkBindingRequest) {
  return operation.assemblyID === request.assemblyID && operation.sourceNodeID === request.sourceNodeID &&
    operation.destinationNodeID === request.destinationNodeID && operation.operationKind === request.operationKind;
}

function requester(operation: BindingOperation, actor: StorageNetworkBindingActor) {
  return operation.intent.storage.ownerId === actor.characterID && operation.walletAddress === actor.walletAddress;
}

export function bindingActorSystemID(actor: Pick<StorageNetworkBindingReader, "session">): number {
  const { session } = actor;
  return Number(session.solarsystemid2 || session._space?.systemID || session.solarsystemid || session.locationid);
}

function storageNetworkBindingMetadata(operation: BindingOperation, deploymentKey: string) {
  return { kind: STORAGE_BINDING_TRANSACTION, transactionUUID: operation.operationID, deploymentKey,
    walletAddress: operation.walletAddress, assemblyID: operation.assemblyID, sourceNodeID: operation.sourceNodeID,
    destinationNodeID: operation.destinationNodeID,
    ...(operation.operationKind ? { operationKind: operation.operationKind } : {}) };
}

/** The worker is the only writer of requests, chain transactions and projections. */
export function createStorageNetworkBindingRuntime(options: {
  runExclusive: <T>(action: () => Promise<T>) => Promise<T>;
  getContext: () => any;
  hasOtherPrepared: () => boolean;
  captureIntent: (request: StorageNetworkBindingRequest, actor: StorageNetworkBindingReader, targeted?: boolean) => SuiStorageNetworkBindingIntent;
  listNearbyNativeLinkNodes?: (storage: AssemblySnapshot) => number[];
  listCandidates: (actor: StorageNetworkBindingActor) => {
    storageUnits: StorageNetworkBindingCandidate[];
    turrets: StorageNetworkBindingCandidate[];
    gates: StorageNetworkBindingCandidate[];
    industryFacilities: StorageNetworkBindingCandidate[];
  };
  assertIntentCurrent: (intent: SuiStorageNetworkBindingIntent, targeted?: boolean) => void;
  assertBindingSettled?: (intent: SuiStorageNetworkBindingIntent) => Promise<void>;
  inventoryFingerprint: (intent: SuiStorageNetworkBindingIntent) => string;
  project: (context: any, intent: SuiStorageNetworkBindingIntent, revision: number) => void;
  now?: () => number;
  verifySignature?: typeof verifySponsoredAssemblySignature;
}) {
  const now = options.now ?? Date.now;
  let offer: { operationID: string; deploymentKey: string; bytes: string; digest: string; sponsorAddress: string;
    expiresAt: number; inventory: string } | null = null;
  let submitting: BindingOperation | null = null;

  function hasPrepared() {
    if (offer && (offer.expiresAt <= now() || options.getContext()?.storageBindingDeploymentKey !== offer.deploymentKey)) offer = null;
    return offer !== null;
  }

  function isFenced(itemID: number) {
    const context = options.getContext();
    const pending = context?.executor.getPendingSponsored?.();
    const prepared = hasPrepared() ? record(context, offer!.operationID) : null;
    const operation = submitting ?? (pending?.kind === STORAGE_BINDING_TRANSACTION ? pending : prepared);
    return Boolean(operation && [operation.assemblyID, operation.sourceNodeID, operation.destinationNodeID].includes(itemID));
  }

  function record(context: any, operationID: string): BindingOperation | undefined {
    const operation = context?.state.storageBindingOperations?.[operationID];
    return operation?.deploymentKey === context?.storageBindingDeploymentKey ? operation : undefined;
  }

  function save(context: any, operation: BindingOperation) {
    const previous = context.state.storageBindingOperations;
    context.state.storageBindingOperations = { ...previous, [operation.operationID]: operation };
    try { context.save(); }
    catch (error) {
      context.state.storageBindingOperations = previous;
      throw error;
    }
  }

  async function withActor<T>(actor: StorageNetworkBindingReader, action: (context: any) => Promise<T>) {
    return options.runExclusive(async () => {
      actor.reauthenticate();
      const context = options.getContext();
      if (!context?.storageBindingDeploymentKey || context.synced.network !== "localnet") bindingError("DEPLOYMENT_UNAVAILABLE");
      await context.assertCurrent();
      actor.reauthenticate();
      return action(context);
    });
  }

  async function confirmCurrentTopology(context: any, intent: SuiStorageNetworkBindingIntent) {
    const affected = [intent.source, intent.destination].filter(node => node !== null);
    const topology = await context.storageBinding.readTopology(intent.storage, affected, Boolean(intent.operationKind));
    const expectedNode = intent.source ? context.chain.deriveId(intent.source.itemId) : null;
    if (topology.revision !== intent.expectedRevision || topology.nodeId !== expectedNode ||
        affected.some(node => topology.members[node.itemId] !== (node === intent.source)) ||
        (intent.operationKind && !matchesAdditionalNetworkTopology(context.chain.deriveId, intent, topology, false))) {
      bindingError("ASSEMBLY_STATE_CHANGED");
    }
  }

  function find(context: any, actor: StorageNetworkBindingActor, operationID: string) {
    const operation = record(context, operationID);
    if (!operation || (!requester(operation, actor) && !nodes(operation).some(node => node.ownerId === actor.characterID))) {
      bindingError("BINDING_REQUEST_NOT_FOUND");
    }
    return operation;
  }

  function requireRequester(operation: BindingOperation, actor: StorageNetworkBindingActor) {
    if (!requester(operation, actor)) bindingError("ACCESS_DENIED");
  }

  function requireNodeOwner(operation: BindingOperation, actor: StorageNetworkBindingActor, nodeID: number) {
    const node = nodes(operation).find(value => value.itemId === String(nodeID));
    if (!node || node.ownerId !== actor.characterID) bindingError("ACCESS_DENIED");
    return node;
  }

  function assertOpen(operation: BindingOperation) {
    if (operation.closed || operation.outcome) bindingError("BINDING_REQUEST_CLOSED");
  }

  function assertCurrent(operation: BindingOperation, actor: StorageNetworkBindingActor, requestSystem = false) {
    actor.reauthenticate();
    options.assertIntentCurrent(operation.intent);
    if (requestSystem && bindingActorSystemID(actor) !== operation.intent.storage.solarSystemId) {
      bindingError("ASSEMBLY_NOT_IN_CURRENT_SYSTEM");
    }
  }

  function describe(context: any, operation: BindingOperation, checked = new Map<string, boolean>(), bindingReady = false) {
    const journal = context.executor.getSponsored(operation.operationID);
    const status = operation.outcome?.status ?? operation.closed ?? (journal?.status === "pending" ? "pending"
      : journal?.status === "failure" ? "failed" : offer?.operationID === operation.operationID && hasPrepared()
        ? "prepared" : "awaiting_approval");
    return { operationID: operation.operationID, assemblyID: operation.assemblyID,
      assemblyKind: networkBindingKindForAssembly(operation.intent.storage),
      ...(operation.operationKind ? { operationKind: operation.operationKind } : {}),
      sourceNodeID: operation.sourceNodeID, destinationNodeID: operation.destinationNodeID,
      requesterID: operation.intent.storage.ownerId, expectedRevision: operation.intent.expectedRevision,
      solarSystemID: operation.intent.storage.solarSystemId, status, bindingReady,
      approvals: nodes(operation).map(node => ({ nodeID: Number(node.itemId), ownerID: node.ownerId,
        approval: operation.approvals[node.itemId] ?? null,
        ...(checked.has(node.itemId) ? { verified: checked.get(node.itemId)! } : {}),
      })),
      ...(operation.outcome ? { digest: operation.outcome.digest, revision: operation.outcome.revision } : {}),
      ...(journal?.status === "pending" || journal?.status === "failure" ? { digest: journal.digest } : {}) };
  }

  async function verifyGrant(context: any, operation: BindingOperation, proof: { nodeItemId: string; digest: string; grantId?: string }) {
    try { return await context.storageBinding.verifyGrant(operation.intent, proof) as GrantProof; }
    catch { return bindingError("BINDING_APPROVAL_INVALID", { nodeID: Number(proof.nodeItemId) }); }
  }

  async function verifyAll(context: any, operation: BindingOperation) {
    const approvals = nodes(operation).map(node => {
      const proof = operation.approvals[node.itemId];
      if (!proof) bindingError("BINDING_APPROVAL_REQUIRED", { nodeID: Number(node.itemId) });
      return proof;
    });
    try { return await Promise.all(approvals.map(proof => verifyGrant(context, operation, proof))); }
    catch (error) {
      if (offer?.operationID === operation.operationID) offer = null;
      throw error;
    }
  }

  function journalOperation(context: any, metadata: Record<string, any>) {
    const operation = record(context, metadata.transactionUUID);
    if (!operation || metadata.deploymentKey !== context.storageBindingDeploymentKey ||
        JSON.stringify(metadata) !== JSON.stringify(storageNetworkBindingMetadata(operation, context.storageBindingDeploymentKey))) {
      throw new Error("Storage Network Node binding transaction has mismatched journal metadata");
    }
    return operation;
  }

  async function reconcileSponsored(context: any, metadata: Record<string, any>, digest: string) {
    const operation = journalOperation(context, metadata);
    if (operation.outcome?.status === "confirmed" && operation.outcome.digest === digest) return;
    const topology = await context.storageBinding.confirmBinding(operation.intent, digest);
    await context.assertCurrent();
    options.project(context, operation.intent, topology.revision);
    save(context, { ...operation, outcome: { status: "confirmed", digest, revision: topology.revision } });
  }

  return {
    hasPrepared, isFenced, reconcileSponsored,
    reconcileSponsoredFailure(context: any, metadata: Record<string, any>, digest: string) {
      const operation = journalOperation(context, metadata);
      if (!operation.outcome) save(context, { ...operation, outcome: { status: "failed", digest } });
    },
    request(actor: StorageNetworkBindingActor, request: StorageNetworkBindingRequest) {
      return withActor(actor, async context => {
        const previous = record(context, request.operationID);
        if (previous) {
          requireRequester(previous, actor);
          if (!describes(previous, request)) bindingError("BINDING_REQUEST_CONFLICT");
          return describe(context, previous);
        }
        const intent = options.captureIntent(request, actor);
        const character = await context.getCharacter(actor.characterID, false);
        if (normalizeSuiAddress(character.address) !== actor.walletAddress) bindingError("ACCESS_DENIED");
        const operation: BindingOperation = { ...request, intent, deploymentKey: context.storageBindingDeploymentKey,
          walletAddress: actor.walletAddress, approvals: {} };
        await confirmCurrentTopology(context, intent);
        assertCurrent(operation, actor, true);
        save(context, operation);
        return describe(context, operation);
      });
    },
    list(actor: StorageNetworkBindingActor) {
      return withActor(actor, async context => Object.values<BindingOperation>(context.state.storageBindingOperations || {})
        .filter(operation => operation.deploymentKey === context.storageBindingDeploymentKey &&
          (requester(operation, actor) || nodes(operation).some(node => node.ownerId === actor.characterID)))
        .map(operation => describe(context, operation)));
    },
    candidates(actor: StorageNetworkBindingActor) {
      return withActor(actor, async () => ({ characterID: actor.characterID, ...options.listCandidates(actor) }));
    },
    nativeCandidate(actor: StorageNetworkBindingReader, assemblyID: number, action: NativePowerBindingAction) {
      return withActor(actor, async context => {
        const tracked: AssemblySnapshot | undefined = context.state.assemblies?.[String(assemblyID)];
        if (!tracked || tracked.ownerId !== actor.characterID || tracked.status !== 1 ||
            tracked.solarSystemId !== bindingActorSystemID(actor) || isFenced(assemblyID)) return false;

        const linking = action === "link";
        if (linking && !isDetachedNetworkBinding(tracked)) return false;
        const endpoints = linking ? options.listNearbyNativeLinkNodes?.(tracked) ?? [] : [Number(tracked.networkNodeId)];
        for (const nodeID of endpoints) {
          actor.reauthenticate();
          if (bindingActorSystemID(actor) !== tracked.solarSystemId) return false;
          if (!Number.isSafeInteger(nodeID) || nodeID <= 0 || isFenced(nodeID)) continue;
          try {
            const request = { operationID: "", assemblyID,
              sourceNodeID: linking ? null : nodeID, destinationNodeID: linking ? nodeID : null };
            const intent = options.captureIntent(request, actor, true);
            if (intent.storage.solarSystemId !== tracked.solarSystemId ||
                (linking && (!isDetachedNetworkBinding(intent.storage) ||
                  intent.expectedRevision !== tracked.networkBindingRevision))) return false;
            await confirmCurrentTopology(context, intent);
            actor.reauthenticate();
            options.assertIntentCurrent(intent, true);
            return bindingActorSystemID(actor) === intent.storage.solarSystemId;
          } catch { /* An unavailable endpoint cannot establish native eligibility. */ }
        }
        return false;
      });
    },
    status(actor: StorageNetworkBindingActor, operationID: string) {
      return withActor(actor, async context => {
        const operation = find(context, actor, operationID);
        const current = describe(context, operation);
        if (current.status !== "awaiting_approval" && current.status !== "prepared") return current;
        const isRequester = requester(operation, actor);
        const proofs = nodes(operation)
          .filter(node => isRequester || node.ownerId === actor.characterID)
          .flatMap(node => {
            const proof = operation.approvals[node.itemId];
            return proof ? [proof] : [];
          });
        if (!proofs.length) return current;
        const checked = new Map<string, boolean>();
        const eligibleProofs = proofs.filter(proof => {
          if (proof.expiresAtMs > now()) return true;
          checked.set(proof.nodeItemId, false);
          return false;
        });
        if (!eligibleProofs.length) return describe(context, operation, checked);

        try {
          assertCurrent(operation, actor, isRequester);
          const live: GrantProof[] = await context.storageBinding.readLiveGrants(operation.intent, eligibleProofs);
          assertCurrent(operation, actor, isRequester);
          const verified = new Set(live.filter(proof => proof.expiresAtMs > now()).map(proof => proof.nodeItemId));
          for (const proof of eligibleProofs) checked.set(proof.nodeItemId, verified.has(proof.nodeItemId));
        } catch { /* An unavailable or changed chain cannot establish readiness. */ }
        actor.reauthenticate();
        const bindingReady = isRequester && nodes(operation).every(node => checked.get(node.itemId) === true) &&
          !context.executor.hasPending() && !options.hasOtherPrepared() && (!hasPrepared() || offer!.operationID === operationID);
        return describe(context, operation, checked, bindingReady);
      });
    },
    prepareGrant(actor: StorageNetworkBindingActor, operationID: string, nodeID: number) {
      return withActor(actor, async context => {
        const operation = find(context, actor, operationID);
        const node = requireNodeOwner(operation, actor, nodeID);
        assertOpen(operation);
        if (context.executor.getSponsored(operationID)) bindingError("BINDING_REQUEST_CLOSED");
        assertCurrent(operation, actor);
        const expiresAtMs = now() + GRANT_MS - 15_000;
        const built = await context.storageBinding.buildGrantTransaction(operation.intent, node.itemId, expiresAtMs);
        if (built.sender !== actor.walletAddress) bindingError("ACCESS_DENIED");
        const bytes = await built.tx.build({ onlyTransactionKind: true, client: context.client });
        assertCurrent(operation, actor);
        return { operationID, nodeID, expiresAtMs, walletAddress: built.sender,
          transactionKind: Buffer.from(bytes).toString("base64") };
      });
    },
    approve(actor: StorageNetworkBindingActor, operationID: string, input: { nodeID: number; grantID: string; transactionDigest: string }) {
      return withActor(actor, async context => {
        const operation = find(context, actor, operationID);
        const node = requireNodeOwner(operation, actor, input.nodeID);
        assertOpen(operation);
        if (context.executor.getSponsored(operationID)) bindingError("BINDING_REQUEST_CLOSED");
        assertCurrent(operation, actor);
        const character = await context.getCharacter(actor.characterID, false);
        if (normalizeSuiAddress(character.address) !== actor.walletAddress) bindingError("ACCESS_DENIED");
        const proof = await verifyGrant(context, operation, { nodeItemId: node.itemId, grantId: input.grantID, digest: input.transactionDigest });
        assertCurrent(operation, actor);
        const updated = { ...operation, approvals: { ...operation.approvals, [node.itemId]: proof } };
        if (offer?.operationID === operationID && operation.approvals[node.itemId]?.grantId !== proof.grantId) offer = null;
        save(context, updated);
        return describe(context, updated);
      });
    },
    decline(actor: StorageNetworkBindingActor, operationID: string, nodeID: number) {
      return close(actor, operationID, "declined", nodeID);
    },
    cancel(actor: StorageNetworkBindingActor, operationID: string) {
      return close(actor, operationID, "canceled");
    },
    prepare(actor: StorageNetworkBindingActor, operationID: string) {
      return withActor(actor, async context => {
        const operation = find(context, actor, operationID);
        requireRequester(operation, actor);
        assertOpen(operation);
        if (context.executor.getSponsored(operationID)?.status === "failure") bindingError("BINDING_REQUEST_CLOSED");
        if (context.executor.hasPending() || options.hasOtherPrepared() || (hasPrepared() && offer!.operationID !== operationID)) {
          bindingError("SPONSOR_BUSY");
        }
        assertCurrent(operation, actor, true);
        const approvals = await verifyAll(context, operation);
        await options.assertBindingSettled?.(operation.intent);
        assertCurrent(operation, actor, true);
        const inventory = options.inventoryFingerprint(operation.intent);
        if (offer && offer.inventory === inventory) return offerResponse(operation, offer);
        offer = null;
        const built = await context.storageBinding.buildBindingTransaction(operation.intent, approvals);
        if (built.sender !== actor.walletAddress) bindingError("ACCESS_DENIED");
        assertCurrent(operation, actor, true);
        const prepared = await context.executor.prepareSponsored(built.tx, built.sender);
        await context.simulateSponsored(prepared.bytes);
        assertCurrent(operation, actor, true);
        if (inventory !== options.inventoryFingerprint(operation.intent)) bindingError("ASSEMBLY_STATE_CHANGED");
        const expiresAt = Math.min(now() + OFFER_MS, built.expiresAtMs, ...approvals.map(proof => proof.expiresAtMs));
        if (!Number.isSafeInteger(expiresAt) || expiresAt <= now()) bindingError("BINDING_APPROVAL_INVALID");
        offer = { ...prepared, expiresAt, deploymentKey: context.storageBindingDeploymentKey, operationID, inventory };
        return offerResponse(operation, offer!);
      });
    },
    submit(actor: StorageNetworkBindingActor, operationID: string, input: { transactionUUID: string; bytes: string; signature: string }) {
      return withActor(actor, async context => {
        const operation = find(context, actor, operationID);
        requireRequester(operation, actor);
        if (input.transactionUUID !== operationID) bindingError("TRANSACTION_MISMATCH");
        const journal = context.executor.getSponsored(operationID);
        const prepared = hasPrepared() && offer?.operationID === operationID ? offer : null;
        if (operation.outcome?.status === "confirmed") {
          if (TransactionDataBuilder.getDigestFromBytes(Buffer.from(input.bytes, "base64")) !== operation.outcome.digest) {
            bindingError("TRANSACTION_MISMATCH");
          }
          return describe(context, operation);
        }
        if (operation.outcome?.status === "failed") bindingError("TRANSACTION_FAILED", { digest: operation.outcome.digest });
        assertOpen(operation);
        if (journal?.status === "failure") bindingError("TRANSACTION_FAILED", { digest: journal.digest });
        if (!journal && !prepared) bindingError("TRANSACTION_NOT_FOUND");
        if (input.bytes !== (journal?.bytes ?? prepared!.bytes)) bindingError("TRANSACTION_MISMATCH");
        if (!await (options.verifySignature ?? verifySponsoredAssemblySignature)(input.bytes, input.signature, actor.walletAddress)) {
          bindingError("INVALID_SIGNATURE");
        }
        actor.reauthenticate();
        if (journal) {
          try { await context.executor.recover(); }
          catch { return submissionError(context, operationID); }
        } else {
          if (context.executor.hasPending() || options.hasOtherPrepared()) bindingError("SPONSOR_BUSY");
          const assertPrepared = () => {
            assertCurrent(operation, actor, true);
            if (prepared!.expiresAt <= now() || options.inventoryFingerprint(operation.intent) !== prepared!.inventory) {
              bindingError("ASSEMBLY_STATE_CHANGED");
            }
          };
          await verifyAll(context, operation);
          await options.assertBindingSettled?.(operation.intent);
          assertPrepared();
          submitting = operation;
          try {
            await context.executor.executeSponsored(storageNetworkBindingMetadata(operation, context.storageBindingDeploymentKey),
              input.bytes, input.signature, assertPrepared);
          } catch (error) {
            if (!context.executor.getSponsored(operationID)) throw error;
            return submissionError(context, operationID);
          } finally {
            submitting = null;
            offer = null;
          }
        }
        return describe(context, record(context, operationID)!);
      });
    },
  };

  function close(actor: StorageNetworkBindingActor, operationID: string, closed: BindingOperation["closed"], nodeID?: number) {
    return withActor(actor, async context => {
      const operation = find(context, actor, operationID);
      if (nodeID === undefined) requireRequester(operation, actor);
      else requireNodeOwner(operation, actor, nodeID);
      if (operation.closed === closed) return describe(context, operation);
      assertOpen(operation);
      if (context.executor.getSponsored(operationID)) bindingError("BINDING_REQUEST_CLOSED");
      if (nodeID !== undefined && operation.approvals[String(nodeID)]) bindingError("BINDING_GRANT_REVOCATION_REQUIRED");
      if (offer?.operationID === operationID) offer = null;
      const updated = { ...operation, closed };
      save(context, updated);
      return describe(context, updated);
    });
  }

  function offerResponse(operation: BindingOperation, prepared: NonNullable<typeof offer>) {
    return { operationID: operation.operationID, transactionUUID: operation.operationID, walletAddress: operation.walletAddress,
      sponsorAddress: prepared.sponsorAddress, expiresAt: prepared.expiresAt, digest: prepared.digest,
      transactionData: prepared.bytes, transactionBytes: prepared.bytes };
  }

  function submissionError(context: any, operationID: string): never {
    const journal = context.executor.getSponsored(operationID);
    return bindingError(journal?.status === "failure" ? "TRANSACTION_FAILED" : "TRANSACTION_PENDING", { digest: journal?.digest });
  }
}

type Runtime = ReturnType<typeof createStorageNetworkBindingRuntime>;
type Route = Exclude<keyof Runtime, "hasPrepared" | "isFenced" | "nativeCandidate" | "reconcileSponsored" | "reconcileSponsoredFailure">;
let active: Runtime | null = null;

export function registerStorageNetworkBindingRuntime(runtime: Runtime) {
  active = runtime;
  return () => { if (active === runtime) active = null; };
}

export function isStorageNetworkBindingFenced(itemID: number): boolean {
  return active?.isFenced(itemID) ?? false;
}

export async function getNativeAssemblyPowerBindingCandidate(
  actor: StorageNetworkBindingReader, assemblyID: number, action: NativePowerBindingAction,
) {
  try { return await active?.nativeCandidate(actor, assemblyID, action) === true; }
  catch { return false; }
}

export async function callStorageNetworkBinding<M extends Route>(method: M, ...args: Parameters<Runtime[M]>) {
  if (!active) return { success: false, errorMsg: "DEPLOYMENT_UNAVAILABLE" };
  try {
    const action = active[method] as (...values: Parameters<Runtime[M]>) => Promise<unknown>;
    return { success: true, data: await action(...args) };
  } catch (error: any) {
    return { success: false, errorMsg: error.code || "STORAGE_BINDING_REQUEST_FAILED", ...(error.params ? { params: error.params } : {}) };
  }
}
