/// This module handles the in-game Network Node functionality
///
/// The Network node is an energy source for all the assemblies connected to it
/// It can be fuelled and burn fuel to produce energy in GJ
/// This energy can be used by the assemblies to perform actions like online, bridging items, etc
/// Assemblies have to be connected to a network node to reserve and release energy
///
/// Resource connections are scoped to one peer node or one bound assembly.
module world::network_node;

use std::{string::String, type_name};
use sui::{clock::Clock, derived_object, dynamic_field as df, event};
use world::{
    access::{Self, OwnerCap, AdminACL, AssemblyAuthority},
    character::Character,
    energy::{Self, EnergySource},
    fuel::{Self, FuelConfig, Fuel},
    in_game_id::{Self, TenantItemId},
    location::{Self, Location, LocationRegistry},
    metadata::{Self, Metadata},
    object_registry::ObjectRegistry,
    status::{Self, AssemblyStatus}
};

// === Errors ===
#[error(code = 0)]
const ENetworkNodeTypeIdEmpty: vector<u8> = b"Network Node TypeId is empty";
#[error(code = 1)]
const ENetworkNodeItemIdEmpty: vector<u8> = b"Network Node ItemId is empty";
#[error(code = 2)]
const ENetworkNodeAlreadyExists: vector<u8> = b"Network Node with this ItemId already exists";
#[error(code = 3)]
const ENetworkNodeNotAuthorized: vector<u8> = b"Network Node access not authorized";
#[error(code = 4)]
const EAssemblyAlreadyConnected: vector<u8> = b"Assembly is already connected to this network node";
#[error(code = 5)]
const EAssemblyNotConnected: vector<u8> = b"Assembly is not connected to this network node";
#[error(code = 6)]
const EAssembliesConnected: vector<u8> = b"Assemblies needs to be disconnected before unanchor";
#[error(code = 7)]
const ENetworkNodeOffline: vector<u8> = b"Network Node is offline";
#[error(code = 8)]
const EUpdateEnergySourcesNotProcessed: vector<u8> =
    b"Energy source must be updated for all connected assemblies";
#[error(code = 9)]
const EOrphanedAssembliesNotOfflined: vector<u8> =
    b"Orphaned assemblies must be offlined before destroying network node";
#[error(code = 10)]
const EMetadataNotSet: vector<u8> = b"Metadata not set on assembly";
#[error(code = 11)]
const EActiveEnergySource: vector<u8> = b"Network Node still burns fuel or has active power";
#[error(code = 12)]
const ERelocationDependenciesChanged: vector<u8> = b"Network Node dependencies changed during relocation";
#[error(code = 13)]
const ERetirementFuelNotEmpty: vector<u8> = b"Released Network Node still contains fuel";
#[error(code = 14)]
const EAdditionalNetworkBindings: vector<u8> = b"Remove additional Network Node bindings before moving or retiring this node";
#[error(code = 15)]
const EResourceConnection: vector<u8> = b"The endpoints do not have this resource connection";
#[error(code = 16)]
const EResourcePowerLimit: vector<u8> = b"The resource connection does not allow this power draw";
#[error(code = 17)]
const EResourcePowerCapacity: vector<u8> = b"Network Node has insufficient live power for this draw";
#[error(code = 18)]
const EResourcePowerInUse: vector<u8> = b"Return checked-out power before changing the supplying grid";
#[error(code = 19)]
const EResourcePowerUnsupported: vector<u8> = b"Resource power requires a World published with the grid guards";
#[error(code = 70)]
const EOrphanedNodeMismatch: vector<u8> = b"Orphan receipt does not belong to this Network Node";

// === Structs ===
/// Hot potato struct to enforce all connected assemblies are brought offline
public struct OfflineAssemblies {
    assembly_ids: vector<ID>,
}

public struct HandleOrphanedAssemblies {
    // The final ID is always the issuing Network Node, including when there are no dependents.
    assembly_ids: vector<ID>,
}

/// Hot potato struct to enforce energy source is updated for each connected assembly
public struct UpdateEnergySources {
    assembly_ids: vector<ID>,
}

public struct NetworkNode has key {
    id: UID,
    key: TenantItemId,
    owner_cap_id: ID,
    type_id: u64,
    status: AssemblyStatus,
    location: Location,
    fuel: Fuel,
    energy_source: EnergySource,
    metadata: Option<Metadata>,
    connected_assembly_ids: vector<ID>,
}

public struct BindingOwnerKey has copy, drop, store {}

public struct AdditionalNetworkBindingKey has copy, drop, store {}
public struct AdditionalNetworkBindingSourceKey has copy, drop, store {}

public struct ResourcePeerKey has copy, drop, store { peer: ID }

public struct ResourcePeerConsent has copy, drop, store {
    location_revision: u64,
    peer_location_revision: u64,
    approval: address,
}

public struct ResourceEndpoint has copy, drop, store {
    id: ID,
    owner_cap_id: ID,
    location_revision: u64,
}

public struct ResourceRoute has copy, drop, store {
    node: ResourceEndpoint,
    peer: ResourceEndpoint,
    node_approval: address,
    peer_approval: address,
    binding_revision: u64,
}

/// A transaction-local proof for exactly one direct or assembly connection.
public struct ResourceConnection<phantom Peer: key> has drop { route: ResourceRoute }

public struct ResourcePowerKey has copy, drop, store { peer: ID }
public struct ResourcePowerInUseKey has copy, drop, store {}

public struct ResourcePowerLimit has drop, store {
    route: ResourceRoute,
    limit: u64,
    checked_out: u64,
}

/// Checkout must be returned to the supplying node in the same transaction.
public struct ResourcePower<phantom Peer: key> {
    route: ResourceRoute,
    amount: u64,
}

