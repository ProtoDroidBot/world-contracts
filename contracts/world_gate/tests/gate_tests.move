#[test_only]
module world_gate::gate_tests;

use std::{bcs, string::utf8, unit_test::assert_eq};
use sui::{clock::{Self, Clock}, test_scenario as ts};
use world::{
    access::{Self, AdminACL, OwnerCap, ServerAddressRegistry},
    character::{Self, Character},
    energy::EnergyConfig,
    location::{Self, LocationRegistry},
    network_node::{Self, NetworkNode},
    object_registry::{Self, ObjectRegistry},
    storage_unit::{Self, NetworkBindingAuthorization, NetworkBindingChange, NetworkBindingEndpoint, NetworkBindingGrant},
    test_helpers::{Self, admin, governor, server_admin, tenant, user_a, user_b}
};
use world_gate::gate::{Self, Gate, GateConfig, JumpPermit};

// Gate constants
const GATE_TYPE_ID_1: u64 = 8888;
const GATE_TYPE_ID_2: u64 = 8889;
const GATE_ITEM_ID_1: u64 = 7001;
const GATE_ITEM_ID_2: u64 = 7002;

// TODO: Move to test_helpers
// Network node constants
const MS_PER_SECOND: u64 = 1000;
const NWN_TYPE_ID: u64 = 111000;
const NWN_ITEM_ID: u64 = 5000;
const FUEL_MAX_CAPACITY: u64 = 1000;
const FUEL_BURN_RATE_IN_MS: u64 = 3600 * MS_PER_SECOND;
const MAX_PRODUCTION: u64 = 100;
const FUEL_TYPE_ID: u64 = 1;
const FUEL_VOLUME: u64 = 10;
const DESTINATION_NODE_ITEM_ID: u64 = 5001;
const POWER_SOURCE_OWNER: address = @0xe;
const POWER_GRANT_EXPIRES_MS: u64 = 10_000;
const POWER_RELINK_ID: vector<u8> = x"11111111111111111111111111111111";
const POWER_DELINK_ID: vector<u8> = x"22222222222222222222222222222222";
const POWER_LINK_ID: vector<u8> = x"33333333333333333333333333333333";

// Mock extension witness types
public struct GateAuth has drop {}
public struct WrongGateAuth has drop {}

/// TODO: Simulate a builder rule: submit a corpse, receive a ticket.
/// In tests, this just issues a ticket to `character.character_address()` via extension logic.
public fun claim_ticket(
    gate_a: &Gate,
    gate_b: &Gate,
    character: &Character,
    expires_at_timestamp_ms: u64,
    ctx: &mut TxContext,
) {
    // todo: add some requirements to claim a ticket
    gate::issue_jump_permit<GateAuth>(
        gate_a,
        gate_b,
        character,
        GateAuth {},
        expires_at_timestamp_ms,
        ctx,
    );
}

fun setup(ts: &mut ts::Scenario) {
    test_helpers::setup_world(ts);
    test_helpers::authorize_assembly_family<Gate, gate::NetworkBindingKey, gate::AssemblyWitness>(ts);
    test_helpers::configure_fuel(ts);
    test_helpers::configure_assembly_energy(ts);
    test_helpers::register_server_address(ts);

    ts::next_tx(ts, governor());
    gate::init_for_testing(ts.ctx());

    // Configure max distance for our gate type
    ts::next_tx(ts, admin());
    {
        let admin_acl = ts::take_shared<AdminACL>(ts);
        let mut gate_config = ts::take_shared<GateConfig>(ts);
        gate::set_max_distance(
            &mut gate_config,
            &admin_acl,
            GATE_TYPE_ID_1,
            1_000_000_000,
            ts.ctx(),
        );
        ts::return_shared(gate_config);
        ts::return_shared(admin_acl);
    };
}

#[test]
#[expected_failure(abort_code = access::EAssemblyFamilyUnauthorized)]
fun authorized_sponsor_cannot_claim_a_gate_with_an_unregistered_witness() {
    let mut ts = ts::begin(governor());
    test_helpers::setup_world(&mut ts);
    test_helpers::authorize_assembly_family<Gate, gate::NetworkBindingKey, gate::AssemblyWitness>(&mut ts);

    ts.next_tx(admin());
    let acl = ts.take_shared<AdminACL>();
    let mut registry = ts.take_shared<ObjectRegistry>();
    let (_, _) = object_registry::borrow_assembly_registry<Gate, gate::NetworkBindingKey, WrongGateAuth>(
        &mut registry, test_helpers::in_game_id(GATE_ITEM_ID_1), &acl, WrongGateAuth {}, ts.ctx(),
    );
    ts::return_shared(registry);
    ts::return_shared(acl);
    ts.end();
}

fun create_character(ts: &mut ts::Scenario, user: address, item_id: u32): ID {
    ts::next_tx(ts, admin());
    let admin_acl = ts::take_shared<AdminACL>(ts);
    let mut registry = ts::take_shared<ObjectRegistry>(ts);
    let character = character::create_character(
        &mut registry,
        &admin_acl,
        item_id,
        tenant(),
        100,
        user,
        utf8(b"name"),
        ts.ctx(),
    );
    let character_id = object::id(&character);
    character.share_character(&admin_acl, ts.ctx());
    ts::return_shared(registry);
    ts::return_shared(admin_acl);
    character_id
}

fun create_network_node(ts: &mut ts::Scenario, character_id: ID): ID {
    create_network_node_with_item(ts, character_id, NWN_ITEM_ID)
}

fun create_network_node_with_item(ts: &mut ts::Scenario, character_id: ID, item_id: u64): ID {
    ts::next_tx(ts, admin());
    let mut registry = ts::take_shared<ObjectRegistry>(ts);
    let character = ts::take_shared_by_id<Character>(ts, character_id);
    let admin_acl = ts::take_shared<AdminACL>(ts);
    let nwn = network_node::anchor(
        &mut registry,
        &character,
        &admin_acl,
        item_id,
        NWN_TYPE_ID,
        test_helpers::get_verified_location_hash(),
        FUEL_MAX_CAPACITY,
        FUEL_BURN_RATE_IN_MS,
        MAX_PRODUCTION,
        ts.ctx(),
    );
    let nwn_id = object::id(&nwn);
    nwn.share_network_node(&admin_acl, ts.ctx());
    ts::return_shared(character);
    ts::return_shared(registry);
    ts::return_shared(admin_acl);
    nwn_id
}

fun create_gate(
    ts: &mut ts::Scenario,
    character_id: ID,
    nwn_id: ID,
    type_id: u64,
    item_id: u64,
): ID {
    ts::next_tx(ts, admin());
    let mut registry = ts::take_shared<ObjectRegistry>(ts);
    let mut nwn = ts::take_shared_by_id<NetworkNode>(ts, nwn_id);
    let character = ts::take_shared_by_id<Character>(ts, character_id);
    let admin_acl = ts::take_shared<AdminACL>(ts);
    let gate_obj = gate::anchor(
        &mut registry,
        &mut nwn,
        &character,
        &admin_acl,
        item_id,
        type_id,
        test_helpers::get_verified_location_hash(),
        ts.ctx(),
    );
    let gate_id = object::id(&gate_obj);
    gate_obj.share_gate(&admin_acl, ts.ctx());
    ts::return_shared(character);
    ts::return_shared(nwn);
    ts::return_shared(registry);
    ts::return_shared(admin_acl);
    gate_id
}

fun bring_network_node_online(ts: &mut ts::Scenario, character_id: ID, nwn_id: ID) {
    ts::next_tx(ts, user_a());
    {
        let clock = clock::create_for_testing(ts.ctx());
        let mut nwn = ts::take_shared_by_id<NetworkNode>(ts, nwn_id);
        let mut character = ts::take_shared_by_id<Character>(ts, character_id);
        let nwn_owner_cap_id = nwn.owner_cap_id();
        let nwn_ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(nwn_owner_cap_id);
        let (owner_cap, receipt) = character.borrow_owner_cap<NetworkNode>(nwn_ticket, ts.ctx());
        nwn.deposit_fuel_test(
            &owner_cap,
            FUEL_TYPE_ID,
            FUEL_VOLUME,
            10,
            &clock,
        );
        nwn.online(&owner_cap, &clock);
        character.return_owner_cap(owner_cap, receipt);
        ts::return_shared(nwn);
        ts::return_shared(character);
        clock.destroy_for_testing();
    };
}

