/// This module handles the functionality of in-game Smart Gates.
///
/// A Gate is a structure in space that enables travel across space.
/// Gates function by linking to another gate, creating a transport link for travel.
/// To link 2 gates, they must be at least 20KM away from each other and owned by the same character.
/// Gates are programmable structures where the owner can define custom rules through extension contracts.
///
/// By default, gates allow anyone to jump without requiring a ticket or pass.
/// However, if the owner configures the gate with extension logic using the typed witness pattern,
/// the gate will require a valid ticket/pass to jump. The pass must be obtained from the external
/// logic programmed by the owner. When extension logic is configured, the `jump` function
/// validates the pass/ticket before allowing the jump.
///
/// Extension pattern: https://github.com/evefrontier/world-contracts/blob/main/docs/architechture.md#layer-3-player-extensions-moddability
module world_gate::gate;

use std::{bcs, string::String, type_name::{Self, TypeName}};
use sui::{clock::Clock, derived_object, dynamic_field as df, event, hash, table::{Self, Table}, transfer::Receiving};
use world::{
    access::{Self, AssemblyAuthority, OwnerCap, ReturnOwnerCapReceipt, ServerAddressRegistry, AdminACL},
    character::{Self, Character},
    energy::EnergyConfig,
    extension_freeze,
    in_game_id::{Self, TenantItemId},
    location::{Self, Location, LocationRegistry},
    metadata::{Self, Metadata},
    network_node::{Self, NetworkNode, OfflineAssemblies, HandleOrphanedAssemblies, UpdateEnergySources, ResourceConnection},
    object_registry::{Self, ObjectRegistry},
    status::{Self, AssemblyStatus},
    storage_unit::{Self, NetworkBindingAuthorization, NetworkBindingChange, NetworkBindingEndpoint,
        NetworkBindingGrant, NetworkBindingTarget},
};

// === Errors ===
#[error(code = 0)]
const EGateTypeIdEmpty: vector<u8> = b"Gate TypeId is empty";
#[error(code = 1)]
const EGateItemIdEmpty: vector<u8> = b"Gate ItemId is empty";
#[error(code = 2)]
const EGateAlreadyExists: vector<u8> = b"Gate with this ItemId already exists";
#[error(code = 3)]
const EGateNotAuthorized: vector<u8> = b"Gate access not authorized";
#[error(code = 4)]
const EExtensionNotAuthorized: vector<u8> =
    b"Access only authorized for the custom contract of the registered type";
#[error(code = 5)]
const ENotOnline: vector<u8> = b"Gate is not online";
#[error(code = 6)]
const ENetworkNodeMismatch: vector<u8> =
    b"Provided network node does not match the gate's configured energy source";
#[error(code = 7)]
const EGatesAlreadyLinked: vector<u8> = b"Gates are already linked";
#[error(code = 8)]
const EGatesNotLinked: vector<u8> = b"Gates are not linked";
#[error(code = 9)]
const EOutOfRange: vector<u8> = b"Invalid distance in location proof";
#[error(code = 10)]
const EJumpPermitExpired: vector<u8> = b"Jump permit has expired";
#[error(code = 11)]
const EInvalidJumpPermit: vector<u8> = b"Invalid jump permit";
#[error(code = 12)]
const EGateHasEnergySource: vector<u8> = b"Gate has an energy source";
#[error(code = 13)]
const EGateOnline: vector<u8> = b"Gate should be offline";
#[error(code = 14)]
const EGatesLinked: vector<u8> = b"Gates are linked";
#[error(code = 15)]
const EMetadataNotSet: vector<u8> = b"Metadata not set on assembly";
#[error(code = 16)]
const EGateTypeMismatch: vector<u8> = b"Gates have different TypeId values";
#[error(code = 17)]
const EExtensionConfigFrozen: vector<u8> = b"Extension configuration is frozen";
#[error(code = 18)]
const EExtensionNotConfigured: vector<u8> = b"Extension must be configured before freezing";
#[error(code = 19)]
const ENoExtensionToRevoke: vector<u8> = b"No extension authorization to revoke";
#[error(code = 20)]
const EGateSelfLink: vector<u8> = b"A gate cannot link to itself";
#[error(code = 21)]
const EGateTenantMismatch: vector<u8> = b"Gates belong to different tenants";
#[error(code = 22)]
const ERouteRevalidationRequired: vector<u8> = b"Gate route requires current location verification";
#[error(code = 23)]
const EStaleRouteRevision: vector<u8> = b"Gate location revisions changed; read and retry";
#[error(code = 24)]
const EGateBindingApprovalRequired: vector<u8> =
    b"Smart Gate power binding requires Network Node owner approval";
#[error(code = 25)]
const ERetirementExtensionActive: vector<u8> = b"Released Gate still has an active extension";

// === Structs ===
public struct GateConfig has key {
    id: UID,
    max_distance_by_type: Table<u64, u64>,
}

public struct GateRouteKey has copy, drop, store {}

/// Dedicated state key and fresh-publication marker for owner-approved power bindings.
public struct NetworkBindingKey has copy, drop, store {}

/// Occupies the operational status of a gate once it has been released for travel relocation.
public struct TravelStatusKey has copy, drop, store { dummy: bool }

/// Earlier relocation bytecode cannot re-anchor a Gate using this separate phase record.
public struct TravelRelocationKey has copy, drop, store { dummy: bool }

public struct GateRouteValidation has copy, drop, store {
    partner_id: ID,
    revision: u64,
    partner_revision: u64,
}

/// The package constructs this witness to authenticate its own assembly objects.
public struct AssemblyWitness has drop {}

public struct Gate has key {
    id: UID,
    key: TenantItemId,
    owner_cap_id: ID,
    type_id: u64,
    linked_gate_id: Option<ID>,
    status: AssemblyStatus,
    location: Location,
    energy_source_id: Option<ID>,
    metadata: Option<Metadata>,
    extension: Option<TypeName>,
    authority: AssemblyAuthority<AssemblyWitness>,
}

// Note : Can add more fields later
public struct JumpPermit has key, store {
    id: UID,
    character_id: ID,
    // Hash that binds this permit to a (source, destination) gate pair.
    // Computed in a direction-agnostic way so the same permit works for A->B and B->A.
    route_hash: vector<u8>,
    expires_at_timestamp_ms: u64,
}

// === Events ===
public struct GateCreatedEvent has copy, drop {
    assembly_id: ID,
    assembly_key: TenantItemId,
    owner_cap_id: ID,
    type_id: u64,
    location_hash: vector<u8>,
    status: status::Status,
}

public struct GateLinkedEvent has copy, drop {
    source_gate_id: ID,
    source_gate_key: TenantItemId,
    destination_gate_id: ID,
    destination_gate_key: TenantItemId,
}

public struct GateUnlinkedEvent has copy, drop {
    source_gate_id: ID,
    source_gate_key: TenantItemId,
    destination_gate_id: ID,
    destination_gate_key: TenantItemId,
}

public struct JumpEvent has copy, drop {
    source_gate_id: ID,
    source_gate_key: TenantItemId,
    destination_gate_id: ID,
    destination_gate_key: TenantItemId,
    character_id: ID,
    character_key: TenantItemId,
}

public struct JumpPermitIssuedEvent has copy, drop {
    jump_permit_id: ID,
    source_gate_id: ID,
    source_gate_key: TenantItemId,
    destination_gate_id: ID,
    destination_gate_key: TenantItemId,
    character_id: ID,
    character_key: TenantItemId,
    route_hash: vector<u8>,
    expires_at_timestamp_ms: u64,
    extension_type: TypeName,
}

public struct ExtensionAuthorizedEvent has copy, drop {
    assembly_id: ID,
    assembly_key: TenantItemId,
    extension_type: TypeName,
    previous_extension: Option<TypeName>,
    owner_cap_id: ID,
}