// === Events ===
public struct NetworkNodeCreatedEvent has copy, drop {
    network_node_id: ID,
    assembly_key: TenantItemId,
    owner_cap_id: ID,
    type_id: u64,
    fuel_max_capacity: u64,
    fuel_burn_rate_in_ms: u64,
    max_energy_production: u64,
}

public struct ResourcePeerConsentChanged has copy, drop {
    node: ID,
    peer: ID,
    approved: bool,
}

// === Public Functions ===
public fun deposit_fuel(
    nwn: &mut NetworkNode,
    admin_acl: &AdminACL,
    owner_cap: &OwnerCap<NetworkNode>,
    type_id: u64,
    volume: u64,
    quantity: u64,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    nwn.status.assert_anchored();
    let nwn_id = object::id(nwn);
    let nwn_key = nwn.key;
    assert!(access::is_authorized(owner_cap, nwn_id), ENetworkNodeNotAuthorized);
    admin_acl.verify_sponsor(ctx);
    nwn.fuel.deposit(nwn_id, nwn_key, type_id, volume, quantity, clock);
}

public fun withdraw_fuel(
    nwn: &mut NetworkNode,
    admin_acl: &AdminACL,
    owner_cap: &OwnerCap<NetworkNode>,
    type_id: u64,
    quantity: u64,
    ctx: &mut TxContext,
) {
    assert_no_resource_power_in_use(nwn);
    nwn.status.assert_anchored();
    let nwn_id = object::id(nwn);
    let nwn_key = nwn.key;
    assert!(access::is_authorized(owner_cap, nwn_id), ENetworkNodeNotAuthorized);
    admin_acl.verify_sponsor(ctx);
    nwn.fuel.withdraw(nwn_id, nwn_key, type_id, quantity);
}

public fun online(nwn: &mut NetworkNode, owner_cap: &OwnerCap<NetworkNode>, clock: &Clock) {
    let nwn_id = object::id(nwn);
    assert!(access::is_authorized(owner_cap, nwn_id), ENetworkNodeNotAuthorized);
    nwn.fuel.start_burning(nwn_id, nwn.key, clock);
    nwn.energy_source.start_energy_production(nwn_id);
    nwn.status.online(nwn_id, nwn.key);
}

/// Takes the network node offline and returns a hot potato that must be consumed
/// by bringing all connected assemblies offline in the same transaction
public fun offline(
    nwn: &mut NetworkNode,
    fuel_config: &FuelConfig,
    owner_cap: &OwnerCap<NetworkNode>,
    clock: &Clock,
): OfflineAssemblies {
    assert_no_resource_power_in_use(nwn);
    let nwn_id = object::id(nwn);
    assert!(access::is_authorized(owner_cap, nwn_id), ENetworkNodeNotAuthorized);
    assert!(nwn.status.is_online(), ENetworkNodeOffline);

    // Update fuel first to consume any pending fuel
    nwn.fuel.update(nwn_id, nwn.key, fuel_config, clock);

    if (nwn.fuel.is_burning()) {
        nwn.fuel.stop_burning(nwn_id, nwn.key, fuel_config, clock);
    };

    if (nwn.energy_source.current_energy_production() > 0) {
        nwn.energy_source.stop_energy_production(nwn_id);
    };

    nwn.status.offline(nwn_id, nwn.key);

    OfflineAssemblies {
        assembly_ids: copy_connected_assembly_ids(nwn),
    }
}

public fun update_metadata_name(
    nwn: &mut NetworkNode,
    owner_cap: &OwnerCap<NetworkNode>,
    name: String,
) {
    assert!(access::is_authorized(owner_cap, object::id(nwn)), ENetworkNodeNotAuthorized);
    nwn.status.assert_anchored();
    assert!(option::is_some(&nwn.metadata), EMetadataNotSet);
    let metadata = option::borrow_mut(&mut nwn.metadata);
    metadata.update_name(nwn.key, name);
}

public fun update_metadata_description(
    nwn: &mut NetworkNode,
    owner_cap: &OwnerCap<NetworkNode>,
    description: String,
) {
    assert!(access::is_authorized(owner_cap, object::id(nwn)), ENetworkNodeNotAuthorized);
    nwn.status.assert_anchored();
    assert!(option::is_some(&nwn.metadata), EMetadataNotSet);
    let metadata = option::borrow_mut(&mut nwn.metadata);
    metadata.update_description(nwn.key, description);
}

public fun update_metadata_url(
    nwn: &mut NetworkNode,
    owner_cap: &OwnerCap<NetworkNode>,
    url: String,
) {
    assert!(access::is_authorized(owner_cap, object::id(nwn)), ENetworkNodeNotAuthorized);
    nwn.status.assert_anchored();
    assert!(option::is_some(&nwn.metadata), EMetadataNotSet);
    let metadata = option::borrow_mut(&mut nwn.metadata);
    metadata.update_url(nwn.key, url);
}

/// Each node owner opts in independently. A node can revoke consent even if its peer is gone.
public fun approve_resource_peer(
    node: &mut NetworkNode,
    peer: &NetworkNode,
    cap: &OwnerCap<NetworkNode>,
    ctx: &mut TxContext,
) {
    assert_resource_cap(&resource_endpoint(node), cap);
    assert_resource_peers(node, peer);
    let peer_id = peer.id();
    let key = ResourcePeerKey { peer: peer_id };
    let location_revision = node.binding_location_revision();
    let peer_location_revision = peer.binding_location_revision();
    if (df::exists(&node.id, key)) {
        let current = df::borrow<ResourcePeerKey, ResourcePeerConsent>(&node.id, key);
        if (current.location_revision == location_revision &&
            current.peer_location_revision == peer_location_revision) return;
        df::remove<ResourcePeerKey, ResourcePeerConsent>(&mut node.id, key);
    };
    let consent = ResourcePeerConsent {
        location_revision,
        peer_location_revision,
        approval: ctx.fresh_object_address(),
    };
    df::add(&mut node.id, key, consent);
    event::emit(ResourcePeerConsentChanged { node: node.id(), peer: peer_id, approved: true });
}

