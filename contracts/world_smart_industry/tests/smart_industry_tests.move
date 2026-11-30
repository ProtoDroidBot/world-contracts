#[test_only]
module world_smart_industry::smart_industry_tests;

use std::{bcs, unit_test::assert_eq};
use sui::{clock::{Self, Clock}, derived_object, test_scenario as ts};
use world::{
    access::{Self, AdminACL, OwnerCap, ServerAddressRegistry},
    assembly::{Self, Assembly},
    character::{Self, Character},
    energy::EnergyConfig,
    location,
    network_node::{Self, NetworkNode},
    object_registry::ObjectRegistry,
    storage_unit::{Self, NetworkBindingAuthorization, NetworkBindingChange, NetworkBindingEndpoint, NetworkBindingGrant},
    test_helpers::{Self, governor, admin, server_admin, user_a, user_b, tenant}
};
use world_smart_industry::smart_industry::{Self, LaneState, SmartIndustry, SmartIndustryRegistry, Snapshot};

const LOCATION_HASH: vector<u8> =
    x"7a8f3b2e9c4d1a6f5e8b2d9c3f7a1e5b7a8f3b2e9c4d1a6f5e8b2d9c3f7a1e5b";
const CHAIN_TIME: u64 = 100_000;
const SOURCE_OWNER: address = @0xe;
const GRANT_EXPIRY: u64 = CHAIN_TIME + 10_000;
const RELINK_OPERATION_ID: vector<u8> = x"11111111111111111111111111111111";
const DELINK_OPERATION_ID: vector<u8> = x"22222222222222222222222222222222";

/// Build real generic assemblies so parent binding and ACL tests use the same
/// paths as live facilities, including the pre-existing TenantItemId registry.
fun setup(ts: &mut ts::Scenario): (ID, ID) {
    smart_industry::init_for_testing(ts.ctx());
    test_helpers::setup_world(ts);
    ts::next_tx(ts, admin());
    let mut registry = ts::take_shared<ObjectRegistry>(ts);
    let acl = ts::take_shared<AdminACL>(ts);
    let character = character::create_character(
        &mut registry,
        &acl,
        2001,
        tenant(),
        100,
        user_a(),
        b"Industry owner".to_string(),
        ts.ctx(),
    );
    let mut node = network_node::anchor(
        &mut registry,
        &character,
        &acl,
        5000,
        111000,
        LOCATION_HASH,
        1000,
        3600000,
        100,
        ts.ctx(),
    );
    let assembly = assembly::anchor(
        &mut registry,
        &mut node,
        &character,
        &acl,
        1001,
        8888,
        LOCATION_HASH,
        ts.ctx(),
    );
    let other = assembly::anchor(
        &mut registry,
        &mut node,
        &character,
        &acl,
        1002,
        8888,
        LOCATION_HASH,
        ts.ctx(),
    );
    let assembly_id = object::id(&assembly);
    let other_id = object::id(&other);
    assembly.share_assembly(&acl, ts.ctx());
    other.share_assembly(&acl, ts.ctx());
    node.share_network_node(&acl, ts.ctx());
    character.share_character(&acl, ts.ctx());
    ts::return_shared(acl);
    ts::return_shared(registry);
    (assembly_id, other_id)
}

fun sample(quantity: u64): Snapshot {
    smart_industry::new_snapshot(
        2001,
        30000142,
        9001,
        60,
        vector[smart_industry::new_item_stack(10, quantity)],
        vector[smart_industry::new_item_stack(20, 2)],
        vector[smart_industry::new_recipe_slot(10, 5, 500)],
        vector[smart_industry::new_recipe_slot(20, 1, 100)],
    )
}

public struct IndustryBindingFixture has drop {
    assembly: ID,
    requester: ID,
    source: ID,
    source_owner: ID,
    destination: ID,
    destination_owner: ID,
}

fun create_binding_character(
    registry: &mut ObjectRegistry, acl: &AdminACL, item: u32, wallet: address, ctx: &mut TxContext,
): Character {
    character::create_character(registry, acl, item, tenant(), 100, wallet, b"owner".to_string(), ctx)
}

fun setup_industry_binding(ts: &mut ts::Scenario): IndustryBindingFixture {
    smart_industry::init_for_testing(ts.ctx());
    test_helpers::setup_world(ts);
    test_helpers::configure_assembly_energy(ts);
    test_helpers::register_server_address(ts);
    ts.next_tx(admin());
    let mut registry = ts.take_shared<ObjectRegistry>();
    let acl = ts.take_shared<AdminACL>();
    let requester = create_binding_character(&mut registry, &acl, 2001, user_a(), ts.ctx());
    let source_owner = create_binding_character(&mut registry, &acl, 2002, SOURCE_OWNER, ts.ctx());
    let destination_owner = create_binding_character(&mut registry, &acl, 2003, user_b(), ts.ctx());
    let mut source = network_node::anchor(&mut registry, &source_owner, &acl, 5000, 111000,
        LOCATION_HASH, 1_000, 3_600_000, 100, ts.ctx());
    let destination = network_node::anchor(&mut registry, &destination_owner, &acl, 5001, 111000,
        LOCATION_HASH, 1_000, 3_600_000, 100, ts.ctx());
    let assembly = assembly::anchor(&mut registry, &mut source, &requester, &acl, 1001, 8888, LOCATION_HASH, ts.ctx());
    let fixture = IndustryBindingFixture {
        assembly: assembly.id(), requester: requester.id(),
        source: source.id(), source_owner: source_owner.id(),
        destination: destination.id(), destination_owner: destination_owner.id(),
    };
    assembly.share_assembly(&acl, ts.ctx());
    source.share_network_node(&acl, ts.ctx());
    destination.share_network_node(&acl, ts.ctx());
    requester.share_character(&acl, ts.ctx());
    source_owner.share_character(&acl, ts.ctx());
    destination_owner.share_character(&acl, ts.ctx());
    ts::return_shared(acl);
    ts::return_shared(registry);
    fixture
}