public struct ExtensionRevokedEvent has copy, drop {
    assembly_id: ID,
    assembly_key: TenantItemId,
    revoked_extension: TypeName,
    owner_cap_id: ID,
}

// === Public Functions ===
public fun authorize_extension<Auth: drop>(gate: &mut Gate, owner_cap: &OwnerCap<Gate>) {
    travel_status(gate).assert_anchored();
    let gate_id = object::id(gate);
    assert!(access::is_authorized(owner_cap, gate_id), EGateNotAuthorized);
    assert!(!extension_freeze::is_extension_frozen(&gate.id), EExtensionConfigFrozen);
    let previous_extension = gate.extension;
    gate.extension.swap_or_fill(type_name::with_defining_ids<Auth>());
    event::emit(ExtensionAuthorizedEvent {
        assembly_id: gate_id,
        assembly_key: gate.key,
        extension_type: type_name::with_defining_ids<Auth>(),
        previous_extension,
        owner_cap_id: object::id(owner_cap),
    });
}

/// Freezes the gate's extension configuration so the owner can no longer change it (builds user trust).
/// Requires an extension to be configured. One-time; cannot be undone.
public fun freeze_extension_config(gate: &mut Gate, owner_cap: &OwnerCap<Gate>) {
    travel_status(gate).assert_anchored();
    let gate_id = object::id(gate);
    assert!(access::is_authorized(owner_cap, gate_id), EGateNotAuthorized);
    assert!(option::is_some(&gate.extension), EExtensionNotConfigured);
    assert!(!extension_freeze::is_extension_frozen(&gate.id), EExtensionConfigFrozen);
    extension_freeze::freeze_extension_config_for_assembly(&gate.authority, &mut gate.id, gate_id);
}

/// Clears extension authorization and restores default gate behaviour (e.g. `jump` without extension permits).
/// Only the `OwnerCap` holder may call; **not allowed after** `freeze_extension_config`.
public fun revoke_extension_authorization(gate: &mut Gate, owner_cap: &OwnerCap<Gate>) {
    travel_status(gate).assert_anchored();
    let gate_id = object::id(gate);
    assert!(access::is_authorized(owner_cap, gate_id), EGateNotAuthorized);
    assert!(!extension_freeze::is_extension_frozen(&gate.id), EExtensionConfigFrozen);
    assert!(option::is_some(&gate.extension), ENoExtensionToRevoke);
    let ext = gate.extension;
    gate.extension = option::none();
    let revoked_extension = option::destroy_some(ext);
    event::emit(ExtensionRevokedEvent {
        assembly_id: gate_id,
        assembly_key: gate.key,
        revoked_extension,
        owner_cap_id: object::id(owner_cap),
    });
}

public fun online(
    gate: &mut Gate,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
    owner_cap: &OwnerCap<Gate>,
) {
    online_at_travel_revision(gate, network_node, energy_config, owner_cap, 0);
}

public fun online_at_travel_revision(
    gate: &mut Gate,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
    owner_cap: &OwnerCap<Gate>,
    expected_revision: u64,
) {
    assert!(relocation_revision(gate) == expected_revision, EStaleRouteRevision);
    let gate_id = object::id(gate);
    let gate_key = gate.key;
    assert!(access::is_authorized(owner_cap, gate_id), EGateNotAuthorized);
    assert!(
        option::contains(&gate.energy_source_id, &object::id(network_node)),
        ENetworkNodeMismatch,
    );
    reserve_energy(gate, network_node, energy_config);

    status::online_for_assembly(
        &gate.authority, travel_status_mut(&mut gate.id, &mut gate.status), gate_id, gate_key,
    );
}

public fun offline(
    gate: &mut Gate,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
    owner_cap: &OwnerCap<Gate>,
) {
    offline_at_travel_revision(gate, network_node, energy_config, owner_cap, 0);
}

public fun offline_at_travel_revision(
    gate: &mut Gate,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
    owner_cap: &OwnerCap<Gate>,
    expected_revision: u64,
) {
    assert!(relocation_revision(gate) == expected_revision, EStaleRouteRevision);
    let gate_id = object::id(gate);
    let gate_key = gate.key;
    assert!(access::is_authorized(owner_cap, gate_id), EGateNotAuthorized);
    assert!(
        option::contains(&gate.energy_source_id, &object::id(network_node)),
        ENetworkNodeMismatch,
    );
    release_energy(gate, network_node, energy_config);

    status::offline_for_assembly(
        &gate.authority, travel_status_mut(&mut gate.id, &mut gate.status), gate_id, gate_key,
    );
}

public fun link_gates(
    source_gate: &mut Gate,
    destination_gate: &mut Gate,
    gate_config: &GateConfig,
    server_registry: &ServerAddressRegistry,
    admin_acl: &AdminACL,
    source_gate_owner_cap: &OwnerCap<Gate>,
    destination_gate_owner_cap: &OwnerCap<Gate>,
    distance_proof: vector<u8>,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    link_gates_at_revisions(source_gate, destination_gate, gate_config, server_registry, admin_acl,
        0, 0, source_gate_owner_cap, destination_gate_owner_cap, distance_proof, clock, ctx);
}

public fun link_gates_at_revisions(
    source_gate: &mut Gate,
    destination_gate: &mut Gate,
    gate_config: &GateConfig,
    server_registry: &ServerAddressRegistry,
    admin_acl: &AdminACL,
    source_revision: u64,
    destination_revision: u64,
    source_gate_owner_cap: &OwnerCap<Gate>,
    destination_gate_owner_cap: &OwnerCap<Gate>,
    distance_proof: vector<u8>,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    // TODO: Remove admin_acl once a location service is exposed for signed server proofs.
    // Until then, this txn must be an authorized sponsored transaction.
    admin_acl.verify_sponsor(ctx);
    assert_route_revisions(source_gate, destination_gate, source_revision, destination_revision);
    validate_gate_link(source_gate, destination_gate, source_gate_owner_cap, destination_gate_owner_cap);

    // Bind the signed distance to these exact Gate objects and both committed locations.
    verify_gates_within_range(
        source_gate,
        destination_gate,
        server_registry,
        gate_config,
        distance_proof,
        clock,
        ctx,
    );

    link(source_gate, destination_gate);
}

/// Restores an existing link once both committed locations pass the distance check.
public fun revalidate_link_after_relocation(
    source_gate: &mut Gate,
    destination_gate: &mut Gate,
    gate_config: &GateConfig,
    server_registry: &ServerAddressRegistry,
    admin_acl: &AdminACL,
    distance_proof: vector<u8>,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    travel_status(source_gate).assert_anchored();
    travel_status(destination_gate).assert_anchored();
    assert!(are_gates_linked(source_gate, destination_gate), EGatesNotLinked);
    assert!(in_game_id::tenant(&source_gate.key) == in_game_id::tenant(&destination_gate.key),
        EGateTenantMismatch);
    assert!(source_gate.type_id == destination_gate.type_id, EGateTypeMismatch);
    verify_gates_within_range(
        source_gate, destination_gate, server_registry, gate_config, distance_proof, clock, ctx,
    );
    record_route_validation(source_gate, destination_gate);
}

// TODO:  Should we allow this ?
public fun unlink_gates(
    source_gate: &mut Gate,
    destination_gate: &mut Gate,
    source_gate_owner_cap: &OwnerCap<Gate>,
    destination_gate_owner_cap: &OwnerCap<Gate>,
) {
    let source_gate_id = object::id(source_gate);
    let destination_gate_id = object::id(destination_gate);

    // Verify authorization
    assert!(access::is_authorized(source_gate_owner_cap, source_gate_id), EGateNotAuthorized);
    assert!(
        access::is_authorized(destination_gate_owner_cap, destination_gate_id),
        EGateNotAuthorized,
    );
    unlink(source_gate, destination_gate);
}

