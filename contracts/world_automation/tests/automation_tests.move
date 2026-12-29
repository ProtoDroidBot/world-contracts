#[test_only]
module world_automation::automation_tests;

use core::{access_cap::AccessCap, admin_service::AdminACL, entity::Entity};
use std::unit_test::assert_eq;
use sui::{clock, test_scenario as ts};
use world_action_queue::{
    action_queue::{Self, Action, ActionQueueRegistry, AssemblyActionQueue},
    test_helpers::{Self, governor, server_admin, user_a}
};
use world_automation::automation::{Self, AssemblyAutomationRoot, Automation, AutomationRegistry};

const AUTOMATION_ID: vector<u8> = x"6666666666664666a666666666666666";
const ACTION_ID: vector<u8> = x"7777777777774777a777777777777777";

fun setup(scenario: &mut ts::Scenario): ID {
    action_queue::init_for_testing(scenario.ctx());
    automation::init_for_testing(scenario.ctx());
    test_helpers::setup_world(scenario);
    test_helpers::register_server_address(scenario);
    test_helpers::create_entity(scenario, 6100)
}

#[test]
fun keeper_advances_bounded_workflow_and_records_completion() {
    let mut scenario = ts::begin(governor());
    let assembly_id = setup(&mut scenario);

    ts::next_tx(&mut scenario, user_a());
    let mut action_registry = ts::take_shared<ActionQueueRegistry>(&scenario);
    let mut automation_registry = ts::take_shared<AutomationRegistry>(&scenario);
    let character = ts::take_shared_by_id<Entity>(&scenario, assembly_id);
    let owner_cap = ts::take_from_sender<AccessCap>(&scenario);
    action_queue::create_queue(
        &mut action_registry,
        assembly_id,
        &character,
        &owner_cap,
        scenario.ctx(),
    );
    automation::create_root(
        &mut automation_registry,
        assembly_id,
        &character,
        &owner_cap,
        scenario.ctx(),
    );
    let queue_id = action_queue::queue_object_id(&action_registry, assembly_id);
    let root_id = automation::root_object_id(&automation_registry, assembly_id);
    ts::return_to_sender(&scenario, owner_cap);
    ts::return_shared(character);
    ts::return_shared(action_registry);
    ts::return_shared(automation_registry);

    ts::next_tx(&mut scenario, user_a());
    let mut clock = clock::create_for_testing(scenario.ctx());
    clock.set_for_testing(1_000);
    let mut root = ts::take_shared_by_id<AssemblyAutomationRoot>(&scenario, root_id);
    let character = ts::take_shared_by_id<Entity>(&scenario, assembly_id);
    let owner_cap = ts::take_from_sender<AccessCap>(&scenario);
    let step = automation::new_step(
        assembly_id,
        b"infrastructure.refuel",
        b"payload",
        vector[],
        0,
        10_000,
        2,
        500,
        automation::no_signal(),
        action_queue::normal_priority(),
        8,
    );
    automation::create_automation(
        &mut root,
        &character,
        &owner_cap,
        AUTOMATION_ID,
        10_000,
        vector[step],
        &clock,
        scenario.ctx(),
    );
    let workflow_id = automation::automation_object_id(&root, AUTOMATION_ID);
    ts::return_to_sender(&scenario, owner_cap);
    ts::return_shared(character);
    ts::return_shared(root);
    clock.destroy_for_testing();

    ts::next_tx(&mut scenario, user_a());
    let mut clock = clock::create_for_testing(scenario.ctx());
    clock.set_for_testing(1_100);
    let mut workflow = ts::take_shared_by_id<Automation>(&scenario, workflow_id);
    let character = ts::take_shared_by_id<Entity>(&scenario, assembly_id);
    let owner_cap = ts::take_from_sender<AccessCap>(&scenario);
    automation::activate(&mut workflow, &character, &owner_cap, &clock, scenario.ctx());
    ts::return_to_sender(&scenario, owner_cap);
    ts::return_shared(character);
    ts::return_shared(workflow);
    clock.destroy_for_testing();

    ts::next_tx(&mut scenario, server_admin());
    let mut clock = clock::create_for_testing(scenario.ctx());
    clock.set_for_testing(1_200);
    let mut workflow = ts::take_shared_by_id<Automation>(&scenario, workflow_id);
    let mut queue = ts::take_shared_by_id<AssemblyActionQueue>(&scenario, queue_id);
    let server_registry = ts::take_shared<AdminACL>(&scenario);
    automation::advance(
        &mut workflow,
        &mut queue,
        &server_registry,
        0,
        ACTION_ID,
        vector[],
        vector[],
        0,
        5_000,
        &clock,
        scenario.ctx(),
    );
    let action_id = action_queue::action_object_id(&queue, ACTION_ID);
    assert_eq!(automation::step_status(&workflow, 0), automation::step_queued_status());
    ts::return_shared(workflow);
    ts::return_shared(queue);
    ts::return_shared(server_registry);
    clock.destroy_for_testing();

    ts::next_tx(&mut scenario, server_admin());
    let mut clock = clock::create_for_testing(scenario.ctx());
    clock.set_for_testing(1_300);
    let mut workflow = ts::take_shared_by_id<Automation>(&scenario, workflow_id);
    let mut action = ts::take_shared_by_id<Action>(&scenario, action_id);
    let server_registry = ts::take_shared<AdminACL>(&scenario);
    action_queue::claim_server_action(
        &mut action,
        &server_registry,
        1_000,
        &clock,
        scenario.ctx(),
    );
    action_queue::complete_server_action(
        &mut action,
        &server_registry,
        true,
        b"done",
        &clock,
        scenario.ctx(),
    );
    automation::record_step_result(
        &mut workflow,
        0,
        &action,
        &server_registry,
        &clock,
        scenario.ctx(),
    );
    assert_eq!(automation::step_status(&workflow, 0), automation::step_succeeded_status());
    assert_eq!(automation::status(&workflow), automation::succeeded_status());
    ts::return_shared(workflow);
    ts::return_shared(action);
    ts::return_shared(server_registry);
    clock.destroy_for_testing();
    scenario.end();
}
