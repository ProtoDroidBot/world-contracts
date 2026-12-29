/// Durable Smart Assembly access grants and guarded cross-owner storage moves.
///
/// A policy is derived from the world ObjectRegistry and an assembly object ID.
/// Grants are independently derived beneath that policy from `(policy_id, 16-byte grant_id)`, which
/// lets clients calculate and verify every object ID before accepting it.
///
/// Owner grants require the current AccessCap recorded when the policy was made.
/// Delegation is attenuating: children cannot outlive their parent, acquire new
/// capabilities, or retain the same delegation depth. Inventory capabilities
/// are intentionally owner-issued only; this makes every custody transaction
/// independently valid even after an ancestor grant is revoked.
module world_assembly_access::assembly_access;

use character::identity;
use core::{
    access,
    access_cap::AccessCap,
    admin_service::AdminACL,
    entity::Entity,
    entity_key,
    object_registry::ObjectRegistry,
    request::Request,
    requirement::{Self, Requirement}
};
use inventory::{inventory::{Self, CargoIn, CargoOut}, item::Item};
use power::grid_load;
use std::{bcs, string::String};
use sui::{clock::{Self, Clock}, derived_object, event};
use variant::variant::VariantKey;
use world_action_queue::authorization;
use world_npc::npc::{Self, NpcProfile};

#[error(code = 0)]
const ENotAssemblyOwner: vector<u8> = b"AccessCap does not authorize this assembly access policy";
#[error(code = 1)]
const EPolicyMismatch: vector<u8> = b"Access policy does not match this registry or assembly";
#[error(code = 2)]
const EGrantIdInvalid: vector<u8> = b"Access grant ID must be exactly 16 bytes";
#[error(code = 3)]
const EPrincipalInvalid: vector<u8> = b"Access principal kind or identifier is invalid";
#[error(code = 4)]
const ECapabilitiesInvalid: vector<u8> =
    b"Access capability mask is empty or contains unknown bits";
#[error(code = 5)]
const EExpiryInvalid: vector<u8> = b"Access grant expiry is invalid";
#[error(code = 6)]
const EDelegationInvalid: vector<u8> = b"Delegated access is amplified or is not delegable";
#[error(code = 7)]
const EGrantInactive: vector<u8> = b"Access grant is revoked, expired, or stale";
#[error(code = 8)]
const ESubjectUnauthorized: vector<u8> = b"Transaction sender is not the access grant subject";
#[error(code = 9)]
const EStaleRevision: vector<u8> = b"Access policy or grant revision changed; read and retry";
#[error(code = 10)]
const ECustodyDelegationForbidden: vector<u8> =
    b"Inventory custody capabilities must be issued directly by the assembly owner";
#[error(code = 11)]
const EStorageBindingMismatch: vector<u8> =
    b"Storage Unit does not match its assembly access policy";
#[error(code = 12)]
const EActionIdInvalid: vector<u8> = b"Assembly action ID must be exactly 16 bytes";
#[error(code = 13)]
const EActionPayloadInvalid: vector<u8> =
    b"Assembly action type, payload, or commitment is invalid";
#[error(code = 14)]
const EActionExpiryInvalid: vector<u8> = b"Assembly action expiry is invalid";
#[error(code = 15)]
const EActionStateInvalid: vector<u8> = b"Assembly action is not in the required state";
#[error(code = 16)]
const EActionClaimInvalid: vector<u8> = b"Assembly action claim duration or claimant is invalid";
#[error(code = 17)]
const EServerUnauthorized: vector<u8> = b"Assembly action requires an authorized world server";

const PRINCIPAL_OWNER: u8 = 0;
const PRINCIPAL_PLAYER: u8 = 1;
const PRINCIPAL_NPC: u8 = 2;
const PRINCIPAL_TRIBE: u8 = 3;
const PRINCIPAL_FACTION: u8 = 4;

const CAP_GUI_VIEW: u64 = 1;
const CAP_OPERATE: u64 = 2;
const CAP_INVENTORY_DEPOSIT: u64 = 4;
const CAP_INVENTORY_WITHDRAW: u64 = 8;
const CAP_CONFIGURE: u64 = 16;
const CAP_MANAGE_ACCESS: u64 = 32;
const CAP_ALL: u64 = 63;
const CAP_CUSTODY: u64 = CAP_INVENTORY_DEPOSIT | CAP_INVENTORY_WITHDRAW;
const GRANT_ID_LENGTH: u64 = 16;
const CUSTODY_OWNED_TO_OPEN: u8 = 1;
const CUSTODY_OPEN_TO_OWNED: u8 = 2;
const CUSTODY_OPEN_TO_OPEN: u8 = 3;
const ACTION_ID_LENGTH: u64 = 16;
const ACTION_COMMITMENT_LENGTH: u64 = 32;
const ACTION_TYPE_MAX_LENGTH: u64 = 96;
const ACTION_PAYLOAD_MAX_LENGTH: u64 = 16384;
const ACTION_OUTCOME_MAX_LENGTH: u64 = 16384;
const ACTION_MAX_TTL_MS: u64 = 7 * 24 * 60 * 60 * 1000;
const ACTION_MAX_CLAIM_TTL_MS: u64 = 5 * 60 * 1000;
const ACTION_QUEUED: u8 = 0;
const ACTION_CLAIMED: u8 = 1;
const ACTION_FULFILLED: u8 = 2;
const ACTION_FAILED: u8 = 3;
const ACTION_CANCELLED: u8 = 4;

public struct AssemblyAccessPolicyKey has copy, drop, store { assembly_id: ID }

public struct AssemblyAccessGrantKey has copy, drop, store {
    policy_id: ID,
    grant_id: vector<u8>,
}

/// Deterministic key shared by the server journal and every dApp queue. UUID
/// bytes are used instead of an address so actions can be prepared offline and
/// retried without creating duplicate objects.
public struct AssemblyActionKey has copy, drop, store { action_id: vector<u8> }

public struct AssemblyAccessPolicy has key {
    id: UID,
    registry_id: ID,
    tenant: String,
    generation: u64,
    assembly_id: ID,
    owner_cap_id: ID,
    revision: u64,
}