/// Issues a jump permit to the character's address. Emits `JumpPermitIssuedEvent` (for indexers and clients).
public fun issue_jump_permit<Auth: drop>(
    source_gate: &Gate,
    destination_gate: &Gate,
    character: &Character,
    auth: Auth,
    expires_at_timestamp_ms: u64,
    ctx: &mut TxContext,
) {
    let _ = issue_jump_permit_at_revisions<Auth>(
        source_gate,
        destination_gate,
        character,
        auth,
        0,
        0,
        expires_at_timestamp_ms,
        ctx,
    );
}

/// Same as `issue_jump_permit` but returns the new permit's object id (additive API for new callers).
public fun issue_jump_permit_with_id<Auth: drop>(
    source_gate: &Gate,
    destination_gate: &Gate,
    character: &Character,
    auth: Auth,
    expires_at_timestamp_ms: u64,
    ctx: &mut TxContext,
): ID {
    issue_jump_permit_at_revisions<Auth>(
        source_gate,
        destination_gate,
        character,
        auth,
        0,
        0,
        expires_at_timestamp_ms,
        ctx,
    )
}

/// Issues a permit only for the endpoint revisions the extension authorized.
public fun issue_jump_permit_at_revisions<Auth: drop>(
    source_gate: &Gate,
    destination_gate: &Gate,
    character: &Character,
    auth: Auth,
    source_revision: u64,
    destination_revision: u64,
    expires_at_timestamp_ms: u64,
    ctx: &mut TxContext,
): ID {
    assert_route_revisions(source_gate, destination_gate, source_revision, destination_revision);
    issue_jump_permit_internal<Auth>(
        source_gate,
        destination_gate,
        character,
        auth,
        expires_at_timestamp_ms,
        ctx,
    )
}

/// Deletes a jump permit by destroying it. Only the owner can call this (by passing their permit).
public fun delete_jump_permit(jump_permit: JumpPermit) {
    let JumpPermit { id, .. } = jump_permit;
    id.delete();
}

/// Deletes a jump permit using the same extension Auth that can issue permits. The caller must have
/// the permit (e.g. passed in by the owner, or held in extension logic).
public fun delete_jump_permit_with_auth<Auth: drop>(
    source_gate: &Gate,
    jump_permit: JumpPermit,
    _: Auth,
) {
    assert_gate_extension_matches<Auth>(source_gate);
    let JumpPermit { id, .. } = jump_permit;
    id.delete();
}

/// Default jump from one gate to another (no permit required).
/// Only allowed when no extension logic is configured.
public fun jump(
    source_gate: &Gate,
    destination_gate: &Gate,
    character: &Character,
    admin_acl: &AdminACL,
    ctx: &mut TxContext,
) {
    jump_at_revisions(source_gate, destination_gate, character, admin_acl, 0, 0, ctx);
}

/// A default jump is authorized for an exact pair of location revisions.
public fun jump_at_revisions(
    source_gate: &Gate,
    destination_gate: &Gate,
    character: &Character,
    admin_acl: &AdminACL,
    source_revision: u64,
    destination_revision: u64,
    ctx: &mut TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    assert_route_revisions(source_gate, destination_gate, source_revision, destination_revision);
    // Default jump is only allowed when no extension is configured
    assert!(option::is_none(&source_gate.extension), EExtensionNotAuthorized);
    jump_internal(source_gate, destination_gate, character);
}

/// Jump from one gate to another using a jump permit.
/// Requires extension logic to be configured and a valid Auth witness type from that extension.
public fun jump_with_permit(
    source_gate: &Gate,
    destination_gate: &Gate,
    character: &Character,
    jump_permit: JumpPermit,
    admin_acl: &AdminACL,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    jump_with_permit_at_revisions(source_gate, destination_gate, character, jump_permit,
        admin_acl, 0, 0, clock, ctx);
}

public fun jump_with_permit_at_revisions(
    source_gate: &Gate,
    destination_gate: &Gate,
    character: &Character,
    jump_permit: JumpPermit,
    admin_acl: &AdminACL,
    source_revision: u64,
    destination_revision: u64,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    assert_route_revisions(source_gate, destination_gate, source_revision, destination_revision);
    validate_jump_permit(source_gate, destination_gate, character, jump_permit, clock);
    jump_internal(source_gate, destination_gate, character);
}

/// Keep the historical ABI while preventing sponsor-only power binding changes.
#[allow(lint(unused_object_with_fields))]
public fun update_energy_source_connected_gate(
    gate: &mut Gate,
    mut update_energy_sources: UpdateEnergySources,
    _network_node: &NetworkNode,
): UpdateEnergySources {
    let found = network_node::remove_energy_sources_assembly_id_for_assembly(
        &gate.authority, &mut update_energy_sources, object::id(gate),
    );
    assert!(!found, EGateBindingApprovalRequired);
    update_energy_sources
}

/// Brings a connected gate offline and removes it from the hot potato
public fun offline_connected_gate(
    gate: &mut Gate,
    mut offline_assemblies: OfflineAssemblies,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
): OfflineAssemblies {
    if (offline_assemblies.ids_length() > 0) {
        let gate_id = object::id(gate);

        let found = network_node::remove_assembly_id_for_assembly(&gate.authority, &mut offline_assemblies, gate_id);
        if (found) {
            if (is_travel_online(gate)) {
                let gate_key = gate.key;
                status::offline_for_assembly(
                    &gate.authority, travel_status_mut(&mut gate.id, &mut gate.status), gate_id, gate_key,
                );
                release_energy(gate, network_node, energy_config);
            };
        }
    };
    offline_assemblies
}

/// Brings a connected gate offline, releases energy, clears energy source, and removes it from the hot potato
/// Must be called for each gate in the hot potato returned by nwn.unanchor()
/// Returns the updated HandleOrphanedAssemblies; after all are processed, call destroy_network_node with it
public fun offline_orphaned_gate(
    gate: &mut Gate,
    mut orphaned_assemblies: HandleOrphanedAssemblies,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
): HandleOrphanedAssemblies {
    let gate_id = object::id(gate);
    if (network_node::remove_orphaned_assembly_id_for_assembly(&gate.authority, &mut orphaned_assemblies, network_node, gate_id)) {
        storage_unit::assert_no_additional_bindings(&gate.id);
        travel_status(gate).assert_anchored();
        assert!(gate.energy_source_id.contains(&object::id(network_node)), ENetworkNodeMismatch);
        if (is_travel_online(gate)) {
            let gate_key = gate.key;
            status::offline_for_assembly(
                &gate.authority, travel_status_mut(&mut gate.id, &mut gate.status), gate_id, gate_key,
            );
            release_energy(gate, network_node, energy_config);
        };
        gate.energy_source_id = option::none();
    };
    orphaned_assemblies
}

public fun update_metadata_name(gate: &mut Gate, owner_cap: &OwnerCap<Gate>, name: String) {
    assert!(access::is_authorized(owner_cap, object::id(gate)), EGateNotAuthorized);
    travel_status(gate).assert_anchored();
    assert!(option::is_some(&gate.metadata), EMetadataNotSet);
    let metadata = option::borrow_mut(&mut gate.metadata);
    metadata.update_name(gate.key, name);
}

public fun update_metadata_description(
    gate: &mut Gate,
    owner_cap: &OwnerCap<Gate>,
    description: String,
) {
    assert!(access::is_authorized(owner_cap, object::id(gate)), EGateNotAuthorized);
    travel_status(gate).assert_anchored();
    assert!(option::is_some(&gate.metadata), EMetadataNotSet);
    let metadata = option::borrow_mut(&mut gate.metadata);
    metadata.update_description(gate.key, description);
}