fun link_and_online_gates(
    ts: &mut ts::Scenario,
    character_id: ID,
    nwn_id: ID,
    gate_a_id: ID,
    gate_b_id: ID,
) {
    ts::next_tx(ts, user_a());
    {
        let mut nwn = ts::take_shared_by_id<NetworkNode>(ts, nwn_id);
        let energy_config = ts::take_shared<EnergyConfig>(ts);
        let gate_config = ts::take_shared<GateConfig>(ts);
        let server_registry = ts::take_shared<ServerAddressRegistry>(ts);
        let admin_acl = ts::take_shared<AdminACL>(ts);
        let mut gate_a = ts::take_shared_by_id<Gate>(ts, gate_a_id);
        let mut gate_b = ts::take_shared_by_id<Gate>(ts, gate_b_id);
        let mut character = ts::take_shared_by_id<Character>(ts, character_id);

        let owner_cap_a_id = gate_a.owner_cap_id();
        let owner_cap_b_id = gate_b.owner_cap_id();
        let gate_a_ticket = ts::receiving_ticket_by_id<OwnerCap<Gate>>(owner_cap_a_id);
        let gate_b_ticket = ts::receiving_ticket_by_id<OwnerCap<Gate>>(owner_cap_b_id);
        let (owner_cap_a, receipt_a) = character.borrow_owner_cap<Gate>(gate_a_ticket, ts.ctx());
        let (owner_cap_b, receipt_b) = character.borrow_owner_cap<Gate>(gate_b_ticket, ts.ctx());

        let proof_bytes = distance_proof_bytes(
            gate_a_id,
            gate_b_id,
            0,
            user_a(),
            test_helpers::get_verified_location_hash(),
            test_helpers::get_verified_location_hash(),
        );
        gate_a.link_gates_for_testing(
            &mut gate_b,
            &gate_config,
            &server_registry,
            &admin_acl,
            &owner_cap_a,
            &owner_cap_b,
            proof_bytes,
            ts.ctx(),
        );

        gate_a.online(&mut nwn, &energy_config, &owner_cap_a);
        gate_b.online(&mut nwn, &energy_config, &owner_cap_b);

        character.return_owner_cap(owner_cap_a, receipt_a);
        character.return_owner_cap(owner_cap_b, receipt_b);
        ts::return_shared(character);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
        ts::return_shared(nwn);
        ts::return_shared(energy_config);
        ts::return_shared(gate_config);
        ts::return_shared(server_registry);
        ts::return_shared(admin_acl);
    };
}

fun authorize_gate_extension(ts: &mut ts::Scenario, character_id: ID, gate_id: ID) {
    ts::next_tx(ts, user_a());
    {
        let mut gate_obj = ts::take_shared_by_id<Gate>(ts, gate_id);
        let mut character = ts::take_shared_by_id<Character>(ts, character_id);
        let owner_cap_id = gate_obj.owner_cap_id();
        let gate_ticket = ts::receiving_ticket_by_id<OwnerCap<Gate>>(owner_cap_id);
        let (owner_cap, receipt) = character.borrow_owner_cap<Gate>(gate_ticket, ts.ctx());
        gate_obj.authorize_extension<GateAuth>(&owner_cap);
        character.return_owner_cap(owner_cap, receipt);
        ts::return_shared(character);
        ts::return_shared(gate_obj);
    };
}

fun distance_proof_bytes(
    source_id: ID,
    target_id: ID,
    distance: u64,
    player: address,
    source_hash: vector<u8>,
    target_hash: vector<u8>,
): vector<u8> {
    let proof = world::location::create_location_proof(
        server_admin(),
        player,
        source_id,
        source_hash,
        target_id,
        target_hash,
        distance,
        b"",
        0,
        x"00",
    );
    bcs::to_bytes(&proof)
}

public struct PowerBindingFixture has drop {
    gate: ID,
    travel_partner: ID,
    requester: ID,
    source: ID,
    source_owner: ID,
    destination: ID,
    destination_owner: ID,
}

fun setup_power_binding(ts: &mut ts::Scenario): PowerBindingFixture {
    setup(ts);
    let requester = create_character(ts, user_a(), 501);
    let source_owner = create_character(ts, POWER_SOURCE_OWNER, 502);
    let destination_owner = create_character(ts, user_b(), 503);
    let source = create_network_node(ts, source_owner);
    let destination = create_network_node_with_item(ts, destination_owner, DESTINATION_NODE_ITEM_ID);
    let gate = create_gate(ts, requester, source, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let travel_partner = create_gate(ts, requester, source, GATE_TYPE_ID_1, GATE_ITEM_ID_2);
    PowerBindingFixture { gate, travel_partner, requester, source, source_owner, destination, destination_owner }
}

fun relocate_power_binding_gate(ts: &mut ts::Scenario, gate_id: ID) {
    ts.next_tx(admin());
    let mut gate = ts.take_shared_by_id<Gate>(gate_id);
    let acl = ts.take_shared<AdminACL>();
    let mut registry = ts.take_shared<LocationRegistry>();
    gate.release_for_travel_relocation(&mut registry, &acl, 0, 1, ts.ctx());
    gate.anchor_after_travel_relocation(&mut registry, &acl, 1, 2,
        test_helpers::get_verified_location_hash(), 30000001, utf8(b"1"), utf8(b"2"), utf8(b"3"), ts.ctx());
    ts::return_shared(gate);
    ts::return_shared(registry);
    ts::return_shared(acl);
}

fun link_power_fixture_travel_route(ts: &mut ts::Scenario, fixture: &PowerBindingFixture): vector<u8> {
    ts.next_tx(user_a());
    let mut gate = ts.take_shared_by_id<Gate>(fixture.gate);
    let mut partner = ts.take_shared_by_id<Gate>(fixture.travel_partner);
    let mut requester = ts.take_shared_by_id<Character>(fixture.requester);
    let config = ts.take_shared<GateConfig>();
    let server = ts.take_shared<ServerAddressRegistry>();
    let acl = ts.take_shared<AdminACL>();
    let ticket = ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate.owner_cap_id());
    let partner_ticket = ts::receiving_ticket_by_id<OwnerCap<Gate>>(partner.owner_cap_id());
    let (cap, receipt) = requester.borrow_owner_cap(ticket, ts.ctx());
    let (partner_cap, partner_receipt) = requester.borrow_owner_cap(partner_ticket, ts.ctx());
    let proof = distance_proof_bytes(gate.id(), partner.id(), 20_000, user_a(),
        gate.location().hash(), partner.location().hash());
    gate.link_gates_for_testing(&mut partner, &config, &server, &acl, &cap, &partner_cap, proof, ts.ctx());
    let route_hash = gate.route_hash(&partner);
    requester.return_owner_cap(cap, receipt);
    requester.return_owner_cap(partner_cap, partner_receipt);
    ts::return_shared(gate);
    ts::return_shared(partner);
    ts::return_shared(requester);
    ts::return_shared(config);
    ts::return_shared(server);
    ts::return_shared(acl);
    route_hash
}

#[test]
fun relocation_retirement_unlinks_the_exact_partner_and_preserves_its_binding() {
    let mut ts = ts::begin(governor());
    let fixture = setup_power_binding(&mut ts);
    link_power_fixture_travel_route(&mut ts, &fixture);
    ts.next_tx(admin());
    let acl = ts.take_shared<AdminACL>();
    let mut registry = ts.take_shared<LocationRegistry>();
    let mut gate = ts.take_shared_by_id<Gate>(fixture.gate);
    let mut partner = ts.take_shared_by_id<Gate>(fixture.travel_partner);
    let mut node = ts.take_shared_by_id<NetworkNode>(fixture.source);
    gate.release_for_travel_relocation(&mut registry, &acl, 0, 1, ts.ctx());
    gate.unlink_gates_by_admin(&mut partner, &acl, ts.ctx());
    gate.retire_released_with_node(&mut node, &mut registry, &acl, 1, ts.ctx());
    assert!(partner.linked_gate_id().is_none());
    assert_eq!(node.connected_assemblies(), vector[fixture.travel_partner]);
    assert_eq!(registry.retired_relocation_revision(fixture.gate), option::some(1));
    assert!(registry.retired_relocation_revision(fixture.travel_partner).is_none());
    ts::return_shared(acl);
    ts::return_shared(partner);
    ts::return_shared(registry);
    ts::return_shared(node);
    let effects = ts.next_tx(admin());
    assert!(effects.deleted().contains(&fixture.gate) && !effects.deleted().contains(&fixture.travel_partner));
    ts.end();
}

fun make_power_binding_terms(
    ts: &mut ts::Scenario, fixture: &PowerBindingFixture, operation: vector<u8>, from: Option<ID>, to: Option<ID>,
): NetworkBindingChange {
    ts.next_tx(user_a());
    let gate = ts.take_shared_by_id<Gate>(fixture.gate);
    let requester = ts.take_shared_by_id<Character>(fixture.requester);
    let source = from.map!(|id| power_binding_endpoint(ts, id));
    let destination = to.map!(|id| power_binding_endpoint(ts, id));
    let terms = gate.new_network_binding_change(&requester, operation, source, destination, 30000001);
    ts::return_shared(gate);
    ts::return_shared(requester);
    terms
}

fun power_binding_endpoint(ts: &ts::Scenario, id: ID): NetworkBindingEndpoint {
    let node = ts.take_shared_by_id<NetworkNode>(id);
    let endpoint = gate::network_binding_endpoint(&node);
    ts::return_shared(node);
    endpoint
}