fun binding_lane_states(): vector<LaneState> {
    vector[
        smart_industry::new_lane_state(1, sample(10),
            smart_industry::new_production(8, 1, 3, 1, 90_000, 150_000, b"".to_string())),
        smart_industry::new_lane_state(2, sample(25),
            smart_industry::new_production(9, 1, 0, 4, 92_000, 152_000, b"".to_string())),
    ]
}

fun create_active_industry(ts: &mut ts::Scenario, assembly_id: ID, clock: &Clock): ID {
    ts.next_tx(admin());
    let mut registry = ts.take_shared<SmartIndustryRegistry>();
    let assembly = ts.take_shared_by_id<Assembly>(assembly_id);
    let acl = ts.take_shared<AdminACL>();
    let industry_id = object::id_from_address(derived_object::derive_address(
        object::id(&registry), smart_industry::new_industry_key(assembly_id),
    ));
    smart_industry::create_with_lane_states(
        &mut registry, &assembly, &acl, 90_000, binding_lane_states(), clock, ts.ctx(),
    );
    ts::return_shared(assembly);
    ts::return_shared(registry);
    ts::return_shared(acl);
    industry_id
}

fun binding_endpoint(ts: &ts::Scenario, id: ID): NetworkBindingEndpoint {
    let node = ts.take_shared_by_id<NetworkNode>(id);
    let endpoint = assembly::network_binding_endpoint(&node);
    ts::return_shared(node);
    endpoint
}

fun binding_terms(
    ts: &mut ts::Scenario, fixture: &IndustryBindingFixture, operation: vector<u8>, from: ID, to: Option<ID>,
): NetworkBindingChange {
    ts.next_tx(user_a());
    let assembly = ts.take_shared_by_id<Assembly>(fixture.assembly);
    let requester = ts.take_shared_by_id<Character>(fixture.requester);
    let source = option::some(binding_endpoint(ts, from));
    let destination = to.map!(|id| binding_endpoint(ts, id));
    let change = assembly.new_network_binding_change(&requester, operation, source, destination, 30000142);
    ts::return_shared(assembly);
    ts::return_shared(requester);
    change
}

fun issue_binding_grant(
    ts: &mut ts::Scenario, fixture: &IndustryBindingFixture, node_id: ID,
    change: NetworkBindingChange, clock: &Clock, alternate_cap: Option<ID>,
): ID {
    let source = node_id == fixture.source;
    ts.next_tx(if (source) SOURCE_OWNER else user_b());
    let assembly = ts.take_shared_by_id<Assembly>(fixture.assembly);
    let node = ts.take_shared_by_id<NetworkNode>(node_id);
    let mut owner = ts.take_shared_by_id<Character>(if (source) fixture.source_owner else fixture.destination_owner);
    let ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(alternate_cap.destroy_with_default(node.owner_cap_id()));
    let grant = assembly.grant_network_binding_change(&node, &mut owner, ticket, change, GRANT_EXPIRY, clock, ts.ctx());
    ts::return_shared(assembly);
    ts::return_shared(node);
    ts::return_shared(owner);
    grant
}

fun binding_approval(
    ts: &mut ts::Scenario, assembly: &Assembly, node: &NetworkNode, owner_id: ID, grant_id: ID,
    terms: &NetworkBindingChange, registry: &ServerAddressRegistry, clock: &Clock,
): (NetworkBindingAuthorization, Character) {
    let mut owner = ts.take_shared_by_id<Character>(owner_id);
    let ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(node.owner_cap_id());
    let grant = ts.take_shared_by_id<NetworkBindingGrant>(grant_id);
    let proof = bcs::to_bytes(&location::create_location_proof(
        server_admin(), user_a(), assembly.id(), LOCATION_HASH, node.id(), LOCATION_HASH,
        80_000, assembly::network_binding_proof_data(terms), GRANT_EXPIRY + 1_000, x"00",
    ));
    let approval = assembly::authorize_network_binding_change_for_testing(
        grant, assembly, node, &mut owner, ticket, proof, registry, clock, ts.ctx(),
    );
    (approval, owner)
}