public fun update_metadata_url(gate: &mut Gate, owner_cap: &OwnerCap<Gate>, url: String) {
    assert!(access::is_authorized(owner_cap, object::id(gate)), EGateNotAuthorized);
    travel_status(gate).assert_anchored();
    assert!(option::is_some(&gate.metadata), EMetadataNotSet);
    let metadata = option::borrow_mut(&mut gate.metadata);
    metadata.update_url(gate.key, url);
}

/// Reveals plain-text location (solarsystem, x, y, z) for this gate. Admin ACL only. Optional; enables dapps (e.g. route maps).
/// Temporary: use until the offchain location reveal service is ready.
public fun reveal_location(
    gate: &Gate,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    solarsystem: u64,
    x: String,
    y: String,
    z: String,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    travel_status(gate).assert_anchored();
    publish_location(gate, registry, solarsystem, x, y, z);
}

fun publish_location(
    gate: &Gate,
    registry: &mut LocationRegistry,
    solarsystem: u64,
    x: String,
    y: String,
    z: String,
) {
    location::reveal_location_for_assembly(
        &gate.authority,
        registry,
        object::id(gate),
        gate.key,
        gate.type_id,
        gate.owner_cap_id,
        location::hash(&gate.location),
        solarsystem,
        x,
        y,
        z,
    );
}

/// Releases a finished assembly for movement while retaining its object and owned state.
public fun release_for_relocation(
    gate: &mut Gate,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    expected_revision: u64,
    revision: u64,
    ctx: &TxContext,
) {
    release_for_travel_relocation(gate, registry, admin_acl, expected_revision, revision, ctx);
}

/// The legacy status stays NULL permanently once the gate first uses this release path.
public fun release_for_travel_relocation(
    gate: &mut Gate,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    expected_revision: u64,
    revision: u64,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    storage_unit::assert_no_additional_bindings(&gate.id);
    assert!(location::relocation_revision(&gate.id) == 0, EStaleRouteRevision);
    travel_status_mut(&mut gate.id, &mut gate.status).release_for_relocation();
    if (!df::exists_(&gate.id, travel_status_key())) {
        df::add(&mut gate.id, travel_status_key(), status::new_released());
    };
    location::release_for_relocation_with_key_for_assembly(
        &gate.authority, &mut gate.id, &mut gate.location, registry, travel_relocation_key(), expected_revision, revision,
    );
}

/// Commits the authorized destination and restores the assembly offline.
public fun anchor_after_relocation(
    gate: &mut Gate,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    expected_revision: u64,
    revision: u64,
    location_hash: vector<u8>,
    solarsystem: u64,
    x: String,
    y: String,
    z: String,
    ctx: &TxContext,
) {
    anchor_after_travel_relocation(gate, registry, admin_acl, expected_revision, revision,
        location_hash, solarsystem, x, y, z, ctx);
}

/// Commits the destination and restores the operational status, leaving legacy travel fenced.
public fun anchor_after_travel_relocation(
    gate: &mut Gate,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    expected_revision: u64,
    revision: u64,
    location_hash: vector<u8>,
    solarsystem: u64,
    x: String,
    y: String,
    z: String,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    assert!(df::exists_(&gate.id, travel_status_key()), EStaleRouteRevision);
    travel_status_mut(&mut gate.id, &mut gate.status).anchor_after_relocation();
    location::anchor_after_relocation_with_key_for_assembly(
        &gate.authority, &mut gate.id, &mut gate.location, travel_relocation_key(), expected_revision, revision, location_hash,
    );
    publish_location(gate, registry, solarsystem, x, y, z);
}

// === View Functions ===
public fun gate_config_id(config: &GateConfig): ID {
    object::id(config)
}

public fun id(gate: &Gate): ID {
    object::id(gate)
}

public fun key(gate: &Gate): TenantItemId {
    gate.key
}

public fun type_id(gate: &Gate): u64 {
    gate.type_id
}

public fun jump_permit_id(permit: &JumpPermit): ID {
    object::id(permit)
}

/// The historical view remains permanently released after the first guarded move.
public fun status(gate: &Gate): &AssemblyStatus {
    &gate.status
}

public fun location(gate: &Gate): &Location {
    &gate.location
}

/// Historical callers deliberately cannot observe a relocated gate as online.
public fun is_online(gate: &Gate): bool {
    gate.status.is_online()
}

public fun travel_status_key(): TravelStatusKey { TravelStatusKey { dummy: false } }

public fun travel_relocation_key(): TravelRelocationKey { TravelRelocationKey { dummy: false } }

public fun travel_status(gate: &Gate): &AssemblyStatus {
    if (df::exists_(&gate.id, travel_status_key())) {
        df::borrow<TravelStatusKey, AssemblyStatus>(&gate.id, travel_status_key())
    } else {
        &gate.status
    }
}

public fun is_travel_online(gate: &Gate): bool {
    location::relocation_revision(&gate.id) == 0 && travel_status(gate).is_online()
}

public fun is_travel_anchored(gate: &Gate): bool {
    location::relocation_revision(&gate.id) == 0 && status::is_anchored(travel_status(gate))
}

fun travel_status_mut(id: &mut UID, legacy_status: &mut AssemblyStatus): &mut AssemblyStatus {
    if (df::exists_(id, travel_status_key())) {
        df::borrow_mut<TravelStatusKey, AssemblyStatus>(id, travel_status_key())
    } else {
        legacy_status
    }
}

public fun are_gates_linked(gate_a: &Gate, gate_b: &Gate): bool {
    let gate_a_id = object::id(gate_a);
    let gate_b_id = object::id(gate_b);
    option::contains(&gate_a.linked_gate_id, &gate_b_id) &&
        option::contains(&gate_b.linked_gate_id, &gate_a_id)
}

public fun relocation_revision(gate: &Gate): u64 {
    location::relocation_revision_with_key(&gate.id, travel_relocation_key())
}

/// Reciprocal configuration is retained during transit. After any relocation,
/// both endpoints must attest the exact current pair of location revisions.
public fun is_route_available(source_gate: &Gate, destination_gate: &Gate): bool {
    if (!is_travel_anchored(source_gate) || !is_travel_anchored(destination_gate) ||
        !are_gates_linked(source_gate, destination_gate)) return false;
    let source_revision = relocation_revision(source_gate);
    let destination_revision = relocation_revision(destination_gate);
    if (source_revision == 0 && destination_revision == 0) return true;
    has_validated_route(source_gate, object::id(destination_gate), source_revision, destination_revision) &&
        has_validated_route(destination_gate, object::id(source_gate), destination_revision, source_revision)
}

public fun linked_gate_id(gate: &Gate): Option<ID> {
    gate.linked_gate_id
}

/// The route hash keeps the original encoding at revision zero, then binds both endpoint revisions.
/// Permit redemption accepts either argument order.
public fun route_hash(source_gate: &Gate, destination_gate: &Gate): vector<u8> {
    let source_revision = relocation_revision(source_gate);
    let destination_revision = relocation_revision(destination_gate);
    let legacy_hash = compute_route_hash(object::id(source_gate), object::id(destination_gate));
    if (source_revision == 0 && destination_revision == 0) return legacy_hash;
    let mut preimage = b"evejs:gate-route:v1";
    preimage.append(legacy_hash);
    preimage.append(bcs::to_bytes(&source_revision));
    preimage.append(bcs::to_bytes(&destination_revision));
    hash::blake2b256(&preimage)
}

public fun owner_cap_id(gate: &Gate): ID {
    gate.owner_cap_id
}

/// Returns the gate's energy source (network node) ID if set
public fun energy_source_id(gate: &Gate): &Option<ID> {
    &gate.energy_source_id
}