fun issue_power_binding_grant(
    ts: &mut ts::Scenario, fixture: &PowerBindingFixture, node_id: ID,
    terms: NetworkBindingChange, clock: &Clock, alternate_cap: Option<ID>,
): ID {
    let source = node_id == fixture.source;
    ts.next_tx(if (source) POWER_SOURCE_OWNER else user_b());
    let gate = ts.take_shared_by_id<Gate>(fixture.gate);
    let node = ts.take_shared_by_id<NetworkNode>(node_id);
    let mut owner = ts.take_shared_by_id<Character>(if (source) fixture.source_owner else fixture.destination_owner);
    let ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(alternate_cap.destroy_with_default(node.owner_cap_id()));
    let grant = gate.grant_network_binding_change(&node, &mut owner, ticket, terms, POWER_GRANT_EXPIRES_MS, clock, ts.ctx());
    ts::return_shared(gate);
    ts::return_shared(node);
    ts::return_shared(owner);
    grant
}

fun power_binding_approval(
    ts: &mut ts::Scenario, gate: &Gate, node: &NetworkNode, owner_id: ID, grant_id: ID,
    terms: &NetworkBindingChange, server: &ServerAddressRegistry, clock: &Clock,
): (NetworkBindingAuthorization, Character) {
    let mut owner = ts.take_shared_by_id<Character>(owner_id);
    let ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(node.owner_cap_id());
    let grant = ts.take_shared_by_id<NetworkBindingGrant>(grant_id);
    let proof = bcs::to_bytes(&location::create_location_proof(
        server_admin(), user_a(), gate.id(), gate.location().hash(), node.id(), test_helpers::binding_location_hash(node),
        80_000, gate::network_binding_proof_data(terms), POWER_GRANT_EXPIRES_MS * 2, x"00",
    ));
    let approval = gate::authorize_network_binding_change_for_testing(
        grant, gate, node, &mut owner, ticket, proof, server, clock, ts.ctx(),
    );
    (approval, owner)
}

fun assert_gate_power_and_travel_route(
    ts: &mut ts::Scenario, fixture: &PowerBindingFixture, power: Option<ID>, revision: u64, route_hash: vector<u8>,
) {
    ts.next_tx(user_a());
    let gate = ts.take_shared_by_id<Gate>(fixture.gate);
    let partner = ts.take_shared_by_id<Gate>(fixture.travel_partner);
    let source = ts.take_shared_by_id<NetworkNode>(fixture.source);
    let destination = ts.take_shared_by_id<NetworkNode>(fixture.destination);
    assert_eq!(*gate.energy_source_id(), power);
    assert_eq!(gate.network_binding_revision(), revision);
    assert_eq!(source.is_assembly_connected(fixture.gate), power == option::some(fixture.source));
    assert_eq!(destination.is_assembly_connected(fixture.gate), power == option::some(fixture.destination));
    assert!(source.is_assembly_connected(fixture.travel_partner));
    assert_eq!(gate.linked_gate_id(), option::some(fixture.travel_partner));
    assert_eq!(partner.linked_gate_id(), option::some(fixture.gate));
    assert!(gate.is_route_available(&partner));
    assert_eq!(gate.route_hash(&partner), route_hash);
    assert_eq!(gate.relocation_revision(), 2);
    assert!(gate.is_travel_anchored() && !gate.is_travel_online());
    ts::return_shared(gate);
    ts::return_shared(partner);
    ts::return_shared(source);
    ts::return_shared(destination);
}

#[test]
fun additional_network_binding_preserves_the_reciprocal_travel_route_and_primary_power() {
    let mut ts = ts::begin(governor());
    let fixture = setup_power_binding(&mut ts);
    let clock = clock::create_for_testing(ts.ctx());
    assert!(gate::is_additional_network_binding_supported());
    relocate_power_binding_gate(&mut ts, fixture.gate);
    let route_hash = link_power_fixture_travel_route(&mut ts, &fixture);

    vector[true, false].do!(|attach| {
        ts.next_tx(user_a());
        let gate = ts.take_shared_by_id<Gate>(fixture.gate);
        let requester = ts.take_shared_by_id<Character>(fixture.requester);
        let terms = gate.new_additional_network_binding_change(&requester,
            if (attach) POWER_LINK_ID else POWER_DELINK_ID,
            option::some(power_binding_endpoint(&ts, fixture.source)),
            option::some(power_binding_endpoint(&ts, fixture.destination)), 30000001, attach);
        ts::return_shared(gate);
        ts::return_shared(requester);
        let from = issue_power_binding_grant(&mut ts, &fixture, fixture.source, terms, &clock, option::none());
        let to = issue_power_binding_grant(&mut ts, &fixture, fixture.destination, terms, &clock, option::none());

        ts.next_tx(user_a());
        let mut gate = ts.take_shared_by_id<Gate>(fixture.gate);
        let mut source = ts.take_shared_by_id<NetworkNode>(fixture.source);
        let mut destination = ts.take_shared_by_id<NetworkNode>(fixture.destination);
        let mut requester = ts.take_shared_by_id<Character>(fixture.requester);
        let server = ts.take_shared<ServerAddressRegistry>();
        let (from, source_owner) = power_binding_approval(&mut ts, &gate, &source, fixture.source_owner, from, &terms, &server, &clock);
        let (to, destination_owner) = power_binding_approval(&mut ts, &gate, &destination, fixture.destination_owner, to, &terms, &server, &clock);
        let ticket = ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate.owner_cap_id());
        let (cap, receipt) = requester.borrow_owner_cap(ticket, ts.ctx());
        if (attach) {
            gate.attach_additional_network_node(&requester, &cap, &receipt, &mut source, &mut destination,
                &source_owner, &destination_owner, from, to, ts.ctx());
        } else {
            gate.detach_additional_network_node(&requester, &cap, &receipt, &mut source, &mut destination,
                &source_owner, &destination_owner, from, to, ts.ctx());
        };
        requester.return_owner_cap(cap, receipt);
        assert_eq!(gate.additional_network_node_ids(), if (attach) vector[fixture.destination] else vector[]);
        assert_eq!(test_helpers::has_additional_binding_source(&source, fixture.gate), attach);
        assert_eq!(destination.additional_binding_assemblies().contains(&fixture.gate), attach);
        ts::return_shared(gate);
        ts::return_shared(source);
        ts::return_shared(destination);
        ts::return_shared(requester);
        ts::return_shared(source_owner);
        ts::return_shared(destination_owner);
        ts::return_shared(server);
        assert_gate_power_and_travel_route(&mut ts, &fixture, option::some(fixture.source),
            if (attach) 1 else 2, route_hash);
    });
    clock.destroy_for_testing();
    ts.end();
}

#[test]
fun relocated_gate_power_relink_and_delink_preserve_its_validated_travel_route() {
    let mut ts = ts::begin(governor());
    let fixture = setup_power_binding(&mut ts);
    let clock = clock::create_for_testing(ts.ctx());
    assert!(gate::is_network_binding_supported());
    relocate_power_binding_gate(&mut ts, fixture.gate);
    let route_hash = link_power_fixture_travel_route(&mut ts, &fixture);
    let source_id = option::some(fixture.source);
    let destination_id = option::some(fixture.destination);
    let terms = make_power_binding_terms(&mut ts, &fixture, POWER_RELINK_ID, source_id, destination_id);
    let from = issue_power_binding_grant(&mut ts, &fixture, fixture.source, terms, &clock, option::none());
    assert_gate_power_and_travel_route(&mut ts, &fixture, option::some(fixture.source), 0, route_hash);
    let to = issue_power_binding_grant(&mut ts, &fixture, fixture.destination, terms, &clock, option::none());
    assert_gate_power_and_travel_route(&mut ts, &fixture, option::some(fixture.source), 0, route_hash);

    ts.next_tx(user_a());
    let mut gate = ts.take_shared_by_id<Gate>(fixture.gate);
    let mut source = ts.take_shared_by_id<NetworkNode>(fixture.source);
    let mut destination = ts.take_shared_by_id<NetworkNode>(fixture.destination);
    let mut requester = ts.take_shared_by_id<Character>(fixture.requester);
    let server = ts.take_shared<ServerAddressRegistry>();
    let energy = ts.take_shared<EnergyConfig>();
    let (from, source_owner) = power_binding_approval(&mut ts, &gate, &source, fixture.source_owner, from, &terms, &server, &clock);
    let (to, destination_owner) = power_binding_approval(&mut ts, &gate, &destination, fixture.destination_owner, to, &terms, &server, &clock);
    let ticket = ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate.owner_cap_id());
    let (cap, receipt) = requester.borrow_owner_cap(ticket, ts.ctx());
    gate.relink_network_node(&requester, &cap, &receipt, &mut source, &mut destination,
        &source_owner, &destination_owner, from, to, &energy, ts.ctx());
    requester.return_owner_cap(cap, receipt);
    ts::return_shared(gate);
    ts::return_shared(source);
    ts::return_shared(destination);
    ts::return_shared(requester);
    ts::return_shared(source_owner);
    ts::return_shared(destination_owner);
    ts::return_shared(server);
    ts::return_shared(energy);
    assert_gate_power_and_travel_route(&mut ts, &fixture, option::some(fixture.destination), 1, route_hash);

    let terms = make_power_binding_terms(&mut ts, &fixture, POWER_DELINK_ID, destination_id, option::none());
    let grant = issue_power_binding_grant(&mut ts, &fixture, fixture.destination, terms, &clock, option::none());
    ts.next_tx(user_a());
    let mut gate = ts.take_shared_by_id<Gate>(fixture.gate);
    let mut destination = ts.take_shared_by_id<NetworkNode>(fixture.destination);
    let mut requester = ts.take_shared_by_id<Character>(fixture.requester);
    let server = ts.take_shared<ServerAddressRegistry>();
    let (approval, owner) = power_binding_approval(&mut ts, &gate, &destination, fixture.destination_owner, grant, &terms, &server, &clock);
    let ticket = ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate.owner_cap_id());
    let (cap, receipt) = requester.borrow_owner_cap(ticket, ts.ctx());
    gate.delink_network_node(&requester, &cap, &receipt, &mut destination, &owner, approval, ts.ctx());
    requester.return_owner_cap(cap, receipt);
    ts::return_shared(gate);
    ts::return_shared(destination);
    ts::return_shared(requester);
    ts::return_shared(owner);
    ts::return_shared(server);
    assert_gate_power_and_travel_route(&mut ts, &fixture, option::none(), 2, route_hash);

    let terms = make_power_binding_terms(&mut ts, &fixture, POWER_LINK_ID, option::none(), source_id);
    let grant = issue_power_binding_grant(&mut ts, &fixture, fixture.source, terms, &clock, option::none());
    ts.next_tx(user_a());
    let mut gate = ts.take_shared_by_id<Gate>(fixture.gate);
    let mut node = ts.take_shared_by_id<NetworkNode>(fixture.source);
    let mut requester = ts.take_shared_by_id<Character>(fixture.requester);
    let server = ts.take_shared<ServerAddressRegistry>();
    let energy = ts.take_shared<EnergyConfig>();
    let (approval, owner) = power_binding_approval(&mut ts, &gate, &node, fixture.source_owner, grant, &terms, &server, &clock);
    let ticket = ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate.owner_cap_id());
    let (cap, receipt) = requester.borrow_owner_cap(ticket, ts.ctx());
    gate.link_network_node(&requester, &cap, &receipt, &mut node, &owner, approval, &energy, ts.ctx());
    requester.return_owner_cap(cap, receipt);
    ts::return_shared(gate);
    ts::return_shared(node);
    ts::return_shared(requester);
    ts::return_shared(owner);
    ts::return_shared(server);
    ts::return_shared(energy);
    assert_gate_power_and_travel_route(&mut ts, &fixture, source_id, 3, route_hash);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
