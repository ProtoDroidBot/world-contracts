/// Transport fitting installed on an upstream Entity and connected to its grid.
module world_catapult::transport;

use core::{
    access_cap,
    admin_service::AdminACL,
    component,
    entity::Entity,
    proof,
    request::Request,
    requirement::{Self, Requirement}
};
use power::{grid_load, power_grid};
use std::internal;
use sui::{bcs, clock::Clock, event};
use world_spatial::location;

#[error(code = 0)]
const EPairMismatch: vector<u8> = b"Distance proof is for another gate pair or committed location";
#[error(code = 1)]
const EOutOfRange: vector<u8> = b"Gate pair exceeds its configured range";
#[error(code = 2)]
const EGateOnline: vector<u8> = b"Both gates must be offline before linking";
#[error(code = 3)]
const EGateTenantMismatch: vector<u8> = b"Gates belong to different tenants";
#[error(code = 4)]
const EGateTypeMismatch: vector<u8> = b"Gates have different transport types";
#[error(code = 5)]
const EGatesAlreadyLinked: vector<u8> = b"A gate is already linked";
#[error(code = 6)]
const EGatesNotLinked: vector<u8> = b"Gates are not mutually linked";
#[error(code = 7)]
const ETrailingBytes: vector<u8> = b"Distance payload has trailing bytes";

public struct Link() has drop;
public struct Unlink() has drop;

/// BCS payload of a core::proof message, authenticated for this exact kind.
public struct DistanceBetween has drop {
    source_id: ID,
    target_id: ID,
    source_hash: vector<u8>,
    target_hash: vector<u8>,
    distance: u64,
}

public struct GatesLinked has copy, drop { source_id: ID, target_id: ID }
public struct GatesUnlinked has copy, drop { source_id: ID, target_id: ID }

public struct Transport has store {
    type_id: u64,
    max_distance: u64,
    linked_gate_id: Option<ID>,
}

public fun component_id(): u64 { component::id_from_name(b"frontier.transport") }

/// Installation is admin-gated by the returned core Request. Range and pairing
/// are configured by the game service, never supplied by a jumping player.
public fun install(
    entity: &mut Entity,
    type_id: u64,
    max_distance: u64,
    linked_gate_id: Option<ID>,
    power_req: u64,
    online: bool,
    clock: &Clock,
    ctx: &mut TxContext,
): Request {
    let req = entity.install(
        component_id(),
        option::none(),
        Transport { type_id, max_distance, linked_gate_id },
        1,
        internal::permit<Transport>(),
        ctx,
    );
    grid_load::connect(
        entity,
        component_id(),
        power_grid::module_power_spec(power_req, power_grid::firm(), 0, 0),
        online,
        internal::permit<Transport>(),
        clock,
    );
    req
}

public fun uninstall(entity: &mut Entity, clock: &Clock, ctx: &mut TxContext): Request {
    assert!(linked_gate_id(entity).is_none(), EGatesAlreadyLinked);
    let (component, req) = entity.uninstall<Transport>(
        component_id(),
        internal::permit<Transport>(),
        ctx,
    );
    let Transport { type_id: _, max_distance: _, linked_gate_id: _ } = component.unwrap(
        internal::permit<Transport>(),
    );
    grid_load::disconnect(entity, component_id(), internal::permit<Transport>(), clock);
    req
}

public fun type_id(entity: &Entity): u64 { borrow(entity).type_id }

public fun max_distance(entity: &Entity): u64 { borrow(entity).max_distance }

public fun linked_gate_id(entity: &Entity): Option<ID> { borrow(entity).linked_gate_id }

public fun is_online(entity: &Entity, clock: &Clock): bool {
    power_grid::module_status(entity, component_id(), clock) == power_grid::online_status()
}

fun borrow(entity: &Entity): &Transport {
    entity.component_ref(component_id(), internal::permit<Transport>()).inner()
}

/// Enable an action with this requirement on each gate before linking it.
public fun link_requirement(): Requirement {
    requirement::from_config(option::some(component_id()), Link())
}

public fun unlink_requirement(): Requirement {
    requirement::from_config(option::some(component_id()), Unlink())
}