/// Scope resource operations to this assembly and one of its confirmed nodes.
public fun resource_connection(gate: &Gate, node: &NetworkNode): ResourceConnection<Gate> {
    storage_unit::resource_connection_for_assembly(
        &gate.authority, &gate.id, &gate.status, gate.key, gate.owner_cap_id,
        gate.energy_source_id, network_binding_revision(gate), node,
    )
}

public fun network_binding_revision(gate: &Gate): u64 {
    storage_unit::binding_revision(&gate.id, NetworkBindingKey {})
}

public fun is_network_binding_supported(): bool {
    // Upgrading an older World cannot disable that publication's legacy Gate setters.
    type_name::defining_id<Gate>() == type_name::defining_id<NetworkBindingKey>()
}

public fun is_additional_network_binding_supported(): bool {
    is_network_binding_supported() && storage_unit::is_additional_network_binding_supported()
}

public fun additional_network_node_ids(gate: &Gate): vector<ID> {
    storage_unit::additional_node_ids(&gate.id)
}

public fun network_binding_endpoint(node: &NetworkNode): NetworkBindingEndpoint {
    storage_unit::network_binding_endpoint(node)
}

public fun new_network_binding_change(
    gate: &Gate,
    requester: &Character,
    operation_id: vector<u8>,
    source: Option<NetworkBindingEndpoint>,
    destination: Option<NetworkBindingEndpoint>,
    solar_system_id: u64,
): NetworkBindingChange {
    storage_unit::new_binding_change(
        &binding_target(gate), &gate.id, NetworkBindingKey {},
        requester, operation_id, source, destination, solar_system_id,
    )
}

public fun new_additional_network_binding_change(
    gate: &Gate,
    requester: &Character,
    operation_id: vector<u8>,
    source: Option<NetworkBindingEndpoint>,
    destination: Option<NetworkBindingEndpoint>,
    solar_system_id: u64,
    attach: bool,
): NetworkBindingChange {
    storage_unit::new_additional_binding_change(
        &binding_target(gate), &gate.id, NetworkBindingKey {},
        requester, operation_id, source, destination, solar_system_id, attach,
    )
}

public fun network_binding_proof_data(change: &NetworkBindingChange): vector<u8> {
    storage_unit::network_binding_proof_data(change)
}

public fun grant_network_binding_change(
    gate: &Gate,
    node: &NetworkNode,
    owner: &mut Character,
    cap_ticket: Receiving<OwnerCap<NetworkNode>>,
    change: NetworkBindingChange,
    expires_at_ms: u64,
    clock: &Clock,
    ctx: &mut TxContext,
): ID {
    storage_unit::grant_binding_change(
        &binding_target(gate), &gate.id, NetworkBindingKey {},
        node, owner, cap_ticket, change, expires_at_ms, clock, ctx,
    )
}

public fun revoke_network_binding_grant(grant: NetworkBindingGrant, owner: &Character, ctx: &TxContext) {
    storage_unit::revoke_network_binding_grant(grant, owner, ctx);
}

public fun expire_network_binding_grant(grant: NetworkBindingGrant, clock: &Clock) {
    storage_unit::expire_network_binding_grant(grant, clock);
}

public fun authorize_network_binding_change(
    grant: NetworkBindingGrant,
    gate: &Gate,
    node: &NetworkNode,
    owner: &mut Character,
    cap_ticket: Receiving<OwnerCap<NetworkNode>>,
    proof: vector<u8>,
    server_registry: &ServerAddressRegistry,
    clock: &Clock,
    ctx: &mut TxContext,
): NetworkBindingAuthorization {
    storage_unit::authorize_binding_change(
        grant, &binding_target(gate), &gate.id, NetworkBindingKey {},
        &gate.location, node, owner, cap_ticket, proof, server_registry, clock, ctx,
    )
}

/// Removes only the power source. The configured travel destination is retained.
public fun delink_network_node(
    gate: &mut Gate,
    requester: &Character,
    cap: &OwnerCap<Gate>,
    receipt: &ReturnOwnerCapReceipt,
    source: &mut NetworkNode,
    source_owner: &Character,
    approval: NetworkBindingAuthorization,
    ctx: &mut TxContext,
) {
    let target = binding_target(gate);
    storage_unit::apply_delink(
        &target, &mut gate.id, &mut gate.energy_source_id, NetworkBindingKey {},
        requester, cap, receipt, source, source_owner, approval, ctx,
    );
}

/// Attaches an offline gate with no power source to the approving Network Node.
public fun link_network_node(
    gate: &mut Gate,
    requester: &Character,
    cap: &OwnerCap<Gate>,
    receipt: &ReturnOwnerCapReceipt,
    destination: &mut NetworkNode,
    destination_owner: &Character,
    approval: NetworkBindingAuthorization,
    energy_config: &EnergyConfig,
    ctx: &mut TxContext,
) {
    let target = binding_target(gate);
    storage_unit::apply_link(
        &target, &mut gate.id, &mut gate.energy_source_id, NetworkBindingKey {},
        requester, cap, receipt, destination, destination_owner, approval, energy_config, ctx,
    );
}

/// Moves the power connection atomically after both Network Node owners approve.
public fun relink_network_node(
    gate: &mut Gate,
    requester: &Character,
    cap: &OwnerCap<Gate>,
    receipt: &ReturnOwnerCapReceipt,
    source: &mut NetworkNode,
    destination: &mut NetworkNode,
    source_owner: &Character,
    destination_owner: &Character,
    source_approval: NetworkBindingAuthorization,
    destination_approval: NetworkBindingAuthorization,
    energy_config: &EnergyConfig,
    ctx: &mut TxContext,
) {
    let target = binding_target(gate);
    storage_unit::apply_relink(
        &target, &mut gate.id, &mut gate.energy_source_id, NetworkBindingKey {},
        requester, cap, receipt, source, destination, source_owner, destination_owner,
        source_approval, destination_approval, energy_config, ctx,
    );
}

public fun attach_additional_network_node(
    gate: &mut Gate,
    requester: &Character,
    cap: &OwnerCap<Gate>,
    receipt: &ReturnOwnerCapReceipt,
    source: &mut NetworkNode,
    destination: &mut NetworkNode,
    source_owner: &Character,
    destination_owner: &Character,
    source_approval: NetworkBindingAuthorization,
    destination_approval: NetworkBindingAuthorization,
    ctx: &mut TxContext,
) {
    let target = binding_target(gate);
    storage_unit::apply_additional_binding(
        &target, &mut gate.id, NetworkBindingKey {}, requester, cap, receipt,
        source, destination, source_owner, destination_owner,
        source_approval, destination_approval, true, ctx,
    );
}

public fun detach_additional_network_node(
    gate: &mut Gate,
    requester: &Character,
    cap: &OwnerCap<Gate>,
    receipt: &ReturnOwnerCapReceipt,
    source: &mut NetworkNode,
    destination: &mut NetworkNode,
    source_owner: &Character,
    destination_owner: &Character,
    source_approval: NetworkBindingAuthorization,
    destination_approval: NetworkBindingAuthorization,
    ctx: &mut TxContext,
) {
    let target = binding_target(gate);
    storage_unit::apply_additional_binding(
        &target, &mut gate.id, NetworkBindingKey {}, requester, cap, receipt,
        source, destination, source_owner, destination_owner,
        source_approval, destination_approval, false, ctx,
    );
}

/// Returns the configured extension type (if any)
public fun extension_type(gate: &Gate): &Option<TypeName> {
    &gate.extension
}

/// Returns true if the gate is configured with extension logic
public fun is_extension_configured(gate: &Gate): bool {
    option::is_some(&gate.extension)
}

/// Returns true if the gate's extension configuration is frozen (owner cannot change extension).
public fun is_extension_frozen(gate: &Gate): bool {
    extension_freeze::is_extension_frozen(&gate.id)
}