fun assert_binding_preserves_industry(
    ts: &mut ts::Scenario, fixture: &IndustryBindingFixture, industry_id: ID, power: Option<ID>, revision: u64,
) {
    ts.next_tx(user_a());
    let assembly = ts.take_shared_by_id<Assembly>(fixture.assembly);
    let source = ts.take_shared_by_id<NetworkNode>(fixture.source);
    let destination = ts.take_shared_by_id<NetworkNode>(fixture.destination);
    let industry = ts.take_shared_by_id<SmartIndustry>(industry_id);
    assert_eq!(*assembly.energy_source_id(), power);
    assert_eq!(assembly.network_binding_revision(), revision);
    assert_eq!(source.is_assembly_connected(fixture.assembly), power == option::some(fixture.source));
    assert_eq!(destination.is_assembly_connected(fixture.assembly), power == option::some(fixture.destination));
    assert_eq!(industry.assembly_id(), fixture.assembly);
    assert_eq!(industry.assembly_key(), assembly.key());
    assert_eq!(industry.revision(), 1);
    assert_eq!(industry.assembly_status(), 1);
    assert_eq!(industry.synced_at_ms(), CHAIN_TIME);
    assert_eq!(*industry.snapshot(), sample(10));
    let lanes = binding_lane_states();
    assert_eq!(*industry.lane_states(), lanes);
    assert_eq!(industry.production(), smart_industry::lane_state_production(&lanes[0]));
    ts::return_shared(assembly);
    ts::return_shared(source);
    ts::return_shared(destination);
    ts::return_shared(industry);
}

#[test]
fun industry_power_relink_and_delink_preserve_inventory_and_active_production_lanes() {
    let mut ts = ts::begin(governor());
    let fixture = setup_industry_binding(&mut ts);
    let mut clock = clock::create_for_testing(ts.ctx());
    clock.set_for_testing(CHAIN_TIME);
    let industry = create_active_industry(&mut ts, fixture.assembly, &clock);
    assert!(assembly::is_network_binding_supported());

    let terms = binding_terms(&mut ts, &fixture, RELINK_OPERATION_ID, fixture.source, option::some(fixture.destination));
    let source_grant = issue_binding_grant(&mut ts, &fixture, fixture.source, terms, &clock, option::none());
    assert_binding_preserves_industry(&mut ts, &fixture, industry, option::some(fixture.source), 0);
    let destination_grant = issue_binding_grant(&mut ts, &fixture, fixture.destination, terms, &clock, option::none());
    assert_binding_preserves_industry(&mut ts, &fixture, industry, option::some(fixture.source), 0);

    ts.next_tx(user_a());
    let mut assembly = ts.take_shared_by_id<Assembly>(fixture.assembly);
    let mut source = ts.take_shared_by_id<NetworkNode>(fixture.source);
    let mut destination = ts.take_shared_by_id<NetworkNode>(fixture.destination);
    let mut requester = ts.take_shared_by_id<Character>(fixture.requester);
    let registry = ts.take_shared<ServerAddressRegistry>();
    let energy = ts.take_shared<EnergyConfig>();
    let (from, source_owner) = binding_approval(&mut ts, &assembly, &source,
        fixture.source_owner, source_grant, &terms, &registry, &clock);
    let (to, destination_owner) = binding_approval(&mut ts, &assembly, &destination,
        fixture.destination_owner, destination_grant, &terms, &registry, &clock);
    let ticket = ts::receiving_ticket_by_id<OwnerCap<Assembly>>(assembly.owner_cap_id());
    let (cap, receipt) = requester.borrow_owner_cap(ticket, ts.ctx());
    assembly.relink_network_node(&requester, &cap, &receipt, &mut source, &mut destination,
        &source_owner, &destination_owner, from, to, &energy, ts.ctx());
    requester.return_owner_cap(cap, receipt);
    ts::return_shared(assembly);
    ts::return_shared(source);
    ts::return_shared(destination);
    ts::return_shared(requester);
    ts::return_shared(source_owner);
    ts::return_shared(destination_owner);
    ts::return_shared(registry);
    ts::return_shared(energy);
    assert_binding_preserves_industry(&mut ts, &fixture, industry, option::some(fixture.destination), 1);

    let terms = binding_terms(&mut ts, &fixture, DELINK_OPERATION_ID, fixture.destination, option::none());
    let grant = issue_binding_grant(&mut ts, &fixture, fixture.destination, terms, &clock, option::none());
    ts.next_tx(user_a());
    let mut assembly = ts.take_shared_by_id<Assembly>(fixture.assembly);
    let mut destination = ts.take_shared_by_id<NetworkNode>(fixture.destination);
    let mut requester = ts.take_shared_by_id<Character>(fixture.requester);
    let registry = ts.take_shared<ServerAddressRegistry>();
    let (approval, owner) = binding_approval(&mut ts, &assembly, &destination,
        fixture.destination_owner, grant, &terms, &registry, &clock);
    let ticket = ts::receiving_ticket_by_id<OwnerCap<Assembly>>(assembly.owner_cap_id());
    let (cap, receipt) = requester.borrow_owner_cap(ticket, ts.ctx());
    assembly.delink_network_node(&requester, &cap, &receipt, &mut destination, &owner, approval, ts.ctx());
    requester.return_owner_cap(cap, receipt);
    ts::return_shared(assembly);
    ts::return_shared(destination);
    ts::return_shared(requester);
    ts::return_shared(owner);
    ts::return_shared(registry);
    assert_binding_preserves_industry(&mut ts, &fixture, industry, option::none(), 2);
    clock.destroy_for_testing();
    ts.end();
}