#[expected_failure(abort_code = storage_unit::EInvalidNetworkBinding)]
fun gate_relocation_invalidates_earlier_power_binding_terms() {
    let mut ts = ts::begin(governor());
    let fixture = setup_power_binding(&mut ts);
    let clock = clock::create_for_testing(ts.ctx());
    let terms = make_power_binding_terms(&mut ts, &fixture, POWER_DELINK_ID, option::some(fixture.source), option::none());
    relocate_power_binding_gate(&mut ts, fixture.gate);
    issue_power_binding_grant(&mut ts, &fixture, fixture.source, terms, &clock, option::none());
    clock.destroy_for_testing();
    ts.end();
}

#[test]
#[expected_failure(abort_code = storage_unit::ENetworkBindingOwnerMismatch)]
fun cannot_approve_gate_power_with_duplicate_network_node_cap() {
    let mut ts = ts::begin(governor());
    let fixture = setup_power_binding(&mut ts);
    ts.next_tx(admin());
    let acl = ts.take_shared<AdminACL>();
    let duplicate = access::create_owner_cap_by_id<NetworkNode>(fixture.destination, &acl, ts.ctx());
    let duplicate_id = object::id(&duplicate);
    access::transfer_owner_cap(duplicate, fixture.destination_owner.to_address());
    ts::return_shared(acl);
    let clock = clock::create_for_testing(ts.ctx());
    let terms = make_power_binding_terms(&mut ts, &fixture, POWER_RELINK_ID,
        option::some(fixture.source), option::some(fixture.destination));
    issue_power_binding_grant(&mut ts, &fixture, fixture.destination, terms, &clock, option::some(duplicate_id));
    clock.destroy_for_testing();
    ts.end();
}

#[test]
#[expected_failure(abort_code = gate::EGateBindingApprovalRequired)]
fun sponsor_cannot_change_gate_power_through_legacy_setter() {
    let mut ts = ts::begin(governor());
    let fixture = setup_power_binding(&mut ts);
    ts.next_tx(admin());
    let mut gate = ts.take_shared_by_id<Gate>(fixture.gate);
    let mut destination = ts.take_shared_by_id<NetworkNode>(fixture.destination);
    let acl = ts.take_shared<AdminACL>();
    gate.update_energy_source(&mut destination, &acl, ts.ctx());
    ts::return_shared(gate);
    ts::return_shared(destination);
    ts::return_shared(acl);
    ts.end();
}

#[test]
#[expected_failure(abort_code = gate::EGateBindingApprovalRequired)]
fun sponsor_cannot_change_gate_power_through_legacy_batch_setter() {
    let mut ts = ts::begin(governor());
    let fixture = setup_power_binding(&mut ts);
    ts.next_tx(admin());
    let mut gate = ts.take_shared_by_id<Gate>(fixture.gate);
    let mut destination = ts.take_shared_by_id<NetworkNode>(fixture.destination);
    let acl = ts.take_shared<AdminACL>();
    let update = destination.connect_assemblies(&acl, vector[fixture.gate], ts.ctx());
    let update = gate.update_energy_source_connected_gate(update, &destination);
    network_node::destroy_update_energy_sources(update);
    ts::return_shared(gate);
    ts::return_shared(destination);
    ts::return_shared(acl);
    ts.end();
}

const TAMPER_SOURCE_ID: u8 = 1;
const TAMPER_TARGET_ID: u8 = 2;
const TAMPER_SOURCE_HASH: u8 = 3;
const TAMPER_TARGET_HASH: u8 = 4;

fun link_with_tampered_proof(tamper: u8) {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 618);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    ts::next_tx(&mut ts, user_a());
    {
        let gate_config = ts::take_shared<GateConfig>(&ts);
        let server_registry = ts::take_shared<ServerAddressRegistry>(&ts);
        let admin_acl = ts::take_shared<AdminACL>(&ts);
        let mut gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let mut gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let mut character = ts::take_shared_by_id<Character>(&ts, character_id);
        let (owner_cap_a, receipt_a) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_a.owner_cap_id()),
            ts.ctx(),
        );
        let (owner_cap_b, receipt_b) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_b.owner_cap_id()),
            ts.ctx(),
        );
        let source_location_hash = test_helpers::get_verified_location_hash();
        let target_location_hash = test_helpers::get_verified_location_hash();
        let proof_source_id = if (tamper == TAMPER_SOURCE_ID) {
            object::id_from_address(@0xbad1)
        } else {
            gate_a_id
        };
        let proof_target_id = if (tamper == TAMPER_TARGET_ID) {
            object::id_from_address(@0xbad2)
        } else {
            gate_b_id
        };
        let proof_source_hash = if (tamper == TAMPER_SOURCE_HASH) {
            x"ff"
        } else {
            source_location_hash
        };
        let proof_target_hash = if (tamper == TAMPER_TARGET_HASH) {
            x"ee"
        } else {
            target_location_hash
        };
        let proof_bytes = distance_proof_bytes(
            proof_source_id,
            proof_target_id,
            0,
            user_a(),
            proof_source_hash,
            proof_target_hash,
        );

        gate_a.link_gates_for_testing(
            &mut gate_b,
            &gate_config,
            &server_registry,
            &admin_acl,
            &owner_cap_a,
            &owner_cap_b,
            proof_bytes,
            ts.ctx(),
        );

        character.return_owner_cap(owner_cap_a, receipt_a);
        character.return_owner_cap(owner_cap_b, receipt_b);
        ts::return_shared(character);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
        ts::return_shared(gate_config);
        ts::return_shared(server_registry);
        ts::return_shared(admin_acl);
    };
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = location::EInvalidSourceStructure)]
fun link_rejects_proof_for_another_source_gate() {
    link_with_tampered_proof(TAMPER_SOURCE_ID);
}

#[test]
#[expected_failure(abort_code = location::EInvalidTargetStructure)]
fun link_rejects_proof_for_another_target_gate() {
    link_with_tampered_proof(TAMPER_TARGET_ID);
}

#[test]
#[expected_failure(abort_code = location::EInvalidSourceLocationHash)]
fun link_rejects_proof_for_another_source_location() {
    link_with_tampered_proof(TAMPER_SOURCE_HASH);
}

#[test]
#[expected_failure(abort_code = location::EInvalidLocationHash)]
fun link_rejects_proof_for_another_target_location() {
    link_with_tampered_proof(TAMPER_TARGET_HASH);
}

#[test]
fun default_jump_no_extension() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 101);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);

    ts::next_tx(&mut ts, user_a());
    {
        let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let character = ts::take_shared_by_id<Character>(&ts, character_id);
        gate_a.test_jump(&gate_b, &character);
        // Should also work from the other side
        gate_b.test_jump(&gate_a, &character);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
        ts::return_shared(character);
    };
    ts::end(ts);
}