public struct AssemblyAccessGrant has key {
    id: UID,
    registry_id: ID,
    tenant: String,
    policy_generation: u64,
    policy_id: ID,
    assembly_id: ID,
    grant_id: vector<u8>,
    recipient_kind: u8,
    recipient_id: String,
    capabilities: u64,
    grantor_kind: u8,
    grantor_id: String,
    parent_grant_id: Option<ID>,
    expires_at_ms: u64,
    delegable: bool,
    delegation_depth: u8,
    revision: u64,
    policy_revision: u64,
    revoked: bool,
}

/// Authoritative cross-assembly action. The local server journal and dApp task
/// queue are projections of this shared object, never independent queues.
public struct AssemblyAction has key {
    id: UID,
    registry_id: ID,
    action_id: vector<u8>,
    source_assembly_id: ID,
    target_assembly_id: ID,
    creator: address,
    action_type: vector<u8>,
    payload: vector<u8>,
    payload_commitment: vector<u8>,
    priority: u64,
    priority_flags: u64,
    created_at_ms: u64,
    expires_at_ms: u64,
    status: u8,
    revision: u64,
    claimed_by: address,
    claim_expires_at_ms: u64,
    outcome: vector<u8>,
    server_action: bool,
}

/// Package-owned root for deterministic access policies.
public struct AssemblyAccessRegistry has key {
    id: UID,
}

public struct AssemblyAccessPolicyCreated has copy, drop {
    policy_id: ID,
    registry_id: ID,
    assembly_id: ID,
    owner_cap_id: ID,
    revision: u64,
}

public struct AssemblyAccessGrantCreated has copy, drop {
    grant_object_id: ID,
    policy_id: ID,
    assembly_id: ID,
    grant_id: vector<u8>,
    recipient_kind: u8,
    recipient_id: String,
    capabilities: u64,
    grantor_kind: u8,
    grantor_id: String,
    parent_grant_id: Option<ID>,
    expires_at_ms: u64,
    delegable: bool,
    delegation_depth: u8,
    policy_revision: u64,
}

public struct AssemblyAccessGrantRevoked has copy, drop {
    grant_object_id: ID,
    policy_id: ID,
    assembly_id: ID,
    grant_id: vector<u8>,
    policy_revision: u64,
    grant_revision: u64,
}

public struct AssemblyCustodyTransferred has copy, drop {
    operation_id: vector<u8>,
    custody_kind: u8,
    source_assembly_id: ID,
    destination_assembly_id: ID,
    actor_character_id: ID,
    type_id: u64,
    quantity: u64,
}

public struct AssemblyActionQueued has copy, drop {
    action_object_id: ID,
    registry_id: ID,
    action_id: vector<u8>,
    source_assembly_id: ID,
    target_assembly_id: ID,
    creator: address,
    action_type: vector<u8>,
    payload_commitment: vector<u8>,
    priority: u64,
    priority_flags: u64,
    created_at_ms: u64,
    expires_at_ms: u64,
    server_action: bool,
}

public struct AssemblyActionTransitioned has copy, drop {
    action_object_id: ID,
    action_id: vector<u8>,
    actor: address,
    status: u8,
    revision: u64,
    at_ms: u64,
}

public fun policy_key(assembly_id: ID): AssemblyAccessPolicyKey {
    AssemblyAccessPolicyKey { assembly_id }
}

public fun grant_key(policy_id: ID, grant_id: vector<u8>): AssemblyAccessGrantKey {
    AssemblyAccessGrantKey { policy_id, grant_id }
}

public fun action_key(action_id: vector<u8>): AssemblyActionKey {
    AssemblyActionKey { action_id }
}

/// Establish the unique policy for any assembly type.
public fun create_policy(
    registry: &mut ObjectRegistry,
    access_registry: &mut AssemblyAccessRegistry,
    assembly_id: ID,
    assembly: &Entity,
    owner_cap: &AccessCap,
    _ctx: &mut TxContext,
) {
    authorization::assert_owner(assembly, owner_cap, assembly_id);
    assert!(
        registry.exists(assembly.key()) && registry.derive_id(assembly.key()) == assembly.id().to_address(),
        EPolicyMismatch,
    );
    let uid = derived_object::claim(&mut access_registry.id, policy_key(assembly_id));
    let policy_id = object::uid_to_inner(&uid);
    let owner_cap_id = object::id(owner_cap);
    let policy = AssemblyAccessPolicy {
        id: uid,
        registry_id: object::id(registry),
        tenant: assembly.key().tenant(),
        generation: 1,
        assembly_id,
        owner_cap_id,
        revision: 1,
    };
    event::emit(AssemblyAccessPolicyCreated {
        policy_id,
        registry_id: object::id(registry),
        assembly_id,
        owner_cap_id,
        revision: 1,
    });
    transfer::share_object(policy);
}

public struct AssemblyAccessPolicyRebound has copy, drop {
    policy_id: ID,
    owner_cap_id: ID,
    generation: u64,
    revision: u64,
}

/// Recover the stable policy after core revoked/reissued the Entity cap.
/// A new generation permanently invalidates every previously issued grant.
public fun rebind_policy(
    policy: &mut AssemblyAccessPolicy,
    assembly: &Entity,
    owner_cap: &AccessCap,
    expected_revision: u64,
) {
    authorization::assert_owner(assembly, owner_cap, policy.assembly_id);
    assert!(policy.revision == expected_revision, EStaleRevision);
    let cap_id = object::id(owner_cap);
    if (policy.owner_cap_id == cap_id) return;
    policy.owner_cap_id = cap_id;
    policy.generation = policy.generation + 1;
    policy.revision = policy.revision + 1;
    event::emit(AssemblyAccessPolicyRebound {
        policy_id: object::id(policy),
        owner_cap_id: cap_id,
        generation: policy.generation,
        revision: policy.revision,
    });
}

fun init(ctx: &mut TxContext) {
    transfer::share_object(AssemblyAccessRegistry { id: object::new(ctx) });
}

#[test_only]
public fun init_for_testing(ctx: &mut TxContext) {
    init(ctx);
}

public fun access_registry_id(registry: &AssemblyAccessRegistry): ID {
    object::id(registry)
}