#[test]
#[expected_failure(abort_code = storage_unit::ENetworkBindingOwnerMismatch)]
fun industry_power_approval_rejects_a_duplicate_network_node_cap() {
    let mut ts = ts::begin(governor());
    let fixture = setup_industry_binding(&mut ts);
    let mut clock = clock::create_for_testing(ts.ctx());
    clock.set_for_testing(CHAIN_TIME);
    create_active_industry(&mut ts, fixture.assembly, &clock);
    ts.next_tx(admin());
    let acl = ts.take_shared<AdminACL>();
    let duplicate = access::create_owner_cap_by_id<NetworkNode>(fixture.destination, &acl, ts.ctx());
    let duplicate_id = object::id(&duplicate);
    access::transfer_owner_cap(duplicate, fixture.destination_owner.to_address());
    ts::return_shared(acl);
    let terms = binding_terms(&mut ts, &fixture, RELINK_OPERATION_ID, fixture.source, option::some(fixture.destination));
    issue_binding_grant(&mut ts, &fixture, fixture.destination, terms, &clock, option::some(duplicate_id));
    clock.destroy_for_testing();
    ts.end();
}

fun create_record(ts: &mut ts::Scenario, assembly_id: ID, sender: address, observed: u64): ID {
    ts::next_tx(ts, sender);
    let mut registry = ts::take_shared<SmartIndustryRegistry>(ts);
    let assembly = ts::take_shared_by_id<Assembly>(ts, assembly_id);
    let acl = ts::take_shared<AdminACL>(ts);
    let mut clock = clock::create_for_testing(ts.ctx());
    clock.set_for_testing(CHAIN_TIME);
    let expected_id = object::id_from_address(
        derived_object::derive_address(
            object::id(&registry),
            smart_industry::new_industry_key(assembly_id),
        ),
    );
    smart_industry::create(&mut registry, &assembly, &acl, observed, sample(10), &clock, ts.ctx());
    clock.destroy_for_testing();
    ts::return_shared(acl);
    ts::return_shared(assembly);
    ts::return_shared(registry);
    expected_id
}

fun sync_record(
    ts: &mut ts::Scenario,
    industry_id: ID,
    assembly_id: ID,
    sender: address,
    expected_revision: u64,
    observed: u64,
) {
    ts::next_tx(ts, sender);
    let mut industry = ts::take_shared_by_id<SmartIndustry>(ts, industry_id);
    let assembly = ts::take_shared_by_id<Assembly>(ts, assembly_id);
    let acl = ts::take_shared<AdminACL>(ts);
    let mut clock = clock::create_for_testing(ts.ctx());
    clock.set_for_testing(CHAIN_TIME);
    smart_industry::sync(
        &mut industry,
        &assembly,
        &acl,
        expected_revision,
        observed,
        sample(25),
        &clock,
        ts.ctx(),
    );
    clock.destroy_for_testing();
    ts::return_shared(acl);
    ts::return_shared(assembly);
    ts::return_shared(industry);
}

#[test]
fun creates_deterministic_sidecar_and_replaces_snapshot() {
    let mut ts = ts::begin(governor());
    let (parent, _) = setup(&mut ts);
    let industry_id = create_record(&mut ts, parent, admin(), 90_000);
    ts::next_tx(&mut ts, admin());
    let industry = ts::take_shared_by_id<SmartIndustry>(&ts, industry_id);
    let registry = ts::take_shared<ObjectRegistry>(&ts);
    assert!(registry.object_exists(test_helpers::in_game_id(1001)), 0);
    assert_eq!(industry.id(), industry_id);
    assert_eq!(industry.assembly_id(), parent);
    assert_eq!(industry.assembly_key(), test_helpers::in_game_id(1001));
    assert_eq!(industry.type_id(), 8888);
    assert_eq!(industry.assembly_status(), 1);
    assert_eq!(industry.revision(), 1);
    assert_eq!(industry.observed_at_ms(), 90_000);
    assert_eq!(industry.synced_at_ms(), CHAIN_TIME);
    assert_eq!(smart_industry::owner_id(industry.snapshot()), 2001);
    assert_eq!(smart_industry::solar_system_id(industry.snapshot()), 30000142);
    assert_eq!(smart_industry::blueprint_id(industry.snapshot()), 9001);
    assert_eq!(smart_industry::run_time(industry.snapshot()), 60);
    assert_eq!(smart_industry::item_quantity(&smart_industry::inputs(industry.snapshot())[0]), 10);
    assert_eq!(
        smart_industry::recipe_max_quantity(
            &smart_industry::blueprint_inputs(industry.snapshot())[0],
        ),
        500,
    );
    ts::return_shared(registry);
    ts::return_shared(industry);

    sync_record(&mut ts, industry_id, parent, admin(), 1, 95_000);
    ts::next_tx(&mut ts, admin());
    let industry = ts::take_shared_by_id<SmartIndustry>(&ts, industry_id);
    assert_eq!(industry.revision(), 2);
    assert_eq!(industry.observed_at_ms(), 95_000);
    assert_eq!(smart_industry::item_quantity(&smart_industry::inputs(industry.snapshot())[0]), 25);
    ts::return_shared(industry);
    ts.end();
}

