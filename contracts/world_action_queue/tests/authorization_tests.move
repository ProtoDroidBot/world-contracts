#[test_only]
module world_action_queue::authorization_tests;

use core::{access_cap::AccessCap, admin_service::{Self, AdminACL}, entity::{Self, Entity}};
use sui::test_scenario as ts;
use world_action_queue::{action_queue::{Self, ActionQueueRegistry}, authorization, test_helpers};

fun setup(scenario: &mut ts::Scenario): ID {
    action_queue::init_for_testing(scenario.ctx());
    test_helpers::setup_world(scenario);
    test_helpers::create_entity(scenario, 1234)
}

#[test]
#[expected_failure(abort_code = authorization::EWrongEntity)]
fun an_entity_cannot_authorize_another_entity_queue() {
    let mut scenario = ts::begin(test_helpers::admin());
    let entity_id = setup(&mut scenario);
    ts::next_tx(&mut scenario, test_helpers::user_a());
    let entity = ts::take_shared_by_id<Entity>(&scenario, entity_id);
    let cap = ts::take_from_sender<AccessCap>(&scenario);
    let mut registry = ts::take_shared<ActionQueueRegistry>(&scenario);
    action_queue::create_queue(
        &mut registry,
        object::id_from_address(@0xDEAD),
        &entity,
        &cap,
        scenario.ctx(),
    );
    ts::return_to_sender(&scenario, cap);
    ts::return_shared(entity);
    ts::return_shared(registry);
    scenario.end();
}

#[test]
#[expected_failure(abort_code = entity::ECapEntityMismatch)]
fun another_entity_cap_cannot_authorize_the_queue() {
    let mut scenario = ts::begin(test_helpers::admin());
    let entity_id = setup(&mut scenario);
    let other_id = test_helpers::create_entity(&mut scenario, 5678);
    ts::next_tx(&mut scenario, test_helpers::user_a());
    let entity = ts::take_shared_by_id<Entity>(&scenario, entity_id);
    let other = ts::take_shared_by_id<Entity>(&scenario, other_id);
    let cap = ts::take_from_sender_by_id<AccessCap>(
        &scenario,
        other.access_cap_id().destroy_some(),
    );
    let mut registry = ts::take_shared<ActionQueueRegistry>(&scenario);
    action_queue::create_queue(&mut registry, entity_id, &entity, &cap, scenario.ctx());
    ts::return_to_sender(&scenario, cap);
    ts::return_shared(entity);
    ts::return_shared(other);
    ts::return_shared(registry);
    scenario.end();
}

#[test]
#[expected_failure(abort_code = entity::EStaleAccessCap)]
fun revoked_cap_cannot_create_a_queue() {
    let mut scenario = ts::begin(test_helpers::admin());
    let entity_id = setup(&mut scenario);
    ts::next_tx(&mut scenario, test_helpers::admin());
    let mut entity = ts::take_shared_by_id<Entity>(&scenario, entity_id);
    let acl = ts::take_shared<AdminACL>(&scenario);
    let mut req = entity.revoke_access(scenario.ctx());
    admin_service::verify_admin(&mut req, &acl, scenario.ctx());
    entity.complete_request(req);
    ts::return_shared(entity);
    ts::return_shared(acl);
    ts::next_tx(&mut scenario, test_helpers::user_a());
    let entity = ts::take_shared_by_id<Entity>(&scenario, entity_id);
    let cap = ts::take_from_sender<AccessCap>(&scenario);
    let mut registry = ts::take_shared<ActionQueueRegistry>(&scenario);
    action_queue::create_queue(&mut registry, entity_id, &entity, &cap, scenario.ctx());
    ts::return_to_sender(&scenario, cap);
    ts::return_shared(entity);
    ts::return_shared(registry);
    scenario.end();
}

#[test]
#[expected_failure(abort_code = action_queue::EServerUnauthorized)]
fun an_unregistered_server_cannot_create_a_queue() {
    let mut scenario = ts::begin(test_helpers::admin());
    let entity_id = setup(&mut scenario);
    ts::next_tx(&mut scenario, test_helpers::user_a());
    let mut registry = ts::take_shared<ActionQueueRegistry>(&scenario);
    let acl = ts::take_shared<AdminACL>(&scenario);
    action_queue::create_server_queue(&mut registry, &acl, entity_id, scenario.ctx());
    ts::return_shared(registry);
    ts::return_shared(acl);
    scenario.end();
}