/// Queue an owner-authored dApp action. The action is immediately shared so a
/// server, another assembly owner, or an indexer can consume the same object.
public fun queue_action(
    access_registry: &mut AssemblyAccessRegistry,
    source_assembly_id: ID,
    target_assembly_id: ID,
    source_assembly: &Entity,
    source_owner_cap: &AccessCap,
    action_id: vector<u8>,
    action_type: vector<u8>,
    payload: vector<u8>,
    payload_commitment: vector<u8>,
    priority: u64,
    priority_flags: u64,
    expires_at_ms: u64,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    authorization::assert_owner(source_assembly, source_owner_cap, source_assembly_id);
    create_action(
        access_registry,
        source_assembly_id,
        target_assembly_id,
        action_id,
        action_type,
        payload,
        payload_commitment,
        priority,
        priority_flags,
        expires_at_ms,
        false,
        clock,
        ctx,
    );
}

/// Queue a world-observed action such as a neighboring-system scan alert.
/// Only an address registered by the deployed world may use this path.
public fun queue_server_action(
    access_registry: &mut AssemblyAccessRegistry,
    server_registry: &AdminACL,
    source_assembly_id: ID,
    target_assembly_id: ID,
    action_id: vector<u8>,
    action_type: vector<u8>,
    payload: vector<u8>,
    payload_commitment: vector<u8>,
    priority: u64,
    priority_flags: u64,
    expires_at_ms: u64,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    assert!(server_registry.is_admin(ctx.sender()), EServerUnauthorized);
    create_action(
        access_registry,
        source_assembly_id,
        target_assembly_id,
        action_id,
        action_type,
        payload,
        payload_commitment,
        priority,
        priority_flags,
        expires_at_ms,
        true,
        clock,
        ctx,
    );
}

fun create_action(
    access_registry: &mut AssemblyAccessRegistry,
    source_assembly_id: ID,
    target_assembly_id: ID,
    action_id: vector<u8>,
    action_type: vector<u8>,
    payload: vector<u8>,
    payload_commitment: vector<u8>,
    priority: u64,
    priority_flags: u64,
    expires_at_ms: u64,
    server_action: bool,
    clock: &Clock,
    ctx: &TxContext,
) {
    assert!(action_id.length() == ACTION_ID_LENGTH, EActionIdInvalid);
    assert!(
        !action_type.is_empty() && action_type.length() <= ACTION_TYPE_MAX_LENGTH &&
            payload.length() <= ACTION_PAYLOAD_MAX_LENGTH &&
            payload_commitment.length() == ACTION_COMMITMENT_LENGTH,
        EActionPayloadInvalid,
    );
    let created_at_ms = clock.timestamp_ms();
    assert!(
        expires_at_ms > created_at_ms && expires_at_ms - created_at_ms <= ACTION_MAX_TTL_MS,
        EActionExpiryInvalid,
    );
    let uid = derived_object::claim(&mut access_registry.id, action_key(copy action_id));
    let action_object_id = object::uid_to_inner(&uid);
    let registry_id = object::id(access_registry);
    let creator = ctx.sender();
    event::emit(AssemblyActionQueued {
        action_object_id,
        registry_id,
        action_id: copy action_id,
        source_assembly_id,
        target_assembly_id,
        creator,
        action_type: copy action_type,
        payload_commitment: copy payload_commitment,
        priority,
        priority_flags,
        created_at_ms,
        expires_at_ms,
        server_action,
    });
    transfer::share_object(AssemblyAction {
        id: uid,
        registry_id,
        action_id,
        source_assembly_id,
        target_assembly_id,
        creator,
        action_type,
        payload,
        payload_commitment,
        priority,
        priority_flags,
        created_at_ms,
        expires_at_ms,
        status: ACTION_QUEUED,
        revision: 1,
        claimed_by: @0x0,
        claim_expires_at_ms: 0,
        outcome: vector[],
        server_action,
    });
}

public fun claim_action(
    action: &mut AssemblyAction,
    target_assembly: &Entity,
    target_owner_cap: &AccessCap,
    claim_ttl_ms: u64,
    clock: &Clock,
    ctx: &TxContext,
) {
    authorization::assert_owner(target_assembly, target_owner_cap, action.target_assembly_id);
    claim(action, claim_ttl_ms, clock, ctx.sender());
}

public fun claim_server_action(
    action: &mut AssemblyAction,
    server_registry: &AdminACL,
    claim_ttl_ms: u64,
    clock: &Clock,
    ctx: &TxContext,
) {
    assert!(server_registry.is_admin(ctx.sender()), EServerUnauthorized);
    claim(action, claim_ttl_ms, clock, ctx.sender());
}

fun claim(action: &mut AssemblyAction, claim_ttl_ms: u64, clock: &Clock, actor: address) {
    let at_ms = clock.timestamp_ms();
    assert!(at_ms < action.expires_at_ms, EActionExpiryInvalid);
    if (
        action.status == ACTION_CLAIMED && action.claimed_by == actor &&
            action.claim_expires_at_ms > at_ms
    ) {
        return
    };
    if (action.status == ACTION_CLAIMED && action.claim_expires_at_ms <= at_ms) {
        action.status = ACTION_QUEUED;
        action.claimed_by = @0x0;
        action.claim_expires_at_ms = 0;
    };
    assert!(action.status == ACTION_QUEUED, EActionStateInvalid);
    assert!(claim_ttl_ms > 0 && claim_ttl_ms <= ACTION_MAX_CLAIM_TTL_MS, EActionClaimInvalid);
    action.status = ACTION_CLAIMED;
    action.claimed_by = actor;
    action.claim_expires_at_ms = at_ms + claim_ttl_ms;
    action.revision = action.revision + 1;
    emit_action_transition(action, actor, at_ms);
}

public fun release_server_action(
    action: &mut AssemblyAction,
    server_registry: &AdminACL,
    clock: &Clock,
    ctx: &TxContext,
) {
    assert!(server_registry.is_admin(ctx.sender()), EServerUnauthorized);
    assert!(
        action.status == ACTION_CLAIMED && action.claimed_by == ctx.sender(),
        EActionClaimInvalid,
    );
    action.status = ACTION_QUEUED;
    action.claimed_by = @0x0;
    action.claim_expires_at_ms = 0;
    action.revision = action.revision + 1;
    emit_action_transition(action, ctx.sender(), clock.timestamp_ms());
}