#[test]
fun status_is_derived_from_the_online_parent() {
    let mut ts = ts::begin(governor());
    // The latest receiving ticket belongs to the second assembly.
    let (_, parent) = setup(&mut ts);
    test_helpers::configure_assembly_energy(&mut ts);
    ts::next_tx(&mut ts, user_a());
    let mut character = ts::take_shared<Character>(&ts);
    let character_id = object::id(&character);
    let mut node = ts::take_shared<NetworkNode>(&ts);
    let mut assembly = ts::take_shared_by_id<Assembly>(&ts, parent);
    let energy_config = ts::take_shared<EnergyConfig>(&ts);
    let clock = clock::create_for_testing(ts.ctx());
    let (node_cap, node_receipt) = character.borrow_owner_cap<NetworkNode>(
        ts::most_recent_receiving_ticket<OwnerCap<NetworkNode>>(&character_id),
        ts.ctx(),
    );
    node.deposit_fuel_test(&node_cap, 1, 10, 10, &clock);
    node.online(&node_cap, &clock);
    character.return_owner_cap(node_cap, node_receipt);
    let (assembly_cap, assembly_receipt) = character.borrow_owner_cap<Assembly>(
        ts::most_recent_receiving_ticket<OwnerCap<Assembly>>(&character_id),
        ts.ctx(),
    );
    assembly.online(&mut node, &energy_config, &assembly_cap);
    character.return_owner_cap(assembly_cap, assembly_receipt);
    clock.destroy_for_testing();
    ts::return_shared(energy_config);
    ts::return_shared(assembly);
    ts::return_shared(node);
    ts::return_shared(character);

    let industry_id = create_record(&mut ts, parent, admin(), 90_000);
    ts::next_tx(&mut ts, admin());
    let industry = ts::take_shared_by_id<SmartIndustry>(&ts, industry_id);
    assert_eq!(industry.assembly_status(), 2);
    ts::return_shared(industry);
    ts.end();
}

#[test]
fun accepts_empty_facility_and_future_skew_boundary() {
    let empty = smart_industry::new_snapshot(
        2001,
        30000142,
        0,
        0,
        vector[],
        vector[],
        vector[],
        vector[],
    );
    assert_eq!(smart_industry::blueprint_id(&empty), 0);
    assert!(smart_industry::inputs(&empty).is_empty(), 0);
    let mut ts = ts::begin(governor());
    let (parent, _) = setup(&mut ts);
    create_record(&mut ts, parent, admin(), CHAIN_TIME + smart_industry::max_future_skew_ms());
    ts.end();
}

#[test]
#[expected_failure(abort_code = access::EUnauthorizedSponsor)]
fun unauthorized_create_rejected() {
    let mut ts = ts::begin(governor());
    let (parent, _) = setup(&mut ts);
    create_record(&mut ts, parent, @0xDEAD, 90_000);
    ts.end();
}

#[test]
#[expected_failure(abort_code = access::EUnauthorizedSponsor)]
fun unauthorized_sync_rejected() {
    let mut ts = ts::begin(governor());
    let (parent, _) = setup(&mut ts);
    let industry = create_record(&mut ts, parent, admin(), 90_000);
    sync_record(&mut ts, industry, parent, @0xDEAD, 1, 95_000);
    ts.end();
}

#[test]
#[expected_failure(abort_code = derived_object::EObjectAlreadyExists)]
fun duplicate_creation_rejected() {
    let mut ts = ts::begin(governor());
    let (parent, _) = setup(&mut ts);
    create_record(&mut ts, parent, admin(), 90_000);
    create_record(&mut ts, parent, admin(), 95_000);
    ts.end();
}

#[test]
#[expected_failure(abort_code = smart_industry::EAssemblyMismatch)]
fun another_parent_rejected() {
    let mut ts = ts::begin(governor());
    let (parent, other) = setup(&mut ts);
    let industry = create_record(&mut ts, parent, admin(), 90_000);
    sync_record(&mut ts, industry, other, admin(), 1, 95_000);
    ts.end();
}

#[test]
#[expected_failure(abort_code = smart_industry::EStaleRevision)]
fun stale_revision_rejected() {
    let mut ts = ts::begin(governor());
    let (parent, _) = setup(&mut ts);
    let industry = create_record(&mut ts, parent, admin(), 90_000);
    sync_record(&mut ts, industry, parent, admin(), 0, 95_000);
    ts.end();
}

