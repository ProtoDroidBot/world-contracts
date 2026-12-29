/// One-way Smart Catapult routes for the Slingshot assembly family.
///
/// A Catapult is a deterministic sidecar for an existing Gate object. The game
/// server selects one destination solar system and attests its source-system
/// distance. No destination Gate object is required. Route changes require the
/// source Gate to be offline; jumps require it to be online.
module world_catapult::catapult;

use character::identity;
use core::{admin_service::{Self, AdminACL}, entity::Entity, entity_key::EntityKey};
use sui::{clock::{Self, Clock}, derived_object, event};
use world_catapult::transport;

#[error(code = 0)]
const ENotCatapultType: vector<u8> = b"Gate type is not a Smart Catapult";
#[error(code = 1)]
const EGateLinked: vector<u8> = b"Smart Catapult cannot have a paired gate link";
#[error(code = 2)]
const EGateOnline: vector<u8> = b"Smart Catapult must be offline to change destination";
#[error(code = 3)]
const EGateOffline: vector<u8> = b"Smart Catapult must be online to jump";
#[error(code = 4)]
const EInvalidSolarSystem: vector<u8> =
    b"Source and destination solar systems must be distinct and nonzero";
#[error(code = 5)]
const EOutOfRange: vector<u8> = b"Destination exceeds the Smart Catapult range";
#[error(code = 6)]
const ECatapultMismatch: vector<u8> = b"Catapult record belongs to another gate";
#[error(code = 7)]
const EStaleRevision: vector<u8> = b"Catapult route revision changed; read and retry";
#[error(code = 8)]
const ENoDestination: vector<u8> = b"Smart Catapult has no destination";

// Client build 3502403 Slingshot and Heavy Slingshot assembly type IDs.
const CATAPULT_TYPE_ID: u64 = 95_627;
const HEAVY_CATAPULT_TYPE_ID: u64 = 95_677;

/// Distinct derived-object namespace; BCS layout is the source Gate ID.
public struct CatapultKey has copy, drop, store {
    gate_id: ID,
}

public struct Catapult has key {
    id: UID,
    gate_id: ID,
    gate_key: EntityKey,
    type_id: u64,
    source_solar_system_id: u64,
    destination_solar_system_id: Option<u64>,
    distance: u64,
    revision: u64,
    updated_at_ms: u64,
}

/// Package-owned root for deterministic Catapult sidecars.
public struct CatapultRegistry has key {
    id: UID,
}

public struct CatapultCreatedEvent has copy, drop {
    catapult_id: ID,
    gate_id: ID,
    gate_key: EntityKey,
    type_id: u64,
    source_solar_system_id: u64,
    destination_solar_system_id: Option<u64>,
    distance: u64,
    revision: u64,
}

public struct CatapultDestinationChangedEvent has copy, drop {
    catapult_id: ID,
    gate_id: ID,
    source_solar_system_id: u64,
    destination_solar_system_id: Option<u64>,
    distance: u64,
    revision: u64,
}

public struct CatapultJumpEvent has copy, drop {
    catapult_id: ID,
    gate_id: ID,
    gate_key: EntityKey,
    source_solar_system_id: u64,
    destination_solar_system_id: u64,
    character_id: ID,
    character_key: EntityKey,
    revision: u64,
}

public fun new_catapult_key(gate_id: ID): CatapultKey {
    CatapultKey { gate_id }
}

/// Creates the unique route sidecar. A zero destination creates an unconfigured
/// record and requires a zero distance.
public fun create(
    registry: &mut CatapultRegistry,
    gate: &Entity,
    admin_acl: &AdminACL,
    source_solar_system_id: u64,
    destination_solar_system_id: u64,
    distance: u64,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    assert_sponsor(admin_acl, ctx);
    validate_gate(gate, clock);
    validate_route(
        gate,
        source_solar_system_id,
        destination_solar_system_id,
        distance,
    );
    let gate_id = object::id(gate);
    let gate_key = gate.key();
    let type_id = transport::type_id(gate);
    let id = derived_object::claim(&mut registry.id, new_catapult_key(gate_id));
    let catapult_id = object::uid_to_inner(&id);
    let destination = destination_option(destination_solar_system_id);
    let catapult = Catapult {
        id,
        gate_id,
        gate_key,
        type_id,
        source_solar_system_id,
        destination_solar_system_id: destination,
        distance,
        revision: 1,
        updated_at_ms: clock::timestamp_ms(clock),
    };
    event::emit(CatapultCreatedEvent {
        catapult_id,
        gate_id,
        gate_key,
        type_id,
        source_solar_system_id,
        destination_solar_system_id: destination,
        distance,
        revision: 1,
    });
    transfer::share_object(catapult);
}

fun init(ctx: &mut TxContext) {
    transfer::share_object(CatapultRegistry { id: object::new(ctx) });
}

#[test_only]
public fun init_for_testing(ctx: &mut TxContext) {
    init(ctx);
}

public fun registry_id(registry: &CatapultRegistry): ID {
    object::id(registry)
}