public fun revoke_resource_peer(node: &mut NetworkNode, peer: ID, cap: &OwnerCap<NetworkNode>) {
    assert_resource_cap(&resource_endpoint(node), cap);
    let key = ResourcePeerKey { peer };
    if (df::exists(&node.id, key)) {
        df::remove<ResourcePeerKey, ResourcePeerConsent>(&mut node.id, key);
        event::emit(ResourcePeerConsentChanged { node: node.id(), peer, approved: false });
    };
}

public fun direct_resource_connection(node: &NetworkNode, peer: &NetworkNode): ResourceConnection<NetworkNode> {
    assert_resource_peers(node, peer);
    let node_endpoint = resource_endpoint(node);
    let peer_endpoint = resource_endpoint(peer);
    ResourceConnection { route: ResourceRoute {
        node: node_endpoint,
        peer: peer_endpoint,
        node_approval: resource_peer_approval(node, &node_endpoint, &peer_endpoint),
        peer_approval: resource_peer_approval(peer, &peer_endpoint, &node_endpoint),
        binding_revision: 0,
    } }
}

/// The supplying owner authorizes a maximum simultaneous draw for this exact connection.
/// A zero limit clears the authorization.
public fun set_resource_power_limit<Peer: key>(
    node: &mut NetworkNode,
    connection: &ResourceConnection<Peer>,
    cap: &OwnerCap<NetworkNode>,
    limit: u64,
) {
    assert!(is_resource_power_supported(), EResourcePowerUnsupported);
    let route = connection.route;
    assert_resource_provider(node, &route);
    assert!(limit <= node.binding_capacity(), EResourcePowerLimit);
    clear_resource_power_limit(node, route.peer.id, cap);
    let key = ResourcePowerKey { peer: route.peer.id };
    if (limit > 0) df::add(&mut node.id, key, ResourcePowerLimit { route, limit, checked_out: 0 });
}

/// Clears the supplier's permission even after the peer disconnects.
public fun clear_resource_power_limit(node: &mut NetworkNode, peer: ID, cap: &OwnerCap<NetworkNode>) {
    assert_resource_cap(&resource_endpoint(node), cap);
    assert_no_resource_power_in_use(node);
    let key = ResourcePowerKey { peer };
    if (df::exists(&node.id, key)) {
        df::remove<ResourcePowerKey, ResourcePowerLimit>(&mut node.id, key);
    };
}

public fun checkout_resource_power<Peer: key>(
    node: &mut NetworkNode,
    connection: &ResourceConnection<Peer>,
    peer_cap: &OwnerCap<Peer>,
    amount: u64,
    fuel_config: &FuelConfig,
    clock: &Clock,
): ResourcePower<Peer> {
    assert!(is_resource_power_supported(), EResourcePowerUnsupported);
    let route = connection.route;
    assert_resource_provider(node, &route);
    assert_resource_cap(&route.peer, peer_cap);
    let available = node.energy_source.available_energy();
    let checked_out = resource_power_in_use(node);
    assert!(node.is_network_node_online() && node.fuel.has_enough_fuel(fuel_config, clock) &&
        available >= checked_out && amount <= available - checked_out, EResourcePowerCapacity);
    let key = ResourcePowerKey { peer: route.peer.id };
    assert!(amount > 0 && df::exists(&node.id, key), EResourcePowerLimit);
    let grant = df::borrow_mut<ResourcePowerKey, ResourcePowerLimit>(&mut node.id, key);
    assert!(grant.route == route && amount <= grant.limit - grant.checked_out, EResourcePowerLimit);
    grant.checked_out = grant.checked_out + amount;
    set_resource_power_in_use(node, checked_out + amount);
    ResourcePower { route, amount }
}

public fun return_resource_power<Peer: key>(node: &mut NetworkNode, power: ResourcePower<Peer>) {
    let ResourcePower { route, amount } = power;
    assert!(node.id() == route.node.id, EResourceConnection);
    let key = ResourcePowerKey { peer: route.peer.id };
    let grant = df::borrow_mut<ResourcePowerKey, ResourcePowerLimit>(&mut node.id, key);
    grant.checked_out = grant.checked_out - amount;
    let checked_out = resource_power_in_use(node);
    set_resource_power_in_use(node, checked_out - amount);
}

/// Workloads validate the supplying node, recipient, and minimum required draw.
public fun assert_resource_power<Peer: key>(power: &ResourcePower<Peer>, node: ID, peer: ID, minimum: u64) {
    assert!(power.route.node.id == node && power.route.peer.id == peer, EResourceConnection);
    assert!(minimum > 0 && power.amount >= minimum, EResourcePowerLimit);
}

// === View Functions ===
public fun id(nwn: &NetworkNode): ID {
    object::id(nwn)
}

public fun resource_connection_endpoints<Peer: key>(connection: &ResourceConnection<Peer>): (ID, ID) {
    (connection.route.node.id, connection.route.peer.id)
}

public fun is_resource_power_supported(): bool {
    type_name::defining_id<NetworkNode>() == type_name::defining_id<ResourcePowerInUseKey>()
}

public fun resource_power_limit<Peer: key>(node: &NetworkNode, connection: &ResourceConnection<Peer>): u64 {
    let route = &connection.route;
    assert_resource_provider(node, route);
    let key = ResourcePowerKey { peer: route.peer.id };
    if (!df::exists(&node.id, key)) return 0;
    let grant = df::borrow<ResourcePowerKey, ResourcePowerLimit>(&node.id, key);
    if (&grant.route == route) grant.limit else 0
}

