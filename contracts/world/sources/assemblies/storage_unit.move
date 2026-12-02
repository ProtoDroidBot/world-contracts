/// This module handles the functionality of the in-game Storage Unit Assembly
///
/// The Storage Unit is a programmable, on-chain storage structure.
/// It can allow players to store, withdraw, and manage items under rules they design themselves.
/// The behaviour of a Storage Unit can be customized by registering a custom contract
/// using the typed witness pattern. https://github.com/evefrontier/world-contracts/blob/main/docs/architechture.md#layer-3-player-extensions-moddability
///
/// Storage Units support three access modes to enable player-to-player interactions:
///
/// 1. **Extension-based access** (Main inventory):
///    - Functions: `deposit_item<Auth>`, `withdraw_item<Auth>`
///    - Allows 3rd party contracts to handle inventory operations on behalf of the owner
///
/// 2. **Extension-to-owned deposit**:
///    - Function: `deposit_to_owned<Auth>`
///    - Allows extensions to push items into a player's owned inventory
///    - Target is validated as an existing Character (owner_cap_id derived on-chain)
///    - Target player does NOT need to be the transaction sender
///    - Source inventory depends on extension logic (main or owned)
///    - Enables async trading, guild hangars, automated rewards
///
/// 3. **Owner-direct access** (Owned inventory)
///    - Functions: `deposit_by_owner`, `withdraw_by_owner`
///    - Allows the owner to deposit/withdraw from their owned inventory
///    - Requires OwnerCap + sender == character address
///
/// Future pattern: Storage Units (extension-controlled), Ships (owner-controlled)
module world::storage_unit;

use std::{bcs, string::String, type_name::{Self, TypeName}};
use sui::{address, clock::Clock, derived_object, dynamic_field as df, event, hash,
    table::{Self, Table}, transfer::Receiving};
use world::{
    access::{Self, OwnerCap, ReturnOwnerCapReceipt, ServerAddressRegistry, AdminACL, AssemblyAuthority},
    character::Character,
    energy::EnergyConfig,
    extension_freeze,
    in_game_id::{Self, TenantItemId},
    inventory::{Self, Inventory, Item},
    location::{Self, Location, LocationRegistry},
    metadata::{Self, Metadata},
    network_node::{Self, NetworkNode, OfflineAssemblies, HandleOrphanedAssemblies, UpdateEnergySources, ResourceConnection},
    object_registry::ObjectRegistry,
    status::{Self, AssemblyStatus, Status}
};

// === Errors ===
#[error(code = 0)]
const EStorageUnitTypeIdEmpty: vector<u8> = b"StorageUnit TypeId is empty";
#[error(code = 1)]
const EStorageUnitItemIdEmpty: vector<u8> = b"StorageUnit ItemId is empty";
#[error(code = 2)]
const EStorageUnitAlreadyExists: vector<u8> = b"StorageUnit with the same Item Id already exists";
#[error(code = 3)]
const EAssemblyNotAuthorized: vector<u8> = b"StorageUnit access not authorized";
#[error(code = 4)]
const EExtensionNotAuthorized: vector<u8> =
    b"Access only authorized for the custom contract of the registered type";
#[error(code = 5)]
const EInventoryNotAuthorized: vector<u8> = b"Inventory Access not authorized";
#[error(code = 6)]
const ENotOnline: vector<u8> = b"Storage Unit is not online";
#[error(code = 7)]
const ETenantMismatch: vector<u8> = b"Item cannot be transferred across tenants";
#[error(code = 8)]
const ENetworkNodeMismatch: vector<u8> =
    b"Provided network node does not match the storage unit's configured energy source";
#[error(code = 9)]
const EStorageUnitInvalidState: vector<u8> = b"Assembly should be offline";
#[error(code = 10)]
const ESenderCannotAccessCharacter: vector<u8> = b"Address cannot access Character";
#[error(code = 11)]
const EItemParentMismatch: vector<u8> = b"Item was not withdrawn from this storage unit";
#[error(code = 12)]
const EMetadataNotSet: vector<u8> = b"Metadata not set on assembly";
#[error(code = 13)]
const EExtensionConfigFrozen: vector<u8> = b"Extension configuration is frozen";
#[error(code = 14)]
const EExtensionNotConfigured: vector<u8> = b"Extension must be configured before freezing";
#[error(code = 15)]
const EOpenStorageNotInitialized: vector<u8> =
    b"Open storage has not been initialized (deposit first)";
#[error(code = 16)]
const ENoExtensionToRevoke: vector<u8> = b"No extension authorization to revoke";
#[error(code = 17)]
const ERelocationExtensionActive: vector<u8> = b"Storage extension must support relocation before release";
#[error(code = 18)]
const EInvalidNetworkBinding: vector<u8> = b"Assembly Network Node binding or location changed";
#[error(code = 19)]
const ENetworkBindingOwnerMismatch: vector<u8> = b"Network binding requires the current owner and exact OwnerCap";
#[error(code = 20)]
const ENetworkBindingGrantExpired: vector<u8> = b"Network binding grant is expired or its lifetime is invalid";
#[error(code = 21)]
const ENetworkBindingGrantMismatch: vector<u8> = b"Network binding grants do not authorize the same change";
#[error(code = 22)]
const ENetworkBindingCapacityExceeded: vector<u8> = b"Network Node capacity is below the assembly's energy requirement";
#[error(code = 23)]
const ENetworkBindingOperationUsed: vector<u8> = b"Network binding operation ID was already used";
#[error(code = 24)]
const ENetworkBindingWorldUnsupported: vector<u8> = b"Network binding requires a World published with the binding guards";

const NETWORK_BINDING_RANGE_METERS: u64 = 80_000;
const MAX_NETWORK_BINDING_GRANT_MS: u64 = 600_000;
const STOCK_NETWORK_BINDING: u8 = 0;
const ATTACH_ADDITIONAL_NETWORK_BINDING: u8 = 1;
const DETACH_ADDITIONAL_NETWORK_BINDING: u8 = 2;
#[error(code = 70)]
const EStorageUnitBindingApprovalRequired: vector<u8> =
    b"Storage Unit binding change requires Network Node owner approval";
#[error(code = 71)]
const ERetirementInventoryNotEmpty: vector<u8> = b"Released storage still contains inventory";
#[error(code = 72)]
const EAdditionalNetworkBindings: vector<u8> = b"Remove additional Network Node bindings before moving, retiring, or replacing the power link";

// Future thought: Can we make the behaviour attached dynamically using dof
// === Structs ===
public struct StorageUnit has key {
    id: UID,
    key: TenantItemId,
    owner_cap_id: ID,
    type_id: u64,
    status: AssemblyStatus,
    location: Location,
    inventory_keys: vector<ID>,
    energy_source_id: Option<ID>,
    metadata: Option<Metadata>,
    extension: Option<TypeName>,
}

public struct NetworkBindingEndpoint has copy, drop, store {
    node_id: ID,
    location_revision: u64,
}

/// Exact terms for both grants in a direct relink. The source or destination may be empty.
public struct NetworkBindingChange has copy, drop, store {
    operation_id: vector<u8>,
    // Historical field names retained in the shared binding wire format.
    storage_unit_id: ID,
    storage_unit_type: u64,
    requester: ID,
    requester_wallet: address,
    requester_revision: u64,
    source: Option<NetworkBindingEndpoint>,
    destination: Option<NetworkBindingEndpoint>,
    binding_revision: u64,
    location_revision: u64,
    tenant: String,
    solar_system_id: u64,
}

public struct NetworkBindingGrant has key {
    id: UID,
    change: NetworkBindingChange,
    node_id: ID,
    owner: ID,
    owner_revision: u64,
    owner_cap_id: ID,
    cap_revision: u64,
    expires_at_ms: u64,
}

/// Must be spent on its exact binding mutation in the same transaction.
public struct NetworkBindingAuthorization {
    change: NetworkBindingChange,
    node_id: ID,
    owner: ID,
    owner_revision: u64,
}

public struct NetworkBindingGrantCreatedEvent has copy, drop {
    grant_id: ID,
    change: NetworkBindingChange,
    node_id: ID,
    owner: ID,
    expires_at_ms: u64,
}

public struct NetworkBindingChangedEvent has copy, drop {
    operation_id: vector<u8>,
    storage_unit_id: ID,
    requester: ID,
    source_node_id: Option<ID>,
    destination_node_id: Option<ID>,
    revision: u64,
}

public struct AdditionalNetworkBindingChangedEvent has copy, drop {
    operation_id: vector<u8>,
    storage_unit_id: ID,
    requester: ID,
    source_node_id: ID,
    additional_node_id: ID,
    attached: bool,
    revision: u64,
}

public struct NetworkBindingGrantRevokedEvent has copy, drop {
    grant_id: ID,
    owner: ID,
}

public struct NetworkBindingKey has copy, drop, store {}
public struct AdditionalNetworkBindingKey has copy, drop, store {}

/// Identifies the first publication that guards the other assembly families' lifecycle paths.
public struct AdditionalNetworkBindingFamilyGuard has drop {}

public struct NetworkBindingState has store {
    revision: u64,
    operations: Table<vector<u8>, u64>,
}

/// Snapshot of the fields common to an offline assembly with guarded bindings.
public struct NetworkBindingTarget has drop {
    id: ID,
    type_id: u64,
    owner_cap_id: ID,
    tenant: String,
    source: Option<ID>,
    binding_revision: u64,
    location_revision: u64,
    external_binding_key: Option<TypeName>,
}