#[test]
fun test_jump_with_permit_succeeds() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 103);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);
    authorize_gate_extension(&mut ts, character_id, gate_a_id);
    authorize_gate_extension(&mut ts, character_id, gate_b_id);

    ts::next_tx(&mut ts, user_a());
    let clock = clock::create_for_testing(ts.ctx());
    let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
    let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
    let character = ts::take_shared_by_id<Character>(&ts, character_id);

    ts::next_tx(&mut ts, user_a());
    {
        let expires_at_timestamp_ms = clock.timestamp_ms() + 10_000;
        claim_ticket(&gate_a, &gate_b, &character, expires_at_timestamp_ms, ts.ctx());
    };

    // Jump A -> B (consume one ticket)
    ts::next_tx(&mut ts, user_a());
    {
        let permit = ts::take_from_sender<JumpPermit>(&ts);
        gate::test_jump_with_permit(&gate_a, &gate_b, &character, permit, &clock);
    };

    ts::next_tx(&mut ts, user_a());
    {
        let expires_at_timestamp_ms = clock.timestamp_ms() + 10_000;
        claim_ticket(&gate_b, &gate_a, &character, expires_at_timestamp_ms, ts.ctx());
    };

    // Jump B -> A (consume the second ticket)
    ts::next_tx(&mut ts, user_a());
    {
        let permit = ts::take_from_sender<JumpPermit>(&ts);
        gate::test_jump_with_permit(&gate_b, &gate_a, &character, permit, &clock);
    };
    ts::return_shared(character);
    ts::return_shared(gate_a);
    ts::return_shared(gate_b);
    clock.destroy_for_testing();
    ts::end(ts);
}

#[test]
fun issue_jump_permit_with_id_matches_minted_object() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 10_402);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);
    authorize_gate_extension(&mut ts, character_id, gate_a_id);
    authorize_gate_extension(&mut ts, character_id, gate_b_id);

    ts::next_tx(&mut ts, user_a());
    let clock = clock::create_for_testing(ts.ctx());
    let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
    let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
    let character = ts::take_shared_by_id<Character>(&ts, character_id);

    ts::next_tx(&mut ts, user_a());
    let permit_id = {
        let expires_at_timestamp_ms = clock.timestamp_ms() + 10_000;
        gate::issue_jump_permit_with_id<GateAuth>(
            &gate_a,
            &gate_b,
            &character,
            GateAuth {},
            expires_at_timestamp_ms,
            ts.ctx(),
        )
    };

    let effects = ts::next_tx(&mut ts, user_a());
    assert_eq!(ts::num_user_events(&effects), 1);

    ts::next_tx(&mut ts, user_a());
    {
        let permit = ts::take_from_sender<JumpPermit>(&ts);
        assert_eq!(gate::jump_permit_id(&permit), permit_id);
        gate::delete_jump_permit(permit);
    };

    ts::return_shared(character);
    ts::return_shared(gate_a);
    ts::return_shared(gate_b);
    clock.destroy_for_testing();
    ts::end(ts);
}

#[test]
fun freeze_extension_config_succeeds() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 701);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);

    authorize_gate_extension(&mut ts, character_id, gate_id);

    ts::next_tx(&mut ts, user_a());
    {
        let mut gate_obj = ts::take_shared_by_id<Gate>(&ts, gate_id);
        let mut character = ts::take_shared_by_id<Character>(&ts, character_id);
        let owner_cap_id = gate_obj.owner_cap_id();
        let gate_ticket = ts::receiving_ticket_by_id<OwnerCap<Gate>>(owner_cap_id);
        let (owner_cap, receipt) = character.borrow_owner_cap<Gate>(gate_ticket, ts.ctx());
        gate_obj.freeze_extension_config(&owner_cap);
        character.return_owner_cap(owner_cap, receipt);
        ts::return_shared(character);
        ts::return_shared(gate_obj);
    };

    ts::next_tx(&mut ts, user_a());
    {
        let gate_obj = ts::take_shared_by_id<Gate>(&ts, gate_id);
        assert_eq!(gate_obj.is_extension_frozen(), true);
        ts::return_shared(gate_obj);
    };
    ts::end(ts);
}

#[test]
fun unanchor_orphan_gate() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 101);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);

    ts::next_tx(&mut ts, admin());
    {
        let mut nwn = ts::take_shared_by_id<NetworkNode>(&ts, nwn_id);
        let energy_config = ts::take_shared<EnergyConfig>(&ts);
        let admin_acl = ts::take_shared<AdminACL>(&ts);
        let orphaned_assemblies = nwn.unanchor(&admin_acl, ts.ctx());
        let mut gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let mut gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let updated_orphaned_assemblies = gate_a.offline_orphaned_gate(
            orphaned_assemblies,
            &mut nwn,
            &energy_config,
        );
        let updated_orphaned_assemblies = gate_b.offline_orphaned_gate(
            updated_orphaned_assemblies,
            &mut nwn,
            &energy_config,
        );
        nwn.destroy_network_node(updated_orphaned_assemblies, &admin_acl, ts.ctx());
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
        ts::return_shared(energy_config);
        ts::return_shared(admin_acl);
    };
    ts::next_tx(&mut ts, admin());
    {
        let admin_acl = ts::take_shared<AdminACL>(&ts);
        let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        gate_a.unanchor_orphan(&admin_acl, ts.ctx());
        gate_b.unanchor_orphan(&admin_acl, ts.ctx());
        ts::return_shared(admin_acl);
    };
    ts::end(ts);
}

#[test]
fun delete_jump_permit_owner_succeeds() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 107);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);
    authorize_gate_extension(&mut ts, character_id, gate_a_id);
    authorize_gate_extension(&mut ts, character_id, gate_b_id);

    ts::next_tx(&mut ts, user_a());
    let clock = clock::create_for_testing(ts.ctx());
    let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
    let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
    let character = ts::take_shared_by_id<Character>(&ts, character_id);

    ts::next_tx(&mut ts, user_a());
    {
        let expires_at_timestamp_ms = clock.timestamp_ms() + 10_000;
        claim_ticket(&gate_a, &gate_b, &character, expires_at_timestamp_ms, ts.ctx());
    };

    ts::next_tx(&mut ts, user_a());
    {
        let permit = ts::take_from_sender<JumpPermit>(&ts);
        gate::delete_jump_permit(permit);
    };

    ts::return_shared(character);
    ts::return_shared(gate_a);
    ts::return_shared(gate_b);
    clock.destroy_for_testing();
    ts::end(ts);
}

#[test]
fun delete_jump_permit_with_auth_succeeds() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 108);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);
    authorize_gate_extension(&mut ts, character_id, gate_a_id);
    authorize_gate_extension(&mut ts, character_id, gate_b_id);

    ts::next_tx(&mut ts, user_a());
    let clock = clock::create_for_testing(ts.ctx());
    let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
    let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
    let character = ts::take_shared_by_id<Character>(&ts, character_id);

    ts::next_tx(&mut ts, user_a());
    {
        let expires_at_timestamp_ms = clock.timestamp_ms() + 10_000;
        claim_ticket(&gate_a, &gate_b, &character, expires_at_timestamp_ms, ts.ctx());
    };

    ts::next_tx(&mut ts, user_a());
    {
        let permit = ts::take_from_sender<JumpPermit>(&ts);
        gate_a.delete_jump_permit_with_auth<GateAuth>(permit, GateAuth {});
    };

    ts::return_shared(character);
    ts::return_shared(gate_a);
    ts::return_shared(gate_b);
    clock.destroy_for_testing();
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::EExtensionNotAuthorized)]
fun default_jump_fails_when_extension_configured() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 102);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);
    authorize_gate_extension(&mut ts, character_id, gate_a_id);
    authorize_gate_extension(&mut ts, character_id, gate_b_id);

    ts::next_tx(&mut ts, user_a());
    {
        let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let character = ts::take_shared_by_id<Character>(&ts, character_id);
        gate_a.test_jump(&gate_b, &character);
        ts::return_shared(character);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
    };
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::EExtensionNotAuthorized)]
fun issue_jump_permit_fails_without_extension() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 200);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);

    ts::next_tx(&mut ts, user_a());
    {
        let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let character = ts::take_shared_by_id<Character>(&ts, character_id);
        // No authorize_extension call here, should abort
        claim_ticket(&gate_a, &gate_b, &character, 123, ts.ctx());
        ts::return_shared(character);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
    };
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::EExtensionNotAuthorized)]
fun issue_jump_permit_fails_wrong_auth() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 201);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);
    authorize_gate_extension(&mut ts, character_id, gate_a_id);

    ts::next_tx(&mut ts, user_a());
    {
        let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let character = ts::take_shared_by_id<Character>(&ts, character_id);
        gate_a.issue_jump_permit<WrongGateAuth>(
            &gate_b,
            &character,
            WrongGateAuth {},
            123,
            ts.ctx(),
        );
        ts::return_shared(character);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
    };
    ts::end(ts);
}