/// Returns the list of connected assembly IDs
public fun connected_assemblies(nwn: &NetworkNode): vector<ID> {
    nwn.connected_assembly_ids
}

/// Checks if an assembly is connected to this network node
public fun is_assembly_connected(nwn: &NetworkNode, assembly_id: ID): bool {
    let mut i = 0;
    let len = nwn.connected_assembly_ids.length();
    while (i < len) {
        if (*vector::borrow(&nwn.connected_assembly_ids, i) == assembly_id) {
            return true
        };
        i = i + 1;
    };
    false
}

public fun additional_binding_assemblies(nwn: &NetworkNode): vector<ID> {
    if (df::exists(&nwn.id, AdditionalNetworkBindingKey {})) {
        *df::borrow<AdditionalNetworkBindingKey, vector<ID>>(&nwn.id, AdditionalNetworkBindingKey {})
    } else {
        vector[]
    }
}

public(package) fun supports_additional_network_binding(): bool {
    let origin = type_name::defining_id<NetworkNode>();
    origin == type_name::defining_id<AdditionalNetworkBindingKey>() &&
        origin == type_name::defining_id<AdditionalNetworkBindingSourceKey>()
}

public(package) fun has_additional_binding_source(nwn: &NetworkNode, assembly_id: ID): bool {
    let key = AdditionalNetworkBindingSourceKey {};
    df::exists(&nwn.id, key) && df::borrow<AdditionalNetworkBindingSourceKey, vector<ID>>(&nwn.id, key).contains(&assembly_id)
}

public(package) fun add_additional_binding(nwn: &mut NetworkNode, assembly_id: ID) {
    add_binding_reference(&mut nwn.id, AdditionalNetworkBindingKey {}, assembly_id);
}

public(package) fun remove_additional_binding(nwn: &mut NetworkNode, assembly_id: ID) {
    remove_binding_reference(&mut nwn.id, AdditionalNetworkBindingKey {}, assembly_id);
}

public(package) fun add_additional_binding_source(nwn: &mut NetworkNode, assembly_id: ID) {
    add_binding_reference(&mut nwn.id, AdditionalNetworkBindingSourceKey {}, assembly_id);
}

public(package) fun remove_additional_binding_source(nwn: &mut NetworkNode, assembly_id: ID) {
    remove_binding_reference(&mut nwn.id, AdditionalNetworkBindingSourceKey {}, assembly_id);
}

fun add_binding_reference<K: copy + drop + store>(uid: &mut UID, key: K, assembly_id: ID) {
    if (!df::exists(uid, key)) df::add(uid, key, vector<ID>[]);
    let assemblies = df::borrow_mut<K, vector<ID>>(uid, key);
    assert!(!assemblies.contains(&assembly_id), EAssemblyAlreadyConnected);
    assemblies.push_back(assembly_id);
}

fun remove_binding_reference<K: copy + drop + store>(uid: &mut UID, key: K, assembly_id: ID) {
    assert!(df::exists(uid, key), EAssemblyNotConnected);
    let assemblies = df::borrow_mut<K, vector<ID>>(uid, key);
    let (found, index) = assemblies.index_of(&assembly_id);
    assert!(found, EAssemblyNotConnected);
    assemblies.remove(index);
    if (assemblies.is_empty()) { df::remove<K, vector<ID>>(uid, key); };
}

fun assert_no_additional_binding_dependencies(nwn: &NetworkNode) {
    assert!(!df::exists(&nwn.id, AdditionalNetworkBindingKey {}) &&
        !df::exists(&nwn.id, AdditionalNetworkBindingSourceKey {}), EAdditionalNetworkBindings);
}

public fun is_network_node_online(nwn: &NetworkNode): bool {
    nwn.status.is_online()
}

public fun owner_cap_id(nwn: &NetworkNode): ID {
    nwn.owner_cap_id
}

/// Nodes created before the owner identity was recorded are ineligible for owner-approved binding changes.
public fun binding_owner(nwn: &NetworkNode): Option<ID> {
    if (df::exists_(&nwn.id, BindingOwnerKey {})) {
        option::some(*df::borrow<BindingOwnerKey, ID>(&nwn.id, BindingOwnerKey {}))
    } else {
        option::none()
    }
}

public(package) fun binding_location_revision(nwn: &NetworkNode): u64 {
    nwn.status.assert_anchored();
    location::relocation_revision(&nwn.id)
}

public(package) fun binding_location(nwn: &NetworkNode): &Location {
    &nwn.location
}

public(package) fun binding_tenant(nwn: &NetworkNode): String {
    in_game_id::tenant(&nwn.key)
}

public(package) fun binding_capacity(nwn: &NetworkNode): u64 {
    nwn.energy_source.max_energy_production()
}

public fun fuel_quantity(nwn: &NetworkNode): u64 {
    nwn.fuel.quantity()
}

public fun ids_length(offline_assemblies: &OfflineAssemblies): u64 {
    offline_assemblies.assembly_ids.length()
}

public fun orphaned_assemblies_length(orphaned_assemblies: &HandleOrphanedAssemblies): u64 {
    orphaned_assemblies.assembly_ids.length() - 1
}

public fun update_energy_sources_ids_length(update_energy_sources: &UpdateEnergySources): u64 {
    update_energy_sources.assembly_ids.length()
}

/// Returns a mutable reference to the energy source
/// Package function to allow assembly module to access energy source
public(package) fun borrow_energy_source(nwn: &mut NetworkNode): &mut EnergySource {
    assert_no_resource_power_in_use(nwn);
    &mut nwn.energy_source
}

public fun need_update(nwn: &NetworkNode, fuel_config: &FuelConfig, clock: &Clock): bool {
    nwn.fuel.need_update(fuel_config, clock)
}

public fun reveal_location(
    nwn: &NetworkNode,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    solarsystem: u64,
    x: String,
    y: String,
    z: String,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    nwn.status.assert_anchored();
    publish_location(nwn, registry, solarsystem, x, y, z);
}

