module world_turret::storage_network_binding_tests;

use std::{bcs, unit_test::assert_eq};
use sui::{clock::{Self, Clock}, test_scenario as ts, transfer::Receiving};
use world::{
    access::{Self, AdminACL, OwnerCap, ServerAddressRegistry},
    assembly::{Self, Assembly},
    character::{Self, Character},
    energy::EnergyConfig,
    location,
    network_node::{Self, NetworkNode},
    object_registry::ObjectRegistry,
    storage_unit::{Self, NetworkBindingAuthorization, NetworkBindingChange, NetworkBindingGrant, StorageUnit},
    test_helpers::{Self, admin, governor, server_admin, tenant, user_a, user_b},
};
use world_turret::turret::{Self, Turret};

const STORAGE_WALLET: address = @0xe;
const SOURCE_NODE_ITEM_ID: u64 = 5000;
const DESTINATION_NODE_ITEM_ID: u64 = 5001;
const STORAGE_ITEM_ID: u64 = 6000;
const SOLAR_SYSTEM_ID: u64 = 30000001;
const RANGE_METERS: u64 = 80_000;
const EXPIRES_AT_MS: u64 = 10_000;
const STORAGE_HASH: vector<u8> = x"1111111111111111111111111111111111111111111111111111111111111111";
const SOURCE_HASH: vector<u8> = x"2222222222222222222222222222222222222222222222222222222222222222";
const DESTINATION_HASH: vector<u8> = x"3333333333333333333333333333333333333333333333333333333333333333";
const FIRST_OPERATION: vector<u8> = x"11111111111111111111111111111111";
const SECOND_OPERATION: vector<u8> = x"22222222222222222222222222222222";
const THIRD_OPERATION: vector<u8> = x"33333333333333333333333333333333";
const FOURTH_OPERATION: vector<u8> = x"44444444444444444444444444444444";

public struct Fixture has drop {
    storage: ID,
    storage_owner: ID,
    storage_cap: ID,
    source: ID,
    source_owner: ID,
    destination: ID,
    destination_owner: ID,
}

fun setup(): (ts::Scenario, Fixture, Clock) {
    setup_with_source_owner(false)
}

fun anchor_additional_binding_test_host(ts: &mut ts::Scenario, ids: &mut Fixture, is_turret: bool) {
    ts.next_tx(admin());
    let mut registry = ts.take_shared<ObjectRegistry>();
    let acl = ts.take_shared<AdminACL>();
    let owner = ts.take_shared_by_id<Character>(ids.storage_owner);
    let mut primary = ts.take_shared_by_id<NetworkNode>(ids.source);
    let host_item_id = STORAGE_ITEM_ID + 1;
    if (is_turret) {
        let host = turret::anchor(&mut registry, &mut primary, &owner, &acl, host_item_id,
            test_helpers::assembly_type_1(), STORAGE_HASH, ts.ctx());
        ids.storage = host.id();
        host.share_turret(&acl, ts.ctx());
    } else {
        let host = assembly::anchor(&mut registry, &mut primary, &owner, &acl, host_item_id,
            test_helpers::assembly_type_1(), STORAGE_HASH, ts.ctx());
        ids.storage = host.id();
        host.share_assembly(&acl, ts.ctx());
    };
    ts::return_shared(owner);
    ts::return_shared(primary);
    ts::return_shared(registry);
    ts::return_shared(acl);
}