// === Admin Functions ===
public fun anchor(
    registry: &mut ObjectRegistry,
    network_node: &mut NetworkNode,
    character: &Character,
    admin_acl: &AdminACL,
    item_id: u64,
    type_id: u64,
    location_hash: vector<u8>,
    ctx: &mut TxContext,
): Gate {
    assert!(type_id != 0, EGateTypeIdEmpty);
    assert!(item_id != 0, EGateItemIdEmpty);

    let gate_key = in_game_id::create_key(item_id, character::tenant(character));
    assert!(!registry.object_exists(gate_key), EGateAlreadyExists);

    let (registry_uid, authority) = object_registry::borrow_assembly_registry<Gate, NetworkBindingKey, AssemblyWitness>(
        registry, gate_key, admin_acl, AssemblyWitness {}, ctx,
    );
    let gate_uid = derived_object::claim(registry_uid, gate_key);
    let gate_id = object::uid_to_inner(&gate_uid);
    let network_node_id = object::id(network_node);

    // Create owner cap first with just the ID
    let owner_cap = access::create_owner_cap_by_id<Gate>(gate_id, admin_acl, ctx);
    let owner_cap_id = object::id(&owner_cap);

    let gate = Gate {
        id: gate_uid,
        key: gate_key,
        owner_cap_id,
        type_id,
        linked_gate_id: option::none(),
        status: status::anchor_for_assembly(&authority, gate_id, gate_key),
        location: location::attach(location_hash),
        energy_source_id: option::some(network_node_id),
        metadata: std::option::some(
            metadata::create_metadata_for_assembly(
                &authority,
                gate_id,
                gate_key,
                b"".to_string(),
                b"".to_string(),
                b"".to_string(),
            ),
        ),
        extension: option::none(),
        authority,
    };

    network_node::connect_assembly_for_assembly(&gate.authority, network_node, gate_id);
    access::transfer_owner_cap(owner_cap, object::id_address(character));

    event::emit(GateCreatedEvent {
        assembly_id: gate_id,
        assembly_key: gate_key,
        owner_cap_id,
        type_id: gate.type_id,
        location_hash: gate.location.hash(),
        status: status::status(&gate.status),
    });

    gate
}

public fun share_gate(gate: Gate, admin_acl: &AdminACL, ctx: &TxContext) {
    admin_acl.verify_sponsor(ctx);
    transfer::share_object(gate);
}

/// Kept for ABI compatibility. Use the owner-approved power binding operations.
public fun update_energy_source(
    _gate: &mut Gate,
    _network_node: &mut NetworkNode,
    _admin_acl: &AdminACL,
    _ctx: &TxContext,
) {
    abort EGateBindingApprovalRequired
}

/// Permanently retires a released, unlinked and detached travel assembly.
public fun retire_released(
    gate: Gate,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    expected_revision: u64,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    assert!(gate.energy_source_id.is_none(), EGateHasEnergySource);
    retire_released_gate(gate, registry, expected_revision);
}

public fun retire_released_with_node(
    gate: Gate,
    network_node: &mut NetworkNode,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    expected_revision: u64,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    assert!(gate.energy_source_id.contains(&object::id(network_node)), ENetworkNodeMismatch);
    network_node::disconnect_retiring_assembly_for_assembly(
        &gate.authority, network_node, object::id(&gate),
    );
    retire_released_gate(gate, registry, expected_revision);
}

fun retire_released_gate(gate: Gate, registry: &mut LocationRegistry, expected_revision: u64) {
    storage_unit::assert_no_additional_bindings(&gate.id);
    assert!(gate.linked_gate_id.is_none(), EGatesLinked);
    assert!(gate.extension.is_none(), ERetirementExtensionActive);
    let Gate { mut id, key, status, location, metadata, authority, .. } = gate;
    let gate_id = object::uid_to_inner(&id);
    location::retire_released_with_key_for_assembly(&authority, &mut id, &location, registry, travel_relocation_key(), expected_revision);
    status::destroy_released(status);
    let travel_status = df::remove<TravelStatusKey, AssemblyStatus>(&mut id, travel_status_key());
    status::retire_released_for_assembly(&authority, travel_status, gate_id, key);
    remove_route_validation_from_id(&mut id);
    location.remove();
    extension_freeze::remove_frozen_marker_if_present_for_assembly(&authority, &mut id);
    metadata.do!(|metadata| metadata.delete());
    storage_unit::remove_network_binding_state_for_assembly(&authority, &mut id, NetworkBindingKey {});
    id.delete();
}

public fun unanchor(
    gate: Gate,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
    admin_acl: &AdminACL,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    storage_unit::assert_no_additional_bindings(&gate.id);
    let Gate {
        mut id,
        authority,
        key,
        status,
        location,
        metadata,
        energy_source_id,
        type_id,
        linked_gate_id,
        ..,
    } = gate;

    let nwn_id = object::id(network_node);
    assert!(option::contains(&energy_source_id, &nwn_id), ENetworkNodeMismatch);

    // Verify gate is not linked before unanchoring
    assert!(option::is_none(&linked_gate_id), EGatesLinked);
    let status = take_retiring_status(&authority, &mut id, status);

    // Release energy if gate is online
    if (status.is_online()) {
        network_node::release_energy_for_assembly(&authority, network_node, energy_config, type_id, nwn_id);
    };

    // Disconnect gate from network node
    let gate_id = object::uid_to_inner(&id);
    network_node::disconnect_assembly_for_assembly(&authority, network_node, gate_id);
    status::unanchor_for_assembly(&authority, status, gate_id, key);

    // TODO: drop everything
    extension_freeze::remove_frozen_marker_if_present_for_assembly(&authority, &mut id);
    location.remove();
    metadata.do!(|metadata| metadata.delete());
    let _ = option::destroy_with_default(energy_source_id, nwn_id);
    storage_unit::remove_network_binding_state_for_assembly(&authority, &mut id, NetworkBindingKey {});
    location::remove_relocation_for_assembly(&authority, &mut id);
    id.delete();
}

public fun unanchor_orphan(gate: Gate, admin_acl: &AdminACL, ctx: &TxContext) {
    admin_acl.verify_sponsor(ctx);
    storage_unit::assert_no_additional_bindings(&gate.id);
    let Gate {
        mut id,
        authority,
        key,
        status,
        location,
        metadata,
        energy_source_id,
        linked_gate_id,
        ..,
    } = gate;

    let status = take_retiring_status(&authority, &mut id, status);
    assert!(option::is_none(&energy_source_id), EGateHasEnergySource);
    assert!(!status.is_online(), EGateOnline);
    // Verify gate is not linked before unanchoring
    assert!(option::is_none(&linked_gate_id), EGatesNotLinked);

    let gate_id = object::uid_to_inner(&id);
    status::unanchor_for_assembly(&authority, status, gate_id, key);
    extension_freeze::remove_frozen_marker_if_present_for_assembly(&authority, &mut id);
    location.remove();
    metadata.do!(|metadata| metadata.delete());
    storage_unit::remove_network_binding_state_for_assembly(&authority, &mut id, NetworkBindingKey {});
    location::remove_relocation_for_assembly(&authority, &mut id);
    id.delete();
}

public fun unlink_and_unanchor(
    mut source_gate: Gate,
    destination_gate: &mut Gate,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
    admin_acl: &AdminACL,
    ctx: &TxContext,
) {
    unlink_gates_by_admin(&mut source_gate, destination_gate, admin_acl, ctx);
    unanchor(source_gate, network_node, energy_config, admin_acl, ctx);
}