public fun complete_server_action(
    action: &mut AssemblyAction,
    server_registry: &AdminACL,
    succeeded: bool,
    outcome: vector<u8>,
    clock: &Clock,
    ctx: &TxContext,
) {
    assert!(server_registry.is_admin(ctx.sender()), EServerUnauthorized);
    assert!(
        action.status == ACTION_CLAIMED && action.claimed_by == ctx.sender(),
        EActionClaimInvalid,
    );
    assert!(outcome.length() <= ACTION_OUTCOME_MAX_LENGTH, EActionPayloadInvalid);
    action.status = if (succeeded) ACTION_FULFILLED else ACTION_FAILED;
    action.outcome = outcome;
    action.claimed_by = @0x0;
    action.claim_expires_at_ms = 0;
    action.revision = action.revision + 1;
    emit_action_transition(action, ctx.sender(), clock.timestamp_ms());
}

public fun cancel_action(
    action: &mut AssemblyAction,
    source_assembly: &Entity,
    source_owner_cap: &AccessCap,
    clock: &Clock,
    ctx: &TxContext,
) {
    authorization::assert_owner(source_assembly, source_owner_cap, action.source_assembly_id);
    let at_ms = clock.timestamp_ms();
    assert!(
        action.status == ACTION_QUEUED ||
            (action.status == ACTION_CLAIMED && action.claim_expires_at_ms <= at_ms),
        EActionStateInvalid,
    );
    action.status = ACTION_CANCELLED;
    action.claimed_by = @0x0;
    action.claim_expires_at_ms = 0;
    action.revision = action.revision + 1;
    emit_action_transition(action, ctx.sender(), at_ms);
}

fun emit_action_transition(action: &AssemblyAction, actor: address, at_ms: u64) {
    event::emit(AssemblyActionTransitioned {
        action_object_id: object::id(action),
        action_id: copy action.action_id,
        actor,
        status: action.status,
        revision: action.revision,
        at_ms,
    });
}

public fun action_id(action: &AssemblyAction): vector<u8> { action.action_id }

public fun action_source(action: &AssemblyAction): ID { action.source_assembly_id }

public fun action_target(action: &AssemblyAction): ID { action.target_assembly_id }

public fun action_type(action: &AssemblyAction): &vector<u8> { &action.action_type }

public fun action_payload(action: &AssemblyAction): &vector<u8> { &action.payload }

public fun action_payload_commitment(action: &AssemblyAction): &vector<u8> {
    &action.payload_commitment
}

public fun action_priority(action: &AssemblyAction): u64 { action.priority }

public fun action_priority_flags(action: &AssemblyAction): u64 { action.priority_flags }

public fun action_status(action: &AssemblyAction): u8 { action.status }

public fun action_revision(action: &AssemblyAction): u64 { action.revision }

public fun action_expires_at_ms(action: &AssemblyAction): u64 { action.expires_at_ms }

public fun action_outcome(action: &AssemblyAction): &vector<u8> { &action.outcome }

public fun action_is_server_authored(action: &AssemblyAction): bool { action.server_action }

public fun action_queued_status(): u8 { ACTION_QUEUED }

public fun action_claimed_status(): u8 { ACTION_CLAIMED }

public fun action_fulfilled_status(): u8 { ACTION_FULFILLED }

public fun action_failed_status(): u8 { ACTION_FAILED }

public fun action_cancelled_status(): u8 { ACTION_CANCELLED }

/// Configure v1 CargoIn/CargoOut permissions to require a direct access grant.
/// Inventory actions retain their own quantity, power, docking, and tenant checks.
public fun bind_storage_unit(
    policy: &AssemblyAccessPolicy,
    storage_unit: &mut Entity,
    owner_cap: &AccessCap,
    ctx: &mut TxContext,
) {
    assert!(storage_unit.id() == policy.assembly_id, EStorageBindingMismatch);
    assert_owner(policy, storage_unit, owner_cap);
    let mut req = access::set_rule<CargoIn>(
        storage_unit,
        option::none(),
        vector[grant_requirement(policy, CAP_INVENTORY_DEPOSIT)],
        ctx,
    );
    storage_unit.verify_owner(&mut req, owner_cap);
    storage_unit.complete_request(req);
    let mut req = access::set_rule<CargoOut>(
        storage_unit,
        option::none(),
        vector[grant_requirement(policy, CAP_INVENTORY_WITHDRAW)],
        ctx,
    );
    storage_unit.verify_owner(&mut req, owner_cap);
    storage_unit.complete_request(req);
}

public struct GrantRequirement has drop { policy_id: ID, capability: u64 }

/// A rule that the Entity owner can attach to a named permission or action.
public fun grant_requirement(policy: &AssemblyAccessPolicy, capability: u64): Requirement {
    validate_capabilities(capability);
    requirement::from_config(
        option::none(),
        GrantRequirement { policy_id: object::id(policy), capability },
    )
}

public fun authorize_character(
    req: &mut Request,
    entity: &Entity,
    policy: &AssemblyAccessPolicy,
    grant: &AssemblyAccessGrant,
    character: &Entity,
    capability: u64,
    clock: &Clock,
    ctx: &TxContext,
) {
    assert_character_capability(policy, grant, character, capability, clock, ctx);
    assert!(entity.key().tenant() == character.key().tenant(), ESubjectUnauthorized);
    finish_grant(req, entity, policy, capability);
}

public fun authorize_npc(
    req: &mut Request,
    entity: &Entity,
    policy: &AssemblyAccessPolicy,
    grant: &AssemblyAccessGrant,
    character: &Entity,
    profile: &NpcProfile,
    capability: u64,
    clock: &Clock,
    ctx: &TxContext,
) {
    assert_npc_character_capability(policy, grant, character, profile, capability, clock, ctx);
    assert!(entity.key().tenant() == profile.tenant(), ESubjectUnauthorized);
    finish_grant(req, entity, policy, capability);
}

fun finish_grant(
    req: &mut Request,
    entity: &Entity,
    policy: &AssemblyAccessPolicy,
    capability: u64,
) {
    assert!(
        req.entity_id() == option::some(entity.id()) && entity.id() == policy.assembly_id,
        EPolicyMismatch,
    );
    // Reissuing or revoking the entity's cap invalidates the former owner's grants.
    assert!(entity.access_cap_id() == option::some(policy.owner_cap_id), ENotAssemblyOwner);
    let (requirement, frame) = req.take_next(internal::permit<GrantRequirement>());
    assert!(
        requirement.data() == bcs::to_bytes(&GrantRequirement { policy_id: object::id(policy), capability }),
        EPolicyMismatch,
    );
    frame.destroy_empty_frame();
}