#[test]
#[expected_failure]
fun test_jump_with_permit_consumes_permit() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 105);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);
    authorize_gate_extension(&mut ts, character_id, gate_a_id);

    ts::next_tx(&mut ts, user_a());
    let clock = clock::create_for_testing(ts.ctx());
    let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
    let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
    let character = ts::take_shared_by_id<Character>(&ts, character_id);

    ts::next_tx(&mut ts, user_a());
    {
        let expires_at_timestamp_ms = clock.timestamp_ms() + 10_000;
        claim_ticket(
            &gate_a,
            &gate_b,
            &character,
            expires_at_timestamp_ms,
            ts.ctx(),
        );
    };
    ts::next_tx(&mut ts, user_a());
    {
        let permit = ts::take_from_sender<JumpPermit>(&ts);

        // First jump succeeds
        gate::test_jump_with_permit(&gate_a, &gate_b, &character, permit, &clock);

        // Permit is deleted, taking another should fail.
        let unexpected = ts::take_from_sender<JumpPermit>(&ts);
        ts::return_to_sender(&ts, unexpected);
    };

    ts::return_shared(character);
    ts::return_shared(gate_a);
    ts::return_shared(gate_b);
    clock.destroy_for_testing();
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::EJumpPermitExpired)]
fun test_jump_with_permit_fails_expired_permit() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 106);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);
    authorize_gate_extension(&mut ts, character_id, gate_a_id);
    authorize_gate_extension(&mut ts, character_id, gate_b_id);

    ts::next_tx(&mut ts, user_a());
    let clock = clock::create_for_testing(ts.ctx());
    let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
    let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
    let character = ts::take_shared_by_id<Character>(&ts, character_id);

    ts::next_tx(&mut ts, user_a());
    {
        // Issue already-expired ticket
        claim_ticket(&gate_a, &gate_b, &character, 0, ts.ctx());
    };
    ts::next_tx(&mut ts, user_a());
    {
        let permit = ts::take_from_sender<JumpPermit>(&ts);
        gate::test_jump_with_permit(&gate_a, &gate_b, &character, permit, &clock);
    };
    ts::return_shared(character);
    ts::return_shared(gate_a);
    ts::return_shared(gate_b);
    clock.destroy_for_testing();
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::EExtensionNotAuthorized)]
fun delete_jump_permit_with_auth_fails_wrong_auth() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 109);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);
    authorize_gate_extension(&mut ts, character_id, gate_a_id);
    authorize_gate_extension(&mut ts, character_id, gate_b_id);

    ts::next_tx(&mut ts, user_a());
    let clock = clock::create_for_testing(ts.ctx());
    let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
    let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
    let character = ts::take_shared_by_id<Character>(&ts, character_id);

    ts::next_tx(&mut ts, user_a());
    {
        let expires_at_timestamp_ms = clock.timestamp_ms() + 10_000;
        claim_ticket(&gate_a, &gate_b, &character, expires_at_timestamp_ms, ts.ctx());
    };

    ts::next_tx(&mut ts, user_a());
    {
        let permit = ts::take_from_sender<JumpPermit>(&ts);
        gate_a.delete_jump_permit_with_auth<WrongGateAuth>(permit, WrongGateAuth {});
    };

    ts::return_shared(character);
    ts::return_shared(gate_a);
    ts::return_shared(gate_b);
    clock.destroy_for_testing();
    ts::end(ts);
}

#[test]
#[expected_failure]
fun delete_jump_permit_fails_when_sender_does_not_own_permit() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 110);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);
    authorize_gate_extension(&mut ts, character_id, gate_a_id);
    authorize_gate_extension(&mut ts, character_id, gate_b_id);

    ts::next_tx(&mut ts, user_a());
    let clock = clock::create_for_testing(ts.ctx());
    let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
    let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
    let character = ts::take_shared_by_id<Character>(&ts, character_id);

    ts::next_tx(&mut ts, user_a());
    {
        let expires_at_timestamp_ms = clock.timestamp_ms() + 10_000;
        claim_ticket(&gate_a, &gate_b, &character, expires_at_timestamp_ms, ts.ctx());
    };

    // user_b does not own the permit (user_a does); take_from_sender aborts
    ts::next_tx(&mut ts, user_b());
    {
        let permit = ts::take_from_sender<JumpPermit>(&ts);
        gate::delete_jump_permit(permit);
    };

    abort
}

#[test]
#[expected_failure(abort_code = gate::EGateNotAuthorized)]
fun authorize_extension_fails_unauthorized_owner_cap() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_a_id = create_character(&mut ts, user_a(), 601);
    let character_b_id = create_character(&mut ts, user_b(), 602);
    let nwn_id = create_network_node(&mut ts, character_a_id);
    let gate_a_id = create_gate(&mut ts, character_a_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_b_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    ts::next_tx(&mut ts, user_b());
    {
        let mut gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let mut character_b = ts::take_shared_by_id<Character>(&ts, character_b_id);
        let (owner_cap_b, receipt_b) = character_b.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_b.owner_cap_id()),
            ts.ctx(),
        );
        gate_a.authorize_extension<GateAuth>(&owner_cap_b);
        character_b.return_owner_cap(owner_cap_b, receipt_b);
        ts::return_shared(character_b);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
    };
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::EExtensionConfigFrozen)]
fun authorize_extension_fails_after_freeze() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 702);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);

    authorize_gate_extension(&mut ts, character_id, gate_id);

    ts::next_tx(&mut ts, user_a());
    {
        let mut gate_obj = ts::take_shared_by_id<Gate>(&ts, gate_id);
        let mut character = ts::take_shared_by_id<Character>(&ts, character_id);
        let (owner_cap, receipt) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_obj.owner_cap_id()),
            ts.ctx(),
        );
        gate_obj.freeze_extension_config(&owner_cap);
        character.return_owner_cap(owner_cap, receipt);
        ts::return_shared(character);
        ts::return_shared(gate_obj);
    };

    authorize_gate_extension(&mut ts, character_id, gate_id);
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::EExtensionNotConfigured)]
fun freeze_extension_config_fails_when_no_extension() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 703);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);

    ts::next_tx(&mut ts, user_a());
    {
        let mut gate_obj = ts::take_shared_by_id<Gate>(&ts, gate_id);
        let mut character = ts::take_shared_by_id<Character>(&ts, character_id);
        let (owner_cap, receipt) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_obj.owner_cap_id()),
            ts.ctx(),
        );
        gate_obj.freeze_extension_config(&owner_cap);
        character.return_owner_cap(owner_cap, receipt);
        ts::return_shared(character);
        ts::return_shared(gate_obj);
    };
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::EGateNotAuthorized)]
fun freeze_extension_config_fails_unauthorized() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_a_id = create_character(&mut ts, user_a(), 704);
    let character_b_id = create_character(&mut ts, user_b(), 705);
    let nwn_id = create_network_node(&mut ts, character_a_id);
    let gate_a_id = create_gate(&mut ts, character_a_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_b_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    authorize_gate_extension(&mut ts, character_a_id, gate_a_id);

    ts::next_tx(&mut ts, user_b());
    {
        let mut gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let mut character_b = ts::take_shared_by_id<Character>(&ts, character_b_id);
        let (owner_cap_b, receipt_b) = character_b.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_b.owner_cap_id()),
            ts.ctx(),
        );
        gate_a.freeze_extension_config(&owner_cap_b);
        character_b.return_owner_cap(owner_cap_b, receipt_b);
        ts::return_shared(character_b);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
    };
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::ENotOnline)]
fun jump_fails_when_gate_is_offline() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 603);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    // Link, but don't online
    ts::next_tx(&mut ts, user_a());
    {
        let gate_config = ts::take_shared<GateConfig>(&ts);
        let server_registry = ts::take_shared<ServerAddressRegistry>(&ts);
        let admin_acl = ts::take_shared<AdminACL>(&ts);
        let mut gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let mut gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let mut character = ts::take_shared_by_id<Character>(&ts, character_id);
        let (owner_cap_a, receipt_a) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_a.owner_cap_id()),
            ts.ctx(),
        );
        let (owner_cap_b, receipt_b) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_b.owner_cap_id()),
            ts.ctx(),
        );
        let proof_bytes = distance_proof_bytes(
            gate_a_id,
            gate_b_id,
            0,
            user_a(),
            test_helpers::get_verified_location_hash(),
            test_helpers::get_verified_location_hash(),
        );
        gate_a.link_gates_for_testing(
            &mut gate_b,
            &gate_config,
            &server_registry,
            &admin_acl,
            &owner_cap_a,
            &owner_cap_b,
            proof_bytes,
            ts.ctx(),
        );
        gate_a.test_jump(&gate_b, &character);

        character.return_owner_cap(owner_cap_a, receipt_a);
        character.return_owner_cap(owner_cap_b, receipt_b);
        ts::return_shared(character);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
        ts::return_shared(gate_config);
        ts::return_shared(server_registry);
        ts::return_shared(admin_acl);
    };
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::ENotOnline)]
fun jump_fails_after_gate_offlined() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 609);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);

    // Offline gate_a
    ts::next_tx(&mut ts, user_a());
    {
        let energy_config = ts::take_shared<EnergyConfig>(&ts);
        let mut nwn = ts::take_shared_by_id<NetworkNode>(&ts, nwn_id);
        let mut gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let mut character = ts::take_shared_by_id<Character>(&ts, character_id);
        let (owner_cap_a, receipt_a) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_a.owner_cap_id()),
            ts.ctx(),
        );
        gate_a.offline(&mut nwn, &energy_config, &owner_cap_a);
        character.return_owner_cap(owner_cap_a, receipt_a);
        ts::return_shared(character);
        ts::return_shared(gate_a);
        ts::return_shared(nwn);
        ts::return_shared(energy_config);
    };

    // Jump should now fail because source gate is offline
    ts::next_tx(&mut ts, user_a());
    {
        let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let character = ts::take_shared_by_id<Character>(&ts, character_id);
        gate_a.test_jump(&gate_b, &character);
        ts::return_shared(character);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
    };
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::EGatesNotLinked)]
fun unlink_fails_when_gates_not_linked() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 604);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    ts::next_tx(&mut ts, user_a());
    {
        let mut gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let mut gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let mut character = ts::take_shared_by_id<Character>(&ts, character_id);
        let (owner_cap_a, receipt_a) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_a.owner_cap_id()),
            ts.ctx(),
        );
        let (owner_cap_b, receipt_b) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_b.owner_cap_id()),
            ts.ctx(),
        );
        gate_a.unlink_gates(&mut gate_b, &owner_cap_a, &owner_cap_b);

        character.return_owner_cap(owner_cap_a, receipt_a);
        character.return_owner_cap(owner_cap_b, receipt_b);
        ts::return_shared(character);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
    };
    ts::end(ts);
}

