#[test_only]
module world_catapult::catapult_tests;

use character::identity;
use core::{
    admin_service::{Self, AdminACL},
    entity::{Self, Entity},
    object_registry::ObjectRegistry,
    test_helpers::{Self, admin}
};
use power::grid_scenario;
use std::unit_test::assert_eq;
use sui::{clock, derived_object, test_scenario as ts};
use world_catapult::{catapult::{Self, Catapult, CatapultRegistry}, transport};

const CATAPULT_TYPE_ID: u64 = 95_627;
const NORMAL_GATE_TYPE_ID: u64 = 84_955;
const LOCATION_HASH: vector<u8> =
    x"7a8f3b2e9c4d1a6f5e8b2d9c3f7a1e5b7a8f3b2e9c4d1a6f5e8b2d9c3f7a1e5b";
const SOURCE_SYSTEM: u64 = 30_000_004;
const DESTINATION_SYSTEM: u64 = 30_000_006;
const MAX_DISTANCE: u64 = 1000;
const CATAPULT_ENERGY: u64 = 50;

fun setup(ts: &mut ts::Scenario, type_id: u64): (ID, ID, ID) {
    catapult::init_for_testing(ts.ctx());
    test_helpers::setup(ts);
    ts::next_tx(ts, admin());
    let mut registry = ts::take_shared<ObjectRegistry>(ts);
    let mut acl = ts::take_shared<AdminACL>(ts);
    admin_service::add_sponsors(&mut acl, vector[admin()], ts.ctx());
    let mut character = test_helpers::claim(&mut registry, &acl, 2001, ts.ctx());
    let mut req = identity::install(&mut character, 100, grid_scenario::owner(), ts.ctx());
    admin_service::verify_admin(&mut req, &acl, ts.ctx());
    character.complete_request(req);
    let character_id = character.id();
    entity::share(character);
    ts::return_shared(acl);
    ts::return_shared(registry);
    let clock = clock::create_for_testing(ts.ctx());
    let gate_id = grid_scenario::setup_entity(
        ts,
        vector[grid_scenario::mw(1000)],
        vector[90_000_000_000],
        &clock,
    );
    ts::next_tx(ts, admin());
    let mut gate = ts::take_shared_by_id<Entity>(ts, gate_id);
    let acl = ts::take_shared<AdminACL>(ts);
    let mut req = transport::install(
        &mut gate,
        type_id,
        MAX_DISTANCE,
        option::none(),
        grid_scenario::mw(CATAPULT_ENERGY),
        false,
        &clock,
        ts.ctx(),
    );
    admin_service::verify_admin(&mut req, &acl, ts.ctx());
    gate.complete_request(req);
    ts::return_shared(gate);
    ts::return_shared(acl);
    clock.destroy_for_testing();
    (character_id, gate_id, gate_id)
}

fun bring_catapult_online(ts: &mut ts::Scenario, _character_id: ID, _node_id: ID, gate_id: ID) {
    let clock = clock::create_for_testing(ts.ctx());
    grid_scenario::power_up(ts, gate_id, 1, &clock);
    grid_scenario::set_desired(ts, gate_id, transport::component_id(), true, &clock);
    clock.destroy_for_testing();
}

fun create_route(ts: &mut ts::Scenario, gate_id: ID, destination: u64, distance: u64): ID {
    ts::next_tx(ts, admin());
    let mut registry = ts::take_shared<CatapultRegistry>(ts);
    let gate = ts::take_shared_by_id<Entity>(ts, gate_id);
    let acl = ts::take_shared<AdminACL>(ts);
    let mut clock = clock::create_for_testing(ts.ctx());
    clock.set_for_testing(100_000);
    let expected_id = object::id_from_address(
        derived_object::derive_address(
            object::id(&registry),
            catapult::new_catapult_key(gate_id),
        ),
    );
    catapult::create(
        &mut registry,
        &gate,
        &acl,
        SOURCE_SYSTEM,
        destination,
        distance,
        &clock,
        ts.ctx(),
    );
    clock.destroy_for_testing();
    ts::return_shared(acl);
    ts::return_shared(gate);
    ts::return_shared(registry);
    expected_id
}