/// Direct owner issuance. This is the only path that may issue deposit or
/// withdraw capabilities.
public fun grant_by_owner(
    registry: &mut ObjectRegistry,
    policy: &mut AssemblyAccessPolicy,
    assembly: &Entity,
    owner_cap: &AccessCap,
    grant_id: vector<u8>,
    recipient_kind: u8,
    recipient_id: String,
    capabilities: u64,
    grantor_kind: u8,
    grantor_id: String,
    expires_at_ms: u64,
    delegable: bool,
    delegation_depth: u8,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    assert_owner(policy, assembly, owner_cap);
    create_grant(
        registry,
        policy,
        grant_id,
        recipient_kind,
        recipient_id,
        capabilities,
        grantor_kind,
        grantor_id,
        option::none(),
        expires_at_ms,
        delegable,
        delegation_depth,
        clock,
        ctx,
    );
}

/// Attenuated delegation by a player Entity. Custody rights cannot be
/// delegated, because a revoked ancestor must not leave a usable asset grant.
public fun delegate_by_character(
    registry: &mut ObjectRegistry,
    policy: &mut AssemblyAccessPolicy,
    parent: &AssemblyAccessGrant,
    character: &Entity,
    grant_id: vector<u8>,
    recipient_kind: u8,
    recipient_id: String,
    capabilities: u64,
    expires_at_ms: u64,
    delegable: bool,
    delegation_depth: u8,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    assert_character_subject(parent, character, clock, ctx);
    assert_delegation(policy, parent, capabilities, expires_at_ms, delegation_depth);
    assert!(capabilities & CAP_CUSTODY == 0, ECustodyDelegationForbidden);
    let grantor_id = entity_key::id(&character.key()).to_string();
    create_grant(
        registry,
        policy,
        grant_id,
        recipient_kind,
        recipient_id,
        capabilities,
        PRINCIPAL_PLAYER,
        grantor_id,
        option::some(object::id(parent)),
        expires_at_ms,
        delegable,
        delegation_depth,
        clock,
        ctx,
    );
}

/// Attenuated delegation by an NPC profile bound to its faction wallet.
public fun delegate_by_npc(
    registry: &mut ObjectRegistry,
    policy: &mut AssemblyAccessPolicy,
    parent: &AssemblyAccessGrant,
    profile: &NpcProfile,
    grant_id: vector<u8>,
    recipient_kind: u8,
    recipient_id: String,
    capabilities: u64,
    expires_at_ms: u64,
    delegable: bool,
    delegation_depth: u8,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    assert_npc_subject(parent, profile, clock, ctx);
    assert_delegation(policy, parent, capabilities, expires_at_ms, delegation_depth);
    assert!(capabilities & CAP_CUSTODY == 0, ECustodyDelegationForbidden);
    create_grant(
        registry,
        policy,
        grant_id,
        recipient_kind,
        recipient_id,
        capabilities,
        PRINCIPAL_NPC,
        profile.npc_id().to_string(),
        option::some(object::id(parent)),
        expires_at_ms,
        delegable,
        delegation_depth,
        clock,
        ctx,
    );
}

public fun revoke_by_owner(
    policy: &mut AssemblyAccessPolicy,
    grant: &mut AssemblyAccessGrant,
    assembly: &Entity,
    owner_cap: &AccessCap,
    expected_policy_revision: u64,
    expected_grant_revision: u64,
) {
    assert_owner(policy, assembly, owner_cap);
    assert_revisions(policy, grant, expected_policy_revision, expected_grant_revision);
    revoke(policy, grant);
}

/// A player may revoke grants they personally issued, or relinquish a grant
/// addressed directly to their Entity. Tribe grants remain group-scoped.
public fun revoke_by_character(
    policy: &mut AssemblyAccessPolicy,
    grant: &mut AssemblyAccessGrant,
    character: &Entity,
    expected_policy_revision: u64,
    expected_grant_revision: u64,
    ctx: &TxContext,
) {
    assert_revisions(policy, grant, expected_policy_revision, expected_grant_revision);
    assert_character_world(grant, character);
    assert!(identity::owner(character) == ctx.sender(), ESubjectUnauthorized);
    let identifier = entity_key::id(&character.key()).to_string();
    let issued = grant.grantor_kind == PRINCIPAL_PLAYER && grant.grantor_id == identifier;
    let direct_recipient =
        grant.recipient_kind == PRINCIPAL_PLAYER && grant.recipient_id == identifier;
    assert!(issued || direct_recipient, ESubjectUnauthorized);
    revoke(policy, grant);
}

public fun revoke_by_npc(
    policy: &mut AssemblyAccessPolicy,
    grant: &mut AssemblyAccessGrant,
    profile: &NpcProfile,
    expected_policy_revision: u64,
    expected_grant_revision: u64,
    ctx: &TxContext,
) {
    assert_revisions(policy, grant, expected_policy_revision, expected_grant_revision);
    assert!(
        !profile.is_retired() && profile.wallet_address() == ctx.sender() && profile.registry_id() == grant.registry_id && profile.tenant() == grant.tenant,
        ESubjectUnauthorized,
    );
    let identifier = profile.npc_id().to_string();
    let issued = grant.grantor_kind == PRINCIPAL_NPC && grant.grantor_id == identifier;
    let direct_recipient =
        grant.recipient_kind == PRINCIPAL_NPC && grant.recipient_id == identifier;
    assert!(issued || direct_recipient, ESubjectUnauthorized);
    revoke(policy, grant);
}

/// v1 custody uses inventory components on Entities. Call `entity::interact`
/// before these handlers and complete every returned Request in the same PTB.
/// A withdrawn Item has no drop/store ability: it must be deposited atomically.
public fun move_owned_to_open(
    policy: &AssemblyAccessPolicy,
    grant: &AssemblyAccessGrant,
    storage_unit: &mut Entity,
    req: &mut Request,
    character: &Entity,
    item: Item,
    operation_id: vector<u8>,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    assert!(operation_id.length() == GRANT_ID_LENGTH, EGrantIdInvalid);
    assert!(item.source() == character.id(), EStorageBindingMismatch);
    let source = item.source();
    let key = item.key();
    let quantity = item.quantity();
    inventory::deposit(storage_unit, req, item);
    grid_load::assert_online(storage_unit, req, clock);
    access::resolve(storage_unit, req);
    authorize_character(
        req,
        storage_unit,
        policy,
        grant,
        character,
        CAP_INVENTORY_DEPOSIT,
        clock,
        ctx,
    );
    emit_custody(
        operation_id,
        CUSTODY_OWNED_TO_OPEN,
        source,
        storage_unit.id(),
        character.id(),
        key.type_id(),
        quantity,
    );
}

