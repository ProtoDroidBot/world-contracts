/// This module handles all the operations for generalized assemblies
/// Basic operations are anchor, unanchor, online, offline and destroy
module world::assembly;

use std::{string::String, type_name};
use sui::{clock::Clock, derived_object, event, transfer::Receiving};
use world::{
    access::{Self, AdminACL, OwnerCap, ReturnOwnerCapReceipt, ServerAddressRegistry},
    character::Character,
    energy::EnergyConfig,
    in_game_id::{Self, TenantItemId},
    location::{Self, Location, LocationRegistry},
    metadata::{Self, Metadata},
    network_node::{NetworkNode, OfflineAssemblies, HandleOrphanedAssemblies, UpdateEnergySources, ResourceConnection},
    object_registry::ObjectRegistry,
    status::{Self, AssemblyStatus},
    storage_unit::{Self, NetworkBindingAuthorization, NetworkBindingChange, NetworkBindingEndpoint,
        NetworkBindingGrant, NetworkBindingTarget},
};

// === Errors ===
#[error(code = 0)]
const EAssemblyTypeIdEmpty: vector<u8> = b"Assembly TypeId is empty";
#[error(code = 1)]
const EAssemblyItemIdEmpty: vector<u8> = b"Assembly ItemId is empty";
#[error(code = 2)]
const EAssemblyAlreadyExists: vector<u8> = b"Assembly with this ItemId already exists";
#[error(code = 3)]
const EAssemblyNotAuthorized: vector<u8> = b"Assembly access not authorized";
#[error(code = 4)]
const ENetworkNodeDoesNotExist: vector<u8> =
    b"Provided network node does not match the assembly's configured energy source";
#[error(code = 5)]
const EAssemblyOnline: vector<u8> = b"Assembly should be offline";
#[error(code = 6)]
const EAssemblyHasEnergySource: vector<u8> = b"Assembly has an energy source";
#[error(code = 7)]
const EMetadataNotSet: vector<u8> = b"Metadata not set on assembly";
#[error(code = 8)]
const EAssemblyBindingApprovalRequired: vector<u8> =
    b"Assembly power binding requires Network Node owner approval";

// === Structs ===
// TODO: find an elegant way to decouple the common fields across all structs
public struct Assembly has key {
    id: UID,
    key: TenantItemId,
    owner_cap_id: ID,
    type_id: u64,
    status: AssemblyStatus,
    location: Location,
    energy_source_id: Option<ID>,
    metadata: Option<Metadata>, // TODO: make it non-optional
}

/// Dedicated state key and fresh-publication marker for guarded Assembly power bindings.
public struct NetworkBindingKey has copy, drop, store {}

// === Events ===
public struct AssemblyCreatedEvent has copy, drop {
    assembly_id: ID,
    assembly_key: TenantItemId,
    owner_cap_id: ID,
    type_id: u64,
}

// === Public Functions ===
public fun online(
    assembly: &mut Assembly,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
    owner_cap: &OwnerCap<Assembly>,
) {
    let assembly_id = object::id(assembly);
    assert!(access::is_authorized(owner_cap, assembly_id), EAssemblyNotAuthorized);
    assert!(option::is_some(&assembly.energy_source_id), ENetworkNodeDoesNotExist);
    assert!(
        *option::borrow(&assembly.energy_source_id) == object::id(network_node),
        ENetworkNodeDoesNotExist,
    );
    reserve_energy(assembly, network_node, energy_config);

    assembly.status.online(assembly_id, assembly.key);
}

public fun offline(
    assembly: &mut Assembly,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
    owner_cap: &OwnerCap<Assembly>,
) {
    let assembly_id = object::id(assembly);
    assert!(access::is_authorized(owner_cap, assembly_id), EAssemblyNotAuthorized);

    // Verify network node matches the assembly's energy source
    assert!(option::is_some(&assembly.energy_source_id), ENetworkNodeDoesNotExist);
    assert!(
        *option::borrow(&assembly.energy_source_id) == object::id(network_node),
        ENetworkNodeDoesNotExist,
    );
    release_energy(assembly, network_node, energy_config);

    assembly.status.offline(assembly_id, assembly.key);
}