macro fun change_additional_binding<$Host: key>(
    $ts: &mut ts::Scenario, $ids: &Fixture, $clock: &Clock, $attach: bool,
    $authorize: |NetworkBindingGrant, &$Host, &NetworkNode, &mut Character, Receiving<OwnerCap<NetworkNode>>,
        vector<u8>, &ServerAddressRegistry, &Clock, &mut TxContext| -> NetworkBindingAuthorization,
) {
    let ts = $ts;
    let ids = $ids;
    let clock = $clock;
    let attach = $attach;
    ts.next_tx(STORAGE_WALLET);
    let host = ts.take_shared_by_id<$Host>(ids.storage);
    let requester = ts.take_shared_by_id<Character>(ids.storage_owner);
    let source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let destination = ts.take_shared_by_id<NetworkNode>(ids.destination);
    let terms = host.new_additional_network_binding_change(
        &requester, if (attach) FIRST_OPERATION else SECOND_OPERATION,
        option::some(storage_unit::network_binding_endpoint(&source)),
        option::some(storage_unit::network_binding_endpoint(&destination)), SOLAR_SYSTEM_ID, attach,
    );
    ts::return_shared(host);
    ts::return_shared(requester);
    ts::return_shared(source);
    ts::return_shared(destination);

    let mut grant_ids = vector[];
    vector[ids.source, ids.destination].do!(|node_id| {
        let is_primary = node_id == ids.source;
        ts.next_tx(if (is_primary) user_a() else user_b());
        let host = ts.take_shared_by_id<$Host>(ids.storage);
        let node = ts.take_shared_by_id<NetworkNode>(node_id);
        let mut owner = ts.take_shared_by_id<Character>(if (is_primary) ids.source_owner else ids.destination_owner);
        let ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(node.owner_cap_id());
        grant_ids.push_back(host.grant_network_binding_change(&node, &mut owner, ticket, terms, EXPIRES_AT_MS, clock, ts.ctx()));
        ts::return_shared(host);
        ts::return_shared(node);
        ts::return_shared(owner);
    });

    ts.next_tx(STORAGE_WALLET);
    let mut host = ts.take_shared_by_id<$Host>(ids.storage);
    let mut requester = ts.take_shared_by_id<Character>(ids.storage_owner);
    let mut source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let mut destination = ts.take_shared_by_id<NetworkNode>(ids.destination);
    let mut source_owner = ts.take_shared_by_id<Character>(ids.source_owner);
    let mut destination_owner = ts.take_shared_by_id<Character>(ids.destination_owner);
    let registry = ts.take_shared<ServerAddressRegistry>();
    let source_grant = ts.take_shared_by_id<NetworkBindingGrant>(*grant_ids.borrow(0));
    let destination_grant = ts.take_shared_by_id<NetworkBindingGrant>(*grant_ids.borrow(1));
    let from = $authorize(source_grant, &host, &source, &mut source_owner,
        ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(source.owner_cap_id()),
        proof_bytes(ids, ids.source, &terms, RANGE_METERS, x"00"), &registry, clock, ts.ctx());
    let to = $authorize(destination_grant, &host, &destination, &mut destination_owner,
        ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(destination.owner_cap_id()),
        proof_bytes(ids, ids.destination, &terms, RANGE_METERS, x"00"), &registry, clock, ts.ctx());
    let ticket = ts::receiving_ticket_by_id<OwnerCap<$Host>>(host.owner_cap_id());
    let (cap, receipt) = requester.borrow_owner_cap(ticket, ts.ctx());
    if (attach) {
        host.attach_additional_network_node(&requester, &cap, &receipt, &mut source, &mut destination,
            &source_owner, &destination_owner, from, to, ts.ctx());
    } else {
        host.detach_additional_network_node(&requester, &cap, &receipt, &mut source, &mut destination,
            &source_owner, &destination_owner, from, to, ts.ctx());
    };
    requester.return_owner_cap(cap, receipt);
    assert_eq!(*host.energy_source_id(), option::some(ids.source));
    assert_eq!(host.network_binding_revision(), if (attach) 1 else 2);
    assert_eq!(host.additional_network_node_ids(), if (attach) vector[ids.destination] else vector[]);
    assert!(source.is_assembly_connected(ids.storage) && !destination.is_assembly_connected(ids.storage));
    assert_eq!(test_helpers::has_additional_binding_source(&source, ids.storage), attach);
    assert_eq!(destination.additional_binding_assemblies().contains(&ids.storage), attach);
    assert_eq!(host.id(), ids.storage);
    ts::return_shared(host);
    ts::return_shared(source);
    ts::return_shared(destination);
    ts::return_shared(requester);
    ts::return_shared(source_owner);
    ts::return_shared(destination_owner);
    ts::return_shared(registry);
}

#[test]
fun turret_additional_binding_keeps_its_primary_power_and_native_identity() {
    assert!(turret::is_additional_network_binding_supported());
    let (mut ts, mut ids, clock) = setup();
    anchor_additional_binding_test_host(&mut ts, &mut ids, true);
    vector[true, false].do!(|attach| change_additional_binding!<Turret>(&mut ts, &ids, &clock, attach,
        |grant, host, node, owner, ticket, proof, registry, clock, ctx|
            turret::authorize_network_binding_change_for_testing(grant, host, node, owner, ticket, proof, registry, clock, ctx)));
    clock.destroy_for_testing();
    ts.end();
}

#[test]
fun industry_host_additional_binding_keeps_its_primary_power_and_native_identity() {
    assert!(assembly::is_additional_network_binding_supported());
    let (mut ts, mut ids, clock) = setup();
    anchor_additional_binding_test_host(&mut ts, &mut ids, false);
    vector[true, false].do!(|attach| change_additional_binding!<Assembly>(&mut ts, &ids, &clock, attach,
        |grant, host, node, owner, ticket, proof, registry, clock, ctx|
            assembly::authorize_network_binding_change_for_testing(grant, host, node, owner, ticket, proof, registry, clock, ctx)));
    clock.destroy_for_testing();
    ts.end();
}

