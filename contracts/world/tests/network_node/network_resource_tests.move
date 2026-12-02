#[test_only]
module world::network_resource_tests;

use std::unit_test::assert_eq;
use sui::{clock::{Self, Clock}, test_scenario as ts};
use world::{
    access::{AdminACL, OwnerCap},
    assembly::{Self, Assembly},
    character::{Self, Character},
    fuel::FuelConfig,
    network_node::{Self, NetworkNode},
    object_registry::ObjectRegistry,
    test_helpers::{Self, admin, governor, tenant, user_a, user_b},
};

const LOCATION_HASH: vector<u8> =
    x"7a8f3b2e9c4d1a6f5e8b2d9c3f7a1e5b7a8f3b2e9c4d1a6f5e8b2d9c3f7a1e5b";
const FUEL_TYPE: u64 = 1;
const POWER_LIMIT: u64 = 30;

public struct Fixture has drop {
    source: ID,
    source_owner: ID,
    peer: ID,
    peer_owner: ID,
    assembly: ID,
}

fun setup(): (ts::Scenario, Fixture, Clock) {
    let mut ts = ts::begin(governor());
    test_helpers::setup_world(&mut ts);
    test_helpers::configure_fuel(&mut ts);

    ts.next_tx(admin());
    let mut registry = ts.take_shared<ObjectRegistry>();
    let acl = ts.take_shared<AdminACL>();
    let source_owner = create_character(&mut registry, &acl, 101, user_a(), ts.ctx());
    let peer_owner = create_character(&mut registry, &acl, 102, user_b(), ts.ctx());
    ts::return_shared(registry);
    ts::return_shared(acl);

    ts.next_tx(admin());
    let mut registry = ts.take_shared<ObjectRegistry>();
    let acl = ts.take_shared<AdminACL>();
    let source_character = ts.take_shared_by_id<Character>(source_owner);
    let peer_character = ts.take_shared_by_id<Character>(peer_owner);
    let mut source = anchor_node(&mut registry, &acl, &source_character, 5000, ts.ctx());
    let peer = anchor_node(&mut registry, &acl, &peer_character, 5001, ts.ctx());
    let assembly = assembly::anchor(
        &mut registry,
        &mut source,
        &source_character,
        &acl,
        6000,
        test_helpers::assembly_type_1(),
        LOCATION_HASH,
        ts.ctx(),
    );
    let ids = Fixture {
        source: source.id(),
        source_owner,
        peer: peer.id(),
        peer_owner,
        assembly: assembly.id(),
    };
    assembly.share_assembly(&acl, ts.ctx());
    source.share_network_node(&acl, ts.ctx());
    peer.share_network_node(&acl, ts.ctx());
    ts::return_shared(source_character);
    ts::return_shared(peer_character);
    ts::return_shared(registry);
    ts::return_shared(acl);
    let clock = clock::create_for_testing(ts.ctx());
    (ts, ids, clock)
}

public(package) fun create_character(
    registry: &mut ObjectRegistry,
    acl: &AdminACL,
    item_id: u32,
    wallet: address,
    ctx: &mut TxContext,
): ID {
    let owner = character::create_character(
        registry, acl, item_id, tenant(), 100, wallet, b"owner".to_string(), ctx,
    );
    let id = owner.id();
    owner.share_character(acl, ctx);
    id
}

public(package) fun anchor_node(
    registry: &mut ObjectRegistry,
    acl: &AdminACL,
    owner: &Character,
    item_id: u64,
    ctx: &mut TxContext,
): NetworkNode {
    network_node::anchor(registry, owner, acl, item_id, 111000, LOCATION_HASH, 1000, 3_600_000, 100, ctx)
}