#[test]
fun creates_one_way_route_and_clears_it_without_a_destination_gate() {
    let mut ts = ts::begin(admin());
    let (_, _, gate_id) = setup(&mut ts, CATAPULT_TYPE_ID);
    let catapult_id = create_route(&mut ts, gate_id, DESTINATION_SYSTEM, 750);

    ts::next_tx(&mut ts, admin());
    let catapult = ts::take_shared_by_id<Catapult>(&ts, catapult_id);
    assert_eq!(catapult.id(), catapult_id);
    assert_eq!(catapult.gate_id(), gate_id);
    assert_eq!(catapult.source_solar_system_id(), SOURCE_SYSTEM);
    assert_eq!(catapult.destination_solar_system_id(), option::some(DESTINATION_SYSTEM));
    assert_eq!(catapult.distance(), 750);
    assert_eq!(catapult.revision(), 1);
    assert_eq!(catapult.updated_at_ms(), 100_000);
    ts::return_shared(catapult);

    ts::next_tx(&mut ts, admin());
    let mut catapult = ts::take_shared_by_id<Catapult>(&ts, catapult_id);
    let gate = ts::take_shared_by_id<Entity>(&ts, gate_id);
    let acl = ts::take_shared<AdminACL>(&ts);
    let mut clock = clock::create_for_testing(ts.ctx());
    clock.set_for_testing(110_000);
    catapult.sync_destination(
        &gate,
        &acl,
        1,
        SOURCE_SYSTEM,
        0,
        0,
        &clock,
        ts.ctx(),
    );
    assert_eq!(catapult.destination_solar_system_id(), option::none());
    assert_eq!(catapult.distance(), 0);
    assert_eq!(catapult.revision(), 2);
    assert_eq!(catapult.updated_at_ms(), 110_000);
    clock.destroy_for_testing();
    ts::return_shared(acl);
    ts::return_shared(gate);
    ts::return_shared(catapult);
    ts::end(ts);
}

#[test]
fun jumps_to_the_configured_system_without_a_destination_gate() {
    let mut ts = ts::begin(admin());
    let (character_id, node_id, gate_id) = setup(&mut ts, CATAPULT_TYPE_ID);
    let catapult_id = create_route(&mut ts, gate_id, DESTINATION_SYSTEM, 750);
    bring_catapult_online(&mut ts, character_id, node_id, gate_id);

    ts::next_tx(&mut ts, admin());
    let catapult = ts::take_shared_by_id<Catapult>(&ts, catapult_id);
    let gate = ts::take_shared_by_id<Entity>(&ts, gate_id);
    let character = ts::take_shared_by_id<Entity>(&ts, character_id);
    let acl = ts::take_shared<AdminACL>(&ts);
    let clock = clock::create_for_testing(ts.ctx());
    catapult.jump(&gate, &character, &acl, &clock, ts.ctx());
    clock.destroy_for_testing();
    ts::return_shared(acl);
    ts::return_shared(character);
    ts::return_shared(gate);
    ts::return_shared(catapult);
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = catapult::EOutOfRange)]
fun rejects_destination_outside_the_type_range() {
    let mut ts = ts::begin(admin());
    let (_, _, gate_id) = setup(&mut ts, CATAPULT_TYPE_ID);
    create_route(&mut ts, gate_id, DESTINATION_SYSTEM, MAX_DISTANCE + 1);
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = catapult::ENotCatapultType)]
fun rejects_a_normal_smart_gate() {
    let mut ts = ts::begin(admin());
    let (_, _, gate_id) = setup(&mut ts, NORMAL_GATE_TYPE_ID);
    create_route(&mut ts, gate_id, DESTINATION_SYSTEM, 10);
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = catapult::EStaleRevision)]
fun stale_route_revision_cannot_overwrite_newer_state() {
    let mut ts = ts::begin(admin());
    let (_, _, gate_id) = setup(&mut ts, CATAPULT_TYPE_ID);
    let catapult_id = create_route(&mut ts, gate_id, DESTINATION_SYSTEM, 750);
    ts::next_tx(&mut ts, admin());
    let mut catapult = ts::take_shared_by_id<Catapult>(&ts, catapult_id);
    let gate = ts::take_shared_by_id<Entity>(&ts, gate_id);
    let acl = ts::take_shared<AdminACL>(&ts);
    let clock = clock::create_for_testing(ts.ctx());
    catapult.sync_destination(
        &gate,
        &acl,
        0,
        SOURCE_SYSTEM,
        DESTINATION_SYSTEM,
        750,
        &clock,
        ts.ctx(),
    );
    clock.destroy_for_testing();
    ts::return_shared(acl);
    ts::return_shared(gate);
    ts::return_shared(catapult);
    ts::end(ts);
}