fun setup_with_source_owner(owned_by_requester: bool): (ts::Scenario, Fixture, Clock) {
    let mut ts = ts::begin(governor());
    test_helpers::setup_world(&mut ts);
    test_helpers::authorize_assembly_family<Turret, turret::NetworkBindingKey, turret::AssemblyWitness>(&mut ts);
    test_helpers::configure_assembly_energy(&mut ts);
    test_helpers::register_server_address(&mut ts);

    ts.next_tx(admin());
    let mut registry = ts.take_shared<ObjectRegistry>();
    let acl = ts.take_shared<AdminACL>();
    let storage_owner = create_character(&mut registry, &acl, 100, STORAGE_WALLET, ts.ctx());
    let source_owner = if (owned_by_requester) {
        storage_owner
    } else {
        create_character(&mut registry, &acl, 101, user_a(), ts.ctx())
    };
    let destination_owner = create_character(&mut registry, &acl, 102, user_b(), ts.ctx());
    ts::return_shared(registry);
    ts::return_shared(acl);

    ts.next_tx(admin());
    let mut registry = ts.take_shared<ObjectRegistry>();
    let acl = ts.take_shared<AdminACL>();
    let storage_character = ts.take_shared_by_id<Character>(storage_owner);
    let destination_character = ts.take_shared_by_id<Character>(destination_owner);
    let mut source = if (owned_by_requester) {
        create_node(&mut registry, &acl, &storage_character, SOURCE_NODE_ITEM_ID, SOURCE_HASH, ts.ctx())
    } else {
        let source_character = ts.take_shared_by_id<Character>(source_owner);
        let node = create_node(&mut registry, &acl, &source_character, SOURCE_NODE_ITEM_ID, SOURCE_HASH, ts.ctx());
        ts::return_shared(source_character);
        node
    };
    let destination = create_node(
        &mut registry, &acl, &destination_character, DESTINATION_NODE_ITEM_ID, DESTINATION_HASH, ts.ctx(),
    );
    let storage = storage_unit::anchor(
        &mut registry, &mut source, &storage_character, &acl, STORAGE_ITEM_ID, test_helpers::assembly_type_1(),
        100_000, STORAGE_HASH, ts.ctx(),
    );
    let ids = Fixture {
        storage: storage.id(), storage_owner, storage_cap: storage.owner_cap_id(),
        source: source.id(), source_owner, destination: destination.id(), destination_owner,
    };
    storage.share_storage_unit(&acl, ts.ctx());
    source.share_network_node(&acl, ts.ctx());
    destination.share_network_node(&acl, ts.ctx());
    ts::return_shared(storage_character);
    ts::return_shared(destination_character);
    ts::return_shared(registry);
    ts::return_shared(acl);
    let clock = clock::create_for_testing(ts.ctx());
    (ts, ids, clock)
}

fun create_character(
    registry: &mut ObjectRegistry, acl: &AdminACL, item: u32, wallet: address, ctx: &mut TxContext,
): ID {
    let character = character::create_character(registry, acl, item, tenant(), 100, wallet, b"owner".to_string(), ctx);
    let id = character.id();
    character.share_character(acl, ctx);
    id
}

fun create_node(
    registry: &mut ObjectRegistry, acl: &AdminACL, owner: &Character, item: u64, hash: vector<u8>,
    ctx: &mut TxContext,
): NetworkNode {
    network_node::anchor(registry, owner, acl, item, 111000, hash, 1000, 3_600_000, 100, ctx)
}

fun make_change(
    ts: &mut ts::Scenario, ids: &Fixture, operation: vector<u8>, from: Option<ID>, to: Option<ID>,
): NetworkBindingChange {
    make_binding_change(ts, ids, operation, from, to, option::none())
}

fun make_binding_change(
    ts: &mut ts::Scenario, ids: &Fixture, operation: vector<u8>, from: Option<ID>, to: Option<ID>,
    additional: Option<bool>,
): NetworkBindingChange {
    ts.next_tx(STORAGE_WALLET);
    let storage = ts.take_shared_by_id<StorageUnit>(ids.storage);
    let owner = ts.take_shared_by_id<Character>(ids.storage_owner);
    let source = from.map!(|id| {
        let node = ts.take_shared_by_id<NetworkNode>(id);
        let endpoint = storage_unit::network_binding_endpoint(&node);
        ts::return_shared(node);
        endpoint
    });
    let destination = to.map!(|id| {
        let node = ts.take_shared_by_id<NetworkNode>(id);
        let endpoint = storage_unit::network_binding_endpoint(&node);
        ts::return_shared(node);
        endpoint
    });
    let change = if (additional.is_some()) {
        storage.new_additional_network_binding_change(
            &owner, operation, source, destination, SOLAR_SYSTEM_ID, additional.destroy_some(),
        )
    } else {
        storage.new_network_binding_change(&owner, operation, source, destination, SOLAR_SYSTEM_ID)
    };
    ts::return_shared(storage);
    ts::return_shared(owner);
    change
}

fun grant(
    ts: &mut ts::Scenario, ids: &Fixture, node_id: ID, sender: address, alternate_cap: Option<ID>,
    change: NetworkBindingChange, clock: &Clock,
): ID {
    ts.next_tx(sender);
    let node = ts.take_shared_by_id<NetworkNode>(node_id);
    let issuer_id = if (node_id == ids.source) ids.source_owner else ids.destination_owner;
    let mut issuer = ts.take_shared_by_id<Character>(issuer_id);
    let storage = ts.take_shared_by_id<StorageUnit>(ids.storage);
    let cap_id = alternate_cap.destroy_with_default(node.owner_cap_id());
    let ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(cap_id);
    let grant_id = storage.grant_network_binding_change(&node, &mut issuer, ticket, change, EXPIRES_AT_MS, clock, ts.ctx());
    ts::return_shared(storage);
    ts::return_shared(node);
    ts::return_shared(issuer);
    grant_id
}