public fun move_open_to_owned(
    policy: &AssemblyAccessPolicy,
    grant: &AssemblyAccessGrant,
    storage_unit: &mut Entity,
    req: &mut Request,
    character: &mut Entity,
    character_req: &mut Request,
    character_cap: &AccessCap,
    operation_id: vector<u8>,
    key: VariantKey,
    quantity: u64,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    assert!(operation_id.length() == GRANT_ID_LENGTH, EGrantIdInvalid);
    let item = inventory::withdraw(storage_unit, req, key, quantity, ctx);
    grid_load::assert_online(storage_unit, req, clock);
    access::resolve(storage_unit, req);
    authorize_character(
        req,
        storage_unit,
        policy,
        grant,
        character,
        CAP_INVENTORY_WITHDRAW,
        clock,
        ctx,
    );
    inventory::deposit(character, character_req, item);
    grid_load::assert_online(character, character_req, clock);
    access::verify_owner(character, character_req, character_cap);
    emit_custody(
        operation_id,
        CUSTODY_OPEN_TO_OWNED,
        storage_unit.id(),
        character.id(),
        character.id(),
        key.type_id(),
        quantity,
    );
}

public fun move_open_between_storage_units(
    source_policy: &AssemblyAccessPolicy,
    source_grant: &AssemblyAccessGrant,
    source: &mut Entity,
    source_req: &mut Request,
    destination_policy: &AssemblyAccessPolicy,
    destination_grant: &AssemblyAccessGrant,
    destination: &mut Entity,
    destination_req: &mut Request,
    character: &Entity,
    operation_id: vector<u8>,
    key: VariantKey,
    quantity: u64,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    assert!(operation_id.length() == GRANT_ID_LENGTH, EGrantIdInvalid);
    let item = inventory::withdraw(source, source_req, key, quantity, ctx);
    grid_load::assert_online(source, source_req, clock);
    access::resolve(source, source_req);
    authorize_character(
        source_req,
        source,
        source_policy,
        source_grant,
        character,
        CAP_INVENTORY_WITHDRAW,
        clock,
        ctx,
    );
    inventory::deposit(destination, destination_req, item);
    grid_load::assert_online(destination, destination_req, clock);
    access::resolve(destination, destination_req);
    authorize_character(
        destination_req,
        destination,
        destination_policy,
        destination_grant,
        character,
        CAP_INVENTORY_DEPOSIT,
        clock,
        ctx,
    );
    emit_custody(
        operation_id,
        CUSTODY_OPEN_TO_OPEN,
        source.id(),
        destination.id(),
        character.id(),
        key.type_id(),
        quantity,
    );
}

public fun move_owned_to_open_by_npc(
    policy: &AssemblyAccessPolicy,
    grant: &AssemblyAccessGrant,
    storage_unit: &mut Entity,
    req: &mut Request,
    character: &Entity,
    profile: &NpcProfile,
    item: Item,
    operation_id: vector<u8>,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    assert!(operation_id.length() == GRANT_ID_LENGTH, EGrantIdInvalid);
    assert!(item.source() == character.id(), EStorageBindingMismatch);
    let source = item.source();
    let key = item.key();
    let quantity = item.quantity();
    inventory::deposit(storage_unit, req, item);
    grid_load::assert_online(storage_unit, req, clock);
    access::resolve(storage_unit, req);
    authorize_npc(
        req,
        storage_unit,
        policy,
        grant,
        character,
        profile,
        CAP_INVENTORY_DEPOSIT,
        clock,
        ctx,
    );
    emit_custody(
        operation_id,
        CUSTODY_OWNED_TO_OPEN,
        source,
        storage_unit.id(),
        character.id(),
        key.type_id(),
        quantity,
    );
}

public fun move_open_to_owned_by_npc(
    policy: &AssemblyAccessPolicy,
    grant: &AssemblyAccessGrant,
    storage_unit: &mut Entity,
    req: &mut Request,
    character: &mut Entity,
    character_req: &mut Request,
    character_cap: &AccessCap,
    profile: &NpcProfile,
    operation_id: vector<u8>,
    key: VariantKey,
    quantity: u64,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    assert!(operation_id.length() == GRANT_ID_LENGTH, EGrantIdInvalid);
    let item = inventory::withdraw(storage_unit, req, key, quantity, ctx);
    grid_load::assert_online(storage_unit, req, clock);
    access::resolve(storage_unit, req);
    authorize_npc(
        req,
        storage_unit,
        policy,
        grant,
        character,
        profile,
        CAP_INVENTORY_WITHDRAW,
        clock,
        ctx,
    );
    inventory::deposit(character, character_req, item);
    grid_load::assert_online(character, character_req, clock);
    access::verify_owner(character, character_req, character_cap);
    emit_custody(
        operation_id,
        CUSTODY_OPEN_TO_OWNED,
        storage_unit.id(),
        character.id(),
        character.id(),
        key.type_id(),
        quantity,
    );
}

public fun move_open_between_storage_units_by_npc(
    source_policy: &AssemblyAccessPolicy,
    source_grant: &AssemblyAccessGrant,
    source: &mut Entity,
    source_req: &mut Request,
    destination_policy: &AssemblyAccessPolicy,
    destination_grant: &AssemblyAccessGrant,
    destination: &mut Entity,
    destination_req: &mut Request,
    character: &Entity,
    profile: &NpcProfile,
    operation_id: vector<u8>,
    key: VariantKey,
    quantity: u64,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    assert!(operation_id.length() == GRANT_ID_LENGTH, EGrantIdInvalid);
    let item = inventory::withdraw(source, source_req, key, quantity, ctx);
    grid_load::assert_online(source, source_req, clock);
    access::resolve(source, source_req);
    authorize_npc(
        source_req,
        source,
        source_policy,
        source_grant,
        character,
        profile,
        CAP_INVENTORY_WITHDRAW,
        clock,
        ctx,
    );
    inventory::deposit(destination, destination_req, item);
    grid_load::assert_online(destination, destination_req, clock);
    access::resolve(destination, destination_req);
    authorize_npc(
        destination_req,
        destination,
        destination_policy,
        destination_grant,
        character,
        profile,
        CAP_INVENTORY_DEPOSIT,
        clock,
        ctx,
    );
    emit_custody(
        operation_id,
        CUSTODY_OPEN_TO_OPEN,
        source.id(),
        destination.id(),
        character.id(),
        key.type_id(),
        quantity,
    );
}