#[test]
#[expected_failure(abort_code = catapult::EGateOffline)]
fun jump_requires_the_source_catapult_online() {
    let mut ts = ts::begin(admin());
    let (character_id, _, gate_id) = setup(&mut ts, CATAPULT_TYPE_ID);
    let catapult_id = create_route(&mut ts, gate_id, DESTINATION_SYSTEM, 750);
    ts::next_tx(&mut ts, admin());
    let catapult = ts::take_shared_by_id<Catapult>(&ts, catapult_id);
    let gate = ts::take_shared_by_id<Entity>(&ts, gate_id);
    let character = ts::take_shared_by_id<Entity>(&ts, character_id);
    let acl = ts::take_shared<AdminACL>(&ts);
    let clock = clock::create_for_testing(ts.ctx());
    catapult.jump(&gate, &character, &acl, &clock, ts.ctx());
    clock.destroy_for_testing();
    ts::return_shared(acl);
    ts::return_shared(character);
    ts::return_shared(gate);
    ts::return_shared(catapult);
    ts::end(ts);
}

fun sync_route_with_participants(sender: address, payer: address) {
    let mut scenario = ts::begin(admin());
    let (_, _, gate_id) = setup(&mut scenario, CATAPULT_TYPE_ID);
    let route_id = create_route(&mut scenario, gate_id, DESTINATION_SYSTEM, 750);
    let builder = ts::ctx_builder_from_sender(sender)
        .set_reference_gas_price(scenario.ctx().reference_gas_price())
        .set_sponsor(payer);
    ts::next_with_context(&mut scenario, builder);
    let mut route = ts::take_shared_by_id<Catapult>(&scenario, route_id);
    let gate = ts::take_shared_by_id<Entity>(&scenario, gate_id);
    let acl = ts::take_shared<AdminACL>(&scenario);
    let clock = clock::create_for_testing(scenario.ctx());
    route.sync_destination(
        &gate,
        &acl,
        1,
        SOURCE_SYSTEM,
        DESTINATION_SYSTEM,
        700,
        &clock,
        scenario.ctx(),
    );
    assert_eq!(route.revision(), 2);
    assert_eq!(route.distance(), 700);
    ts::return_shared(route);
    ts::return_shared(gate);
    ts::return_shared(acl);
    clock.destroy_for_testing();
    scenario.end();
}

#[test]
fun authorized_server_can_update_route_with_an_unlisted_gas_payer() {
    sync_route_with_participants(admin(), @0xDEAD);
}

#[test]
fun authorized_sponsor_can_fund_a_player_route_update() {
    sync_route_with_participants(@0xB, admin());
}

#[test]
#[expected_failure(abort_code = catapult::EUnauthorizedSponsor)]
fun unlisted_sender_and_payer_cannot_update_route() {
    sync_route_with_participants(@0xB, @0xDEAD);
}

#[test]
#[expected_failure(abort_code = catapult::ECharacterTenantMismatch)]
fun jump_rejects_a_character_from_another_tenant() {
    let mut scenario = ts::begin(admin());
    let (character_id, node_id, gate_id) = setup(&mut scenario, CATAPULT_TYPE_ID);
    let route_id = create_route(&mut scenario, gate_id, DESTINATION_SYSTEM, 750);
    bring_catapult_online(&mut scenario, character_id, node_id, gate_id);
    ts::next_tx(&mut scenario, admin());
    let mut registry = ts::take_shared<ObjectRegistry>(&scenario);
    let acl = ts::take_shared<AdminACL>(&scenario);
    let (mut foreign, mut req) = entity::new(&mut registry, 2002, b"foreign".to_string());
    admin_service::verify_admin(&mut req, &acl, scenario.ctx());
    foreign.complete_request(req);
    let mut req = identity::install(&mut foreign, 100, grid_scenario::owner(), scenario.ctx());
    admin_service::verify_admin(&mut req, &acl, scenario.ctx());
    foreign.complete_request(req);
    let route = ts::take_shared_by_id<Catapult>(&scenario, route_id);
    let gate = ts::take_shared_by_id<Entity>(&scenario, gate_id);
    let clock = clock::create_for_testing(scenario.ctx());
    route.jump(&gate, &foreign, &acl, &clock, scenario.ctx());
    foreign.share();
    ts::return_shared(route);
    ts::return_shared(gate);
    ts::return_shared(acl);
    ts::return_shared(registry);
    clock.destroy_for_testing();
    scenario.end();
}