public fun update_metadata_name(
    assembly: &mut Assembly,
    owner_cap: &OwnerCap<Assembly>,
    name: String,
) {
    assert!(access::is_authorized(owner_cap, object::id(assembly)), EAssemblyNotAuthorized);
    assembly.status.assert_anchored();
    assert!(option::is_some(&assembly.metadata), EMetadataNotSet);
    let metadata = option::borrow_mut(&mut assembly.metadata);
    metadata.update_name(assembly.key, name);
}

public fun update_metadata_description(
    assembly: &mut Assembly,
    owner_cap: &OwnerCap<Assembly>,
    description: String,
) {
    assert!(access::is_authorized(owner_cap, object::id(assembly)), EAssemblyNotAuthorized);
    assembly.status.assert_anchored();
    assert!(option::is_some(&assembly.metadata), EMetadataNotSet);
    let metadata = option::borrow_mut(&mut assembly.metadata);
    metadata.update_description(assembly.key, description);
}

public fun update_metadata_url(
    assembly: &mut Assembly,
    owner_cap: &OwnerCap<Assembly>,
    url: String,
) {
    assert!(access::is_authorized(owner_cap, object::id(assembly)), EAssemblyNotAuthorized);
    assembly.status.assert_anchored();
    assert!(option::is_some(&assembly.metadata), EMetadataNotSet);
    let metadata = option::borrow_mut(&mut assembly.metadata);
    metadata.update_url(assembly.key, url);
}

/// Reveals plain-text location (solarsystem, x, y, z) for this assembly. Admin ACL only. Optional; enables dapps (e.g. route maps).
/// Temporary: use until the offchain location reveal service is ready.
public fun reveal_location(
    assembly: &Assembly,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    solarsystem: u64,
    x: String,
    y: String,
    z: String,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    assembly.status.assert_anchored();
    publish_location(assembly, registry, solarsystem, x, y, z);
}

fun publish_location(
    assembly: &Assembly,
    registry: &mut LocationRegistry,
    solarsystem: u64,
    x: String,
    y: String,
    z: String,
) {
    location::reveal_location(
        registry,
        object::id(assembly),
        assembly.key,
        assembly.type_id,
        assembly.owner_cap_id,
        location::hash(&assembly.location),
        solarsystem,
        x,
        y,
        z,
    );
}

/// Releases a finished assembly for movement while retaining its object and owned state.
public fun release_for_relocation(
    assembly: &mut Assembly,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    expected_revision: u64,
    revision: u64,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    storage_unit::assert_no_additional_bindings(&assembly.id);
    assembly.status.release_for_relocation();
    location::release_for_relocation(
        &mut assembly.id, &mut assembly.location, registry, expected_revision, revision,
    );
}

/// Commits the authorized destination and restores the assembly offline.
public fun anchor_after_relocation(
    assembly: &mut Assembly,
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
    assembly.status.anchor_after_relocation();
    location::anchor_after_relocation(
        &mut assembly.id, &mut assembly.location, expected_revision, revision, location_hash,
    );
    publish_location(assembly, registry, solarsystem, x, y, z);
}

// === View Functions ===
/// Immutable game identity, also used by supplemental assembly records.
public fun key(assembly: &Assembly): TenantItemId {
    assembly.key
}

public fun type_id(assembly: &Assembly): u64 {
    assembly.type_id
}

public fun status(assembly: &Assembly): &AssemblyStatus {
    &assembly.status
}

public fun owner_cap_id(assembly: &Assembly): ID {
    assembly.owner_cap_id
}

/// Returns the assembly's energy source (network node) ID if set
public fun energy_source_id(assembly: &Assembly): &Option<ID> {
    &assembly.energy_source_id
}

/// Power bindings operate on this host without changing any supplemental record.
/// Scope resource operations to this assembly and one of its confirmed nodes.
public fun resource_connection(assembly: &Assembly, node: &NetworkNode): ResourceConnection<Assembly> {
    storage_unit::resource_connection_for(
        &assembly.id, &assembly.status, assembly.key, assembly.owner_cap_id,
        assembly.energy_source_id, network_binding_revision(assembly), node,
    )
}