public(package) fun approve_peer(ts: &mut ts::Scenario, owner_id: ID, wallet: address, node_id: ID, peer_id: ID) {
    ts.next_tx(wallet);
    let mut owner = ts.take_shared_by_id<Character>(owner_id);
    let mut node = ts.take_shared_by_id<NetworkNode>(node_id);
    let peer = ts.take_shared_by_id<NetworkNode>(peer_id);
    let ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(node.owner_cap_id());
    let (cap, receipt) = owner.borrow_owner_cap(ticket, ts.ctx());
    node.approve_resource_peer(&peer, &cap, ts.ctx());
    owner.return_owner_cap(cap, receipt);
    ts::return_shared(node);
    ts::return_shared(peer);
    ts::return_shared(owner);
}

fun approve_both(ts: &mut ts::Scenario, ids: &Fixture) {
    approve_peer(ts, ids.source_owner, user_a(), ids.source, ids.peer);
    approve_peer(ts, ids.peer_owner, user_b(), ids.peer, ids.source);
}

fun enable_source_power(ts: &mut ts::Scenario, ids: &Fixture, clock: &Clock) {
    approve_both(ts, ids);
    ts.next_tx(user_a());
    let mut source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let peer = ts.take_shared_by_id<NetworkNode>(ids.peer);
    let mut owner = ts.take_shared_by_id<Character>(ids.source_owner);
    let ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(source.owner_cap_id());
    let (cap, receipt) = owner.borrow_owner_cap(ticket, ts.ctx());
    source.deposit_fuel_test(&cap, FUEL_TYPE, 10, 10, clock);
    source.online(&cap, clock);
    let connection = source.direct_resource_connection(&peer);
    source.set_resource_power_limit(&connection, &cap, POWER_LIMIT);
    owner.return_owner_cap(cap, receipt);
    ts::return_shared(source);
    ts::return_shared(peer);
    ts::return_shared(owner);
}