fun publish_location(
    nwn: &NetworkNode,
    registry: &mut LocationRegistry,
    solarsystem: u64,
    x: String,
    y: String,
    z: String,
) {
    location::reveal_location(
        registry,
        object::id(nwn),
        nwn.key,
        nwn.type_id,
        nwn.owner_cap_id,
        location::hash(&nwn.location),
        solarsystem,
        x,
        y,
        z,
    );
}

/// Releases a finished assembly for movement while retaining its object and owned state.
public fun release_for_relocation(
    nwn: &mut NetworkNode,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    expected_revision: u64,
    revision: u64,
    expected_dependents: vector<ID>,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    assert_no_additional_binding_dependencies(nwn);
    assert!(nwn.connected_assembly_ids == expected_dependents, ERelocationDependenciesChanged);
    assert!(!nwn.fuel.is_burning() && nwn.energy_source.current_energy_production() == 0 &&
        nwn.energy_source.total_reserved_energy() == 0, EActiveEnergySource);
    nwn.status.release_for_relocation();
    location::release_for_relocation(
        &mut nwn.id, &mut nwn.location, registry, expected_revision, revision,
    );
}

/// Commits the authorized destination and restores the assembly offline.
public fun anchor_after_relocation(
    nwn: &mut NetworkNode,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    expected_revision: u64,
    revision: u64,
    location_hash: vector<u8>,
    solarsystem: u64,
    x: String,
    y: String,
    z: String,
    expected_dependents: vector<ID>,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    assert!(nwn.connected_assembly_ids == expected_dependents, ERelocationDependenciesChanged);
    assert!(!nwn.fuel.is_burning() && nwn.energy_source.current_energy_production() == 0 &&
        nwn.energy_source.total_reserved_energy() == 0, EActiveEnergySource);
    nwn.status.anchor_after_relocation();
    location::anchor_after_relocation(
        &mut nwn.id, &mut nwn.location, expected_revision, revision, location_hash,
    );
    publish_location(nwn, registry, solarsystem, x, y, z);
}

// === Admin Functions ===
public fun anchor(
    registry: &mut ObjectRegistry,
    character: &Character,
    admin_acl: &AdminACL,
    item_id: u64,
    type_id: u64,
    location_hash: vector<u8>,
    fuel_max_capacity: u64,
    fuel_burn_rate_in_ms: u64,
    max_energy_production: u64,
    ctx: &mut TxContext,
): NetworkNode {
    assert!(type_id != 0, ENetworkNodeTypeIdEmpty);
    assert!(item_id != 0, ENetworkNodeItemIdEmpty);

    let tenant = character.tenant();
    let nwn_key = in_game_id::create_key(item_id, tenant);
    assert!(!registry.object_exists(nwn_key), ENetworkNodeAlreadyExists);

    let nwn_uid = derived_object::claim(registry.borrow_registry_id(), nwn_key);
    let nwn_id = object::uid_to_inner(&nwn_uid);

    let owner_cap = access::create_owner_cap_by_id<NetworkNode>(nwn_id, admin_acl, ctx);
    let owner_cap_id = object::id(&owner_cap);

    let mut nwn = NetworkNode {
        id: nwn_uid,
        key: nwn_key,
        owner_cap_id,
        type_id,
        status: status::anchor(nwn_id, nwn_key),
        location: location::attach(location_hash),
        fuel: fuel::create(fuel_max_capacity, fuel_burn_rate_in_ms),
        energy_source: energy::create(max_energy_production),
        metadata: std::option::some(
            metadata::create_metadata(
                nwn_id,
                nwn_key,
                b"".to_string(),
                b"".to_string(),
                b"".to_string(),
            ),
        ),
        connected_assembly_ids: vector[],
    };

    df::add(&mut nwn.id, BindingOwnerKey {}, character.id());
    access::transfer_owner_cap(owner_cap, object::id_address(character));

    event::emit(NetworkNodeCreatedEvent {
        network_node_id: nwn_id,
        assembly_key: nwn_key,
        owner_cap_id,
        type_id,
        fuel_max_capacity,
        fuel_burn_rate_in_ms,
        max_energy_production,
    });

    nwn
}

public fun share_network_node(nwn: NetworkNode, admin_acl: &AdminACL, ctx: &TxContext) {
    admin_acl.verify_sponsor(ctx);
    transfer::share_object(nwn);
}

/// Connects assemblies to the network node and returns a hot potato that must be consumed
/// by updating each assembly's energy source in the same transaction.
/// Update each supported assembly's source and then call destroy_update_energy_sources.
/// Assemblies with guarded power bindings use their owner-approved binding operations.
/// Note: UpdateEnergySources hot potato enforces that all connected assemblies
/// have their energy sources updated before the transaction completes.
public fun connect_assemblies(
    nwn: &mut NetworkNode,
    admin_acl: &AdminACL,
    assembly_ids: vector<ID>,
    ctx: &TxContext,
): UpdateEnergySources {
    admin_acl.verify_sponsor(ctx);
    nwn.status.assert_anchored();
    let mut connected_ids = vector[];
    let mut i = 0;
    let len = assembly_ids.length();
    while (i < len) {
        let assembly_id = *vector::borrow(&assembly_ids, i);
        connect_assembly(nwn, assembly_id);
        vector::push_back(&mut connected_ids, assembly_id);
        i = i + 1;
    };
    UpdateEnergySources {
        assembly_ids: connected_ids,
    }
}