public fun network_binding_revision(assembly: &Assembly): u64 {
    storage_unit::binding_revision(&assembly.id, NetworkBindingKey {})
}

public fun is_network_binding_supported(): bool {
    // Upgrading an older World cannot disable that publication's legacy Assembly setters.
    type_name::defining_id<Assembly>() == type_name::defining_id<NetworkBindingKey>()
}

public fun is_additional_network_binding_supported(): bool {
    is_network_binding_supported() && storage_unit::additional_network_binding_family_supported<Assembly>()
}

public fun additional_network_node_ids(assembly: &Assembly): vector<ID> {
    storage_unit::additional_node_ids(&assembly.id)
}

public fun network_binding_endpoint(node: &NetworkNode): NetworkBindingEndpoint {
    storage_unit::network_binding_endpoint(node)
}

public fun new_network_binding_change(
    assembly: &Assembly,
    requester: &Character,
    operation_id: vector<u8>,
    source: Option<NetworkBindingEndpoint>,
    destination: Option<NetworkBindingEndpoint>,
    solar_system_id: u64,
): NetworkBindingChange {
    storage_unit::new_binding_change(
        &binding_target(assembly), &assembly.id, NetworkBindingKey {},
        requester, operation_id, source, destination, solar_system_id,
    )
}

public fun new_additional_network_binding_change(
    assembly: &Assembly,
    requester: &Character,
    operation_id: vector<u8>,
    source: Option<NetworkBindingEndpoint>,
    destination: Option<NetworkBindingEndpoint>,
    solar_system_id: u64,
    attach: bool,
): NetworkBindingChange {
    storage_unit::new_additional_binding_change(
        &binding_target(assembly), &assembly.id, NetworkBindingKey {},
        requester, operation_id, source, destination, solar_system_id, attach,
    )
}

public fun network_binding_proof_data(change: &NetworkBindingChange): vector<u8> {
    storage_unit::network_binding_proof_data(change)
}