fun authorization(
    ts: &mut ts::Scenario, ids: &Fixture, storage: &StorageUnit, node: &NetworkNode, grant_id: ID,
    change: &NetworkBindingChange, distance: u64, registry: &ServerAddressRegistry, clock: &Clock,
): (NetworkBindingAuthorization, Character) {
    let source = node.id() == ids.source;
    let mut issuer = ts.take_shared_by_id<Character>(if (source) ids.source_owner else ids.destination_owner);
    let ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(node.owner_cap_id());
    let grant = ts.take_shared_by_id<NetworkBindingGrant>(grant_id);
    let proof = proof_bytes(ids, node.id(), change, distance, x"00");
    let authorization = storage_unit::authorize_network_binding_change_for_testing(
        grant, storage, node, &mut issuer, ticket, proof, registry, clock, ts.ctx(),
    );
    (authorization, issuer)
}

fun proof_bytes(
    ids: &Fixture, node: ID, change: &NetworkBindingChange, distance: u64, signature: vector<u8>,
): vector<u8> {
    bcs::to_bytes(&location::create_location_proof(
        server_admin(), STORAGE_WALLET, ids.storage, STORAGE_HASH, node,
        if (node == ids.source) SOURCE_HASH else DESTINATION_HASH, distance,
        storage_unit::network_binding_proof_data(change), EXPIRES_AT_MS * 2, signature,
    ))
}

fun delink(
    ts: &mut ts::Scenario, ids: &Fixture, grant_id: ID, change: &NetworkBindingChange, distance: u64, clock: &Clock,
) {
    ts.next_tx(STORAGE_WALLET);
    let mut storage = ts.take_shared_by_id<StorageUnit>(ids.storage);
    let mut source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let mut owner = ts.take_shared_by_id<Character>(ids.storage_owner);
    let registry = ts.take_shared<ServerAddressRegistry>();
    let ticket = ts::receiving_ticket_by_id<OwnerCap<StorageUnit>>(ids.storage_cap);
    let (authorization, issuer) = authorization(ts, ids, &storage, &source, grant_id, change, distance, &registry, clock);
    let (cap, receipt) = owner.borrow_owner_cap(ticket, ts.ctx());
    storage.delink_network_node(&owner, &cap, &receipt, &mut source, &issuer, authorization, ts.ctx());
    owner.return_owner_cap(cap, receipt);
    ts::return_shared(storage);
    ts::return_shared(source);
    ts::return_shared(owner);
    ts::return_shared(issuer);
    ts::return_shared(registry);
}

fun link(
    ts: &mut ts::Scenario, ids: &Fixture, node_id: ID, grant_id: ID, change: &NetworkBindingChange, clock: &Clock,
) {
    ts.next_tx(STORAGE_WALLET);
    let mut storage = ts.take_shared_by_id<StorageUnit>(ids.storage);
    let mut destination = ts.take_shared_by_id<NetworkNode>(node_id);
    let mut owner = ts.take_shared_by_id<Character>(ids.storage_owner);
    let registry = ts.take_shared<ServerAddressRegistry>();
    let energy = ts.take_shared<EnergyConfig>();
    let ticket = ts::receiving_ticket_by_id<OwnerCap<StorageUnit>>(ids.storage_cap);
    let (authorization, issuer) = authorization(
        ts, ids, &storage, &destination, grant_id, change, RANGE_METERS, &registry, clock,
    );
    let (cap, receipt) = owner.borrow_owner_cap(ticket, ts.ctx());
    storage.link_network_node(&owner, &cap, &receipt, &mut destination, &issuer, authorization, &energy, ts.ctx());
    owner.return_owner_cap(cap, receipt);
    ts::return_shared(storage);
    ts::return_shared(destination);
    ts::return_shared(owner);
    ts::return_shared(issuer);
    ts::return_shared(registry);
    ts::return_shared(energy);
}

fun relink(
    ts: &mut ts::Scenario, ids: &Fixture, source_grant: ID, destination_grant: ID,
    source_change: &NetworkBindingChange, destination_change: &NetworkBindingChange, clock: &Clock,
) {
    apply_two_node_change(ts, ids, source_grant, destination_grant, source_change, destination_change, option::none(), clock);
}