#[test]
#[expected_failure(abort_code = smart_industry::EStaleObservation)]
fun repeated_observation_rejected() {
    let mut ts = ts::begin(governor());
    let (parent, _) = setup(&mut ts);
    let industry = create_record(&mut ts, parent, admin(), 90_000);
    sync_record(&mut ts, industry, parent, admin(), 1, 90_000);
    ts.end();
}

#[test]
#[expected_failure(abort_code = smart_industry::EStaleObservation)]
fun older_observation_rejected() {
    let mut ts = ts::begin(governor());
    let (parent, _) = setup(&mut ts);
    let industry = create_record(&mut ts, parent, admin(), 90_000);
    sync_record(&mut ts, industry, parent, admin(), 1, 89_999);
    ts.end();
}

#[test]
#[expected_failure(abort_code = smart_industry::EFutureObservation)]
fun future_creation_rejected() {
    let mut ts = ts::begin(governor());
    let (parent, _) = setup(&mut ts);
    create_record(&mut ts, parent, admin(), CHAIN_TIME + 30_001);
    ts.end();
}

#[test]
#[expected_failure(abort_code = smart_industry::EFutureObservation)]
fun future_sync_rejected() {
    let mut ts = ts::begin(governor());
    let (parent, _) = setup(&mut ts);
    let industry = create_record(&mut ts, parent, admin(), 90_000);
    sync_record(&mut ts, industry, parent, admin(), 1, CHAIN_TIME + 30_001);
    ts.end();
}

#[test]
#[expected_failure(abort_code = smart_industry::EInvalidStack)]
fun zero_inventory_quantity_rejected() {
    smart_industry::new_item_stack(10, 0);
}

#[test]
#[expected_failure(abort_code = smart_industry::EInvalidStack)]
fun zero_inventory_type_rejected() {
    smart_industry::new_item_stack(0, 1);
}

#[test]
#[expected_failure(abort_code = smart_industry::EUnsortedTypes)]
fun duplicate_inventory_rejected() {
    smart_industry::new_snapshot(
        2001,
        30000142,
        0,
        0,
        vector[smart_industry::new_item_stack(10, 1), smart_industry::new_item_stack(10, 2)],
        vector[],
        vector[],
        vector[],
    );
}

#[test]
#[expected_failure(abort_code = smart_industry::EUnsortedTypes)]
fun descending_inventory_rejected() {
    smart_industry::new_snapshot(
        2001,
        30000142,
        0,
        0,
        vector[],
        vector[smart_industry::new_item_stack(20, 1), smart_industry::new_item_stack(10, 1)],
        vector[],
        vector[],
    );
}

#[test]
#[expected_failure(abort_code = smart_industry::ETooManyItems)]
fun oversized_inventory_rejected() {
    let mut items = vector[];
    let mut type_id = 1;
    while (type_id <= 257) {
        items.push_back(smart_industry::new_item_stack(type_id, 1));
        type_id = type_id + 1;
    };
    smart_industry::new_snapshot(2001, 30000142, 0, 0, items, vector[], vector[], vector[]);
}

#[test]
#[expected_failure(abort_code = smart_industry::EInvalidRecipe)]
fun recipe_exceeding_capacity_rejected() {
    smart_industry::new_recipe_slot(10, 10, 9);
}

#[test]
#[expected_failure(abort_code = smart_industry::EInvalidRecipe)]
fun zero_recipe_quantity_rejected() {
    smart_industry::new_recipe_slot(10, 0, 9);
}

#[test]
#[expected_failure(abort_code = smart_industry::EUnsortedTypes)]
fun duplicate_recipe_rejected() {
    smart_industry::new_snapshot(
        2001,
        30000142,
        9001,
        60,
        vector[],
        vector[],
        vector[
            smart_industry::new_recipe_slot(10, 1, 10),
            smart_industry::new_recipe_slot(10, 2, 20),
        ],
        vector[],
    );
}

#[test]
#[expected_failure(abort_code = smart_industry::EInvalidBlueprint)]
fun recipe_without_blueprint_rejected() {
    smart_industry::new_snapshot(
        2001,
        30000142,
        0,
        0,
        vector[],
        vector[],
        vector[smart_industry::new_recipe_slot(10, 1, 10)],
        vector[],
    );
}

#[test]
#[expected_failure(abort_code = smart_industry::EInvalidBlueprint)]
fun blueprint_without_runtime_rejected() {
    smart_industry::new_snapshot(2001, 30000142, 9001, 0, vector[], vector[], vector[], vector[]);
}

#[test]
#[expected_failure(abort_code = smart_industry::EInvalidIdentity)]
fun missing_owner_rejected() {
    smart_industry::new_snapshot(0, 30000142, 0, 0, vector[], vector[], vector[], vector[]);
}

#[test]
#[expected_failure(abort_code = smart_industry::EInvalidIdentity)]
fun missing_system_rejected() {
    smart_industry::new_snapshot(2001, 0, 0, 0, vector[], vector[], vector[], vector[]);
}