/// Permanently retires an already released node after all custody and bindings are cleared.
public fun retire_released(
    nwn: NetworkNode,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    expected_revision: u64,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    assert_no_additional_binding_dependencies(&nwn);
    assert!(nwn.connected_assembly_ids.is_empty(), EAssembliesConnected);
    assert!(nwn.fuel.quantity() == 0, ERetirementFuelNotEmpty);
    assert!(!nwn.fuel.is_burning() && nwn.energy_source.current_energy_production() == 0 &&
        nwn.energy_source.total_reserved_energy() == 0, EActiveEnergySource);
    let NetworkNode { mut id, key, status, location, fuel, energy_source, metadata, connected_assembly_ids, .. } = nwn;
    let nwn_id = object::uid_to_inner(&id);
    location::retire_released(&mut id, &location, registry, expected_revision);
    status.retire_released(nwn_id, key);
    location.remove();
    fuel::delete(fuel, nwn_id, key);
    energy::delete(energy_source);
    connected_assembly_ids.destroy_empty();
    metadata.do!(|metadata| metadata.delete());
    if (df::exists_(&id, BindingOwnerKey {})) {
        df::remove<BindingOwnerKey, ID>(&mut id, BindingOwnerKey {});
    };
    id.delete();
}

/// Starts retirement and returns a receipt scoped to this Network Node.
/// Process each connected assembly with its offline orphan handler before destroying the node.
public fun unanchor(
    nwn: &mut NetworkNode,
    admin_acl: &AdminACL,
    ctx: &TxContext,
): HandleOrphanedAssemblies {
    admin_acl.verify_sponsor(ctx);
    assert_no_resource_power_in_use(nwn);
    assert_no_additional_binding_dependencies(nwn);
    nwn.status.assert_anchored();
    let nwn_id = object::id(nwn);
    if (nwn.energy_source.current_energy_production() > 0) {
        nwn.energy_source.stop_energy_production(nwn_id);
    };

    let mut assembly_ids = copy_connected_assembly_ids(nwn);
    assembly_ids.push_back(nwn_id);
    HandleOrphanedAssemblies { assembly_ids }
}

/// Destroys the Network Node after handling all dependents from its retirement receipt.
public fun destroy_network_node(
    nwn: NetworkNode,
    mut orphaned_assemblies: HandleOrphanedAssemblies,
    admin_acl: &AdminACL,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    assert_no_additional_binding_dependencies(&nwn);
    let nwn_id = object::id(&nwn);
    assert_orphaned_assemblies_node(&orphaned_assemblies, &nwn);
    orphaned_assemblies.assembly_ids.pop_back();
    orphaned_assemblies.destroy_orphaned_assemblies();
    assert!(nwn.connected_assembly_ids.is_empty(), EAssembliesConnected);

    let NetworkNode {
        mut id,
        key,
        status,
        location,
        fuel,
        energy_source,
        metadata,
        connected_assembly_ids,
        ..,
    } = nwn;

    // Delete fuel and energy
    fuel::delete(fuel, nwn_id, key);
    energy::delete(energy_source);
    connected_assembly_ids.destroy_empty();

    // Clean up location, status, and metadata
    location.remove();
    status.unanchor(nwn_id, key);
    metadata.do!(|metadata| metadata.delete());

    if (df::exists_(&id, BindingOwnerKey {})) {
        df::remove<BindingOwnerKey, ID>(&mut id, BindingOwnerKey {});
    };
    location::remove_relocation(&mut id);
    id.delete();
}

// TODO : This does not work as expected
/// Updates fuel and returns a hot potato if the network node goes offline due to fuel depletion
/// The client must bring all connected assemblies offline using the hot potato
public fun update_fuel(
    nwn: &mut NetworkNode,
    fuel_config: &FuelConfig,
    admin_acl: &AdminACL,
    clock: &Clock,
    ctx: &TxContext,
): OfflineAssemblies {
    admin_acl.verify_sponsor(ctx);
    nwn.status.assert_anchored();
    let nwn_id = object::id(nwn);

    if (nwn.status.is_online()) {
        // Update fuel first
        nwn.fuel.update(nwn_id, nwn.key, fuel_config, clock);

        if (!nwn.fuel.is_burning()) {
            assert_no_resource_power_in_use(nwn);
            // Fuel depleted - bring network node offline
            if (nwn.energy_source.current_energy_production() > 0) {
                nwn.energy_source.stop_energy_production(nwn_id);
            };

            nwn.status.offline(nwn_id, nwn.key);

            // Return hot potato with connected assembly IDs
            return OfflineAssemblies {
                assembly_ids: copy_connected_assembly_ids(nwn),
            }
        };
    };
    // Fuel still burning or already offline - return empty hot potato
    OfflineAssemblies {
        assembly_ids: vector[],
    }
}

/// Destroys the hot potato, ensuring all assemblies have been processed
/// Must be called at the end of the transaction after all assemblies are offline
/// The hot potato itself serves as authorization since it can only be obtained from capped functions
public fun destroy_offline_assemblies(offline_assemblies: OfflineAssemblies) {
    assert!(offline_assemblies.assembly_ids.length() == 0, EAssembliesConnected);
    let OfflineAssemblies {
        assembly_ids,
    } = offline_assemblies;
    assembly_ids.destroy_empty();
}

/// Destroys the UpdateEnergySources hot potato; call after updating energy source for each connected assembly
public fun destroy_update_energy_sources(update_energy_sources: UpdateEnergySources) {
    assert!(update_energy_sources.assembly_ids.length() == 0, EUpdateEnergySourcesNotProcessed);
    let UpdateEnergySources {
        assembly_ids,
    } = update_energy_sources;
    assembly_ids.destroy_empty();
}

/// Consumes the receipt after node destruction removes its issuing ID.
public fun destroy_orphaned_assemblies(orphaned_assemblies: HandleOrphanedAssemblies) {
    assert!(orphaned_assemblies.assembly_ids.length() == 0, EOrphanedAssembliesNotOfflined);
    let HandleOrphanedAssemblies {
        assembly_ids,
    } = orphaned_assemblies;
    assembly_ids.destroy_empty();
}