fun apply_two_node_change(
    ts: &mut ts::Scenario, ids: &Fixture, source_grant: ID, destination_grant: ID,
    source_change: &NetworkBindingChange, destination_change: &NetworkBindingChange, additional: Option<bool>,
    clock: &Clock,
) {
    ts.next_tx(STORAGE_WALLET);
    let mut storage = ts.take_shared_by_id<StorageUnit>(ids.storage);
    let mut source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let mut destination = ts.take_shared_by_id<NetworkNode>(ids.destination);
    let mut owner = ts.take_shared_by_id<Character>(ids.storage_owner);
    let registry = ts.take_shared<ServerAddressRegistry>();
    let energy = ts.take_shared<EnergyConfig>();
    let ticket = ts::receiving_ticket_by_id<OwnerCap<StorageUnit>>(ids.storage_cap);
    let (from, source_owner) = authorization(
        ts, ids, &storage, &source, source_grant, source_change, RANGE_METERS, &registry, clock,
    );
    let (to, destination_owner) = authorization(
        ts, ids, &storage, &destination, destination_grant, destination_change, RANGE_METERS, &registry, clock,
    );
    let (cap, receipt) = owner.borrow_owner_cap(ticket, ts.ctx());
    if (additional.is_none()) {
        storage.relink_network_node(
            &owner, &cap, &receipt, &mut source, &mut destination, &source_owner, &destination_owner,
            from, to, &energy, ts.ctx(),
        );
    } else if (additional.destroy_some()) {
        storage.attach_additional_network_node(
            &owner, &cap, &receipt, &mut source, &mut destination, &source_owner, &destination_owner,
            from, to, ts.ctx(),
        );
    } else {
        storage.detach_additional_network_node(
            &owner, &cap, &receipt, &mut source, &mut destination, &source_owner, &destination_owner,
            from, to, ts.ctx(),
        );
    };
    owner.return_owner_cap(cap, receipt);
    ts::return_shared(storage);
    ts::return_shared(source);
    ts::return_shared(destination);
    ts::return_shared(owner);
    ts::return_shared(source_owner);
    ts::return_shared(destination_owner);
    ts::return_shared(registry);
    ts::return_shared(energy);
}

fun assert_binding(ts: &mut ts::Scenario, ids: &Fixture, node: Option<ID>, revision: u64) {
    ts.next_tx(STORAGE_WALLET);
    let storage = ts.take_shared_by_id<StorageUnit>(ids.storage);
    let source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let destination = ts.take_shared_by_id<NetworkNode>(ids.destination);
    assert_eq!(*storage.energy_source_id(), node);
    assert_eq!(storage.network_binding_revision(), revision);
    assert_eq!(source.is_assembly_connected(ids.storage), node == option::some(ids.source));
    assert_eq!(destination.is_assembly_connected(ids.storage), node == option::some(ids.destination));
    storage.status().assert_anchored();
    assert!(!storage.status().is_online());
    assert_eq!(storage.owner_cap_id(), ids.storage_cap);
    assert_eq!(storage.location().hash(), STORAGE_HASH);
    assert_eq!(storage.inventory_keys(), vector[ids.storage_cap, storage.open_storage_key()]);
    ts::return_shared(storage);
    ts::return_shared(source);
    ts::return_shared(destination);
}

fun additional_change(
    ts: &mut ts::Scenario, ids: &Fixture, operation: vector<u8>, attach: bool, clock: &Clock,
): (NetworkBindingChange, ID, ID) {
    let change = make_binding_change(
        ts, ids, operation, option::some(ids.source), option::some(ids.destination), option::some(attach),
    );
    let source_grant = grant(ts, ids, ids.source, user_a(), option::none(), change, clock);
    let destination_grant = grant(ts, ids, ids.destination, user_b(), option::none(), change, clock);
    (change, source_grant, destination_grant)
}

fun assert_additional_binding(ts: &mut ts::Scenario, ids: &Fixture, expected: vector<ID>, revision: u64) {
    assert_binding(ts, ids, option::some(ids.source), revision);
    ts.next_tx(STORAGE_WALLET);
    let storage = ts.take_shared_by_id<StorageUnit>(ids.storage);
    let source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let destination = ts.take_shared_by_id<NetworkNode>(ids.destination);
    assert_eq!(storage.additional_network_node_ids(), expected);
    let linked = expected.contains(&ids.destination);
    assert_eq!(destination.additional_binding_assemblies(), if (linked) vector[ids.storage] else vector[]);
    assert_eq!(test_helpers::has_additional_binding_source(&source, ids.storage), !expected.is_empty());
    let primary_connection = storage.resource_connection(&source);
    let (primary_node_id, primary_assembly_id) = network_node::resource_connection_endpoints(&primary_connection);
    assert_eq!(primary_node_id, ids.source);
    assert_eq!(primary_assembly_id, ids.storage);
    if (linked) {
        let additional_connection = storage.resource_connection(&destination);
        let (additional_node_id, additional_assembly_id) =
            network_node::resource_connection_endpoints(&additional_connection);
        assert_eq!(additional_node_id, ids.destination);
        assert_eq!(additional_assembly_id, ids.storage);
    };
    ts::return_shared(storage);
    ts::return_shared(source);
    ts::return_shared(destination);
}

fun create_second_destination(ts: &mut ts::Scenario, ids: &Fixture): ID {
    ts.next_tx(admin());
    let mut registry = ts.take_shared<ObjectRegistry>();
    let acl = ts.take_shared<AdminACL>();
    let owner = ts.take_shared_by_id<Character>(ids.destination_owner);
    let node = create_node(&mut registry, &acl, &owner, DESTINATION_NODE_ITEM_ID + 1, DESTINATION_HASH, ts.ctx());
    let id = node.id();
    node.share_network_node(&acl, ts.ctx());
    ts::return_shared(registry);
    ts::return_shared(acl);
    ts::return_shared(owner);
    id
}