fun create_grant(
    registry: &ObjectRegistry,
    policy: &mut AssemblyAccessPolicy,
    grant_id: vector<u8>,
    recipient_kind: u8,
    recipient_id: String,
    capabilities: u64,
    grantor_kind: u8,
    grantor_id: String,
    parent_grant_id: Option<ID>,
    expires_at_ms: u64,
    delegable: bool,
    delegation_depth: u8,
    clock: &Clock,
    _ctx: &mut TxContext,
) {
    assert!(policy.registry_id == object::id(registry), EPolicyMismatch);
    assert!(grant_id.length() == GRANT_ID_LENGTH, EGrantIdInvalid);
    validate_principal(recipient_kind, &recipient_id, false);
    validate_principal(grantor_kind, &grantor_id, true);
    validate_capabilities(capabilities);
    assert!(expires_at_ms > clock::timestamp_ms(clock), EExpiryInvalid);
    assert!(
        (delegable && delegation_depth > 0) || (!delegable && delegation_depth == 0),
        EDelegationInvalid,
    );
    let policy_id = object::id(policy);
    let uid = derived_object::claim(
        &mut policy.id,
        grant_key(policy_id, grant_id),
    );
    let grant_object_id = object::uid_to_inner(&uid);
    policy.revision = policy.revision + 1;
    let grant = AssemblyAccessGrant {
        id: uid,
        tenant: policy.tenant,
        policy_generation: policy.generation,
        registry_id: policy.registry_id,
        policy_id,
        assembly_id: policy.assembly_id,
        grant_id,
        recipient_kind,
        recipient_id,
        capabilities,
        grantor_kind,
        grantor_id,
        parent_grant_id,
        expires_at_ms,
        delegable,
        delegation_depth,
        revision: 1,
        policy_revision: policy.revision,
        revoked: false,
    };
    event::emit(AssemblyAccessGrantCreated {
        grant_object_id,
        policy_id,
        assembly_id: grant.assembly_id,
        grant_id,
        recipient_kind,
        recipient_id,
        capabilities,
        grantor_kind,
        grantor_id,
        parent_grant_id,
        expires_at_ms,
        delegable,
        delegation_depth,
        policy_revision: policy.revision,
    });
    transfer::share_object(grant);
}

fun assert_owner(policy: &AssemblyAccessPolicy, assembly: &Entity, owner_cap: &AccessCap) {
    authorization::assert_owner(assembly, owner_cap, policy.assembly_id);
    assert!(object::id(owner_cap) == policy.owner_cap_id, ENotAssemblyOwner);
}

fun assert_delegation(
    policy: &AssemblyAccessPolicy,
    parent: &AssemblyAccessGrant,
    capabilities: u64,
    expires_at_ms: u64,
    delegation_depth: u8,
) {
    assert_grant_policy(policy, parent);
    validate_capabilities(capabilities);
    assert!(
        !parent.revoked &&
            parent.delegable &&
            parent.delegation_depth > 0 &&
            delegation_depth < parent.delegation_depth &&
            capabilities & parent.capabilities == capabilities &&
            parent.capabilities & CAP_MANAGE_ACCESS != 0 &&
            expires_at_ms <= parent.expires_at_ms,
        EDelegationInvalid,
    );
}

fun assert_revisions(
    policy: &AssemblyAccessPolicy,
    grant: &AssemblyAccessGrant,
    expected_policy_revision: u64,
    expected_grant_revision: u64,
) {
    assert_grant_policy(policy, grant);
    assert!(
        policy.revision == expected_policy_revision && grant.revision == expected_grant_revision,
        EStaleRevision,
    );
    assert!(!grant.revoked, EGrantInactive);
}

fun revoke(policy: &mut AssemblyAccessPolicy, grant: &mut AssemblyAccessGrant) {
    grant.revoked = true;
    grant.revision = grant.revision + 1;
    policy.revision = policy.revision + 1;
    grant.policy_revision = policy.revision;
    event::emit(AssemblyAccessGrantRevoked {
        grant_object_id: object::id(grant),
        policy_id: object::id(policy),
        assembly_id: policy.assembly_id,
        grant_id: grant.grant_id,
        policy_revision: policy.revision,
        grant_revision: grant.revision,
    });
}

fun assert_character_capability(
    policy: &AssemblyAccessPolicy,
    grant: &AssemblyAccessGrant,
    character: &Entity,
    capability: u64,
    clock: &Clock,
    ctx: &TxContext,
) {
    assert!(option::is_none(&grant.parent_grant_id), ECustodyDelegationForbidden);
    assert_character_subject(grant, character, clock, ctx);
    assert_grant_policy(policy, grant);
    assert!(grant.capabilities & capability == capability, ECapabilitiesInvalid);
}

fun assert_character_subject(
    grant: &AssemblyAccessGrant,
    character: &Entity,
    clock: &Clock,
    ctx: &TxContext,
) {
    assert_active(grant, clock);
    assert!(
        object::id_from_address(derived_object::derive_address(grant.registry_id, character.key())) == character.id(),
        ESubjectUnauthorized,
    );
    assert_character_world(grant, character);
    assert!(identity::owner(character) == ctx.sender(), ESubjectUnauthorized);
    let direct = entity_key::id(&character.key()).to_string();
    let tribe = identity::tribe_id(character).to_string();
    assert!(
        (grant.recipient_kind == PRINCIPAL_PLAYER && grant.recipient_id == direct) ||
            (grant.recipient_kind == PRINCIPAL_TRIBE && grant.recipient_id == tribe),
        ESubjectUnauthorized,
    );
}

