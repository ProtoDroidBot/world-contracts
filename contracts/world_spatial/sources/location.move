/// Committed and server-revealed locations on upstream Entities. The game
/// service attests to coordinates; revealing them does not claim a hash preimage.
module world_spatial::location;

use core::{
    admin_service,
    component,
    entity::Entity,
    request::Request,
    requirement::{Self, Requirement}
};
use std::{internal, string::String};
use sui::event;

public struct Location has drop, store {
    hash: vector<u8>,
    revealed: Option<Coordinates>,
}
public struct Coordinates has copy, drop, store {
    solarsystem: u64,
    x: String,
    y: String,
    z: String,
}
public struct Reveal() has drop;
public struct LocationRevealed has copy, drop {
    entity_id: ID,
    location_hash: vector<u8>,
    coordinates: Coordinates,
}

#[error(code = 0)]
const EInvalidHash: vector<u8> = b"Location commitment must be 32 bytes";
#[error(code = 1)]
const EInvalidSystem: vector<u8> = b"Solar system must be nonzero";

public fun component_id(): u64 { component::id_from_name(b"frontier.location") }

public fun install(entity: &mut Entity, hash: vector<u8>, ctx: &mut TxContext): Request {
    assert!(hash.length() == 32, EInvalidHash);
    entity.install(
        component_id(),
        option::none(),
        Location { hash, revealed: option::none() },
        1,
        internal::permit<Location>(),
        ctx,
    )
}

public fun uninstall(entity: &mut Entity, ctx: &mut TxContext): Request {
    let (component, req) = entity.uninstall<Location>(
        component_id(),
        internal::permit<Location>(),
        ctx,
    );
    let _ = component.unwrap(internal::permit<Location>());
    req
}

public fun hash(entity: &Entity): vector<u8> { borrow(entity).hash }

public fun revealed(entity: &Entity): Option<Coordinates> { borrow(entity).revealed }

public fun solar_system(coordinates: &Coordinates): u64 { coordinates.solarsystem }

public fun x(coordinates: &Coordinates): String { coordinates.x }

public fun y(coordinates: &Coordinates): String { coordinates.y }

public fun z(coordinates: &Coordinates): String { coordinates.z }

public fun reveal_requirement(): Requirement {
    requirement::from_config(option::some(component_id()), Reveal())
}

/// Handler for an admin action. The appended admin requirement must be consumed
/// before the Entity can complete the request and persist the disclosure.
public fun reveal(
    entity: &mut Entity,
    req: &mut Request,
    solarsystem: u64,
    x: String,
    y: String,
    z: String,
) {
    assert!(solarsystem > 0, EInvalidSystem);
    let entity_id = entity.id();
    let location = entity.component_mut(req, internal::permit<Location>()).inner_mut();
    let (_, mut frame) = req.take_next(internal::permit<Reveal>());
    let coordinates = Coordinates { solarsystem, x, y, z };
    location.revealed = option::some(coordinates);
    event::emit(LocationRevealed { entity_id, location_hash: location.hash, coordinates });
    frame.require(admin_service::admin_requirement());
    req.enqueue(frame);
}

fun borrow(entity: &Entity): &Location {
    entity.component_ref(component_id(), internal::permit<Location>()).inner()
}