#[test]
fun multiple_additional_network_bindings_preserve_stock_power_and_can_be_removed_independently() {
    let (mut ts, mut ids, clock) = setup();
    let first_destination = ids.destination;
    let second_destination = create_second_destination(&mut ts, &ids);
    let (attach, source_grant, destination_grant) = additional_change(&mut ts, &ids, FIRST_OPERATION, true, &clock);
    apply_two_node_change(&mut ts, &ids, source_grant, destination_grant, &attach, &attach, option::some(true), &clock);
    assert_additional_binding(&mut ts, &ids, vector[first_destination], 1);

    ids.destination = second_destination;
    let (attach, source_grant, destination_grant) = additional_change(&mut ts, &ids, SECOND_OPERATION, true, &clock);
    apply_two_node_change(&mut ts, &ids, source_grant, destination_grant, &attach, &attach, option::some(true), &clock);
    assert_additional_binding(&mut ts, &ids, vector[first_destination, second_destination], 2);

    ids.destination = first_destination;
    let (detach, source_grant, destination_grant) = additional_change(&mut ts, &ids, THIRD_OPERATION, false, &clock);
    apply_two_node_change(&mut ts, &ids, source_grant, destination_grant, &detach, &detach, option::some(false), &clock);
    assert_additional_binding(&mut ts, &ids, vector[second_destination], 3);

    ids.destination = second_destination;
    let (detach, source_grant, destination_grant) = additional_change(&mut ts, &ids, FOURTH_OPERATION, false, &clock);
    apply_two_node_change(&mut ts, &ids, source_grant, destination_grant, &detach, &detach, option::some(false), &clock);
    assert_additional_binding(&mut ts, &ids, vector[], 4);
    clock.destroy_for_testing();
    ts.end();
}