fun assert_npc_character_capability(
    policy: &AssemblyAccessPolicy,
    grant: &AssemblyAccessGrant,
    character: &Entity,
    profile: &NpcProfile,
    capability: u64,
    clock: &Clock,
    ctx: &TxContext,
) {
    assert!(option::is_none(&grant.parent_grant_id), ECustodyDelegationForbidden);
    npc::assert_character_binding(profile, character);
    assert_npc_subject(grant, profile, clock, ctx);
    assert_grant_policy(policy, grant);
    assert!(grant.capabilities & capability == capability, ECapabilitiesInvalid);
}

fun assert_npc_subject(
    grant: &AssemblyAccessGrant,
    profile: &NpcProfile,
    clock: &Clock,
    ctx: &TxContext,
) {
    assert_active(grant, clock);
    assert!(
        !profile.is_retired() && profile.wallet_address() == ctx.sender() && profile.registry_id() == grant.registry_id && profile.tenant() == grant.tenant,
        ESubjectUnauthorized,
    );
    assert!(
        (grant.recipient_kind == PRINCIPAL_NPC && grant.recipient_id == profile.npc_id().to_string()) ||
            (grant.recipient_kind == PRINCIPAL_FACTION &&
                grant.recipient_id == profile.profile_faction_key()),
        ESubjectUnauthorized,
    );
}

fun assert_character_world(grant: &AssemblyAccessGrant, character: &Entity) {
    assert!(
        character.key().tenant() == grant.tenant &&
        object::id_from_address(derived_object::derive_address(grant.registry_id, character.key())) == character.id(),
        ESubjectUnauthorized,
    );
}

fun assert_active(grant: &AssemblyAccessGrant, clock: &Clock) {
    assert!(!grant.revoked && grant.expires_at_ms > clock::timestamp_ms(clock), EGrantInactive);
}

fun assert_grant_policy(policy: &AssemblyAccessPolicy, grant: &AssemblyAccessGrant) {
    assert!(
        grant.registry_id == policy.registry_id &&
            grant.tenant == policy.tenant && grant.policy_generation == policy.generation &&
            grant.policy_id == object::id(policy) &&
            grant.assembly_id == policy.assembly_id,
        EPolicyMismatch,
    );
}

fun validate_principal(kind: u8, identifier: &String, allow_owner: bool) {
    let valid_kind =
        (allow_owner && kind == PRINCIPAL_OWNER) ||
        kind == PRINCIPAL_PLAYER || kind == PRINCIPAL_NPC ||
        kind == PRINCIPAL_TRIBE || kind == PRINCIPAL_FACTION;
    assert!(
        valid_kind && identifier.length() <= 128 &&
        ((allow_owner && kind == PRINCIPAL_OWNER) || !identifier.is_empty()),
        EPrincipalInvalid,
    );
}

fun validate_capabilities(capabilities: u64) {
    assert!(capabilities > 0 && capabilities & CAP_ALL == capabilities, ECapabilitiesInvalid);
}

fun emit_custody(
    operation_id: vector<u8>,
    custody_kind: u8,
    source_assembly_id: ID,
    destination_assembly_id: ID,
    actor_character_id: ID,
    type_id: u64,
    quantity: u64,
) {
    event::emit(AssemblyCustodyTransferred {
        operation_id,
        custody_kind,
        source_assembly_id,
        destination_assembly_id,
        actor_character_id,
        type_id,
        quantity,
    });
}

public fun id(policy: &AssemblyAccessPolicy): ID { object::id(policy) }

public fun registry_id(policy: &AssemblyAccessPolicy): ID { policy.registry_id }

public fun assembly_id(policy: &AssemblyAccessPolicy): ID { policy.assembly_id }

public fun owner_cap_id(policy: &AssemblyAccessPolicy): ID { policy.owner_cap_id }

public fun policy_revision(policy: &AssemblyAccessPolicy): u64 { policy.revision }

public fun grant_object_id(grant: &AssemblyAccessGrant): ID { object::id(grant) }

public fun grant_policy_id(grant: &AssemblyAccessGrant): ID { grant.policy_id }

public fun grant_assembly_id(grant: &AssemblyAccessGrant): ID { grant.assembly_id }

public fun grant_identifier(grant: &AssemblyAccessGrant): vector<u8> { grant.grant_id }

public fun recipient_kind(grant: &AssemblyAccessGrant): u8 { grant.recipient_kind }

public fun recipient_id(grant: &AssemblyAccessGrant): String { grant.recipient_id }

public fun capabilities(grant: &AssemblyAccessGrant): u64 { grant.capabilities }

public fun grantor_kind(grant: &AssemblyAccessGrant): u8 { grant.grantor_kind }

public fun grantor_id(grant: &AssemblyAccessGrant): String { grant.grantor_id }

public fun parent_grant_id(grant: &AssemblyAccessGrant): Option<ID> { grant.parent_grant_id }

public fun expires_at_ms(grant: &AssemblyAccessGrant): u64 { grant.expires_at_ms }

public fun is_delegable(grant: &AssemblyAccessGrant): bool { grant.delegable }

public fun delegation_depth(grant: &AssemblyAccessGrant): u8 { grant.delegation_depth }

public fun grant_revision(grant: &AssemblyAccessGrant): u64 { grant.revision }

public fun grant_policy_revision(grant: &AssemblyAccessGrant): u64 { grant.policy_revision }

public fun is_revoked(grant: &AssemblyAccessGrant): bool { grant.revoked }

public fun player_principal(): u8 { PRINCIPAL_PLAYER }

public fun npc_principal(): u8 { PRINCIPAL_NPC }

public fun tribe_principal(): u8 { PRINCIPAL_TRIBE }

public fun faction_principal(): u8 { PRINCIPAL_FACTION }

public fun gui_view_capability(): u64 { CAP_GUI_VIEW }

public fun operate_capability(): u64 { CAP_OPERATE }

public fun inventory_deposit_capability(): u64 { CAP_INVENTORY_DEPOSIT }

public fun inventory_withdraw_capability(): u64 { CAP_INVENTORY_WITHDRAW }

public fun configure_capability(): u64 { CAP_CONFIGURE }

public fun manage_access_capability(): u64 { CAP_MANAGE_ACCESS }

public fun policy_generation(policy: &AssemblyAccessPolicy): u64 { policy.generation }

public fun policy_tenant(policy: &AssemblyAccessPolicy): String { policy.tenant }

public fun grant_generation(grant: &AssemblyAccessGrant): u64 { grant.policy_generation }