#[test]
#[expected_failure(abort_code = network_node::EResourceConnection)]
fun unilateral_approval_cannot_create_a_direct_connection() {
    let (mut ts, ids, clock) = setup();
    approve_peer(&mut ts, ids.source_owner, user_a(), ids.source, ids.peer);
    ts.next_tx(user_a());
    let source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let peer = ts.take_shared_by_id<NetworkNode>(ids.peer);
    source.direct_resource_connection(&peer);
    ts::return_shared(source);
    ts::return_shared(peer);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
fun direct_connection_draws_and_returns_power() {
    let (mut ts, ids, clock) = setup();
    enable_source_power(&mut ts, &ids, &clock);
    ts.next_tx(user_b());
    let mut source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let peer = ts.take_shared_by_id<NetworkNode>(ids.peer);
    let mut owner = ts.take_shared_by_id<Character>(ids.peer_owner);
    let config = ts.take_shared<FuelConfig>();
    let ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(peer.owner_cap_id());
    let (cap, receipt) = owner.borrow_owner_cap(ticket, ts.ctx());

    let connection = source.direct_resource_connection(&peer);
    let (provider, recipient) = connection.resource_connection_endpoints();
    assert_eq!(provider, ids.source);
    assert_eq!(recipient, ids.peer);
    assert_eq!(source.resource_power_limit(&connection), POWER_LIMIT);

    let first = source.checkout_resource_power(&connection, &cap, 10, &config, &clock);
    let second = source.checkout_resource_power(&connection, &cap, 20, &config, &clock);
    first.assert_resource_power(ids.source, ids.peer, 10);
    second.assert_resource_power(ids.source, ids.peer, 20);
    source.return_resource_power(first);
    source.return_resource_power(second);

    let full = source.checkout_resource_power(&connection, &cap, POWER_LIMIT, &config, &clock);
    source.return_resource_power(full);
    owner.return_owner_cap(cap, receipt);
    ts::return_shared(source);
    ts::return_shared(peer);
    ts::return_shared(owner);
    ts::return_shared(config);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
#[expected_failure(abort_code = network_node::EResourcePowerLimit)]
fun simultaneous_draws_cannot_exceed_the_agreed_limit() {
    let (mut ts, ids, clock) = setup();
    enable_source_power(&mut ts, &ids, &clock);
    ts.next_tx(user_b());
    let mut source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let peer = ts.take_shared_by_id<NetworkNode>(ids.peer);
    let mut owner = ts.take_shared_by_id<Character>(ids.peer_owner);
    let config = ts.take_shared<FuelConfig>();
    let ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(peer.owner_cap_id());
    let (cap, receipt) = owner.borrow_owner_cap(ticket, ts.ctx());
    let connection = source.direct_resource_connection(&peer);

    let first = source.checkout_resource_power(&connection, &cap, POWER_LIMIT, &config, &clock);
    let excess = source.checkout_resource_power(&connection, &cap, 1, &config, &clock);
    source.return_resource_power(first);
    source.return_resource_power(excess);

    owner.return_owner_cap(cap, receipt);
    ts::return_shared(source);
    ts::return_shared(peer);
    ts::return_shared(owner);
    ts::return_shared(config);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
fun reapproval_requires_a_new_power_grant() {
    let (mut ts, ids, clock) = setup();
    enable_source_power(&mut ts, &ids, &clock);
    ts.next_tx(user_b());
    let mut peer = ts.take_shared_by_id<NetworkNode>(ids.peer);
    let mut owner = ts.take_shared_by_id<Character>(ids.peer_owner);
    let ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(peer.owner_cap_id());
    let (cap, receipt) = owner.borrow_owner_cap(ticket, ts.ctx());
    peer.revoke_resource_peer(ids.source, &cap);
    owner.return_owner_cap(cap, receipt);
    ts::return_shared(peer);
    ts::return_shared(owner);

    approve_peer(&mut ts, ids.peer_owner, user_b(), ids.peer, ids.source);
    ts.next_tx(user_b());
    let source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let peer = ts.take_shared_by_id<NetworkNode>(ids.peer);
    let connection = source.direct_resource_connection(&peer);
    assert_eq!(source.resource_power_limit(&connection), 0);
    ts::return_shared(source);
    ts::return_shared(peer);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
fun assembly_connection_draws_power_for_its_assembly() {
    let (mut ts, ids, clock) = setup();
    ts.next_tx(user_a());
    let mut source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let assembly = ts.take_shared_by_id<Assembly>(ids.assembly);
    let mut owner = ts.take_shared_by_id<Character>(ids.source_owner);
    let config = ts.take_shared<FuelConfig>();
    let source_ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(source.owner_cap_id());
    let assembly_ticket = ts::receiving_ticket_by_id<OwnerCap<Assembly>>(assembly.owner_cap_id());
    let (source_cap, source_receipt) = owner.borrow_owner_cap(source_ticket, ts.ctx());
    let (assembly_cap, assembly_receipt) = owner.borrow_owner_cap(assembly_ticket, ts.ctx());
    source.deposit_fuel_test(&source_cap, FUEL_TYPE, 10, 10, &clock);
    source.online(&source_cap, &clock);

    let connection = assembly.resource_connection(&source);
    let (provider, recipient) = connection.resource_connection_endpoints();
    assert_eq!(provider, ids.source);
    assert_eq!(recipient, ids.assembly);
    source.set_resource_power_limit(&connection, &source_cap, POWER_LIMIT);
    let power = source.checkout_resource_power(&connection, &assembly_cap, POWER_LIMIT, &config, &clock);
    power.assert_resource_power(ids.source, ids.assembly, POWER_LIMIT);
    source.return_resource_power(power);

    owner.return_owner_cap(source_cap, source_receipt);
    owner.return_owner_cap(assembly_cap, assembly_receipt);
    ts::return_shared(owner);
    ts::return_shared(config);
    ts::return_shared(assembly);
    ts::return_shared(source);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
#[expected_failure(abort_code = network_node::EResourceConnection)]
fun direct_node_consent_cannot_authorize_an_unbound_assembly() {
    let (mut ts, ids, clock) = setup();
    approve_both(&mut ts, &ids);
    ts.next_tx(user_a());
    let peer = ts.take_shared_by_id<NetworkNode>(ids.peer);
    let assembly = ts.take_shared_by_id<Assembly>(ids.assembly);
    assembly.resource_connection(&peer);
    ts::return_shared(assembly);
    ts::return_shared(peer);
    clock.destroy_for_testing();
    ts.end();
}