#[test, expected_failure(abort_code = network_node::EResourceConnection)]
fun shared_storage_binding_does_not_open_a_direct_resource_connection() {
    let (mut ts, ids, clock) = setup();
    let (attach, source_grant, destination_grant) = additional_change(&mut ts, &ids, FIRST_OPERATION, true, &clock);
    apply_two_node_change(&mut ts, &ids, source_grant, destination_grant, &attach, &attach, option::some(true), &clock);
    assert_additional_binding(&mut ts, &ids, vector[ids.destination], 1);

    ts.next_tx(STORAGE_WALLET);
    let source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let destination = ts.take_shared_by_id<NetworkNode>(ids.destination);
    network_node::direct_resource_connection(&source, &destination);
    ts::return_shared(source);
    ts::return_shared(destination);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
#[expected_failure(abort_code = network_node::EAdditionalNetworkBindings)]
fun additional_network_binding_fences_retirement_of_primary_node() {
    let (mut ts, ids, clock) = setup();
    let (attach, source_grant, destination_grant) = additional_change(&mut ts, &ids, FIRST_OPERATION, true, &clock);
    apply_two_node_change(&mut ts, &ids, source_grant, destination_grant, &attach, &attach, option::some(true), &clock);
    ts.next_tx(admin());
    let mut node = ts.take_shared_by_id<NetworkNode>(ids.source);
    let acl = ts.take_shared<AdminACL>();
    node.unanchor(&acl, ts.ctx()).destroy_orphaned_assemblies();
    ts::return_shared(node);
    ts::return_shared(acl);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
#[expected_failure(abort_code = storage_unit::ENetworkBindingGrantMismatch)]
fun additional_network_binding_grants_cannot_relink_stock_power() {
    let (mut ts, ids, clock) = setup();
    let (attach, source_grant, destination_grant) = additional_change(&mut ts, &ids, FIRST_OPERATION, true, &clock);
    relink(&mut ts, &ids, source_grant, destination_grant, &attach, &attach, &clock);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
fun three_owners_relink_in_one_binding_revision() {
    let (mut ts, ids, clock) = setup();
    let change = make_change(&mut ts, &ids, FIRST_OPERATION, option::some(ids.source), option::some(ids.destination));
    let source_grant = grant(&mut ts, &ids, ids.source, user_a(), option::none(), change, &clock);
    assert_binding(&mut ts, &ids, option::some(ids.source), 0);
    let destination_grant = grant(&mut ts, &ids, ids.destination, user_b(), option::none(), change, &clock);
    assert_binding(&mut ts, &ids, option::some(ids.source), 0);
    relink(&mut ts, &ids, source_grant, destination_grant, &change, &change, &clock);
    assert_binding(&mut ts, &ids, option::some(ids.destination), 1);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
fun delink_and_attach_use_independent_grants() {
    let (mut ts, ids, clock) = setup();
    let change = make_change(&mut ts, &ids, FIRST_OPERATION, option::some(ids.source), option::none());
    let source_grant = grant(&mut ts, &ids, ids.source, user_a(), option::none(), change, &clock);
    delink(&mut ts, &ids, source_grant, &change, RANGE_METERS, &clock);
    assert_binding(&mut ts, &ids, option::none(), 1);

    let change = make_change(&mut ts, &ids, SECOND_OPERATION, option::none(), option::some(ids.destination));
    let destination_grant = grant(&mut ts, &ids, ids.destination, user_b(), option::none(), change, &clock);
    link(&mut ts, &ids, ids.destination, destination_grant, &change, &clock);
    assert_binding(&mut ts, &ids, option::some(ids.destination), 2);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
fun same_owner_can_delink_with_a_separate_node_approval() {
    let (mut ts, ids, clock) = setup_with_source_owner(true);
    let change = make_change(&mut ts, &ids, FIRST_OPERATION, option::some(ids.source), option::none());
    let grant_id = grant(&mut ts, &ids, ids.source, STORAGE_WALLET, option::none(), change, &clock);
    assert_binding(&mut ts, &ids, option::some(ids.source), 0);

    ts.next_tx(STORAGE_WALLET);
    let mut storage = ts.take_shared_by_id<StorageUnit>(ids.storage);
    let mut source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let mut owner = ts.take_shared_by_id<Character>(ids.storage_owner);
    let registry = ts.take_shared<ServerAddressRegistry>();
    let approval = ts.take_shared_by_id<NetworkBindingGrant>(grant_id);
    let network_ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(source.owner_cap_id());
    let storage_ticket = ts::receiving_ticket_by_id<OwnerCap<StorageUnit>>(ids.storage_cap);
    let proof = proof_bytes(&ids, ids.source, &change, RANGE_METERS, x"00");
    let authorization = storage_unit::authorize_network_binding_change_for_testing(
        approval, &storage, &source, &mut owner, network_ticket, proof, &registry, &clock, ts.ctx(),
    );
    let (cap, receipt) = owner.borrow_owner_cap(storage_ticket, ts.ctx());
    storage.delink_network_node(&owner, &cap, &receipt, &mut source, &owner, authorization, ts.ctx());
    owner.return_owner_cap(cap, receipt);
    ts::return_shared(storage);
    ts::return_shared(source);
    ts::return_shared(owner);
    ts::return_shared(registry);

    assert_binding(&mut ts, &ids, option::none(), 1);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
#[expected_failure(abort_code = location::ESignatureVerificationFailed)]
fun production_authorization_rejects_an_invalid_distance_signature() {
    let (mut ts, ids, clock) = setup();
    let change = make_change(&mut ts, &ids, FIRST_OPERATION, option::some(ids.source), option::none());
    let grant_id = grant(&mut ts, &ids, ids.source, user_a(), option::none(), change, &clock);

    ts.next_tx(STORAGE_WALLET);
    let mut storage = ts.take_shared_by_id<StorageUnit>(ids.storage);
    let mut source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let mut issuer = ts.take_shared_by_id<Character>(ids.source_owner);
    let mut owner = ts.take_shared_by_id<Character>(ids.storage_owner);
    let registry = ts.take_shared<ServerAddressRegistry>();
    let approval = ts.take_shared_by_id<NetworkBindingGrant>(grant_id);
    let network_ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(source.owner_cap_id());
    let storage_ticket = ts::receiving_ticket_by_id<OwnerCap<StorageUnit>>(ids.storage_cap);
    let proof = proof_bytes(&ids, ids.source, &change, RANGE_METERS, vector::tabulate!(97, |_| 0));
    let authorization = storage_unit::authorize_network_binding_change(
        approval, &storage, &source, &mut issuer, network_ticket, proof, &registry, &clock, ts.ctx(),
    );
    let (cap, receipt) = owner.borrow_owner_cap(storage_ticket, ts.ctx());
    storage.delink_network_node(&owner, &cap, &receipt, &mut source, &issuer, authorization, ts.ctx());
    owner.return_owner_cap(cap, receipt);
    ts::return_shared(storage);
    ts::return_shared(source);
    ts::return_shared(issuer);
    ts::return_shared(owner);
    ts::return_shared(registry);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
#[expected_failure(abort_code = storage_unit::ENetworkBindingGrantMismatch)]
fun relink_rejects_grants_for_different_operations() {
    let (mut ts, ids, clock) = setup();
    let from = make_change(&mut ts, &ids, FIRST_OPERATION, option::some(ids.source), option::some(ids.destination));
    let to = make_change(&mut ts, &ids, SECOND_OPERATION, option::some(ids.source), option::some(ids.destination));
    let source_grant = grant(&mut ts, &ids, ids.source, user_a(), option::none(), from, &clock);
    let destination_grant = grant(&mut ts, &ids, ids.destination, user_b(), option::none(), to, &clock);
    relink(&mut ts, &ids, source_grant, destination_grant, &from, &to, &clock);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
#[expected_failure(abort_code = storage_unit::ENetworkBindingOwnerMismatch)]
fun owner_cannot_issue_a_grant_with_same_target_duplicate_cap() {
    let (mut ts, ids, clock) = setup();
    ts.next_tx(admin());
    let acl = ts.take_shared<AdminACL>();
    let duplicate = access::create_owner_cap_by_id<NetworkNode>(ids.source, &acl, ts.ctx());
    let duplicate_cap_id = object::id(&duplicate);
    access::transfer_owner_cap(duplicate, ids.source_owner.to_address());
    ts::return_shared(acl);

    let change = make_change(&mut ts, &ids, FIRST_OPERATION, option::some(ids.source), option::none());
    grant(&mut ts, &ids, ids.source, user_a(), option::some(duplicate_cap_id), change, &clock);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
#[expected_failure(abort_code = character::ESenderCannotAccessCharacter)]
fun sponsor_cannot_issue_a_grant_for_node_owner() {
    let (mut ts, ids, clock) = setup();
    let change = make_change(&mut ts, &ids, FIRST_OPERATION, option::some(ids.source), option::none());
    grant(&mut ts, &ids, ids.source, admin(), option::none(), change, &clock);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
#[expected_failure(abort_code = storage_unit::ENetworkBindingGrantExpired)]
fun expired_grant_cannot_authorize_delink() {
    let (mut ts, ids, mut clock) = setup();
    let change = make_change(&mut ts, &ids, FIRST_OPERATION, option::some(ids.source), option::none());
    let source_grant = grant(&mut ts, &ids, ids.source, user_a(), option::none(), change, &clock);
    clock.set_for_testing(EXPIRES_AT_MS + 1);
    delink(&mut ts, &ids, source_grant, &change, RANGE_METERS, &clock);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
#[expected_failure(abort_code = storage_unit::EInvalidNetworkBinding)]
fun stale_grant_cannot_authorize_when_original_node_is_restored() {
    let (mut ts, ids, clock) = setup();
    let stale_change = make_change(&mut ts, &ids, FIRST_OPERATION, option::some(ids.source), option::none());
    let stale_grant = grant(&mut ts, &ids, ids.source, user_a(), option::none(), stale_change, &clock);
    let change = make_change(&mut ts, &ids, SECOND_OPERATION, option::some(ids.source), option::none());
    let current_grant = grant(&mut ts, &ids, ids.source, user_a(), option::none(), change, &clock);
    delink(&mut ts, &ids, current_grant, &change, RANGE_METERS, &clock);

    let change = make_change(&mut ts, &ids, THIRD_OPERATION, option::none(), option::some(ids.source));
    let link_grant = grant(&mut ts, &ids, ids.source, user_a(), option::none(), change, &clock);
    link(&mut ts, &ids, ids.source, link_grant, &change, &clock);
    assert_binding(&mut ts, &ids, option::some(ids.source), 2);
    delink(&mut ts, &ids, stale_grant, &stale_change, RANGE_METERS, &clock);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
#[expected_failure(abort_code = storage_unit::ENetworkBindingOwnerMismatch)]
fun grant_cannot_authorize_after_exact_cap_transfers_away_and_back() {
    let (mut ts, ids, clock) = setup();
    let change = make_change(&mut ts, &ids, FIRST_OPERATION, option::some(ids.source), option::none());
    let source_grant = grant(&mut ts, &ids, ids.source, user_a(), option::none(), change, &clock);

    ts.next_tx(user_a());
    let node = ts.take_shared_by_id<NetworkNode>(ids.source);
    let mut issuer = ts.take_shared_by_id<Character>(ids.source_owner);
    let cap_id = node.owner_cap_id();
    let (cap, receipt) = issuer.borrow_owner_cap(ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(cap_id), ts.ctx());
    access::transfer_owner_cap_with_receipt(cap, receipt, user_b(), ts.ctx());
    ts::return_shared(node);
    ts::return_shared(issuer);

    ts.next_tx(user_b());
    let cap = ts.take_from_sender_by_id<OwnerCap<NetworkNode>>(cap_id);
    access::transfer_owner_cap(cap, ids.source_owner.to_address());

    delink(&mut ts, &ids, source_grant, &change, RANGE_METERS, &clock);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
fun node_owner_can_revoke_an_unused_grant() {
    let (mut ts, ids, clock) = setup();
    let change = make_change(&mut ts, &ids, FIRST_OPERATION, option::some(ids.source), option::none());
    let source_grant = grant(&mut ts, &ids, ids.source, user_a(), option::none(), change, &clock);

    ts.next_tx(user_a());
    let owner = ts.take_shared_by_id<Character>(ids.source_owner);
    let approval = ts.take_shared_by_id<NetworkBindingGrant>(source_grant);
    storage_unit::revoke_network_binding_grant(approval, &owner, ts.ctx());
    ts::return_shared(owner);

    assert_binding(&mut ts, &ids, option::some(ids.source), 0);
    assert!(ts::most_recent_id_shared<NetworkBindingGrant>().is_none());
    clock.destroy_for_testing();
    ts.end();
}

#[test]
#[expected_failure(abort_code = location::EOutOfRange)]
fun approved_delink_rejects_distance_over_limit() {
    let (mut ts, ids, clock) = setup();
    let change = make_change(&mut ts, &ids, FIRST_OPERATION, option::some(ids.source), option::none());
    let source_grant = grant(&mut ts, &ids, ids.source, user_a(), option::none(), change, &clock);
    delink(&mut ts, &ids, source_grant, &change, RANGE_METERS + 1, &clock);
    clock.destroy_for_testing();
    ts.end();
}