// === Package Functions ===
public(package) fun assembly_resource_connection<Peer: key>(
    node: &NetworkNode,
    assembly_id: ID,
    owner_cap_id: ID,
    assembly_tenant: String,
    location_revision: u64,
    binding_revision: u64,
    connected: bool,
): ResourceConnection<Peer> {
    node.status.assert_anchored();
    assert!(connected && node.binding_tenant() == assembly_tenant, EResourceConnection);
    ResourceConnection { route: ResourceRoute {
        node: resource_endpoint(node),
        peer: ResourceEndpoint { id: assembly_id, owner_cap_id, location_revision },
        node_approval: @0x0,
        peer_approval: @0x0,
        binding_revision,
    } }
}

public(package) fun resource_connection_caps<Peer: key>(connection: &ResourceConnection<Peer>): (ID, ID) {
    (connection.route.node.owner_cap_id, connection.route.peer.owner_cap_id)
}

/// Consumes one dependent from the issuing node's receipt and membership list.
public(package) fun remove_orphaned_assembly_id(
    orphaned_assemblies: &mut HandleOrphanedAssemblies,
    nwn: &mut NetworkNode,
    assembly_id: ID,
): bool {
    assert_orphaned_assemblies_node(orphaned_assemblies, nwn);
    assert!(assembly_id != object::id(nwn), EOrphanedNodeMismatch);
    let found = remove_id_from_assembly_ids(&mut orphaned_assemblies.assembly_ids, assembly_id);
    if (found) disconnect_assembly(nwn, assembly_id);
    found
}

/// Removes an assembly ID from the OfflineAssemblies list
public(package) fun remove_assembly_id(
    offline_assemblies: &mut OfflineAssemblies,
    assembly_id: ID,
): bool {
    remove_id_from_assembly_ids(&mut offline_assemblies.assembly_ids, assembly_id)
}

/// Removes an assembly ID from the UpdateEnergySources list
public(package) fun remove_energy_sources_assembly_id(
    update_energy_sources: &mut UpdateEnergySources,
    assembly_id: ID,
): bool {
    remove_id_from_assembly_ids(&mut update_energy_sources.assembly_ids, assembly_id)
}

public(package) fun connect_assembly(nwn: &mut NetworkNode, assembly_id: ID) {
    nwn.status.assert_anchored();
    assert!(!is_assembly_connected(nwn, assembly_id), EAssemblyAlreadyConnected);
    vector::push_back(&mut nwn.connected_assembly_ids, assembly_id);
}

public(package) fun disconnect_assembly(nwn: &mut NetworkNode, assembly_id: ID) {
    nwn.status.assert_anchored();
    assert!(!has_additional_binding_source(nwn, assembly_id), EAdditionalNetworkBindings);
    let found = remove_id_from_assembly_ids(&mut nwn.connected_assembly_ids, assembly_id);
    assert!(found, EAssemblyNotConnected);
}

/// A confirmed released child has relinquished its draw already. Its terminal
/// transaction can remove the binding even if the parent is also released.
public(package) fun disconnect_retiring_assembly(nwn: &mut NetworkNode, assembly_id: ID) {
    assert!(!has_additional_binding_source(nwn, assembly_id), EAdditionalNetworkBindings);
    if (!nwn.status.is_anchored()) {
        assert!(!nwn.fuel.is_burning() && nwn.energy_source.current_energy_production() == 0 &&
            nwn.energy_source.total_reserved_energy() == 0, EActiveEnergySource);
    };
    assert!(remove_id_from_assembly_ids(&mut nwn.connected_assembly_ids, assembly_id), EAssemblyNotConnected);
}

public fun remove_orphaned_assembly_id_for_assembly<W>(
    authority: &AssemblyAuthority<W>, orphaned_assemblies: &mut HandleOrphanedAssemblies,
    nwn: &mut NetworkNode, assembly_id: ID,
): bool {
    access::assert_assembly_id(authority, assembly_id);
    remove_orphaned_assembly_id(orphaned_assemblies, nwn, assembly_id)
}

public fun remove_assembly_id_for_assembly<W>(
    authority: &AssemblyAuthority<W>, offline_assemblies: &mut OfflineAssemblies, assembly_id: ID,
): bool {
    access::assert_assembly_id(authority, assembly_id);
    remove_assembly_id(offline_assemblies, assembly_id)
}

public fun remove_energy_sources_assembly_id_for_assembly<W>(
    authority: &AssemblyAuthority<W>, update_energy_sources: &mut UpdateEnergySources, assembly_id: ID,
): bool {
    access::assert_assembly_id(authority, assembly_id);
    remove_energy_sources_assembly_id(update_energy_sources, assembly_id)
}

public fun connect_assembly_for_assembly<W>(authority: &AssemblyAuthority<W>, nwn: &mut NetworkNode, assembly_id: ID) {
    access::assert_assembly_id(authority, assembly_id);
    connect_assembly(nwn, assembly_id);
}

public fun disconnect_assembly_for_assembly<W>(authority: &AssemblyAuthority<W>, nwn: &mut NetworkNode, assembly_id: ID) {
    access::assert_assembly_id(authority, assembly_id);
    disconnect_assembly(nwn, assembly_id);
}

public fun disconnect_retiring_assembly_for_assembly<W>(
    authority: &AssemblyAuthority<W>, nwn: &mut NetworkNode, assembly_id: ID,
) {
    access::assert_assembly_id(authority, assembly_id);
    disconnect_retiring_assembly(nwn, assembly_id);
}

public fun reserve_energy_for_assembly<W>(
    authority: &AssemblyAuthority<W>, nwn: &mut NetworkNode, config: &energy::EnergyConfig, type_id: u64,
) {
    assert!(is_assembly_connected(nwn, access::authorized_assembly_id(authority)), EAssemblyNotConnected);
    let node_id = object::id(nwn);
    borrow_energy_source(nwn).reserve_energy(node_id, config, type_id);
}