/// Replaces or clears the route. `destination_solar_system_id == 0` clears it.
public fun sync_destination(
    catapult: &mut Catapult,
    gate: &Entity,
    admin_acl: &AdminACL,
    expected_revision: u64,
    source_solar_system_id: u64,
    destination_solar_system_id: u64,
    distance: u64,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    assert_sponsor(admin_acl, ctx);
    assert!(catapult.revision == expected_revision, EStaleRevision);
    assert!(
        catapult.gate_id == object::id(gate) && catapult.gate_key == gate.key()
        && catapult.type_id == transport::type_id(gate),
        ECatapultMismatch,
    );
    assert!(catapult.source_solar_system_id == source_solar_system_id, ECatapultMismatch);
    validate_gate(gate, clock);
    validate_route(
        gate,
        source_solar_system_id,
        destination_solar_system_id,
        distance,
    );
    catapult.destination_solar_system_id = destination_option(destination_solar_system_id);
    catapult.distance = distance;
    catapult.revision = catapult.revision + 1;
    catapult.updated_at_ms = clock::timestamp_ms(clock);
    event::emit(CatapultDestinationChangedEvent {
        catapult_id: object::id(catapult),
        gate_id: catapult.gate_id,
        source_solar_system_id,
        destination_solar_system_id: catapult.destination_solar_system_id,
        distance,
        revision: catapult.revision,
    });
}

/// Emits an auditable one-way jump authorization. The game server performs the
/// actual session transfer after validating the same route.
public fun jump(
    catapult: &Catapult,
    gate: &Entity,
    character: &Entity,
    admin_acl: &AdminACL,
    clock: &Clock,
    ctx: &TxContext,
) {
    assert_sponsor(admin_acl, ctx);
    assert!(
        catapult.gate_id == object::id(gate) && catapult.gate_key == gate.key()
        && catapult.type_id == transport::type_id(gate),
        ECatapultMismatch,
    );
    assert!(transport::is_online(gate, clock), EGateOffline);
    assert!(character.key().tenant() == gate.key().tenant(), ECharacterTenantMismatch);
    assert!(option::is_none(&transport::linked_gate_id(gate)), EGateLinked);
    assert!(option::is_some(&catapult.destination_solar_system_id), ENoDestination);
    assert!(catapult.distance <= transport::max_distance(gate), EOutOfRange);
    let _owner = identity::owner(character);
    event::emit(CatapultJumpEvent {
        catapult_id: object::id(catapult),
        gate_id: catapult.gate_id,
        gate_key: catapult.gate_key,
        source_solar_system_id: catapult.source_solar_system_id,
        destination_solar_system_id: *option::borrow(&catapult.destination_solar_system_id),
        character_id: object::id(character),
        character_key: character.key(),
        revision: catapult.revision,
    });
}

public fun is_catapult_type(type_id: u64): bool {
    type_id == CATAPULT_TYPE_ID || type_id == HEAVY_CATAPULT_TYPE_ID
}

public fun id(catapult: &Catapult): ID { object::id(catapult) }

public fun gate_id(catapult: &Catapult): ID { catapult.gate_id }

public fun source_solar_system_id(catapult: &Catapult): u64 { catapult.source_solar_system_id }

public fun destination_solar_system_id(catapult: &Catapult): Option<u64> {
    catapult.destination_solar_system_id
}

public fun distance(catapult: &Catapult): u64 { catapult.distance }

public fun revision(catapult: &Catapult): u64 { catapult.revision }

public fun updated_at_ms(catapult: &Catapult): u64 { catapult.updated_at_ms }

fun validate_gate(gate: &Entity, clock: &Clock) {
    assert!(is_catapult_type(transport::type_id(gate)), ENotCatapultType);
    assert!(option::is_none(&transport::linked_gate_id(gate)), EGateLinked);
    assert!(!transport::is_online(gate, clock), EGateOnline);
}

fun validate_route(
    gate: &Entity,
    source_solar_system_id: u64,
    destination_solar_system_id: u64,
    distance: u64,
) {
    assert!(source_solar_system_id > 0, EInvalidSolarSystem);
    if (destination_solar_system_id == 0) {
        assert!(distance == 0, EInvalidSolarSystem);
    } else {
        assert!(source_solar_system_id != destination_solar_system_id, EInvalidSolarSystem);
        assert!(distance <= transport::max_distance(gate), EOutOfRange);
    }
}

fun destination_option(destination_solar_system_id: u64): Option<u64> {
    if (destination_solar_system_id == 0) option::none()
    else option::some(destination_solar_system_id)
}

#[error(code = 9)]
const EUnauthorizedSponsor: vector<u8> = b"Signer is not an authorized sponsor";

#[error(code = 10)]
const ECharacterTenantMismatch: vector<u8> = b"Character and catapult belong to different tenants";

fun assert_sponsor(acl: &AdminACL, ctx: &TxContext) {
    assert!(
        admin_service::is_sponsor(acl, ctx.sender()) ||
            admin_service::is_sponsor(acl, ctx.sponsor().destroy_or!(ctx.sender())),
        EUnauthorizedSponsor,
    );
}