/// Both requests target their respective gate's Transport. After this handler,
/// each requires that gate's current owner cap before it can be completed.
/// core::proof authenticates the admin server, sender, kind and deadline.
public fun link_gates(
    source: &mut Entity,
    source_req: &mut Request,
    target: &mut Entity,
    target_req: &mut Request,
    acl: &AdminACL,
    proof_bytes: vector<u8>,
    clock: &Clock,
    ctx: &mut TxContext,
) {
    let payload = proof::verify(acl, proof_bytes, clock, internal::permit<DistanceBetween>(), ctx);
    link_with_payload(source, source_req, target, target_req, payload, clock);
}

public fun unlink_gates(
    source: &mut Entity,
    source_req: &mut Request,
    target: &mut Entity,
    target_req: &mut Request,
) {
    let source_id = source.id();
    let target_id = target.id();
    assert!(
        linked_gate_id(source) == option::some(target_id) &&
        linked_gate_id(target) == option::some(source_id),
        EGatesNotLinked,
    );
    set_link(source, source_req, option::none());
    set_link(target, target_req, option::none());
    let (_, mut source_frame) = source_req.take_next(internal::permit<Unlink>());
    let (_, mut target_frame) = target_req.take_next(internal::permit<Unlink>());
    source_frame.require(access_cap::owner_requirement());
    target_frame.require(access_cap::owner_requirement());
    source_req.enqueue(source_frame);
    target_req.enqueue(target_frame);
    event::emit(GatesUnlinked { source_id, target_id });
}

/// Canonical payload builder for server integrations. Wrap these bytes in the
/// upstream ProofMessage using the DistanceBetween kind and sign that message.
public fun distance_payload(
    source_id: ID,
    target_id: ID,
    source_hash: vector<u8>,
    target_hash: vector<u8>,
    distance: u64,
): vector<u8> {
    bcs::to_bytes(&DistanceBetween { source_id, target_id, source_hash, target_hash, distance })
}

fun link_with_payload(
    source: &mut Entity,
    source_req: &mut Request,
    target: &mut Entity,
    target_req: &mut Request,
    payload: vector<u8>,
    clock: &Clock,
) {
    let source_id = source.id();
    let target_id = target.id();
    assert!(source_id != target_id, EPairMismatch);
    assert!(source.key().tenant() == target.key().tenant(), EGateTenantMismatch);
    assert!(type_id(source) == type_id(target), EGateTypeMismatch);
    assert!(!is_online(source, clock) && !is_online(target, clock), EGateOnline);
    assert!(
        linked_gate_id(source).is_none() && linked_gate_id(target).is_none(),
        EGatesAlreadyLinked,
    );
    let mut bytes = bcs::new(payload);
    let proof_source = object::id_from_address(bytes.peel_address());
    let proof_target = object::id_from_address(bytes.peel_address());
    let source_hash = bytes.peel_vec_u8();
    let target_hash = bytes.peel_vec_u8();
    let distance = bytes.peel_u64();
    assert!(bytes.into_remainder_bytes().is_empty(), ETrailingBytes);
    assert!(
        proof_source == source_id && proof_target == target_id &&
        source_hash == location::hash(source) && target_hash == location::hash(target),
        EPairMismatch,
    );
    assert!(distance <= max_distance(source) && distance <= max_distance(target), EOutOfRange);
    set_link(source, source_req, option::some(target_id));
    set_link(target, target_req, option::some(source_id));
    let (_, mut source_frame) = source_req.take_next(internal::permit<Link>());
    let (_, mut target_frame) = target_req.take_next(internal::permit<Link>());
    source_frame.require(access_cap::owner_requirement());
    target_frame.require(access_cap::owner_requirement());
    source_req.enqueue(source_frame);
    target_req.enqueue(target_frame);
    event::emit(GatesLinked { source_id, target_id });
}

fun set_link(entity: &mut Entity, req: &Request, linked_gate_id: Option<ID>) {
    entity.component_mut(req, internal::permit<Transport>()).inner_mut().linked_gate_id =
        linked_gate_id;
}

/// Tests exercise binding/state checks without embedding private server keys.
/// Production callers must enter through link_gates and core::proof::verify.
#[test_only]
public fun link_gates_for_testing(
    source: &mut Entity,
    source_req: &mut Request,
    target: &mut Entity,
    target_req: &mut Request,
    payload: vector<u8>,
    clock: &Clock,
) {
    link_with_payload(source, source_req, target, target_req, payload, clock);
}