#[test]
fun production_upgrade_mirrors_paid_runs_and_stop_in_same_revision() {
    let mut ts = ts::begin(governor());
    let (parent, _) = setup(&mut ts);
    let industry_id = create_record(&mut ts, parent, admin(), 90_000);
    ts::next_tx(&mut ts, admin());
    let mut industry = ts::take_shared_by_id<SmartIndustry>(&ts, industry_id);
    smart_industry::remove_production_for_testing(&mut industry);
    assert!(!industry.has_production(), 0);
    assert_eq!(smart_industry::production_state(&industry.production()), 0);
    let assembly = ts::take_shared_by_id<Assembly>(&ts, parent);
    let acl = ts::take_shared<AdminACL>(&ts);
    let mut clock = clock::create_for_testing(ts.ctx());
    clock.set_for_testing(CHAIN_TIME);
    smart_industry::sync_with_production(
        &mut industry,
        &assembly,
        &acl,
        1,
        91_000,
        sample(5),
        smart_industry::new_production(8, 1, 3, 0, 91_000, 151_000, b"".to_string()),
        &clock,
        ts.ctx(),
    );
    assert!(industry.has_production(), 0);
    assert_eq!(industry.revision(), 2);
    assert_eq!(smart_industry::production_job_id(&industry.production()), 8);
    assert_eq!(smart_industry::production_state(&industry.production()), 1);
    assert_eq!(smart_industry::production_requested_runs(&industry.production()), 3);
    assert_eq!(smart_industry::item_quantity(&smart_industry::inputs(industry.snapshot())[0]), 5);
    smart_industry::sync_with_production(
        &mut industry,
        &assembly,
        &acl,
        2,
        92_000,
        sample(10),
        smart_industry::new_production(8, 2, 3, 1, 151_000, 211_000, b"".to_string()),
        &clock,
        ts.ctx(),
    );
    assert_eq!(smart_industry::production_state(&industry.production()), 2);
    assert_eq!(smart_industry::production_completed_runs(&industry.production()), 1);
    smart_industry::sync_with_production(
        &mut industry,
        &assembly,
        &acl,
        3,
        93_000,
        sample(10),
        smart_industry::new_production(8, 3, 3, 2, 151_000, 211_000, b"DISCONTINUED".to_string()),
        &clock,
        ts.ctx(),
    );
    assert_eq!(industry.revision(), 4);
    assert_eq!(smart_industry::production_completed_runs(&industry.production()), 2);
    assert_eq!(
        smart_industry::production_stop_reason(&industry.production()),
        b"DISCONTINUED".to_string(),
    );
    clock.destroy_for_testing();
    ts::return_shared(acl);
    ts::return_shared(assembly);
    ts::return_shared(industry);
    ts.end();
}

#[test]
fun production_accepts_continuous_and_completed_batches() {
    let continuous = smart_industry::new_production(1, 1, 0, 100, 1, 2, b"".to_string());
    assert_eq!(smart_industry::production_requested_runs(&continuous), 0);
    let completed = smart_industry::new_production(2, 3, 3, 3, 1, 2, b"COMPLETED".to_string());
    assert_eq!(smart_industry::production_state(&completed), 3);
}

#[test]
fun multiple_production_lanes_sync_in_one_revision_and_keep_lane_one_compatibility() {
    let mut ts = ts::begin(governor());
    let (parent, _) = setup(&mut ts);
    let industry_id = create_record(&mut ts, parent, admin(), 90_000);
    ts::next_tx(&mut ts, admin());
    let mut industry = ts::take_shared_by_id<SmartIndustry>(&ts, industry_id);
    let assembly = ts::take_shared_by_id<Assembly>(&ts, parent);
    let acl = ts::take_shared<AdminACL>(&ts);
    let mut clock = clock::create_for_testing(ts.ctx());
    clock.set_for_testing(CHAIN_TIME);
    smart_industry::sync_with_lanes(
        &mut industry,
        &assembly,
        &acl,
        1,
        91_000,
        sample(5),
        vector[
            smart_industry::new_lane_production(
                1,
                smart_industry::new_production(
                    8, 1, 3, 0, 91_000, 151_000, b"".to_string(),
                ),
            ),
            smart_industry::new_lane_production(
                2,
                smart_industry::new_production(
                    9, 1, 0, 4, 92_000, 152_000, b"".to_string(),
                ),
            ),
        ],
        &clock,
        ts.ctx(),
    );
    assert!(industry.has_lane_productions(), 0);
    assert_eq!(industry.revision(), 2);
    assert_eq!(smart_industry::production_job_id(&industry.production()), 8);
    let lanes = industry.lane_productions();
    assert_eq!(lanes.length(), 2);
    assert_eq!(smart_industry::lane_production_lane_id(&lanes[1]), 2);
    assert_eq!(
        smart_industry::production_job_id(&smart_industry::lane_production_value(&lanes[1])),
        9,
    );
    clock.destroy_for_testing();
    ts::return_shared(acl);
    ts::return_shared(assembly);
    ts::return_shared(industry);
    ts.end();
}