/// The assembly's previous node can still owe a release after orphan removal.
public fun release_energy_for_assembly<W>(
    _authority: &AssemblyAuthority<W>, nwn: &mut NetworkNode, config: &energy::EnergyConfig,
    type_id: u64, expected_node_id: ID,
) {
    let node_id = object::id(nwn);
    assert!(node_id == expected_node_id, EAssemblyNotConnected);
    borrow_energy_source(nwn).release_energy(node_id, config, type_id);
}

// === Private Functions ===
fun resource_endpoint(node: &NetworkNode): ResourceEndpoint {
    ResourceEndpoint {
        id: node.id(),
        owner_cap_id: node.owner_cap_id(),
        location_revision: location::relocation_revision(&node.id),
    }
}

fun assert_resource_cap<T: key>(endpoint: &ResourceEndpoint, cap: &OwnerCap<T>) {
    assert!(object::id(cap) == endpoint.owner_cap_id && access::is_authorized(cap, endpoint.id),
        ENetworkNodeNotAuthorized);
}

fun assert_resource_peers(node: &NetworkNode, peer: &NetworkNode) {
    node.status.assert_anchored();
    peer.status.assert_anchored();
    assert!(node.id() != peer.id() && node.binding_tenant() == peer.binding_tenant(), EResourceConnection);
}

fun resource_peer_approval(
    node: &NetworkNode, endpoint: &ResourceEndpoint, peer: &ResourceEndpoint,
): address {
    let key = ResourcePeerKey { peer: peer.id };
    assert!(df::exists(&node.id, key), EResourceConnection);
    let consent = df::borrow<ResourcePeerKey, ResourcePeerConsent>(&node.id, key);
    assert!(consent.location_revision == endpoint.location_revision &&
        consent.peer_location_revision == peer.location_revision, EResourceConnection);
    consent.approval
}

fun assert_resource_provider(node: &NetworkNode, route: &ResourceRoute) {
    node.status.assert_anchored();
    assert!(resource_endpoint(node) == route.node, EResourceConnection);
    if (route.node_approval != @0x0) {
        assert!(resource_peer_approval(node, &route.node, &route.peer) == route.node_approval,
            EResourceConnection);
    };
}

fun assert_no_resource_power_in_use(node: &NetworkNode) {
    assert!(!df::exists(&node.id, ResourcePowerInUseKey {}), EResourcePowerInUse);
}

fun resource_power_in_use(node: &NetworkNode): u64 {
    let key = ResourcePowerInUseKey {};
    if (df::exists(&node.id, key)) *df::borrow<ResourcePowerInUseKey, u64>(&node.id, key) else 0
}

fun set_resource_power_in_use(node: &mut NetworkNode, amount: u64) {
    let key = ResourcePowerInUseKey {};
    if (amount == 0) {
        df::remove<ResourcePowerInUseKey, u64>(&mut node.id, key);
    } else if (df::exists(&node.id, key)) {
        *df::borrow_mut<ResourcePowerInUseKey, u64>(&mut node.id, key) = amount;
    } else {
        df::add(&mut node.id, key, amount);
    };
}

fun assert_orphaned_assemblies_node(orphaned_assemblies: &HandleOrphanedAssemblies, nwn: &NetworkNode) {
    let ids = &orphaned_assemblies.assembly_ids;
    assert!(
        !ids.is_empty() && *ids.borrow(ids.length() - 1) == object::id(nwn),
        EOrphanedNodeMismatch,
    );
}

/// Removes an assembly ID from a vector of assembly IDs; returns true if found and removed
fun remove_id_from_assembly_ids(assembly_ids: &mut vector<ID>, assembly_id: ID): bool {
    let mut i = 0;
    let len = assembly_ids.length();
    while (i < len) {
        if (*vector::borrow(assembly_ids, i) == assembly_id) {
            vector::remove(assembly_ids, i);
            return true
        };
        i = i + 1;
    };
    false
}

/// Creates a copy of the connected assembly IDs vector
fun copy_connected_assembly_ids(nwn: &NetworkNode): vector<ID> {
    let mut assembly_ids = vector[];
    let mut i = 0;
    let len = nwn.connected_assembly_ids.length();
    while (i < len) {
        vector::push_back(&mut assembly_ids, *vector::borrow(&nwn.connected_assembly_ids, i));
        i = i + 1;
    };
    assembly_ids
}

// === Test Functions ===
#[test_only]
public fun fuel(network_node: &NetworkNode): &Fuel {
    &network_node.fuel
}

#[test_only]
public fun energy(network_node: &NetworkNode): &EnergySource {
    &network_node.energy_source
}

#[test_only]
public fun status(network_node: &NetworkNode): &AssemblyStatus {
    &network_node.status
}

#[test_only]
public fun deposit_fuel_test(
    nwn: &mut NetworkNode,
    owner_cap: &OwnerCap<NetworkNode>,
    type_id: u64,
    volume: u64,
    quantity: u64,
    clock: &Clock,
) {
    let nwn_id = object::id(nwn);
    assert!(access::is_authorized(owner_cap, nwn_id), ENetworkNodeNotAuthorized);
    nwn.fuel.deposit(nwn_id, nwn.key, type_id, volume, quantity, clock);
}

#[test_only]
public fun withdraw_fuel_test(
    nwn: &mut NetworkNode,
    owner_cap: &OwnerCap<NetworkNode>,
    type_id: u64,
    quantity: u64,
) {
    let nwn_id = object::id(nwn);
    assert!(access::is_authorized(owner_cap, nwn_id), ENetworkNodeNotAuthorized);
    nwn.fuel.withdraw(nwn_id, nwn.key, type_id, quantity);
}