/// Unlink source from destination, then unanchor the source gate as an orphan (no energy source).
/// Use when the source gate is not connected to a network node.
public fun unlink_and_unanchor_orphan(
    mut source_gate: Gate,
    destination_gate: &mut Gate,
    admin_acl: &AdminACL,
    ctx: &TxContext,
) {
    unlink_gates_by_admin(&mut source_gate, destination_gate, admin_acl, ctx);
    unanchor_orphan(source_gate, admin_acl, ctx);
}

public fun set_max_distance(
    gate_config: &mut GateConfig,
    admin_acl: &AdminACL,
    type_id: u64,
    max_distance: u64,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    assert!(type_id != 0, EGateTypeIdEmpty);
    assert!(max_distance > 0, EOutOfRange);

    if (gate_config.max_distance_by_type.contains(type_id)) {
        gate_config.max_distance_by_type.remove(type_id);
    };
    gate_config.max_distance_by_type.add(type_id, max_distance);
}

public fun unlink_gates_by_admin(
    source_gate: &mut Gate,
    destination_gate: &mut Gate,
    admin_acl: &AdminACL,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    unlink(source_gate, destination_gate);
}

// === View Functions ===
/// Returns the configured maximum jump distance for a Gate type.
public fun max_distance(gate_config: &GateConfig, type_id: u64): u64 {
    assert!(type_id != 0, EGateTypeIdEmpty);
    if (gate_config.max_distance_by_type.contains(type_id)) {
        *gate_config.max_distance_by_type.borrow(type_id)
    } else {
        abort EGateTypeIdEmpty
    }
}

// === Private Functions ===
fun binding_target(gate: &Gate): NetworkBindingTarget {
    storage_unit::network_binding_target_for_assembly(
        &gate.authority, &gate.id, gate.key, gate.type_id, gate.owner_cap_id, travel_status(gate),
        gate.energy_source_id, NetworkBindingKey {}, relocation_revision(gate), is_network_binding_supported(),
    )
}

fun reserve_energy(gate: &Gate, network_node: &mut NetworkNode, energy_config: &EnergyConfig) {
    network_node::reserve_energy_for_assembly(&gate.authority, network_node, energy_config, gate.type_id);
}

fun release_energy(gate: &Gate, network_node: &mut NetworkNode, energy_config: &EnergyConfig) {
    let expected_node_id = *gate.energy_source_id.borrow();
    network_node::release_energy_for_assembly(
        &gate.authority, network_node, energy_config, gate.type_id, expected_node_id,
    );
}

/// Verifies that two gates are within the maximum allowed distance using a location proof.
fun verify_gates_within_range(
    source_gate: &Gate,
    destination_gate: &Gate,
    server_registry: &ServerAddressRegistry,
    gate_config: &GateConfig,
    distance_proof: vector<u8>,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    let max_distance = max_distance(gate_config, source_gate.type_id);
    let source_revision = relocation_revision(source_gate);
    let destination_revision = relocation_revision(destination_gate);
    let expected_data = if (source_revision == 0 && destination_revision == 0) {
        option::none()
    } else {
        let mut data = b"evejs:gate-distance:v1";
        data.append(bcs::to_bytes(&source_revision));
        data.append(bcs::to_bytes(&destination_revision));
        option::some(data)
    };
    location::verify_distance_between_with_data(
        &source_gate.location,
        &destination_gate.location,
        object::id(source_gate),
        object::id(destination_gate),
        server_registry,
        distance_proof,
        max_distance,
        expected_data,
        clock,
        ctx,
    );
}

fun validate_gate_link(
    source_gate: &Gate,
    destination_gate: &Gate,
    source_gate_owner_cap: &OwnerCap<Gate>,
    destination_gate_owner_cap: &OwnerCap<Gate>,
) {
    assert!(is_travel_anchored(source_gate) && is_travel_anchored(destination_gate), ERouteRevalidationRequired);
    let source_gate_id = object::id(source_gate);
    let destination_gate_id = object::id(destination_gate);
    assert!(source_gate_id != destination_gate_id, EGateSelfLink);
    assert!(access::is_authorized(source_gate_owner_cap, source_gate_id), EGateNotAuthorized);
    assert!(access::is_authorized(destination_gate_owner_cap, destination_gate_id), EGateNotAuthorized);
    assert!(option::is_none(&source_gate.linked_gate_id) &&
        option::is_none(&destination_gate.linked_gate_id), EGatesAlreadyLinked);
    assert!(!is_travel_online(source_gate) && !is_travel_online(destination_gate), EGateOnline);
    assert!(in_game_id::tenant(&source_gate.key) == in_game_id::tenant(&destination_gate.key),
        EGateTenantMismatch);
    assert!(source_gate.type_id == destination_gate.type_id, EGateTypeMismatch);
}

fun link(source_gate: &mut Gate, destination_gate: &mut Gate) {
    let source_gate_id = object::id(source_gate);
    let destination_gate_id = object::id(destination_gate);
    source_gate.linked_gate_id = option::some(destination_gate_id);
    destination_gate.linked_gate_id = option::some(source_gate_id);
    record_route_validation(source_gate, destination_gate);
    event::emit(GateLinkedEvent {
        source_gate_id,
        source_gate_key: source_gate.key,
        destination_gate_id,
        destination_gate_key: destination_gate.key,
    });
}

fun record_route_validation(source_gate: &mut Gate, destination_gate: &mut Gate) {
    let source_revision = relocation_revision(source_gate);
    let destination_revision = relocation_revision(destination_gate);
    if (source_revision == 0 && destination_revision == 0) return;
    let source_id = object::id(source_gate);
    let destination_id = object::id(destination_gate);
    set_route_validation(source_gate, GateRouteValidation {
        partner_id: destination_id, revision: source_revision, partner_revision: destination_revision,
    });
    set_route_validation(destination_gate, GateRouteValidation {
        partner_id: source_id, revision: destination_revision, partner_revision: source_revision,
    });
}

fun set_route_validation(gate: &mut Gate, validation: GateRouteValidation) {
    if (df::exists_(&gate.id, GateRouteKey {})) {
        *df::borrow_mut<GateRouteKey, GateRouteValidation>(&mut gate.id, GateRouteKey {}) = validation;
    } else {
        df::add(&mut gate.id, GateRouteKey {}, validation);
    };
}

fun has_validated_route(gate: &Gate, partner_id: ID, revision: u64, partner_revision: u64): bool {
    if (!df::exists_(&gate.id, GateRouteKey {})) return false;
    let validated = df::borrow<GateRouteKey, GateRouteValidation>(&gate.id, GateRouteKey {});
    validated.partner_id == partner_id && validated.revision == revision &&
        validated.partner_revision == partner_revision
}

fun assert_route_revisions(source: &Gate, destination: &Gate, source_revision: u64, destination_revision: u64) {
    assert!(relocation_revision(source) == source_revision && relocation_revision(destination) == destination_revision,
        EStaleRouteRevision);
}

fun take_retiring_status(
    authority: &AssemblyAuthority<AssemblyWitness>,
    id: &mut UID,
    legacy_status: AssemblyStatus,
): AssemblyStatus {
    if (!df::exists_(id, travel_status_key())) return legacy_status;
    status::destroy_released(legacy_status);
    location::remove_relocation_with_key_for_assembly(authority, id, travel_relocation_key());
    remove_route_validation_from_id(id);
    df::remove<TravelStatusKey, AssemblyStatus>(id, travel_status_key())
}

fun remove_route_validation(gate: &mut Gate) {
    remove_route_validation_from_id(&mut gate.id);
}

fun remove_route_validation_from_id(id: &mut UID) {
    if (df::exists_(id, GateRouteKey {})) {
        df::remove<GateRouteKey, GateRouteValidation>(id, GateRouteKey {});
    };
}

