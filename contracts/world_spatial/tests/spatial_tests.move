#[test_only]
module world_spatial::spatial_tests;

use core::{
    action,
    admin_service::{Self, AdminACL},
    entity::{Self, Entity},
    object_registry::ObjectRegistry,
    test_helpers::{Self, admin, tenant}
};
use sui::test_scenario as ts;
use world_spatial::{location, rift};

const HASH: vector<u8> = x"0101010101010101010101010101010101010101010101010101010101010101";

fun spawn(scenario: &mut ts::Scenario): ID {
    test_helpers::setup(scenario);
    ts::next_tx(scenario, admin());
    let mut registry = ts::take_shared<ObjectRegistry>(scenario);
    let acl = ts::take_shared<AdminACL>(scenario);
    let mut rift = rift::spawn(&mut registry, &acl, 123, tenant(), HASH, scenario.ctx());
    let id = rift.id();
    let mut req = rift.enable_admin_action(
        b"broadcast".to_string(),
        action::new(vector[location::reveal_requirement()]),
        scenario.ctx(),
    );
    admin_service::verify_admin(&mut req, &acl, scenario.ctx());
    rift.complete_request(req);
    entity::share(rift);
    ts::return_shared(registry);
    ts::return_shared(acl);
    id
}

fun reveal(scenario: &mut ts::Scenario, id: ID, sender: address, verify: bool) {
    ts::next_tx(scenario, sender);
    let mut rift = ts::take_shared_by_id<Entity>(scenario, id);
    let acl = ts::take_shared<AdminACL>(scenario);
    let mut req = rift.interact(b"broadcast".to_string(), scenario.ctx());
    rift::broadcast_location(
        &mut rift,
        &mut req,
        42,
        b"1".to_string(),
        b"2".to_string(),
        b"3".to_string(),
    );
    if (verify) admin_service::verify_admin(&mut req, &acl, scenario.ctx());
    rift.complete_request(req);
    assert!(location::hash(&rift) == HASH);
    assert!(location::solar_system(&location::revealed(&rift).destroy_some()) == 42);
    ts::return_shared(rift);
    ts::return_shared(acl);
}

#[test]
fun rift_reveal_and_despawn_use_entity_lifecycle() {
    let mut scenario = ts::begin(admin());
    let id = spawn(&mut scenario);
    reveal(&mut scenario, id, admin(), true);
    ts::next_tx(&mut scenario, admin());
    let rift = ts::take_shared_by_id<Entity>(&scenario, id);
    let acl = ts::take_shared<AdminACL>(&scenario);
    rift::despawn(rift, &acl, scenario.ctx());
    ts::return_shared(acl);
    scenario.end();
}

#[test]
#[expected_failure(abort_code = admin_service::EUnauthorizedAdmin)]
fun player_cannot_reveal_rift() {
    let mut scenario = ts::begin(admin());
    let id = spawn(&mut scenario);
    reveal(&mut scenario, id, @0xBAD, true);
    scenario.end();
}

#[test]
#[expected_failure(abort_code = core::request::ERequestNotComplete)]
fun disclosure_cannot_skip_admin_requirement() {
    let mut scenario = ts::begin(admin());
    let id = spawn(&mut scenario);
    reveal(&mut scenario, id, @0xBAD, false);
    scenario.end();
}

#[test]
#[expected_failure(abort_code = location::EInvalidHash)]
fun malformed_commitment_is_rejected() {
    let mut scenario = ts::begin(admin());
    test_helpers::setup(&mut scenario);
    ts::next_tx(&mut scenario, admin());
    let mut registry = ts::take_shared<ObjectRegistry>(&scenario);
    let acl = ts::take_shared<AdminACL>(&scenario);
    let rift = rift::spawn(&mut registry, &acl, 123, tenant(), b"bad", scenario.ctx());
    entity::share(rift);
    ts::return_shared(registry);
    ts::return_shared(acl);
    scenario.end();
}