#[test]
fun complete_lane_states_keep_blueprints_and_escrow_independent() {
    let mut ts = ts::begin(governor());
    let (parent, _) = setup(&mut ts);
    let industry_id = create_record(&mut ts, parent, admin(), 90_000);
    ts::next_tx(&mut ts, admin());
    let mut industry = ts::take_shared_by_id<SmartIndustry>(&ts, industry_id);
    let assembly = ts::take_shared_by_id<Assembly>(&ts, parent);
    let acl = ts::take_shared<AdminACL>(&ts);
    let mut clock = clock::create_for_testing(ts.ctx());
    clock.set_for_testing(CHAIN_TIME);
    let empty_lane = smart_industry::new_snapshot(
        2001,
        30000142,
        0,
        0,
        vector[],
        vector[],
        vector[],
        vector[],
    );
    let producing_lane = smart_industry::new_snapshot(
        2001,
        30000142,
        9002,
        120,
        vector[smart_industry::new_item_stack(30, 17)],
        vector[smart_industry::new_item_stack(40, 6)],
        vector[smart_industry::new_recipe_slot(30, 3, 300)],
        vector[smart_industry::new_recipe_slot(40, 2, 200)],
    );
    smart_industry::sync_with_lane_states(
        &mut industry,
        &assembly,
        &acl,
        1,
        91_000,
        vector[
            smart_industry::new_lane_state(
                1,
                empty_lane,
                smart_industry::idle_production(),
            ),
            smart_industry::new_lane_state(
                2,
                producing_lane,
                smart_industry::new_production(
                    9, 1, 0, 4, 92_000, 152_000, b"".to_string(),
                ),
            ),
        ],
        &clock,
        ts.ctx(),
    );
    assert!(industry.has_lane_states(), 0);
    assert_eq!(smart_industry::blueprint_id(industry.snapshot()), 0);
    assert_eq!(smart_industry::production_state(&industry.production()), 0);
    let lanes = industry.lane_states();
    assert_eq!(lanes.length(), 2);
    assert_eq!(smart_industry::lane_state_lane_id(&lanes[1]), 2);
    assert_eq!(smart_industry::blueprint_id(smart_industry::lane_state_snapshot(&lanes[1])), 9002);
    assert_eq!(
        smart_industry::item_quantity(
            &smart_industry::inputs(smart_industry::lane_state_snapshot(&lanes[1]))[0],
        ),
        17,
    );
    let lane_two_production = smart_industry::lane_state_production(&lanes[1]);
    assert_eq!(smart_industry::production_job_id(&lane_two_production), 9);
    let productions = industry.lane_productions();
    assert_eq!(
        smart_industry::production_job_id(
            &smart_industry::lane_production_value(&productions[1]),
        ),
        9,
    );
    clock.destroy_for_testing();
    ts::return_shared(acl);
    ts::return_shared(assembly);
    ts::return_shared(industry);
    ts.end();
}

#[test]
#[expected_failure(abort_code = smart_industry::EInvalidLane)]
fun production_lanes_reject_zero_lane() {
    smart_industry::new_lane_production(0, smart_industry::idle_production());
}

#[test]
#[expected_failure(abort_code = smart_industry::EInvalidProduction)]
fun production_rejects_running_finished_batch() {
    smart_industry::new_production(1, 1, 3, 3, 1, 2, b"".to_string());
}

#[test]
#[expected_failure(abort_code = smart_industry::EInvalidProduction)]
fun production_rejects_early_completion() {
    smart_industry::new_production(1, 3, 3, 2, 1, 2, b"COMPLETED".to_string());
}

#[test]
#[expected_failure(abort_code = smart_industry::EInvalidProduction)]
fun production_rejects_invalid_deadline() {
    smart_industry::new_production(1, 1, 3, 0, 2, 2, b"".to_string());
}

#[test]
#[expected_failure(abort_code = smart_industry::EInvalidProduction)]
fun production_rejects_invalid_reason_token() {
    smart_industry::new_production(1, 3, 3, 0, 1, 2, b"manual".to_string());
}

#[test]
#[expected_failure(abort_code = access::EUnauthorizedSponsor)]
fun production_sync_rejects_unauthorized_writer() {
    let mut ts = ts::begin(governor());
    let (parent, _) = setup(&mut ts);
    let industry_id = create_record(&mut ts, parent, admin(), 90_000);
    ts::next_tx(&mut ts, @0xDEAD);
    let mut industry = ts::take_shared_by_id<SmartIndustry>(&ts, industry_id);
    let assembly = ts::take_shared_by_id<Assembly>(&ts, parent);
    let acl = ts::take_shared<AdminACL>(&ts);
    let clock = clock::create_for_testing(ts.ctx());
    smart_industry::sync_with_production(
        &mut industry,
        &assembly,
        &acl,
        1,
        91_000,
        sample(5),
        smart_industry::new_production(1, 1, 3, 0, 1, 2, b"".to_string()),
        &clock,
        ts.ctx(),
    );
    clock.destroy_for_testing();
    ts::return_shared(acl);
    ts::return_shared(assembly);
    ts::return_shared(industry);
    ts.end();
}