public fun grant_network_binding_change(
    assembly: &Assembly,
    node: &NetworkNode,
    owner: &mut Character,
    cap_ticket: Receiving<OwnerCap<NetworkNode>>,
    change: NetworkBindingChange,
    expires_at_ms: u64,
    clock: &Clock,
    ctx: &mut TxContext,
): ID {
    storage_unit::grant_binding_change(
        &binding_target(assembly), &assembly.id, NetworkBindingKey {},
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
    assembly: &Assembly,
    node: &NetworkNode,
    owner: &mut Character,
    cap_ticket: Receiving<OwnerCap<NetworkNode>>,
    proof: vector<u8>,
    server_registry: &ServerAddressRegistry,
    clock: &Clock,
    ctx: &mut TxContext,
): NetworkBindingAuthorization {
    storage_unit::authorize_binding_change(
        grant, &binding_target(assembly), &assembly.id, NetworkBindingKey {},
        &assembly.location, node, owner, cap_ticket, proof, server_registry, clock, ctx,
    )
}

public fun delink_network_node(
    assembly: &mut Assembly,
    requester: &Character,
    cap: &OwnerCap<Assembly>,
    receipt: &ReturnOwnerCapReceipt,
    source: &mut NetworkNode,
    source_owner: &Character,
    approval: NetworkBindingAuthorization,
    ctx: &mut TxContext,
) {
    let target = binding_target(assembly);
    storage_unit::apply_delink(
        &target, &mut assembly.id, &mut assembly.energy_source_id, NetworkBindingKey {},
        requester, cap, receipt, source, source_owner, approval, ctx,
    );
}

public fun link_network_node(
    assembly: &mut Assembly,
    requester: &Character,
    cap: &OwnerCap<Assembly>,
    receipt: &ReturnOwnerCapReceipt,
    destination: &mut NetworkNode,
    destination_owner: &Character,
    approval: NetworkBindingAuthorization,
    energy_config: &EnergyConfig,
    ctx: &mut TxContext,
) {
    let target = binding_target(assembly);
    storage_unit::apply_link(
        &target, &mut assembly.id, &mut assembly.energy_source_id, NetworkBindingKey {},
        requester, cap, receipt, destination, destination_owner, approval, energy_config, ctx,
    );
}

public fun relink_network_node(
    assembly: &mut Assembly,
    requester: &Character,
    cap: &OwnerCap<Assembly>,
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
    let target = binding_target(assembly);
    storage_unit::apply_relink(
        &target, &mut assembly.id, &mut assembly.energy_source_id, NetworkBindingKey {},
        requester, cap, receipt, source, destination, source_owner, destination_owner,
        source_approval, destination_approval, energy_config, ctx,
    );
}

public fun attach_additional_network_node(
    assembly: &mut Assembly,
    requester: &Character,
    cap: &OwnerCap<Assembly>,
    receipt: &ReturnOwnerCapReceipt,
    source: &mut NetworkNode,
    destination: &mut NetworkNode,
    source_owner: &Character,
    destination_owner: &Character,
    source_approval: NetworkBindingAuthorization,
    destination_approval: NetworkBindingAuthorization,
    ctx: &mut TxContext,
) {
    let target = binding_target(assembly);
    storage_unit::apply_additional_binding(
        &target, &mut assembly.id, NetworkBindingKey {}, requester, cap, receipt,
        source, destination, source_owner, destination_owner,
        source_approval, destination_approval, true, ctx,
    );
}

public fun detach_additional_network_node(
    assembly: &mut Assembly,
    requester: &Character,
    cap: &OwnerCap<Assembly>,
    receipt: &ReturnOwnerCapReceipt,
    source: &mut NetworkNode,
    destination: &mut NetworkNode,
    source_owner: &Character,
    destination_owner: &Character,
    source_approval: NetworkBindingAuthorization,
    destination_approval: NetworkBindingAuthorization,
    ctx: &mut TxContext,
) {
    let target = binding_target(assembly);
    storage_unit::apply_additional_binding(
        &target, &mut assembly.id, NetworkBindingKey {}, requester, cap, receipt,
        source, destination, source_owner, destination_owner,
        source_approval, destination_approval, false, ctx,
    );
}

// === View Functions ===
public fun id(assembly: &Assembly): ID {
    object::id(assembly)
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
): Assembly {
    assert!(type_id != 0, EAssemblyTypeIdEmpty);
    assert!(item_id != 0, EAssemblyItemIdEmpty);

    let tenant = character.tenant();
    // key to derive assembly object id
    let assembly_key = in_game_id::create_key(item_id, tenant);
    assert!(!registry.object_exists(assembly_key), EAssemblyAlreadyExists);

    let assembly_uid = derived_object::claim(registry.borrow_registry_id(), assembly_key);
    let assembly_id = object::uid_to_inner(&assembly_uid);
    let network_node_id = object::id(network_node);

    // Create owner cap first with just the ID
    let owner_cap = access::create_owner_cap_by_id<Assembly>(assembly_id, admin_acl, ctx);
    let owner_cap_id = object::id(&owner_cap);

    let assembly = Assembly {
        id: assembly_uid,
        key: assembly_key,
        owner_cap_id,
        type_id,
        status: status::anchor(assembly_id, assembly_key),
        location: location::attach(location_hash),
        energy_source_id: option::some(network_node_id),
        metadata: std::option::some(
            metadata::create_metadata(
                assembly_id,
                assembly_key,
                b"".to_string(),
                b"".to_string(),
                b"".to_string(),
            ),
        ),
    };

    access::transfer_owner_cap(owner_cap, object::id_address(character));

    // Connect assembly to network node
    network_node.connect_assembly(assembly_id);

    event::emit(AssemblyCreatedEvent {
        assembly_id,
        assembly_key,
        owner_cap_id,
        type_id,
    });
    assembly
}

public fun share_assembly(assembly: Assembly, admin_acl: &AdminACL, ctx: &TxContext) {
    admin_acl.verify_sponsor(ctx);
    transfer::share_object(assembly);
}

/// Kept for ABI compatibility. Use the owner-approved power binding operations.
public fun update_energy_source(
    _assembly: &mut Assembly,
    _network_node: &mut NetworkNode,
    _admin_acl: &AdminACL,
    _ctx: &TxContext,
) {
    abort EAssemblyBindingApprovalRequired
}

/// Keep the historical ABI while preventing sponsor-only power binding changes.
#[allow(lint(unused_object_with_fields))]
public fun update_energy_source_connected_assembly(
    assembly: &mut Assembly,
    mut update_energy_sources: UpdateEnergySources,
    _network_node: &NetworkNode,
): UpdateEnergySources {
    let found = update_energy_sources.remove_energy_sources_assembly_id(object::id(assembly));
    assert!(!found, EAssemblyBindingApprovalRequired);
    update_energy_sources
}

/// Brings a connected assembly offline and removes it from the hot potato
/// Must be called for each assembly in the hot potato list
/// Returns the updated hot potato with the processed assembly removed
/// After all assemblies are processed, call destroy_offline_assemblies to consume the hot potato
public fun offline_connected_assembly(
    assembly: &mut Assembly,
    mut offline_assemblies: OfflineAssemblies,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
): OfflineAssemblies {
    if (offline_assemblies.ids_length() > 0) {
        let assembly_id = object::id(assembly);
        let found = offline_assemblies.remove_assembly_id(assembly_id);
        if (found) {
            bring_offline_and_release_energy(assembly, assembly_id, network_node, energy_config);
        }
    };
    offline_assemblies
}

/// Brings a connected assembly offline, releases energy, clears energy source, and removes it from the hot potato
/// Must be called for each assembly in the hot potato returned by nwn.unanchor()
/// Returns the updated HandleOrphanedAssemblies; after all are processed, call destroy_network_node with it
public fun offline_orphaned_assembly(
    assembly: &mut Assembly,
    mut orphaned_assemblies: HandleOrphanedAssemblies,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
): HandleOrphanedAssemblies {
    let assembly_id = object::id(assembly);
    if (orphaned_assemblies.remove_orphaned_assembly_id(network_node, assembly_id)) {
        storage_unit::assert_no_additional_bindings(&assembly.id);
        assembly.status.assert_anchored();
        assert!(
            assembly.energy_source_id.contains(&object::id(network_node)),
            ENetworkNodeDoesNotExist,
        );
        bring_offline_and_release_energy(assembly, assembly_id, network_node, energy_config);
        assembly.energy_source_id = option::none();
    };
    orphaned_assemblies
}

/// Permanently retires an already released, detached assembly.
public fun retire_released(
    assembly: Assembly,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    expected_revision: u64,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    assert!(assembly.energy_source_id.is_none(), EAssemblyHasEnergySource);
    retire_released_assembly(assembly, registry, expected_revision);
}

/// Permanently retires a released assembly without restoring its power draw.
public fun retire_released_with_node(
    assembly: Assembly,
    network_node: &mut NetworkNode,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    expected_revision: u64,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    assert!(assembly.energy_source_id.contains(&object::id(network_node)), ENetworkNodeDoesNotExist);
    network_node.disconnect_retiring_assembly(object::id(&assembly));
    retire_released_assembly(assembly, registry, expected_revision);
}

fun retire_released_assembly(assembly: Assembly, registry: &mut LocationRegistry, expected_revision: u64) {
    storage_unit::assert_no_additional_bindings(&assembly.id);
    let Assembly { mut id, key, status, location, metadata, .. } = assembly;
    let assembly_id = object::uid_to_inner(&id);
    location::retire_released(&mut id, &location, registry, expected_revision);
    status.retire_released(assembly_id, key);
    location.remove();
    metadata.do!(|metadata| metadata.delete());
    storage_unit::remove_network_binding_state(&mut id, NetworkBindingKey {});
    id.delete();
}

public fun unanchor(
    assembly: Assembly,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
    admin_acl: &AdminACL,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    storage_unit::assert_no_additional_bindings(&assembly.id);
    let Assembly {
        mut id,
        key,
        status,
        location,
        metadata,
        energy_source_id,
        type_id,
        ..,
    } = assembly;

    assert!(option::is_some(&energy_source_id), ENetworkNodeDoesNotExist);
    assert!(
        *option::borrow(&energy_source_id) == object::id(network_node),
        ENetworkNodeDoesNotExist,
    );

    // Release energy if assembly is online
    if (status.is_online()) {
        release_energy_by_type(network_node, energy_config, type_id);
    };

    // Disconnect assembly from network node
    let assembly_id = object::uid_to_inner(&id);
    network_node.disconnect_assembly(assembly_id);

    location.remove();
    status.unanchor(assembly_id, key);
    metadata.do!(|metadata| metadata.delete());
    let _ = option::destroy_with_default(energy_source_id, object::id(network_node));

    // deleting doesnt mean the object id can be reclaimed.
    // however right now according to game design you cannot anchor after unanchor so its safe
    storage_unit::remove_network_binding_state(&mut id, NetworkBindingKey {});
    location::remove_relocation(&mut id);
    id.delete();
    // In future we can do
    // derived_object::reclaim(&mut registry, id);
}

public fun unanchor_orphan(assembly: Assembly, admin_acl: &AdminACL, ctx: &TxContext) {
    admin_acl.verify_sponsor(ctx);
    storage_unit::assert_no_additional_bindings(&assembly.id);
    let Assembly {
        mut id,
        key,
        status,
        location,
        metadata,
        energy_source_id,
        ..,
    } = assembly;

    // Orphaned assemblies should already be disconnected and offline.
    assert!(option::is_none(&energy_source_id), EAssemblyHasEnergySource);
    assert!(!status.is_online(), EAssemblyOnline);

    location.remove();
    let assembly_id = object::uid_to_inner(&id);
    status.unanchor(assembly_id, key);
    metadata.do!(|metadata| metadata.delete());
    option::destroy_none(energy_source_id);

    storage_unit::remove_network_binding_state(&mut id, NetworkBindingKey {});
    location::remove_relocation(&mut id);
    id.delete();
}

// === Private Functions ===
fun binding_target(assembly: &Assembly): NetworkBindingTarget {
    storage_unit::network_binding_target(
        &assembly.id, assembly.key, assembly.type_id, assembly.owner_cap_id, &assembly.status,
        assembly.energy_source_id, NetworkBindingKey {}, location::relocation_revision(&assembly.id),
        is_network_binding_supported(),
    )
}

/// Brings the assembly offline if online and releases energy to the network node
fun bring_offline_and_release_energy(
    assembly: &mut Assembly,
    assembly_id: ID,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
) {
    if (assembly.status.is_online()) {
        assembly.status.offline(assembly_id, assembly.key);
        release_energy(assembly, network_node, energy_config);
    };
}

/// Reserves energy from the network node for the assembly
fun reserve_energy(
    assembly: &Assembly,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
) {
    let energy_source_id = object::id(network_node);
    network_node
        .borrow_energy_source()
        .reserve_energy(
            energy_source_id,
            energy_config,
            assembly.type_id,
        );
}

/// Releases energy to the network node for the assembly
fun release_energy(
    assembly: &Assembly,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
) {
    release_energy_by_type(network_node, energy_config, assembly.type_id);
}

/// Releases energy to the network node by assembly type
fun release_energy_by_type(
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
    type_id: u64,
) {
    let energy_source_id = object::id(network_node);
    network_node
        .borrow_energy_source()
        .release_energy(
            energy_source_id,
            energy_config,
            type_id,
        );
}

#[test_only]
public fun authorize_network_binding_change_for_testing(
    grant: NetworkBindingGrant,
    assembly: &Assembly,
    node: &NetworkNode,
    owner: &mut Character,
    cap_ticket: Receiving<OwnerCap<NetworkNode>>,
    proof: vector<u8>,
    server_registry: &ServerAddressRegistry,
    clock: &Clock,
    ctx: &mut TxContext,
): NetworkBindingAuthorization {
    storage_unit::authorize_binding_change_for_testing(
        grant, &binding_target(assembly), &assembly.id, NetworkBindingKey {},
        &assembly.location, node, owner, cap_ticket, proof, server_registry, clock, ctx,
    )
}

#[test_only]
public fun location(assembly: &Assembly): &Location {
    &assembly.location
}