#[test]
fun unlink_gates_by_admin_succeeds() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 611);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);

    ts::next_tx(&mut ts, admin());
    {
        let admin_acl = ts::take_shared<AdminACL>(&ts);
        let mut gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let mut gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);

        gate::unlink_gates_by_admin(&mut gate_a, &mut gate_b, &admin_acl, ts.ctx());

        assert!(!gate::are_gates_linked(&gate_a, &gate_b), 0);
        let linked_a = gate_a.linked_gate_id();
        let linked_b = gate_b.linked_gate_id();
        assert!(option::is_none(&linked_a), 0);
        assert!(option::is_none(&linked_b), 0);

        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
        ts::return_shared(admin_acl);
    };

    ts::end(ts);
}

#[test]
fun unlink_and_unanchor_succeeds() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 612);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);

    ts::next_tx(&mut ts, admin());
    {
        let admin_acl = ts::take_shared<AdminACL>(&ts);
        let energy_config = ts::take_shared<EnergyConfig>(&ts);
        let mut nwn = ts::take_shared_by_id<NetworkNode>(&ts, nwn_id);
        let mut gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let source_gate = ts::take_shared_by_id<Gate>(&ts, gate_a_id);

        gate::unlink_and_unanchor(
            source_gate,
            &mut gate_b,
            &mut nwn,
            &energy_config,
            &admin_acl,
            ts.ctx(),
        );

        assert!(option::is_none(&gate_b.linked_gate_id()), 0);
        ts::return_shared(gate_b);
        ts::return_shared(nwn);
        ts::return_shared(energy_config);
        ts::return_shared(admin_acl);
    };

    ts::end(ts);
}

#[test]
fun unlink_and_unanchor_orphan_succeeds() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 614);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);

    // Make both gates orphans (off nwn, no energy source) while still linked
    ts::next_tx(&mut ts, admin());
    {
        let mut nwn = ts::take_shared_by_id<NetworkNode>(&ts, nwn_id);
        let energy_config = ts::take_shared<EnergyConfig>(&ts);
        let admin_acl = ts::take_shared<AdminACL>(&ts);
        let orphaned_assemblies = nwn.unanchor(&admin_acl, ts.ctx());
        let mut gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let mut gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let updated_orphaned_assemblies = gate_a.offline_orphaned_gate(
            orphaned_assemblies,
            &mut nwn,
            &energy_config,
        );
        let updated_orphaned_assemblies = gate_b.offline_orphaned_gate(
            updated_orphaned_assemblies,
            &mut nwn,
            &energy_config,
        );
        nwn.destroy_network_node(updated_orphaned_assemblies, &admin_acl, ts.ctx());
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
        ts::return_shared(energy_config);
        ts::return_shared(admin_acl);
    };

    ts::next_tx(&mut ts, admin());
    {
        let admin_acl = ts::take_shared<AdminACL>(&ts);
        let mut gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let source_gate = ts::take_shared_by_id<Gate>(&ts, gate_a_id);

        gate::unlink_and_unanchor_orphan(source_gate, &mut gate_b, &admin_acl, ts.ctx());

        assert!(option::is_none(&gate_b.linked_gate_id()), 0);
        ts::return_shared(gate_b);
        ts::return_shared(admin_acl);
    };

    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::EGatesNotLinked)]
fun unlink_and_unanchor_fails_when_gates_not_linked() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 613);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    // Do not link gates

    ts::next_tx(&mut ts, admin());
    {
        let admin_acl = ts::take_shared<AdminACL>(&ts);
        let energy_config = ts::take_shared<EnergyConfig>(&ts);
        let mut nwn = ts::take_shared_by_id<NetworkNode>(&ts, nwn_id);
        let mut gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let source_gate = ts::take_shared_by_id<Gate>(&ts, gate_a_id);

        gate::unlink_and_unanchor(
            source_gate,
            &mut gate_b,
            &mut nwn,
            &energy_config,
            &admin_acl,
            ts.ctx(),
        );
        ts::return_shared(gate_b);
        ts::return_shared(nwn);
        ts::return_shared(energy_config);
        ts::return_shared(admin_acl);
    };
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::EGatesNotLinked)]
fun unlink_and_unanchor_orphan_fails_when_gates_not_linked() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 615);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    // Make gates orphans without linking
    ts::next_tx(&mut ts, admin());
    {
        let mut nwn = ts::take_shared_by_id<NetworkNode>(&ts, nwn_id);
        let energy_config = ts::take_shared<EnergyConfig>(&ts);
        let admin_acl = ts::take_shared<AdminACL>(&ts);
        let orphaned_assemblies = nwn.unanchor(&admin_acl, ts.ctx());
        let mut gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let mut gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let updated_orphaned_assemblies = gate_a.offline_orphaned_gate(
            orphaned_assemblies,
            &mut nwn,
            &energy_config,
        );
        let updated_orphaned_assemblies = gate_b.offline_orphaned_gate(
            updated_orphaned_assemblies,
            &mut nwn,
            &energy_config,
        );
        nwn.destroy_network_node(updated_orphaned_assemblies, &admin_acl, ts.ctx());
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
        ts::return_shared(energy_config);
        ts::return_shared(admin_acl);
    };

    ts::next_tx(&mut ts, admin());
    {
        let admin_acl = ts::take_shared<AdminACL>(&ts);
        let mut gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let source_gate = ts::take_shared_by_id<Gate>(&ts, gate_a_id);

        gate::unlink_and_unanchor_orphan(source_gate, &mut gate_b, &admin_acl, ts.ctx());
        ts::return_shared(gate_b);
        ts::return_shared(admin_acl);
    };
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::EGateHasEnergySource)]
fun unlink_and_unanchor_orphan_fails_when_source_has_energy_source() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 616);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);

    // Source gate still has energy source; unanchor_orphan will abort
    ts::next_tx(&mut ts, admin());
    {
        let admin_acl = ts::take_shared<AdminACL>(&ts);
        let mut gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let source_gate = ts::take_shared_by_id<Gate>(&ts, gate_a_id);

        gate::unlink_and_unanchor_orphan(source_gate, &mut gate_b, &admin_acl, ts.ctx());
        ts::return_shared(gate_b);
        ts::return_shared(admin_acl);
    };
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::EGateTypeMismatch)]
fun link_fails_when_gate_types_mismatch() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 617);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_2, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::EGatesAlreadyLinked)]
fun link_fails_when_gates_already_linked() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 610);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);

    // Attempt to link again
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_b_id, gate_a_id);
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = location::EOutOfRange)]
fun link_fails_when_distance_exceeds_max() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 605);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    // Set max distance to 1 for our type
    ts::next_tx(&mut ts, admin());
    {
        let admin_acl = ts::take_shared<AdminACL>(&ts);
        let mut gate_config = ts::take_shared<GateConfig>(&ts);
        gate::set_max_distance(&mut gate_config, &admin_acl, GATE_TYPE_ID_1, 1, ts.ctx());
        ts::return_shared(gate_config);
        ts::return_shared(admin_acl);
    };

    ts::next_tx(&mut ts, user_a());
    {
        let gate_config = ts::take_shared<GateConfig>(&ts);
        let server_registry = ts::take_shared<ServerAddressRegistry>(&ts);
        let admin_acl = ts::take_shared<AdminACL>(&ts);
        let mut gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let mut gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let mut character = ts::take_shared_by_id<Character>(&ts, character_id);
        let (owner_cap_a, receipt_a) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_a.owner_cap_id()),
            ts.ctx(),
        );
        let (owner_cap_b, receipt_b) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_b.owner_cap_id()),
            ts.ctx(),
        );
        let proof_bytes = distance_proof_bytes(
            gate_a_id,
            gate_b_id,
            2,
            user_a(),
            test_helpers::get_verified_location_hash(),
            test_helpers::get_verified_location_hash(),
        );
        gate_a.link_gates_for_testing(
            &mut gate_b,
            &gate_config,
            &server_registry,
            &admin_acl,
            &owner_cap_a,
            &owner_cap_b,
            proof_bytes,
            ts.ctx(),
        );
        character.return_owner_cap(owner_cap_a, receipt_a);
        character.return_owner_cap(owner_cap_b, receipt_b);
        ts::return_shared(character);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
        ts::return_shared(gate_config);
        ts::return_shared(server_registry);
        ts::return_shared(admin_acl);
    };
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::EInvalidJumpPermit)]
fun jump_fails_when_ticket_issued_for_user_a_used_by_user_b() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_a_id = create_character(&mut ts, user_a(), 606);
    let character_b_id = create_character(&mut ts, user_b(), 607);
    let nwn_id = create_network_node(&mut ts, character_a_id);
    let gate_a_id = create_gate(&mut ts, character_a_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_a_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_a_id, nwn_id);
    link_and_online_gates(&mut ts, character_a_id, nwn_id, gate_a_id, gate_b_id);
    authorize_gate_extension(&mut ts, character_a_id, gate_a_id);
    authorize_gate_extension(&mut ts, character_a_id, gate_b_id);

    // Issue ticket to user_a in one tx
    ts::next_tx(&mut ts, user_a());
    {
        let clock = clock::create_for_testing(ts.ctx());
        let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let character_a = ts::take_shared_by_id<Character>(&ts, character_a_id);
        let expires_at_timestamp_ms = clock.timestamp_ms() + 10_000;
        claim_ticket(&gate_a, &gate_b, &character_a, expires_at_timestamp_ms, ts.ctx());
        ts::return_shared(character_a);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
        clock.destroy_for_testing();
    };

    // Move ticket to user_b
    ts::next_tx(&mut ts, user_a());
    {
        let permit = ts::take_from_sender<JumpPermit>(&ts);
        transfer::public_transfer(permit, user_b());
    };

    // user_b attempts to use it with their own character, should fail EInvalidJumpPermit
    ts::next_tx(&mut ts, user_b());
    {
        let clock = clock::create_for_testing(ts.ctx());
        let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let character_b = ts::take_shared_by_id<Character>(&ts, character_b_id);
        let permit = ts::take_from_sender<JumpPermit>(&ts);
        gate::test_jump_with_permit(&gate_a, &gate_b, &character_b, permit, &clock);
        ts::return_shared(character_b);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
        clock.destroy_for_testing();
    };
    ts::end(ts);
}