fun compute_route_hash(gate_a_id: ID, gate_b_id: ID): vector<u8> {
    let a_bytes = bcs::to_bytes(&gate_a_id);
    let b_bytes = bcs::to_bytes(&gate_b_id);
    let mut concatenated = a_bytes;
    vector::append(&mut concatenated, b_bytes);

    // Hash with Blake2b-256 (returns 32 bytes)
    hash::blake2b256(&concatenated)
}

fun jump_internal(source_gate: &Gate, destination_gate: &Gate, character: &Character) {
    let source_gate_id = object::id(source_gate);
    let destination_gate_id = object::id(destination_gate);

    // Verify both gates are online
    assert!(is_travel_online(source_gate), ENotOnline);
    assert!(is_travel_online(destination_gate), ENotOnline);

    // Verify gates are linked
    assert!(option::contains(&source_gate.linked_gate_id, &destination_gate_id), EGatesNotLinked);
    assert!(is_route_available(source_gate, destination_gate), ERouteRevalidationRequired);

    event::emit(JumpEvent {
        source_gate_id,
        source_gate_key: source_gate.key,
        destination_gate_id,
        destination_gate_key: destination_gate.key,
        character_id: object::id(character),
        character_key: character::key(character),
    });
}

fun validate_jump_permit(
    source_gate: &Gate,
    destination_gate: &Gate,
    character: &Character,
    jump_permit: JumpPermit,
    clock: &Clock,
) {
    // Validate jump permit then invalidate it
    assert!(jump_permit.expires_at_timestamp_ms > clock.timestamp_ms(), EJumpPermitExpired);
    assert!(jump_permit.character_id == object::id(character), EInvalidJumpPermit);
    assert!(
        jump_permit.route_hash == route_hash(source_gate, destination_gate)
        || jump_permit.route_hash == route_hash(destination_gate, source_gate),
        EInvalidJumpPermit,
    );

    // TODO: We can allow the permit to be used multiple times and make the invalidation action chosen by the builder extension logic later.
    // Invalidate the permit by deleting the object
    let JumpPermit { id, .. } = jump_permit;
    id.delete();
}

fun unlink(source_gate: &mut Gate, destination_gate: &mut Gate) {
    let source_gate_id = object::id(source_gate);
    let destination_gate_id = object::id(destination_gate);

    // Verify gates are linked
    assert!(
        option::contains(&source_gate.linked_gate_id, &destination_gate_id) &&
            option::contains(&destination_gate.linked_gate_id, &source_gate_id),
        EGatesNotLinked,
    );

    // Unlink the gates
    source_gate.linked_gate_id = option::none();
    destination_gate.linked_gate_id = option::none();
    remove_route_validation(source_gate);
    remove_route_validation(destination_gate);

    event::emit(GateUnlinkedEvent {
        source_gate_id,
        source_gate_key: source_gate.key,
        destination_gate_id,
        destination_gate_key: destination_gate.key,
    });
}

fun assert_gate_extension_matches<Auth: drop>(gate: &Gate) {
    assert!(option::is_some(&gate.extension), EExtensionNotAuthorized);
    let extension_type = option::borrow(&gate.extension);
    assert!(extension_type == &type_name::with_defining_ids<Auth>(), EExtensionNotAuthorized);
}

/// Abort unless both gates are configured with extension type `Auth` (same witness on each).
fun assert_jump_permit_extension_authorization<Auth: drop>(
    source_gate: &Gate,
    destination_gate: &Gate,
) {
    assert_gate_extension_matches<Auth>(source_gate);
    // Require destination gate to use the same extension witness so the permit works both ways.
    // TODO: Should we make this optional ?
    assert_gate_extension_matches<Auth>(destination_gate);
}

fun issue_jump_permit_internal<Auth: drop>(
    source_gate: &Gate,
    destination_gate: &Gate,
    character: &Character,
    _: Auth,
    expires_at_timestamp_ms: u64,
    ctx: &mut TxContext,
): ID {
    assert!(is_travel_anchored(source_gate) && is_travel_anchored(destination_gate), ERouteRevalidationRequired);
    if (relocation_revision(source_gate) != 0 || relocation_revision(destination_gate) != 0) {
        assert!(is_route_available(source_gate, destination_gate), ERouteRevalidationRequired);
    };
    assert_jump_permit_extension_authorization<Auth>(source_gate, destination_gate);

    let source_gate_id = object::id(source_gate);
    let destination_gate_id = object::id(destination_gate);

    // Bind the permit to the (source, destination) gate pair in a direction-agnostic way
    // so that the holder can jump both ways between the two linked gates.
    let route_hash = route_hash(source_gate, destination_gate);
    let character_id = object::id(character);

    let permit_uid = object::new(ctx);
    let jump_permit_id = object::uid_to_inner(&permit_uid);

    let jump_permit = JumpPermit {
        id: permit_uid,
        route_hash,
        character_id,
        expires_at_timestamp_ms,
    };
    transfer::transfer(jump_permit, character.character_address());

    let extension_type = type_name::with_defining_ids<Auth>();
    event::emit(JumpPermitIssuedEvent {
        jump_permit_id,
        source_gate_id,
        source_gate_key: source_gate.key,
        destination_gate_id,
        destination_gate_key: destination_gate.key,
        character_id,
        character_key: character::key(character),
        route_hash,
        expires_at_timestamp_ms,
        extension_type,
    });

    jump_permit_id
}

// === Package Functions (Init) ===
fun init(ctx: &mut TxContext) {
    transfer::share_object(GateConfig {
        id: object::new(ctx),
        max_distance_by_type: table::new(ctx),
    });
}

// === Test Functions ===
#[test_only]
public fun authorize_network_binding_change_for_testing(
    grant: NetworkBindingGrant,
    gate: &Gate,
    node: &NetworkNode,
    owner: &mut Character,
    cap_ticket: Receiving<OwnerCap<NetworkNode>>,
    proof: vector<u8>,
    server_registry: &ServerAddressRegistry,
    clock: &Clock,
    ctx: &mut TxContext,
): NetworkBindingAuthorization {
    storage_unit::authorize_binding_change_for_testing(
        grant, &binding_target(gate), &gate.id, NetworkBindingKey {},
        &gate.location, node, owner, cap_ticket, proof, server_registry, clock, ctx,
    )
}

#[test_only]
public fun init_for_testing(ctx: &mut TxContext) {
    init(ctx);
}

#[test_only]
public fun link_gates_for_testing(
    source_gate: &mut Gate,
    destination_gate: &mut Gate,
    gate_config: &GateConfig,
    server_registry: &ServerAddressRegistry,
    admin_acl: &AdminACL,
    source_gate_owner_cap: &OwnerCap<Gate>,
    destination_gate_owner_cap: &OwnerCap<Gate>,
    distance_proof: vector<u8>,
    ctx: &mut TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    validate_gate_link(source_gate, destination_gate, source_gate_owner_cap, destination_gate_owner_cap);
    location::verify_distance_between_without_signature(
        &source_gate.location,
        &destination_gate.location,
        object::id(source_gate),
        object::id(destination_gate),
        server_registry,
        distance_proof,
        max_distance(gate_config, source_gate.type_id),
        ctx,
    );
    link(source_gate, destination_gate);
}

#[test_only]
public fun test_jump(source_gate: &Gate, destination_gate: &Gate, character: &Character) {
    assert!(option::is_none(&source_gate.extension), EExtensionNotAuthorized);
    jump_internal(source_gate, destination_gate, character);
}

#[test_only]
public fun test_jump_with_permit(
    source_gate: &Gate,
    destination_gate: &Gate,
    character: &Character,
    jump_permit: JumpPermit,
    clock: &Clock,
) {
    validate_jump_permit(source_gate, destination_gate, character, jump_permit, clock);
    jump_internal(source_gate, destination_gate, character);
}
