/// Server-managed rifts use the current ObjectRegistry and Entity lifecycle.
/// No player access capability is minted. Mining remains a game-server concern.
module world_spatial::rift;

use core::{
    admin_service::{Self, AdminACL},
    component,
    entity::{Self, Entity},
    entity_key::EntityKey,
    object_registry::ObjectRegistry,
    request::Request
};
use std::{internal, string::String};
use sui::event;
use world_spatial::location;

public struct Rift has drop, store {}
public struct RiftSpawnedEvent has copy, drop {
    rift_id: ID,
    rift_key: EntityKey,
    location_hash: vector<u8>,
}
public struct RiftLocationBroadcastEvent has copy, drop {
    rift_id: ID,
    rift_key: EntityKey,
    location_hash: vector<u8>,
    solarsystem: u64,
    x: String,
    y: String,
    z: String,
}

#[error(code = 0)]
const ENotRift: vector<u8> = b"Entity is not a rift";
#[error(code = 1)]
const EInvalidItemId: vector<u8> = b"Rift item ID must be nonzero";

public fun component_id(): u64 { component::id_from_name(b"frontier.rift") }

public fun spawn(
    registry: &mut ObjectRegistry,
    acl: &AdminACL,
    item_id: u64,
    tenant: String,
    hash: vector<u8>,
    ctx: &mut TxContext,
): Entity {
    assert!(item_id > 0, EInvalidItemId);
    let (mut entity, mut req) = entity::new(registry, item_id, tenant);
    admin_service::verify_admin(&mut req, acl, ctx);
    entity.complete_request(req);
    let mut req = entity.install(
        component_id(),
        option::none(),
        Rift {},
        1,
        internal::permit<Rift>(),
        ctx,
    );
    admin_service::verify_admin(&mut req, acl, ctx);
    entity.complete_request(req);
    let mut req = location::install(&mut entity, hash, ctx);
    admin_service::verify_admin(&mut req, acl, ctx);
    entity.complete_request(req);
    event::emit(RiftSpawnedEvent {
        rift_id: entity.id(),
        rift_key: entity.key(),
        location_hash: hash,
    });
    entity
}

public fun broadcast_location(
    entity: &mut Entity,
    req: &mut Request,
    solarsystem: u64,
    x: String,
    y: String,
    z: String,
) {
    assert!(entity.has_component_with_type<Rift>(component_id()), ENotRift);
    event::emit(RiftLocationBroadcastEvent {
        rift_id: entity.id(),
        rift_key: entity.key(),
        location_hash: location::hash(entity),
        solarsystem,
        x,
        y,
        z,
    });
    location::reveal(entity, req, solarsystem, x, y, z);
}

public fun despawn(mut entity: Entity, acl: &AdminACL, ctx: &mut TxContext) {
    assert!(entity.has_component_with_type<Rift>(component_id()), ENotRift);
    let mut req = location::uninstall(&mut entity, ctx);
    admin_service::verify_admin(&mut req, acl, ctx);
    entity.complete_request(req);
    let (component, mut req) = entity.uninstall<Rift>(
        component_id(),
        internal::permit<Rift>(),
        ctx,
    );
    let _ = component.unwrap(internal::permit<Rift>());
    admin_service::verify_admin(&mut req, acl, ctx);
    entity.complete_request(req);
    let (mut req, ticket) = entity.request_delete();
    admin_service::verify_admin(&mut req, acl, ctx);
    entity.delete(req, ticket);
}
