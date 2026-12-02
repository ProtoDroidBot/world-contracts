/// Unified registry to derive all in-game object ids for game assets
///
/// All game assets (characters, assemblies, network nodes, etc) derive their deterministic object IDs
/// from this single registry using TenantItemId (item_id + tenant) as the derivation key. This
/// guarantees that each in-game item ID can only be used once across all object types.
module world::object_registry;

use sui::derived_object;
use world::{access::{Self, AdminACL, AssemblyAuthority}, in_game_id::TenantItemId};

// === Structs ===
public struct ObjectRegistry has key {
    id: UID,
}

// === View Functions ===
public fun id(registry: &ObjectRegistry): ID {
    object::id(registry)
}

public fun object_exists(registry: &ObjectRegistry, key: TenantItemId): bool {
    derived_object::exists(&registry.id, key)
}

/// A governed assembly module must call `derived_object::claim` directly for Sui's UID verifier.
/// Its witness and an authorized sponsor are required before it can borrow the registry UID.
public fun borrow_assembly_registry<T: key, K: copy + drop + store, W: drop>(
    registry: &mut ObjectRegistry,
    key: TenantItemId,
    admin_acl: &AdminACL,
    witness: W,
    ctx: &TxContext,
): (&mut UID, AssemblyAuthority<W>) {
    let assembly_id = object::id_from_address(derived_object::derive_address(object::id(registry), key));
    let authority = access::issue_assembly_authority<T, K, W>(admin_acl, witness, assembly_id, ctx);
    (&mut registry.id, authority)
}

// === Package Functions ===
public(package) fun borrow_registry_id(registry: &mut ObjectRegistry): &mut UID {
    &mut registry.id
}

// === Private Functions ===
fun init(ctx: &mut TxContext) {
    transfer::share_object(ObjectRegistry {
        id: object::new(ctx),
    });
}

#[test_only]
public fun init_for_testing(ctx: &mut TxContext) {
    init(ctx);
}