// === Events ===
public struct StorageUnitCreatedEvent has copy, drop {
    storage_unit_id: ID,
    assembly_key: TenantItemId,
    owner_cap_id: ID,
    type_id: u64,
    max_capacity: u64,
    location_hash: vector<u8>,
    status: Status,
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
public fun authorize_extension<Auth: drop>(
    storage_unit: &mut StorageUnit,
    owner_cap: &OwnerCap<StorageUnit>,
) {
    storage_unit.status.assert_anchored();
    let storage_unit_id = object::id(storage_unit);
    assert!(access::is_authorized(owner_cap, storage_unit_id), EAssemblyNotAuthorized);
    assert!(!extension_freeze::is_extension_frozen(&storage_unit.id), EExtensionConfigFrozen);
    let previous_extension = storage_unit.extension;
    storage_unit.extension.swap_or_fill(type_name::with_defining_ids<Auth>());
    event::emit(ExtensionAuthorizedEvent {
        assembly_id: storage_unit_id,
        assembly_key: storage_unit.key,
        extension_type: type_name::with_defining_ids<Auth>(),
        previous_extension,
        owner_cap_id: object::id(owner_cap),
    });
}

/// Freezes the storage unit's extension configuration so the owner can no longer change it (builds user trust).
/// Requires an extension to be configured. One-time; cannot be undone.
public fun freeze_extension_config(
    storage_unit: &mut StorageUnit,
    owner_cap: &OwnerCap<StorageUnit>,
) {
    storage_unit.status.assert_anchored();
    let storage_unit_id = object::id(storage_unit);
    assert!(access::is_authorized(owner_cap, storage_unit_id), EAssemblyNotAuthorized);
    assert!(option::is_some(&storage_unit.extension), EExtensionNotConfigured);
    assert!(!extension_freeze::is_extension_frozen(&storage_unit.id), EExtensionConfigFrozen);
    extension_freeze::freeze_extension_config(&mut storage_unit.id, storage_unit_id);
}

/// Clears extension authorization and restores default storage unit behaviour.
/// Only the `OwnerCap` holder may call; **not allowed after** `freeze_extension_config`.
public fun revoke_extension_authorization(
    storage_unit: &mut StorageUnit,
    owner_cap: &OwnerCap<StorageUnit>,
) {
    storage_unit.status.assert_anchored();
    let storage_unit_id = object::id(storage_unit);
    assert!(access::is_authorized(owner_cap, storage_unit_id), EAssemblyNotAuthorized);
    assert!(!extension_freeze::is_extension_frozen(&storage_unit.id), EExtensionConfigFrozen);
    assert!(option::is_some(&storage_unit.extension), ENoExtensionToRevoke);
    let ext = storage_unit.extension;
    storage_unit.extension = option::none();
    let revoked_extension = option::destroy_some(ext);
    event::emit(ExtensionRevokedEvent {
        assembly_id: storage_unit_id,
        assembly_key: storage_unit.key,
        revoked_extension,
        owner_cap_id: object::id(owner_cap),
    });
}

public fun online(
    storage_unit: &mut StorageUnit,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
    owner_cap: &OwnerCap<StorageUnit>,
) {
    let storage_unit_id = object::id(storage_unit);
    assert!(access::is_authorized(owner_cap, storage_unit_id), EAssemblyNotAuthorized);
    assert!(option::is_some(&storage_unit.energy_source_id), ENetworkNodeMismatch);
    assert!(
        *option::borrow(&storage_unit.energy_source_id) == object::id(network_node),
        ENetworkNodeMismatch,
    );
    reserve_energy(storage_unit, network_node, energy_config);

    storage_unit.status.online(storage_unit_id, storage_unit.key);
}

public fun offline(
    storage_unit: &mut StorageUnit,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
    owner_cap: &OwnerCap<StorageUnit>,
) {
    let storage_unit_id = object::id(storage_unit);
    assert!(access::is_authorized(owner_cap, storage_unit_id), EAssemblyNotAuthorized);

    // Verify network node matches the storage unit's energy source
    assert!(option::is_some(&storage_unit.energy_source_id), ENetworkNodeMismatch);
    assert!(
        *option::borrow(&storage_unit.energy_source_id) == object::id(network_node),
        ENetworkNodeMismatch,
    );
    release_energy(storage_unit, network_node, energy_config);

    storage_unit.status.offline(storage_unit_id, storage_unit.key);
}

// TODO: add additional check for proximity proof
/// Bridges items from chain to game inventory
public fun chain_item_to_game_inventory<T: key>(
    storage_unit: &mut StorageUnit,
    server_registry: &ServerAddressRegistry,
    character: &Character,
    owner_cap: &OwnerCap<T>,
    type_id: u64,
    quantity: u32,
    location_proof: vector<u8>,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    assert!(character.character_address() == ctx.sender(), ESenderCannotAccessCharacter);
    let storage_unit_id = object::id(storage_unit);
    check_inventory_authorization(owner_cap, storage_unit, character.id());
    assert!(storage_unit.status.is_online(), ENotOnline);

    let owner_cap_id = object::id(owner_cap);
    let inventory = df::borrow_mut<ID, Inventory>(
        &mut storage_unit.id,
        owner_cap_id,
    );
    inventory.burn_items_with_proof(
        storage_unit_id,
        storage_unit.key,
        character,
        server_registry,
        &storage_unit.location,
        location_proof,
        type_id,
        quantity,
        clock,
        ctx,
    );
}

public fun deposit_item<Auth: drop>(
    storage_unit: &mut StorageUnit,
    character: &Character,
    item: Item,
    _: Auth,
    _: &mut TxContext,
) {
    let storage_unit_id = object::id(storage_unit);
    assert!(
        storage_unit.extension.contains(&type_name::with_defining_ids<Auth>()),
        EExtensionNotAuthorized,
    );
    assert!(storage_unit.status.is_online(), ENotOnline);
    assert!(inventory::tenant(&item) == storage_unit.key.tenant(), ETenantMismatch);
    assert!(inventory::parent_id(&item) == storage_unit_id, EItemParentMismatch);
    let inventory = df::borrow_mut<ID, Inventory>(
        &mut storage_unit.id,
        storage_unit.owner_cap_id,
    );
    inventory.deposit_item(
        storage_unit_id,
        storage_unit.key,
        storage_unit.owner_cap_id,
        character,
        item,
    );
}

public fun withdraw_item<Auth: drop>(
    storage_unit: &mut StorageUnit,
    character: &Character,
    _: Auth,
    type_id: u64,
    quantity: u32,
    ctx: &mut TxContext,
): Item {
    let storage_unit_id = object::id(storage_unit);
    assert!(
        storage_unit.extension.contains(&type_name::with_defining_ids<Auth>()),
        EExtensionNotAuthorized,
    );
    assert!(storage_unit.status.is_online(), ENotOnline);

    let inventory = df::borrow_mut<ID, Inventory>(
        &mut storage_unit.id,
        storage_unit.owner_cap_id,
    );

    inventory.withdraw_item(
        storage_unit_id,
        storage_unit.key,
        storage_unit.owner_cap_id,
        character,
        type_id,
        quantity,
        storage_unit.location.hash(),
        ctx,
    )
}

/// Extension-only deposit into open storage (contract-controlled).
/// Owners and players can withdraw only via `withdraw_from_open_inventory`, i.e. through extension logic, not directly.
/// Creates the open inventory on first use. Only the registered extension can call this.
public fun deposit_to_open_inventory<Auth: drop>(
    storage_unit: &mut StorageUnit,
    character: &Character,
    item: Item,
    _: Auth,
    _: &mut TxContext,
) {
    let storage_unit_id = object::id(storage_unit);
    assert!(
        storage_unit.extension.contains(&type_name::with_defining_ids<Auth>()),
        EExtensionNotAuthorized,
    );
    assert!(storage_unit.status.is_online(), ENotOnline);
    assert!(inventory::tenant(&item) == storage_unit.key.tenant(), ETenantMismatch);
    assert!(inventory::parent_id(&item) == storage_unit_id, EItemParentMismatch);

    ensure_open_inventory(storage_unit);

    let key = open_storage_key(storage_unit);
    let inventory = df::borrow_mut<ID, Inventory>(&mut storage_unit.id, key);
    inventory.deposit_item(
        storage_unit_id,
        storage_unit.key,
        key,
        character,
        item,
    );
}

/// Extension-only deposit of an item withdrawn from another Storage Unit.
///
/// The ordinary deposit helpers deliberately require `item.parent_id()` to be
/// this Storage Unit.  A cross-owner/cross-assembly transfer must instead keep
/// both assemblies in the same programmable transaction and name the source
/// object explicitly.  Only the configured extension can construct its
/// witness, so an arbitrary caller cannot relabel an Item's custody origin.
public fun deposit_external_to_open_inventory<Auth: drop>(
    storage_unit: &mut StorageUnit,
    source_storage_unit: &StorageUnit,
    character: &Character,
    item: Item,
    _: Auth,
    _: &mut TxContext,
) {
    let storage_unit_id = object::id(storage_unit);
    assert!(
        storage_unit.extension.contains(&type_name::with_defining_ids<Auth>()),
        EExtensionNotAuthorized,
    );
    assert!(storage_unit.status.is_online(), ENotOnline);
    assert!(source_storage_unit.status.is_online(), ENotOnline);
    assert!(inventory::tenant(&item) == storage_unit.key.tenant(), ETenantMismatch);
    assert!(source_storage_unit.key.tenant() == storage_unit.key.tenant(), ETenantMismatch);
    assert!(inventory::parent_id(&item) == object::id(source_storage_unit), EItemParentMismatch);

    ensure_open_inventory(storage_unit);
    let key = open_storage_key(storage_unit);
    let inventory = df::borrow_mut<ID, Inventory>(&mut storage_unit.id, key);
    inventory.deposit_item(
        storage_unit_id,
        storage_unit.key,
        key,
        character,
        item,
    );
}

/// Extension-only withdraw from open storage. Only the registered extension can call this.
/// Aborts with EOpenStorageNotInitialized if open storage has never been used (no prior deposit_to_open_inventory).
public fun withdraw_from_open_inventory<Auth: drop>(
    storage_unit: &mut StorageUnit,
    character: &Character,
    _: Auth,
    type_id: u64,
    quantity: u32,
    ctx: &mut TxContext,
): Item {
    let storage_unit_id = object::id(storage_unit);
    assert!(
        storage_unit.extension.contains(&type_name::with_defining_ids<Auth>()),
        EExtensionNotAuthorized,
    );
    assert!(storage_unit.status.is_online(), ENotOnline);
    let key = open_storage_key(storage_unit);
    assert!(df::exists_(&storage_unit.id, key), EOpenStorageNotInitialized);

    let inventory = df::borrow_mut<ID, Inventory>(&mut storage_unit.id, key);
    inventory.withdraw_item(
        storage_unit_id,
        storage_unit.key,
        key,
        character,
        type_id,
        quantity,
        storage_unit.location.hash(),
        ctx,
    )
}

/// Extension-authorized deposit into a player's owned inventory.
/// Unlike `deposit_by_owner`, the recipient (the `character` argument) does NOT need to be
/// the transaction sender. The recipient's owned inventory is derived from
/// `character.owner_cap_id()`, ensuring the character is a valid, existing Character.
/// Creates the owned inventory if it doesn't exist yet.
public fun deposit_to_owned<Auth: drop>(
    storage_unit: &mut StorageUnit,
    character: &Character,
    item: Item,
    _: Auth,
    _: &mut TxContext,
) {
    let storage_unit_id = object::id(storage_unit);
    assert!(
        storage_unit.extension.contains(&type_name::with_defining_ids<Auth>()),
        EExtensionNotAuthorized,
    );
    assert!(storage_unit.status.is_online(), ENotOnline);
    assert!(item.tenant() == storage_unit.key.tenant(), ETenantMismatch);
    assert!(character.tenant() == storage_unit.key.tenant(), ETenantMismatch);
    assert!(item.parent_id() == storage_unit_id, EItemParentMismatch);

    let owner_cap_id = character.owner_cap_id();

    if (!df::exists_(&storage_unit.id, owner_cap_id)) {
        let owner_inv = df::borrow<ID, Inventory>(
            &storage_unit.id,
            storage_unit.owner_cap_id,
        );
        let owned_inventory = inventory::create(owner_inv.max_capacity());
        storage_unit.inventory_keys.push_back(owner_cap_id);
        df::add(&mut storage_unit.id, owner_cap_id, owned_inventory);
    };

    let inventory = df::borrow_mut<ID, Inventory>(
        &mut storage_unit.id,
        owner_cap_id,
    );
    inventory.deposit_item(
        storage_unit_id,
        storage_unit.key,
        owner_cap_id,
        character,
        item,
    );
}

public fun deposit_by_owner<T: key>(
    storage_unit: &mut StorageUnit,
    item: Item,
    character: &Character,
    owner_cap: &OwnerCap<T>,
    ctx: &mut TxContext,
) {
    assert!(character.character_address() == ctx.sender(), ESenderCannotAccessCharacter);
    let storage_unit_id = object::id(storage_unit);
    let owner_cap_id = object::id(owner_cap);
    assert!(storage_unit.status.is_online(), ENotOnline);
    check_inventory_authorization(owner_cap, storage_unit, character.id());
    assert!(inventory::tenant(&item) == storage_unit.key.tenant(), ETenantMismatch);
    assert!(inventory::parent_id(&item) == storage_unit_id, EItemParentMismatch);

    let inventory = df::borrow_mut<ID, Inventory>(
        &mut storage_unit.id,
        owner_cap_id,
    );

    inventory.deposit_item(
        storage_unit_id,
        storage_unit.key,
        owner_cap_id,
        character,
        item,
    );
}

public fun withdraw_by_owner<T: key>(
    storage_unit: &mut StorageUnit,
    character: &Character,
    owner_cap: &OwnerCap<T>,
    type_id: u64,
    quantity: u32,
    ctx: &mut TxContext,
): Item {
    assert!(character.character_address() == ctx.sender(), ESenderCannotAccessCharacter);
    let storage_unit_id = object::id(storage_unit);
    let owner_cap_id = object::id(owner_cap);
    assert!(storage_unit.status.is_online(), ENotOnline);
    check_inventory_authorization(owner_cap, storage_unit, character.id());

    let inventory = df::borrow_mut<ID, Inventory>(
        &mut storage_unit.id,
        owner_cap_id,
    );

    inventory.withdraw_item(
        storage_unit_id,
        storage_unit.key,
        owner_cap_id,
        character,
        type_id,
        quantity,
        storage_unit.location.hash(),
        ctx,
    )
}

public fun update_metadata_name(
    storage_unit: &mut StorageUnit,
    owner_cap: &OwnerCap<StorageUnit>,
    name: String,
) {
    assert!(access::is_authorized(owner_cap, object::id(storage_unit)), EAssemblyNotAuthorized);
    storage_unit.status.assert_anchored();
    assert!(option::is_some(&storage_unit.metadata), EMetadataNotSet);
    let metadata = option::borrow_mut(&mut storage_unit.metadata);
    metadata.update_name(storage_unit.key, name);
}

public fun update_metadata_description(
    storage_unit: &mut StorageUnit,
    owner_cap: &OwnerCap<StorageUnit>,
    description: String,
) {
    assert!(access::is_authorized(owner_cap, object::id(storage_unit)), EAssemblyNotAuthorized);
    storage_unit.status.assert_anchored();
    assert!(option::is_some(&storage_unit.metadata), EMetadataNotSet);
    let metadata = option::borrow_mut(&mut storage_unit.metadata);
    metadata.update_description(storage_unit.key, description);
}

public fun update_metadata_url(
    storage_unit: &mut StorageUnit,
    owner_cap: &OwnerCap<StorageUnit>,
    url: String,
) {
    assert!(access::is_authorized(owner_cap, object::id(storage_unit)), EAssemblyNotAuthorized);
    storage_unit.status.assert_anchored();
    assert!(option::is_some(&storage_unit.metadata), EMetadataNotSet);
    let metadata = option::borrow_mut(&mut storage_unit.metadata);
    metadata.update_url(storage_unit.key, url);
}

/// Reveals plain-text location (solarsystem, x, y, z) for this storage unit. Admin ACL only. Optional; enables dapps (e.g. route maps).
/// Temporary: use until the offchain location reveal service is ready.
public fun reveal_location(
    storage_unit: &StorageUnit,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    solarsystem: u64,
    x: String,
    y: String,
    z: String,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    storage_unit.status.assert_anchored();
    publish_location(storage_unit, registry, solarsystem, x, y, z);
}

fun publish_location(
    storage_unit: &StorageUnit,
    registry: &mut LocationRegistry,
    solarsystem: u64,
    x: String,
    y: String,
    z: String,
) {
    location::reveal_location(
        registry,
        object::id(storage_unit),
        storage_unit.key,
        storage_unit.type_id,
        storage_unit.owner_cap_id,
        location::hash(&storage_unit.location),
        solarsystem,
        x,
        y,
        z,
    );
}

/// Releases a finished assembly for movement while retaining its object and owned state.
public fun release_for_relocation(
    storage_unit: &mut StorageUnit,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    expected_revision: u64,
    revision: u64,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    assert_no_additional_bindings(&storage_unit.id);
    assert!(option::is_none(&storage_unit.extension), ERelocationExtensionActive);
    storage_unit.status.release_for_relocation();
    location::release_for_relocation(
        &mut storage_unit.id, &mut storage_unit.location, registry, expected_revision, revision,
    );
}

/// Commits the authorized destination and restores the assembly offline.
public fun anchor_after_relocation(
    storage_unit: &mut StorageUnit,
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
    storage_unit.status.anchor_after_relocation();
    location::anchor_after_relocation(
        &mut storage_unit.id, &mut storage_unit.location, expected_revision, revision, location_hash,
    );
    publish_location(storage_unit, registry, solarsystem, x, y, z);
}

// === View Functions ===
public fun id(storage_unit: &StorageUnit): ID {
    object::id(storage_unit)
}

public fun status(storage_unit: &StorageUnit): &AssemblyStatus {
    &storage_unit.status
}

public fun location(storage_unit: &StorageUnit): &Location {
    &storage_unit.location
}

public fun inventory(storage_unit: &StorageUnit, owner_cap_id: ID): &Inventory {
    df::borrow(&storage_unit.id, owner_cap_id)
}

public fun owner_cap_id(storage_unit: &StorageUnit): ID {
    storage_unit.owner_cap_id
}

/// Returns the storage unit's energy source (network node) ID if set
public fun energy_source_id(storage_unit: &StorageUnit): &Option<ID> {
    &storage_unit.energy_source_id
}

/// Scope resource operations to this assembly and one of its confirmed nodes.
public fun resource_connection(storage_unit: &StorageUnit, node: &NetworkNode): ResourceConnection<StorageUnit> {
    resource_connection_for(
        &storage_unit.id, &storage_unit.status, storage_unit.key, storage_unit.owner_cap_id,
        storage_unit.energy_source_id, network_binding_revision(storage_unit), node,
    )
}

public fun network_binding_revision(storage_unit: &StorageUnit): u64 {
    binding_revision(&storage_unit.id, NetworkBindingKey {})
}

public fun is_network_binding_supported(): bool {
    // Earlier package versions can still call their legacy setters. A fresh type
    // origin ensures the grant and StorageUnit first shipped with the same guards.
    type_name::defining_id<StorageUnit>() == type_name::defining_id<NetworkBindingGrant>()
}

public fun is_additional_network_binding_supported(): bool {
    let origin = type_name::defining_id<StorageUnit>();
    is_network_binding_supported() && network_node::supports_additional_network_binding() &&
        origin == type_name::defining_id<AdditionalNetworkBindingKey>() &&
        origin == type_name::defining_id<NetworkNode>() && origin == type_name::defining_id<Character>() &&
        origin == type_name::defining_id<OwnerCap<NetworkNode>>()
}

public fun additional_network_node_ids(storage_unit: &StorageUnit): vector<ID> {
    additional_node_ids(&storage_unit.id)
}

public(package) fun additional_network_binding_family_supported<T: key>(): bool {
    is_additional_network_binding_supported() &&
        type_name::defining_id<T>() == type_name::defining_id<AdditionalNetworkBindingFamilyGuard>()
}

public fun additional_node_ids(uid: &UID): vector<ID> {
    let key = AdditionalNetworkBindingKey {};
    if (df::exists(uid, key)) {
        *df::borrow<AdditionalNetworkBindingKey, vector<ID>>(uid, key)
    } else {
        vector[]
    }
}

public fun network_binding_endpoint(node: &NetworkNode): NetworkBindingEndpoint {
    NetworkBindingEndpoint { node_id: node.id(), location_revision: node.binding_location_revision() }
}

public fun new_network_binding_change(
    storage_unit: &StorageUnit,
    requester: &Character,
    operation_id: vector<u8>,
    source: Option<NetworkBindingEndpoint>,
    destination: Option<NetworkBindingEndpoint>,
    solar_system_id: u64,
): NetworkBindingChange {
    new_binding_change(
        &binding_target(storage_unit), &storage_unit.id, NetworkBindingKey {},
        requester, operation_id, source, destination, solar_system_id,
    )
}

/// The additional operation authorizes a topology edge and leaves stock energy on the source.
public fun new_additional_network_binding_change(
    storage_unit: &StorageUnit,
    requester: &Character,
    operation_id: vector<u8>,
    source: Option<NetworkBindingEndpoint>,
    destination: Option<NetworkBindingEndpoint>,
    solar_system_id: u64,
    attach: bool,
): NetworkBindingChange {
    new_additional_binding_change(
        &binding_target(storage_unit), &storage_unit.id, NetworkBindingKey {},
        requester, operation_id, source, destination, solar_system_id, attach,
    )
}

/// Use these bytes as the data field of the server-signed proof for each node in the change.
public fun network_binding_proof_data(change: &NetworkBindingChange): vector<u8> {
    let mut data = b"evejs:storage-network-binding:v1";
    data.append(bcs::to_bytes(change));
    data
}

/// The node owner's transaction proves consent with the exact cap and returns it immediately.
/// Sharing the grant without returning it as a value makes it an input to a later transaction.
public fun grant_network_binding_change(
    storage_unit: &StorageUnit,
    node: &NetworkNode,
    owner: &mut Character,
    cap_ticket: Receiving<OwnerCap<NetworkNode>>,
    change: NetworkBindingChange,
    expires_at_ms: u64,
    clock: &Clock,
    ctx: &mut TxContext,
): ID {
    grant_binding_change(
        &binding_target(storage_unit), &storage_unit.id, NetworkBindingKey {},
        node, owner, cap_ticket, change, expires_at_ms, clock, ctx,
    )
}

public fun grant_binding_change<K: copy + drop + store>(
    target: &NetworkBindingTarget,
    uid: &UID,
    state_key: K,
    node: &NetworkNode,
    owner: &mut Character,
    cap_ticket: Receiving<OwnerCap<NetworkNode>>,
    change: NetworkBindingChange,
    expires_at_ms: u64,
    clock: &Clock,
    ctx: &mut TxContext,
): ID {
    assert_binding_change(target, uid, state_key, &change);
    assert_node_binding_change(node, &change);
    assert_network_binding_owner(node, owner, &change);
    let now = clock.timestamp_ms();
    assert!(expires_at_ms > now && expires_at_ms - now <= MAX_NETWORK_BINDING_GRANT_MS,
        ENetworkBindingGrantExpired);

    let (mut cap, receipt) = owner.borrow_owner_cap(cap_ticket, ctx);
    assert_exact_network_node_cap(node, &cap);
    let cap_revision = access::track_owner_cap_transfers(&mut cap);
    owner.return_owner_cap(cap, receipt);

    let grant = NetworkBindingGrant {
        id: object::new(ctx),
        change,
        node_id: node.id(),
        owner: owner.id(),
        owner_revision: owner.owner_revision(),
        owner_cap_id: node.owner_cap_id(),
        cap_revision,
        expires_at_ms,
    };
    let grant_id = object::id(&grant);
    event::emit(NetworkBindingGrantCreatedEvent {
        grant_id, change, node_id: grant.node_id, owner: grant.owner, expires_at_ms,
    });
    transfer::share_object(grant);
    grant_id
}

public fun revoke_network_binding_grant(grant: NetworkBindingGrant, owner: &Character, ctx: &TxContext) {
    assert!(grant.owner == owner.id() && owner.character_address() == ctx.sender(),
        ENetworkBindingOwnerMismatch);
    event::emit(NetworkBindingGrantRevokedEvent { grant_id: object::id(&grant), owner: grant.owner });
    let NetworkBindingGrant { id, .. } = grant;
    id.delete();
}

public fun expire_network_binding_grant(grant: NetworkBindingGrant, clock: &Clock) {
    assert!(clock.timestamp_ms() >= grant.expires_at_ms, ENetworkBindingGrantExpired);
    let NetworkBindingGrant { id, .. } = grant;
    id.delete();
}

/// Proves live custody and proximity for one owner-issued grant in the requesting owner's transaction.
public fun authorize_network_binding_change(
    grant: NetworkBindingGrant,
    storage_unit: &StorageUnit,
    node: &NetworkNode,
    owner: &mut Character,
    cap_ticket: Receiving<OwnerCap<NetworkNode>>,
    proof: vector<u8>,
    server_registry: &ServerAddressRegistry,
    clock: &Clock,
    ctx: &mut TxContext,
): NetworkBindingAuthorization {
    authorize_binding_change(
        grant, &binding_target(storage_unit), &storage_unit.id, NetworkBindingKey {},
        &storage_unit.location, node, owner, cap_ticket, proof, server_registry, clock, ctx,
    )
}

public fun authorize_binding_change<K: copy + drop + store>(
    grant: NetworkBindingGrant,
    target: &NetworkBindingTarget,
    uid: &UID,
    state_key: K,
    assembly_location: &Location,
    node: &NetworkNode,
    owner: &mut Character,
    cap_ticket: Receiving<OwnerCap<NetworkNode>>,
    proof: vector<u8>,
    server_registry: &ServerAddressRegistry,
    clock: &Clock,
    ctx: &mut TxContext,
): NetworkBindingAuthorization {
    validate_network_binding_grant(&grant, target, uid, state_key, node, owner, cap_ticket, clock, ctx);
    location::verify_distance_between_with_data(
        assembly_location, node.binding_location(), target.id, node.id(), server_registry,
        proof, NETWORK_BINDING_RANGE_METERS, option::some(network_binding_proof_data(&grant.change)), clock, ctx,
    );
    consume_network_binding_grant(grant)
}

public fun delink_network_node(
    storage_unit: &mut StorageUnit,
    requester: &Character,
    cap: &OwnerCap<StorageUnit>,
    receipt: &ReturnOwnerCapReceipt,
    source: &mut NetworkNode,
    source_owner: &Character,
    approval: NetworkBindingAuthorization,
    ctx: &mut TxContext,
) {
    let target = binding_target(storage_unit);
    apply_delink(
        &target, &mut storage_unit.id, &mut storage_unit.energy_source_id, NetworkBindingKey {},
        requester, cap, receipt, source, source_owner, approval, ctx,
    );
}

public fun link_network_node(
    storage_unit: &mut StorageUnit,
    requester: &Character,
    cap: &OwnerCap<StorageUnit>,
    receipt: &ReturnOwnerCapReceipt,
    destination: &mut NetworkNode,
    destination_owner: &Character,
    approval: NetworkBindingAuthorization,
    energy_config: &EnergyConfig,
    ctx: &mut TxContext,
) {
    let target = binding_target(storage_unit);
    apply_link(
        &target, &mut storage_unit.id, &mut storage_unit.energy_source_id, NetworkBindingKey {},
        requester, cap, receipt, destination, destination_owner, approval, energy_config, ctx,
    );
}

public fun relink_network_node(
    storage_unit: &mut StorageUnit,
    requester: &Character,
    cap: &OwnerCap<StorageUnit>,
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
    let target = binding_target(storage_unit);
    apply_relink(
        &target, &mut storage_unit.id, &mut storage_unit.energy_source_id, NetworkBindingKey {},
        requester, cap, receipt, source, destination, source_owner, destination_owner,
        source_approval, destination_approval, energy_config, ctx,
    );
}

public fun attach_additional_network_node(
    storage_unit: &mut StorageUnit,
    requester: &Character,
    cap: &OwnerCap<StorageUnit>,
    receipt: &ReturnOwnerCapReceipt,
    source: &mut NetworkNode,
    destination: &mut NetworkNode,
    source_owner: &Character,
    destination_owner: &Character,
    source_approval: NetworkBindingAuthorization,
    destination_approval: NetworkBindingAuthorization,
    ctx: &mut TxContext,
) {
    let target = binding_target(storage_unit);
    apply_additional_binding(
        &target, &mut storage_unit.id, NetworkBindingKey {}, requester, cap, receipt,
        source, destination, source_owner, destination_owner,
        source_approval, destination_approval, true, ctx,
    );
}

public fun detach_additional_network_node(
    storage_unit: &mut StorageUnit,
    requester: &Character,
    cap: &OwnerCap<StorageUnit>,
    receipt: &ReturnOwnerCapReceipt,
    source: &mut NetworkNode,
    destination: &mut NetworkNode,
    source_owner: &Character,
    destination_owner: &Character,
    source_approval: NetworkBindingAuthorization,
    destination_approval: NetworkBindingAuthorization,
    ctx: &mut TxContext,
) {
    let target = binding_target(storage_unit);
    apply_additional_binding(
        &target, &mut storage_unit.id, NetworkBindingKey {}, requester, cap, receipt,
        source, destination, source_owner, destination_owner,
        source_approval, destination_approval, false, ctx,
    );
}

/// Returns true if the storage unit's extension configuration is frozen (owner cannot change extension).
public fun is_extension_frozen(storage_unit: &StorageUnit): bool {
    extension_freeze::is_extension_frozen(&storage_unit.id)
}

/// Returns the dynamic field key for open storage (contract-only; no owner or player control).
/// Clients can use this to identify the open slot in inventory_keys and display it separately.
public fun open_storage_key(storage_unit: &StorageUnit): ID {
    open_storage_key_from_id(object::id(storage_unit))
}

/// Returns true if this storage unit has open storage (always true for SSUs anchored with open storage).
public fun has_open_storage(storage_unit: &StorageUnit): bool {
    df::exists_(&storage_unit.id, open_storage_key(storage_unit))
}

// === Admin Functions ===
public fun anchor(
    registry: &mut ObjectRegistry,
    network_node: &mut NetworkNode,
    character: &Character,
    admin_acl: &AdminACL,
    item_id: u64,
    type_id: u64,
    max_capacity: u64,
    location_hash: vector<u8>,
    ctx: &mut TxContext,
): StorageUnit {
    assert!(type_id != 0, EStorageUnitTypeIdEmpty);
    assert!(item_id != 0, EStorageUnitItemIdEmpty);

    let storage_unit_key = in_game_id::create_key(item_id, character.tenant());
    assert!(!registry.object_exists(storage_unit_key), EStorageUnitAlreadyExists);

    let assembly_uid = derived_object::claim(registry.borrow_registry_id(), storage_unit_key);
    let assembly_id = object::uid_to_inner(&assembly_uid);
    let network_node_id = object::id(network_node);

    // Create owner cap and transfer to Character object
    let owner_cap = access::create_owner_cap_by_id<StorageUnit>(assembly_id, admin_acl, ctx);
    let owner_cap_id = object::id(&owner_cap);

    let mut storage_unit = StorageUnit {
        id: assembly_uid,
        key: storage_unit_key,
        owner_cap_id,
        type_id: type_id,
        status: status::anchor(assembly_id, storage_unit_key),
        location: location::attach(location_hash),
        inventory_keys: vector[],
        energy_source_id: option::some(network_node_id),
        metadata: std::option::some(
            metadata::create_metadata(
                assembly_id,
                storage_unit_key,
                b"".to_string(),
                b"".to_string(),
                b"".to_string(),
            ),
        ),
        extension: option::none(),
    };

    access::transfer_owner_cap(owner_cap, object::id_address(character));

    network_node.connect_assembly(assembly_id);

    let inventory = inventory::create(max_capacity);
    storage_unit.inventory_keys.push_back(owner_cap_id);
    df::add(&mut storage_unit.id, owner_cap_id, inventory);

    // Future: we could set open-inventory max_capacity separately from owner ephemeral/owned (EVM version had different limits).
    // If we do, we must change how we bootstrap max_capacity in ensure_open_inventory for existing SSUs (currently uses owner ephemeral capacity, same as deposit_to_owned).
    let open_inv_key = open_storage_key_from_id(assembly_id);
    let open_inventory = inventory::create(max_capacity);
    storage_unit.inventory_keys.push_back(open_inv_key);
    df::add(&mut storage_unit.id, open_inv_key, open_inventory);

    event::emit(StorageUnitCreatedEvent {
        storage_unit_id: assembly_id,
        assembly_key: storage_unit_key,
        owner_cap_id,
        type_id: type_id,
        max_capacity,
        location_hash,
        status: status::status(&storage_unit.status),
    });

    storage_unit
}

public fun share_storage_unit(storage_unit: StorageUnit, admin_acl: &AdminACL, ctx: &TxContext) {
    admin_acl.verify_sponsor(ctx);
    transfer::share_object(storage_unit);
}

/// Retained for package compatibility. Use the owner-approved binding operation.
public fun update_energy_source(
    _storage_unit: &mut StorageUnit,
    _network_node: &mut NetworkNode,
    admin_acl: &AdminACL,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    abort EStorageUnitBindingApprovalRequired
}

/// Retained for package compatibility. Batch updates cannot authorize Storage Unit binding.
public fun update_energy_source_connected_storage_unit(
    storage_unit: &mut StorageUnit,
    mut update_energy_sources: UpdateEnergySources,
    _network_node: &NetworkNode,
): UpdateEnergySources {
    let found = update_energy_sources.remove_energy_sources_assembly_id(object::id(storage_unit));
    assert!(!found, EStorageUnitBindingApprovalRequired);
    update_energy_sources
}

//  TODO : Can we generalise this function for all assembly
/// Brings a connected storage unit offline and removes it from the hot potato
/// Must be called for each storage unit in the hot potato list
/// Returns the updated hot potato with the processed storage unit removed
/// After all storage units are processed, call destroy_offline_assemblies to consume the hot potato
/// Used for nwn.offline() flow; keeps the energy source so the storage unit can go online again with the same NWN.
public fun offline_connected_storage_unit(
    storage_unit: &mut StorageUnit,
    mut offline_assemblies: OfflineAssemblies,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
): OfflineAssemblies {
    if (offline_assemblies.ids_length() > 0) {
        let storage_unit_id = object::id(storage_unit);
        let found = offline_assemblies.remove_assembly_id(storage_unit_id);
        if (found) {
            bring_offline_and_release_energy(
                storage_unit,
                storage_unit_id,
                network_node,
                energy_config,
            );
        }
    };
    offline_assemblies
}

/// Brings a connected storage unit offline, releases energy, clears energy source, and removes it from the hot potato
/// Must be called for each storage unit in the hot potato returned by nwn.unanchor()
/// Returns the updated HandleOrphanedAssemblies; after all are processed, call destroy_network_node with it
public fun offline_orphaned_storage_unit(
    storage_unit: &mut StorageUnit,
    mut orphaned_assemblies: HandleOrphanedAssemblies,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
): HandleOrphanedAssemblies {
    let storage_unit_id = object::id(storage_unit);
    if (orphaned_assemblies.remove_orphaned_assembly_id(network_node, storage_unit_id)) {
        assert_no_additional_bindings(&storage_unit.id);
        storage_unit.status.assert_anchored();
        assert!(
            storage_unit.energy_source_id.contains(&object::id(network_node)),
            ENetworkNodeMismatch,
        );
        bring_offline_and_release_energy(storage_unit, storage_unit_id, network_node, energy_config);
        storage_unit.energy_source_id = option::none();
    };
    orphaned_assemblies
}

// On unanchor the storage unit is scooped back into inventory in game
// So we burn the items and delete the object
/// Permanently retires a released, detached Storage Unit with no native inventory custody.
public fun retire_released(
    storage_unit: StorageUnit,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    expected_revision: u64,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    assert!(storage_unit.energy_source_id.is_none(), ENetworkNodeMismatch);
    retire_released_storage(storage_unit, registry, expected_revision);
}

public fun retire_released_with_node(
    storage_unit: StorageUnit,
    network_node: &mut NetworkNode,
    registry: &mut LocationRegistry,
    admin_acl: &AdminACL,
    expected_revision: u64,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    assert!(storage_unit.energy_source_id.contains(&object::id(network_node)), ENetworkNodeMismatch);
    network_node.disconnect_retiring_assembly(object::id(&storage_unit));
    retire_released_storage(storage_unit, registry, expected_revision);
}

fun retire_released_storage(storage_unit: StorageUnit, registry: &mut LocationRegistry, expected_revision: u64) {
    assert_no_additional_bindings(&storage_unit.id);
    assert!(storage_unit.extension.is_none(), ERelocationExtensionActive);
    let StorageUnit { mut id, key, status, location, inventory_keys, metadata, .. } = storage_unit;
    let storage_unit_id = object::uid_to_inner(&id);
    location::retire_released(&mut id, &location, registry, expected_revision);
    status.retire_released(storage_unit_id, key);
    inventory_keys.destroy!(|inventory_key| {
        let inventory = df::remove<ID, Inventory>(&mut id, inventory_key);
        assert!(inventory.is_empty(), ERetirementInventoryNotEmpty);
        inventory.delete(storage_unit_id, key);
    });
    location.remove();
    extension_freeze::remove_frozen_marker_if_present(&mut id);
    metadata.do!(|metadata| metadata.delete());
    remove_network_binding_state(&mut id, NetworkBindingKey {});
    id.delete();
}

public fun unanchor(
    storage_unit: StorageUnit,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
    admin_acl: &AdminACL,
    ctx: &TxContext,
) {
    admin_acl.verify_sponsor(ctx);
    assert_no_additional_bindings(&storage_unit.id);
    let StorageUnit {
        mut id,
        key,
        status,
        location,
        inventory_keys,
        metadata,
        energy_source_id,
        type_id,
        ..,
    } = storage_unit;

    assert!(option::is_some(&energy_source_id), ENetworkNodeMismatch);
    assert!(*option::borrow(&energy_source_id) == object::id(network_node), ENetworkNodeMismatch);

    // Release energy if storage unit is online
    if (status.is_online()) {
        release_energy_by_type(network_node, energy_config, type_id);
    };

    // Disconnect storage unit from network node
    let storage_unit_id = object::uid_to_inner(&id);
    network_node.disconnect_assembly(storage_unit_id);

    status.unanchor(storage_unit_id, key);
    location.remove();

    // loop through inventory_keys
    inventory_keys.destroy!(
        |inventory_key| df::remove<ID, Inventory>(&mut id, inventory_key).delete(
            storage_unit_id,
            key,
        ),
    );
    extension_freeze::remove_frozen_marker_if_present(&mut id);
    metadata.do!(|metadata| metadata.delete());
    let _ = option::destroy_with_default(energy_source_id, object::id(network_node));
    remove_network_binding_state(&mut id, NetworkBindingKey {});
    location::remove_relocation(&mut id);
    id.delete();
}

public fun unanchor_orphan(storage_unit: StorageUnit, admin_acl: &AdminACL, ctx: &TxContext) {
    admin_acl.verify_sponsor(ctx);
    assert_no_additional_bindings(&storage_unit.id);
    let StorageUnit {
        mut id,
        key,
        status,
        location,
        inventory_keys,
        metadata,
        energy_source_id,
        ..,
    } = storage_unit;

    location.remove();
    let storage_unit_id = object::uid_to_inner(&id);
    inventory_keys.destroy!(
        |inventory_key| df::remove<ID, Inventory>(&mut id, inventory_key).delete(
            storage_unit_id,
            key,
        ),
    );
    status.unanchor(storage_unit_id, key);
    extension_freeze::remove_frozen_marker_if_present(&mut id);
    metadata.do!(|metadata| metadata.delete());
    option::destroy_none(energy_source_id);

    remove_network_binding_state(&mut id, NetworkBindingKey {});
    location::remove_relocation(&mut id);
    id.delete();
}

/// Bridges items from game to chain inventory
public fun game_item_to_chain_inventory<T: key>(
    storage_unit: &mut StorageUnit,
    admin_acl: &AdminACL,
    character: &Character,
    owner_cap: &OwnerCap<T>,
    item_id: u64,
    type_id: u64,
    volume: u64,
    quantity: u32,
    ctx: &mut TxContext,
) {
    assert!(character.character_address() == ctx.sender(), ESenderCannotAccessCharacter);
    admin_acl.verify_sponsor(ctx);
    let storage_unit_id = object::id(storage_unit);
    let owner_cap_id = object::id(owner_cap);
    assert!(storage_unit.status.is_online(), ENotOnline);
    check_inventory_authorization(owner_cap, storage_unit, character.id());

    // create an owned inventory if it does not exist for a character
    if (!df::exists_(&storage_unit.id, owner_cap_id)) {
        let owner_inv = df::borrow<ID, Inventory>(
            &storage_unit.id,
            storage_unit.owner_cap_id,
        );
        let inventory = inventory::create(owner_inv.max_capacity());

        storage_unit.inventory_keys.push_back(owner_cap_id);
        df::add(&mut storage_unit.id, owner_cap_id, inventory);
    };

    let inventory = df::borrow_mut<ID, Inventory>(
        &mut storage_unit.id,
        owner_cap_id,
    );
    inventory.mint_items(
        storage_unit_id,
        storage_unit.key,
        character,
        storage_unit.key.tenant(),
        item_id,
        type_id,
        volume,
        quantity,
    )
}

// === Private Functions ===
fun endpoint_id(endpoint: &Option<NetworkBindingEndpoint>): Option<ID> {
    if (endpoint.is_some()) {
        option::some(endpoint.borrow().node_id)
    } else {
        option::none()
    }
}

fun binding_mode(change: &NetworkBindingChange): u8 {
    let bytes = &change.operation_id;
    if (bytes.length() == 16) return STOCK_NETWORK_BINDING;
    assert!(bytes.length() == 17, EInvalidNetworkBinding);
    let mode = *bytes.borrow(16);
    assert!(mode == ATTACH_ADDITIONAL_NETWORK_BINDING || mode == DETACH_ADDITIONAL_NETWORK_BINDING,
        EInvalidNetworkBinding);
    mode
}

fun binding_operation_id(change: &NetworkBindingChange): vector<u8> {
    let mut operation_id = change.operation_id;
    if (operation_id.length() == 17) { operation_id.pop_back(); };
    operation_id
}

public fun assert_no_additional_bindings(uid: &UID) {
    assert!(!df::exists(uid, AdditionalNetworkBindingKey {}), EAdditionalNetworkBindings);
}

public(package) fun resource_connection_for<Peer: key>(
    uid: &UID,
    status: &AssemblyStatus,
    key: TenantItemId,
    owner_cap_id: ID,
    primary: Option<ID>,
    binding_revision: u64,
    node: &NetworkNode,
): ResourceConnection<Peer> {
    status.assert_anchored();
    let assembly_id = object::uid_to_inner(uid);
    let node_id = node.id();
    let connected = if (primary == option::some(node_id)) {
        node.is_assembly_connected(assembly_id)
    } else {
        additional_node_ids(uid).contains(&node_id) &&
            node.additional_binding_assemblies().contains(&assembly_id)
    };
    network_node::assembly_resource_connection(
        node, assembly_id, owner_cap_id, key.tenant(), location::relocation_revision(uid),
        binding_revision, connected,
    )
}

public fun resource_connection_for_assembly<Peer: key, W>(
    authority: &AssemblyAuthority<W>,
    uid: &UID,
    status: &AssemblyStatus,
    key: TenantItemId,
    owner_cap_id: ID,
    primary: Option<ID>,
    binding_revision: u64,
    node: &NetworkNode,
): ResourceConnection<Peer> {
    access::assert_assembly_type<Peer, W>(authority);
    access::assert_assembly_uid(authority, uid);
    resource_connection_for(uid, status, key, owner_cap_id, primary, binding_revision, node)
}

fun binding_target(storage_unit: &StorageUnit): NetworkBindingTarget {
    network_binding_target(
        &storage_unit.id, storage_unit.key, storage_unit.type_id, storage_unit.owner_cap_id,
        &storage_unit.status, storage_unit.energy_source_id, NetworkBindingKey {},
        location::relocation_revision(&storage_unit.id), is_network_binding_supported(),
    )
}

public fun binding_revision<K: copy + drop + store>(uid: &UID, state_key: K): u64 {
    if (df::exists(uid, state_key)) {
        df::borrow<K, NetworkBindingState>(uid, state_key).revision
    } else {
        0
    }
}

public(package) fun network_binding_target<K: copy + drop + store>(
    uid: &UID,
    key: TenantItemId,
    type_id: u64,
    owner_cap_id: ID,
    status: &AssemblyStatus,
    source: Option<ID>,
    state_key: K,
    location_revision: u64,
    supported: bool,
): NetworkBindingTarget {
    assert!(supported, ENetworkBindingWorldUnsupported);
    status.assert_anchored();
    assert!(!status.is_online(), EStorageUnitInvalidState);
    NetworkBindingTarget {
        id: object::uid_to_inner(uid),
        type_id,
        owner_cap_id,
        tenant: in_game_id::tenant(&key),
        source,
        binding_revision: binding_revision(uid, state_key),
        location_revision,
        external_binding_key: option::none(),
    }
}

/// The target is transaction-local and can only be built by an admitted assembly's module.
public fun network_binding_target_for_assembly<W, K: copy + drop + store>(
    authority: &AssemblyAuthority<W>,
    uid: &UID,
    key: TenantItemId,
    type_id: u64,
    owner_cap_id: ID,
    status: &AssemblyStatus,
    source: Option<ID>,
    state_key: K,
    location_revision: u64,
    supported: bool,
): NetworkBindingTarget {
    access::assert_assembly_uid(authority, uid);
    access::assert_assembly_binding_key<K, W>(authority);
    let mut target = network_binding_target(
        uid, key, type_id, owner_cap_id, status, source, state_key, location_revision, supported,
    );
    target.external_binding_key = option::some(type_name::with_defining_ids<K>());
    target
}

public fun new_binding_change<K: copy + drop + store>(
    target: &NetworkBindingTarget,
    uid: &UID,
    state_key: K,
    requester: &Character,
    operation_id: vector<u8>,
    source: Option<NetworkBindingEndpoint>,
    destination: Option<NetworkBindingEndpoint>,
    solar_system_id: u64,
): NetworkBindingChange {
    assert!(operation_id.length() == 16, EInvalidNetworkBinding);
    build_binding_change(target, uid, state_key, requester, operation_id, source, destination, solar_system_id)
}

public fun new_additional_binding_change<K: copy + drop + store>(
    target: &NetworkBindingTarget,
    uid: &UID,
    state_key: K,
    requester: &Character,
    mut operation_id: vector<u8>,
    source: Option<NetworkBindingEndpoint>,
    destination: Option<NetworkBindingEndpoint>,
    solar_system_id: u64,
    attach: bool,
): NetworkBindingChange {
    assert!(operation_id.length() == 16, EInvalidNetworkBinding);
    // The discriminator becomes part of the owner grant and signed location proof.
    operation_id.push_back(if (attach) ATTACH_ADDITIONAL_NETWORK_BINDING else DETACH_ADDITIONAL_NETWORK_BINDING);
    build_binding_change(target, uid, state_key, requester, operation_id, source, destination, solar_system_id)
}

fun build_binding_change<K: copy + drop + store>(
    target: &NetworkBindingTarget,
    uid: &UID,
    state_key: K,
    requester: &Character,
    operation_id: vector<u8>,
    source: Option<NetworkBindingEndpoint>,
    destination: Option<NetworkBindingEndpoint>,
    solar_system_id: u64,
): NetworkBindingChange {
    let change = NetworkBindingChange {
        operation_id,
        storage_unit_id: target.id,
        storage_unit_type: target.type_id,
        requester: requester.id(),
        requester_wallet: requester.character_address(),
        requester_revision: requester.owner_revision(),
        source,
        destination,
        binding_revision: target.binding_revision,
        location_revision: target.location_revision,
        tenant: requester.tenant(),
        solar_system_id,
    };
    assert_binding_change(target, uid, state_key, &change);
    change
}

fun assert_binding_change<K: copy + drop + store>(
    target: &NetworkBindingTarget,
    uid: &UID,
    state_key: K,
    change: &NetworkBindingChange,
) {
    let state_key_type = type_name::with_defining_ids<K>();
    let external_family = target.external_binding_key.is_some();
    if (external_family) {
        assert!(target.external_binding_key.contains(&state_key_type), ENetworkBindingWorldUnsupported);
    };
    let mode = binding_mode(change);
    let source_id = endpoint_id(&change.source);
    let destination_id = endpoint_id(&change.destination);
    assert!(change.solar_system_id != 0 &&
        source_id != destination_id && target.source == source_id &&
        target.id == object::uid_to_inner(uid) && target.id == change.storage_unit_id &&
        target.type_id == change.storage_unit_type && target.tenant == change.tenant &&
        target.location_revision == change.location_revision &&
        target.binding_revision == change.binding_revision, EInvalidNetworkBinding);
    if (mode == STOCK_NETWORK_BINDING) {
        assert_no_additional_bindings(uid);
    } else {
        // Storage Units were guarded one publication earlier than the other families.
        assert!(is_additional_network_binding_supported() &&
            (external_family || state_key_type == type_name::with_defining_ids<NetworkBindingKey>() ||
                type_name::defining_id<K>() == type_name::defining_id<AdditionalNetworkBindingFamilyGuard>()),
            ENetworkBindingWorldUnsupported);
        assert!(source_id.is_some() && destination_id.is_some(), EInvalidNetworkBinding);
        let key = AdditionalNetworkBindingKey {};
        let linked = df::exists(uid, key) &&
            df::borrow<AdditionalNetworkBindingKey, vector<ID>>(uid, key).contains(destination_id.borrow());
        assert!(linked == (mode == DETACH_ADDITIONAL_NETWORK_BINDING), EInvalidNetworkBinding);
    };
    if (df::exists(uid, state_key)) {
        let state = df::borrow<K, NetworkBindingState>(uid, state_key);
        assert!(!state.operations.contains(binding_operation_id(change)), ENetworkBindingOperationUsed);
    };
}

fun assert_node_binding_change(node: &NetworkNode, change: &NetworkBindingChange) {
    let endpoint = option::some(network_binding_endpoint(node));
    let is_source = change.source == endpoint;
    assert!((is_source || change.destination == endpoint) && node.binding_tenant() == change.tenant &&
        node.is_assembly_connected(change.storage_unit_id) == is_source, EInvalidNetworkBinding);
    let mode = binding_mode(change);
    if (!is_source && mode != STOCK_NETWORK_BINDING) {
        assert!(node.additional_binding_assemblies().contains(&change.storage_unit_id) ==
            (mode == DETACH_ADDITIONAL_NETWORK_BINDING), EInvalidNetworkBinding);
    };
}

fun assert_network_binding_owner(node: &NetworkNode, owner: &Character, change: &NetworkBindingChange) {
    assert!(node.binding_owner() == option::some(owner.id()) && owner.tenant() == change.tenant,
        ENetworkBindingOwnerMismatch);
}

fun assert_exact_network_node_cap(node: &NetworkNode, cap: &OwnerCap<NetworkNode>) {
    assert!(object::id(cap) == node.owner_cap_id() && access::is_authorized(cap, node.id()),
        ENetworkBindingOwnerMismatch);
}

fun validate_network_binding_grant<K: copy + drop + store>(
    grant: &NetworkBindingGrant,
    target: &NetworkBindingTarget,
    uid: &UID,
    state_key: K,
    node: &NetworkNode,
    owner: &mut Character,
    cap_ticket: Receiving<OwnerCap<NetworkNode>>,
    clock: &Clock,
    ctx: &TxContext,
) {
    assert!(clock.timestamp_ms() < grant.expires_at_ms, ENetworkBindingGrantExpired);
    assert!(ctx.sender() == grant.change.requester_wallet && grant.node_id == node.id(),
        ENetworkBindingGrantMismatch);
    assert_binding_change(target, uid, state_key, &grant.change);
    assert_node_binding_change(node, &grant.change);
    assert_network_binding_owner(node, owner, &grant.change);
    assert!(owner.id() == grant.owner && owner.owner_revision() == grant.owner_revision &&
        node.owner_cap_id() == grant.owner_cap_id, ENetworkBindingOwnerMismatch);

    let (cap, receipt) = owner.receive_owner_cap_for_verified_grant(cap_ticket);
    assert_exact_network_node_cap(node, &cap);
    assert!(access::owner_cap_transfer_revision(&cap) == grant.cap_revision, ENetworkBindingOwnerMismatch);
    owner.return_owner_cap(cap, receipt);
}

fun consume_network_binding_grant(grant: NetworkBindingGrant): NetworkBindingAuthorization {
    let NetworkBindingGrant { id, change, node_id, owner, owner_revision, .. } = grant;
    id.delete();
    NetworkBindingAuthorization { change, node_id, owner, owner_revision }
}

fun assert_current_binding_approval(approval: &NetworkBindingAuthorization, node: &NetworkNode, owner: &Character) {
    assert!(approval.node_id == node.id(), ENetworkBindingGrantMismatch);
    assert_node_binding_change(node, &approval.change);
    assert_network_binding_owner(node, owner, &approval.change);
    assert!(approval.owner == owner.id() && approval.owner_revision == owner.owner_revision(),
        ENetworkBindingOwnerMismatch);
}

fun assert_binding_requester<T: key, K: copy + drop + store>(
    target: &NetworkBindingTarget,
    uid: &UID,
    state_key: K,
    requester: &Character,
    cap: &OwnerCap<T>,
    receipt: &ReturnOwnerCapReceipt,
    change: &NetworkBindingChange,
    ctx: &TxContext,
) {
    assert_binding_change(target, uid, state_key, change);
    assert!(requester.id() == change.requester && requester.tenant() == change.tenant &&
        requester.character_address() == change.requester_wallet &&
        requester.owner_revision() == change.requester_revision && ctx.sender() == change.requester_wallet,
        ENetworkBindingOwnerMismatch);
    assert!(object::id(cap) == target.owner_cap_id && access::is_authorized(cap, target.id) &&
        access::was_borrowed_from(cap, receipt, object::id_address(requester)),
        ENetworkBindingOwnerMismatch);
}

fun assert_binding_capacity(target: &NetworkBindingTarget, node: &NetworkNode, energy_config: &EnergyConfig) {
    assert!(energy_config.assembly_energy(target.type_id) <= node.binding_capacity(),
        ENetworkBindingCapacityExceeded);
}

public fun apply_delink<T: key, K: copy + drop + store>(
    target: &NetworkBindingTarget,
    uid: &mut UID,
    energy_source: &mut Option<ID>,
    state_key: K,
    requester: &Character,
    cap: &OwnerCap<T>,
    receipt: &ReturnOwnerCapReceipt,
    source: &mut NetworkNode,
    source_owner: &Character,
    approval: NetworkBindingAuthorization,
    ctx: &mut TxContext,
) {
    assert_current_binding_approval(&approval, source, source_owner);
    let NetworkBindingAuthorization { change, .. } = approval;
    assert!(binding_mode(&change) == STOCK_NETWORK_BINDING &&
        change.source == option::some(network_binding_endpoint(source)) &&
        change.destination.is_none(), ENetworkBindingGrantMismatch);
    assert_binding_requester(target, uid, state_key, requester, cap, receipt, &change, ctx);
    source.disconnect_assembly(target.id);
    record_network_binding_change(uid, energy_source, state_key, change, ctx);
}

public fun apply_link<T: key, K: copy + drop + store>(
    target: &NetworkBindingTarget,
    uid: &mut UID,
    energy_source: &mut Option<ID>,
    state_key: K,
    requester: &Character,
    cap: &OwnerCap<T>,
    receipt: &ReturnOwnerCapReceipt,
    destination: &mut NetworkNode,
    destination_owner: &Character,
    approval: NetworkBindingAuthorization,
    energy_config: &EnergyConfig,
    ctx: &mut TxContext,
) {
    assert_current_binding_approval(&approval, destination, destination_owner);
    let NetworkBindingAuthorization { change, .. } = approval;
    assert!(binding_mode(&change) == STOCK_NETWORK_BINDING &&
        change.destination == option::some(network_binding_endpoint(destination)) &&
        change.source.is_none(), ENetworkBindingGrantMismatch);
    assert_binding_requester(target, uid, state_key, requester, cap, receipt, &change, ctx);
    assert_binding_capacity(target, destination, energy_config);
    destination.connect_assembly(target.id);
    record_network_binding_change(uid, energy_source, state_key, change, ctx);
}

public fun apply_relink<T: key, K: copy + drop + store>(
    target: &NetworkBindingTarget,
    uid: &mut UID,
    energy_source: &mut Option<ID>,
    state_key: K,
    requester: &Character,
    cap: &OwnerCap<T>,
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
    assert_current_binding_approval(&source_approval, source, source_owner);
    assert_current_binding_approval(&destination_approval, destination, destination_owner);
    let NetworkBindingAuthorization { change, .. } = source_approval;
    let NetworkBindingAuthorization { change: destination_change, .. } = destination_approval;
    assert!(binding_mode(&change) == STOCK_NETWORK_BINDING && change == destination_change &&
        change.source == option::some(network_binding_endpoint(source)) &&
        change.destination == option::some(network_binding_endpoint(destination)),
        ENetworkBindingGrantMismatch);
    assert_binding_requester(target, uid, state_key, requester, cap, receipt, &change, ctx);
    assert_binding_capacity(target, destination, energy_config);
    source.disconnect_assembly(target.id);
    destination.connect_assembly(target.id);
    record_network_binding_change(uid, energy_source, state_key, change, ctx);
}

public fun apply_additional_binding<T: key, K: copy + drop + store>(
    target: &NetworkBindingTarget,
    uid: &mut UID,
    state_key: K,
    requester: &Character,
    cap: &OwnerCap<T>,
    receipt: &ReturnOwnerCapReceipt,
    source: &mut NetworkNode,
    destination: &mut NetworkNode,
    source_owner: &Character,
    destination_owner: &Character,
    source_approval: NetworkBindingAuthorization,
    destination_approval: NetworkBindingAuthorization,
    attach: bool,
    ctx: &mut TxContext,
) {
    assert_current_binding_approval(&source_approval, source, source_owner);
    assert_current_binding_approval(&destination_approval, destination, destination_owner);
    let NetworkBindingAuthorization { change, .. } = source_approval;
    let NetworkBindingAuthorization { change: destination_change, .. } = destination_approval;
    let expected_mode = if (attach) ATTACH_ADDITIONAL_NETWORK_BINDING else DETACH_ADDITIONAL_NETWORK_BINDING;
    assert!(binding_mode(&change) == expected_mode && change == destination_change &&
        change.source == option::some(network_binding_endpoint(source)) &&
        change.destination == option::some(network_binding_endpoint(destination)), ENetworkBindingGrantMismatch);
    assert_binding_requester(target, uid, state_key, requester, cap, receipt, &change, ctx);

    let key = AdditionalNetworkBindingKey {};
    let has_links = df::exists(uid, key);
    assert!(source.has_additional_binding_source(target.id) == has_links, EInvalidNetworkBinding);
    if (attach) {
        if (!has_links) {
            df::add(uid, key, vector<ID>[]);
            source.add_additional_binding_source(target.id);
        };
        df::borrow_mut<AdditionalNetworkBindingKey, vector<ID>>(uid, key).push_back(destination.id());
        destination.add_additional_binding(target.id);
    } else {
        let additional_nodes = df::borrow_mut<AdditionalNetworkBindingKey, vector<ID>>(uid, key);
        let (found, index) = additional_nodes.index_of(&destination.id());
        assert!(found, EInvalidNetworkBinding);
        additional_nodes.remove(index);
        if (additional_nodes.is_empty()) {
            df::remove<AdditionalNetworkBindingKey, vector<ID>>(uid, key);
            source.remove_additional_binding_source(target.id);
        };
        destination.remove_additional_binding(target.id);
    };

    let operation_id = binding_operation_id(&change);
    let revision = record_binding_revision(uid, state_key, operation_id, change.binding_revision, ctx);
    event::emit(AdditionalNetworkBindingChangedEvent {
        operation_id, storage_unit_id: target.id, requester: change.requester,
        source_node_id: source.id(), additional_node_id: destination.id(), attached: attach, revision,
    });
}

fun record_network_binding_change<K: copy + drop + store>(
    uid: &mut UID,
    energy_source: &mut Option<ID>,
    state_key: K,
    change: NetworkBindingChange,
    ctx: &mut TxContext,
) {
    let source_node_id = endpoint_id(&change.source);
    let destination_node_id = endpoint_id(&change.destination);
    *energy_source = destination_node_id;
    let revision = record_binding_revision(uid, state_key, change.operation_id, change.binding_revision, ctx);
    event::emit(NetworkBindingChangedEvent {
        operation_id: change.operation_id,
        storage_unit_id: change.storage_unit_id,
        requester: change.requester,
        source_node_id,
        destination_node_id,
        revision,
    });
}

fun record_binding_revision<K: copy + drop + store>(
    uid: &mut UID, state_key: K, operation_id: vector<u8>, previous_revision: u64, ctx: &mut TxContext,
): u64 {
    if (!df::exists(uid, state_key)) {
        df::add(uid, state_key, NetworkBindingState { revision: 0, operations: table::new(ctx) });
    };
    let revision = previous_revision + 1;
    let state = df::borrow_mut<K, NetworkBindingState>(uid, state_key);
    state.revision = revision;
    state.operations.add(operation_id, revision);
    revision
}

public(package) fun remove_network_binding_state<K: copy + drop + store>(id: &mut UID, state_key: K) {
    if (df::exists(id, state_key)) {
        let NetworkBindingState { operations, .. } = df::remove<K, NetworkBindingState>(id, state_key);
        operations.drop();
    };
}

public fun remove_network_binding_state_for_assembly<W, K: copy + drop + store>(
    authority: &AssemblyAuthority<W>, id: &mut UID, state_key: K,
) {
    access::assert_assembly_uid(authority, id);
    access::assert_assembly_binding_key<K, W>(authority);
    remove_network_binding_state(id, state_key);
}

/// Deterministic key for open inventory derived from storage unit id (no collision with owner_cap_id).
fun open_storage_key_from_id(storage_unit_id: ID): ID {
    let mut storage_unit_id_bytes = bcs::to_bytes(&storage_unit_id);
    vector::append(&mut storage_unit_id_bytes, b"open_inventory");
    let digest = hash::blake2b256(&storage_unit_id_bytes);
    let addr = address::from_bytes(digest);
    object::id_from_address(addr)
}

/// Creates the open inventory if it does not exist (backward compat for SSUs anchored before open storage existed).
/// Bootstraps max_capacity from owner ephemeral (same as deposit_to_owned).
/// TODO: If we later decouple native vs ephemeral capacity, this bootstrap must be updated.
fun ensure_open_inventory(storage_unit: &mut StorageUnit) {
    let key = open_storage_key(storage_unit);
    if (!df::exists_(&storage_unit.id, key)) {
        let owner_inv = df::borrow<ID, Inventory>(
            &storage_unit.id,
            storage_unit.owner_cap_id,
        );
        let open_inventory = inventory::create(owner_inv.max_capacity());
        storage_unit.inventory_keys.push_back(key);
        df::add(&mut storage_unit.id, key, open_inventory);
    };
}

fun bring_offline_and_release_energy(
    storage_unit: &mut StorageUnit,
    storage_unit_id: ID,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
) {
    if (storage_unit.status.is_online()) {
        storage_unit.status.offline(storage_unit_id, storage_unit.key);
        release_energy(storage_unit, network_node, energy_config);
    };
}

fun reserve_energy(
    storage_unit: &StorageUnit,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
) {
    let network_node_id = object::id(network_node);
    network_node
        .borrow_energy_source()
        .reserve_energy(
            network_node_id,
            energy_config,
            storage_unit.type_id,
        );
}

fun release_energy(
    storage_unit: &StorageUnit,
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
) {
    release_energy_by_type(network_node, energy_config, storage_unit.type_id);
}

fun release_energy_by_type(
    network_node: &mut NetworkNode,
    energy_config: &EnergyConfig,
    type_id: u64,
) {
    let network_node_id = object::id(network_node);
    network_node
        .borrow_energy_source()
        .release_energy(
            network_node_id,
            energy_config,
            type_id,
        );
}

fun check_inventory_authorization<T: key>(
    owner_cap: &OwnerCap<T>,
    storage_unit: &StorageUnit,
    character_id: ID,
) {
    // If OwnerCap type is StorageUnit then check if authorised object id is storage unit id
    // else if its Character type then the authorized object id is character id
    let owner_cap_type = type_name::with_defining_ids<T>();
    let storage_unit_id = object::id(storage_unit);

    if (owner_cap_type == type_name::with_defining_ids<StorageUnit>()) {
        assert!(access::is_authorized(owner_cap, storage_unit_id), EInventoryNotAuthorized);
    } else if (owner_cap_type == type_name::with_defining_ids<Character>()) {
        assert!(access::is_authorized(owner_cap, character_id), EInventoryNotAuthorized);
    } else {
        assert!(false, EInventoryNotAuthorized);
    };
}

// === Test Functions ===
#[test_only]
public fun authorize_network_binding_change_for_testing(
    grant: NetworkBindingGrant,
    storage_unit: &StorageUnit,
    node: &NetworkNode,
    owner: &mut Character,
    cap_ticket: Receiving<OwnerCap<NetworkNode>>,
    proof: vector<u8>,
    server_registry: &ServerAddressRegistry,
    clock: &Clock,
    ctx: &mut TxContext,
): NetworkBindingAuthorization {
    authorize_binding_change_for_testing(
        grant, &binding_target(storage_unit), &storage_unit.id, NetworkBindingKey {},
        &storage_unit.location, node, owner, cap_ticket, proof, server_registry, clock, ctx,
    )
}

#[test_only]
public fun authorize_binding_change_for_testing<K: copy + drop + store>(
    grant: NetworkBindingGrant,
    target: &NetworkBindingTarget,
    uid: &UID,
    state_key: K,
    assembly_location: &Location,
    node: &NetworkNode,
    owner: &mut Character,
    cap_ticket: Receiving<OwnerCap<NetworkNode>>,
    proof: vector<u8>,
    server_registry: &ServerAddressRegistry,
    clock: &Clock,
    ctx: &mut TxContext,
): NetworkBindingAuthorization {
    validate_network_binding_grant(&grant, target, uid, state_key, node, owner, cap_ticket, clock, ctx);
    location::verify_scoped_distance_without_signature(
        assembly_location, node.binding_location(), target.id, node.id(), server_registry,
        proof, NETWORK_BINDING_RANGE_METERS, network_binding_proof_data(&grant.change), clock, ctx,
    );
    consume_network_binding_grant(grant)
}

#[test_only]
public fun inventory_mut(storage_unit: &mut StorageUnit, owner_cap_id: ID): &mut Inventory {
    df::borrow_mut<ID, Inventory>(&mut storage_unit.id, owner_cap_id)
}

#[test_only]
public fun borrow_status_mut(storage_unit: &mut StorageUnit): &mut AssemblyStatus {
    &mut storage_unit.status
}

#[test_only]
public fun item_quantity(storage_unit: &StorageUnit, owner_cap_id: ID, type_id: u64): u32 {
    let inventory = df::borrow<ID, Inventory>(&storage_unit.id, owner_cap_id);
    inventory.item_quantity(type_id)
}

#[test_only]
public fun contains_item(storage_unit: &StorageUnit, owner_cap_id: ID, type_id: u64): bool {
    let inventory = df::borrow<ID, Inventory>(&storage_unit.id, owner_cap_id);
    inventory.contains_item(type_id)
}

#[test_only]
public fun inventory_keys(storage_unit: &StorageUnit): vector<ID> {
    storage_unit.inventory_keys
}

#[test_only]
public fun has_inventory(storage_unit: &StorageUnit, owner_cap_id: ID): bool {
    df::exists_(&storage_unit.id, owner_cap_id)
}

#[test_only]
public fun chain_item_to_game_inventory_test<T: key>(
    storage_unit: &mut StorageUnit,
    server_registry: &ServerAddressRegistry,
    character: &Character,
    owner_cap: &OwnerCap<T>,
    type_id: u64,
    quantity: u32,
    location_proof: vector<u8>,
    ctx: &mut TxContext,
) {
    assert!(character.character_address() == ctx.sender(), ESenderCannotAccessCharacter);
    let storage_unit_id = object::id(storage_unit);
    let owner_cap_id = object::id(owner_cap);
    check_inventory_authorization(owner_cap, storage_unit, character.id());
    assert!(storage_unit.status.is_online(), ENotOnline);

    let inventory = df::borrow_mut<ID, Inventory>(&mut storage_unit.id, owner_cap_id);
    inventory.burn_items_with_proof_test(
        storage_unit_id,
        storage_unit.key,
        character,
        server_registry,
        &storage_unit.location,
        location_proof,
        type_id,
        quantity,
        ctx,
    );
}

#[test_only]
public fun game_item_to_chain_inventory_test<T: key>(
    storage_unit: &mut StorageUnit,
    character: &Character,
    owner_cap: &OwnerCap<T>,
    item_id: u64,
    type_id: u64,
    volume: u64,
    quantity: u32,
    ctx: &mut TxContext,
) {
    assert!(character.character_address() == ctx.sender(), ESenderCannotAccessCharacter);
    let storage_unit_id = object::id(storage_unit);
    let owner_cap_id = object::id(owner_cap);
    assert!(storage_unit.status.is_online(), ENotOnline);
    check_inventory_authorization(owner_cap, storage_unit, character.id());

    // create an owned inventory if it does not exist for a character
    if (!df::exists_(&storage_unit.id, owner_cap_id)) {
        let owner_inv = df::borrow<ID, Inventory>(
            &storage_unit.id,
            storage_unit.owner_cap_id,
        );
        let inventory = inventory::create(owner_inv.max_capacity());

        storage_unit.inventory_keys.push_back(owner_cap_id);
        df::add(&mut storage_unit.id, owner_cap_id, inventory);
    };

    let inventory = df::borrow_mut<ID, Inventory>(
        &mut storage_unit.id,
        owner_cap_id,
    );
    inventory.mint_items(
        storage_unit_id,
        storage_unit.key,
        character,
        storage_unit.key.tenant(),
        item_id,
        type_id,
        volume,
        quantity,
    )
}