#[test]
#[expected_failure]
fun cannot_jump_after_unanchor() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 608);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);

    // Jump before unanchor (should succeed)
    ts::next_tx(&mut ts, user_a());
    {
        let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let character = ts::take_shared_by_id<Character>(&ts, character_id);
        gate_a.test_jump(&gate_b, &character);
        ts::return_shared(character);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
    };

    // Unlink first (unanchor requires not linked)
    ts::next_tx(&mut ts, user_a());
    {
        let mut gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let mut gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let mut character = ts::take_shared_by_id<Character>(&ts, character_id);
        let (owner_cap_a, receipt_a) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_a.owner_cap_id()),
            ts.ctx(),
        );
        let (owner_cap_b, receipt_b) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_b.owner_cap_id()),
            ts.ctx(),
        );
        gate_a.unlink_gates(&mut gate_b, &owner_cap_a, &owner_cap_b);
        character.return_owner_cap(owner_cap_a, receipt_a);
        character.return_owner_cap(owner_cap_b, receipt_b);
        ts::return_shared(character);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
    };

    // Unanchor gate_a
    ts::next_tx(&mut ts, admin());
    {
        let admin_acl = ts::take_shared<AdminACL>(&ts);
        let energy_config = ts::take_shared<EnergyConfig>(&ts);
        let mut nwn = ts::take_shared_by_id<NetworkNode>(&ts, nwn_id);
        let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        gate_a.unanchor(&mut nwn, &energy_config, &admin_acl, ts.ctx());
        ts::return_shared(nwn);
        ts::return_shared(energy_config);
        ts::return_shared(admin_acl);
    };

    // Now jump cannot happen
    ts::next_tx(&mut ts, user_a());
    {
        let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let character = ts::take_shared_by_id<Character>(&ts, character_id);
        gate_a.test_jump(&gate_b, &character);
        ts::return_shared(character);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
    };
    ts::end(ts);
}

// unanchor fails when gate has energy source
#[test]
#[expected_failure(abort_code = gate::EGateHasEnergySource)]
fun unanchor_orphan_gate_fails_when_energy_source_set() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 101);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_a_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    let gate_b_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_2);

    bring_network_node_online(&mut ts, character_id, nwn_id);
    link_and_online_gates(&mut ts, character_id, nwn_id, gate_a_id, gate_b_id);

    // unlink the gates
    ts::next_tx(&mut ts, user_a());
    {
        let mut gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let mut gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        let mut character = ts::take_shared_by_id<Character>(&ts, character_id);
        let (owner_cap_a, receipt_a) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_a.owner_cap_id()),
            ts.ctx(),
        );
        let (owner_cap_b, receipt_b) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_b.owner_cap_id()),
            ts.ctx(),
        );
        gate_a.unlink_gates(&mut gate_b, &owner_cap_a, &owner_cap_b);
        character.return_owner_cap(owner_cap_a, receipt_a);
        character.return_owner_cap(owner_cap_b, receipt_b);
        ts::return_shared(gate_a);
        ts::return_shared(gate_b);
        ts::return_shared(character);
    };
    ts::next_tx(&mut ts, admin());
    {
        let admin_acl = ts::take_shared<AdminACL>(&ts);
        let gate_a = ts::take_shared_by_id<Gate>(&ts, gate_a_id);
        let gate_b = ts::take_shared_by_id<Gate>(&ts, gate_b_id);
        gate_a.unanchor_orphan(&admin_acl, ts.ctx());
        gate_b.unanchor_orphan(&admin_acl, ts.ctx());
        ts::return_shared(admin_acl);
    };
    ts::end(ts);
}

#[test]
fun revoke_extension_authorization_succeeds_before_freeze() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 750);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    authorize_gate_extension(&mut ts, character_id, gate_id);

    ts::next_tx(&mut ts, user_a());
    {
        let mut gate_obj = ts::take_shared_by_id<Gate>(&ts, gate_id);
        let mut character = ts::take_shared_by_id<Character>(&ts, character_id);
        let (owner_cap, receipt) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_obj.owner_cap_id()),
            ts.ctx(),
        );
        assert!(gate_obj.is_extension_configured());
        gate_obj.revoke_extension_authorization(&owner_cap);
        assert!(!gate_obj.is_extension_configured());
        character.return_owner_cap(owner_cap, receipt);
        ts::return_shared(character);
        ts::return_shared(gate_obj);
    };
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::ENoExtensionToRevoke)]
fun revoke_extension_authorization_fails_when_no_extension() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 751);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);

    ts::next_tx(&mut ts, user_a());
    {
        let mut gate_obj = ts::take_shared_by_id<Gate>(&ts, gate_id);
        let mut character = ts::take_shared_by_id<Character>(&ts, character_id);
        let (owner_cap, receipt) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_obj.owner_cap_id()),
            ts.ctx(),
        );
        gate_obj.revoke_extension_authorization(&owner_cap);
        character.return_owner_cap(owner_cap, receipt);
        ts::return_shared(character);
        ts::return_shared(gate_obj);
    };
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = gate::EExtensionConfigFrozen)]
fun revoke_extension_authorization_fails_after_freeze() {
    let mut ts = ts::begin(governor());
    setup(&mut ts);

    let character_id = create_character(&mut ts, user_a(), 752);
    let nwn_id = create_network_node(&mut ts, character_id);
    let gate_id = create_gate(&mut ts, character_id, nwn_id, GATE_TYPE_ID_1, GATE_ITEM_ID_1);
    authorize_gate_extension(&mut ts, character_id, gate_id);

    ts::next_tx(&mut ts, user_a());
    {
        let mut gate_obj = ts::take_shared_by_id<Gate>(&ts, gate_id);
        let mut character = ts::take_shared_by_id<Character>(&ts, character_id);
        let (owner_cap, receipt) = character.borrow_owner_cap<Gate>(
            ts::receiving_ticket_by_id<OwnerCap<Gate>>(gate_obj.owner_cap_id()),
            ts.ctx(),
        );
        gate_obj.freeze_extension_config(&owner_cap);
        gate_obj.revoke_extension_authorization(&owner_cap);
        character.return_owner_cap(owner_cap, receipt);
        ts::return_shared(character);
        ts::return_shared(gate_obj);
    };
    ts::end(ts);
}
