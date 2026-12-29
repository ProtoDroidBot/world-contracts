#[test_only]
module world_assembly_access::assembly_access_tests;

use core::{
    access_cap::AccessCap,
    action,
    admin_service::{Self, AdminACL},
    entity::{Self, Entity},
    object_registry::ObjectRegistry
};
use std::{string::utf8, unit_test::assert_eq};
use sui::{clock, derived_object, test_scenario as ts};
use world_assembly_access::assembly_access::{
    Self,
    AssemblyAccessGrant,
    AssemblyAccessPolicy,
    AssemblyAccessRegistry,
    AssemblyAction,
};
use world_npc::test_helpers::{Self, admin, governor, tenant, user_a};

const CHARACTER_ITEM_ID: u32 = 1234;
const GRANT_ID: vector<u8> = x"11111111111141118111111111111111";
const ACTION_ID: vector<u8> = x"22222222222242228222222222222222";

fun create_character(scenario: &mut ts::Scenario): ID {
    assembly_access::init_for_testing(scenario.ctx());
    ts::next_tx(scenario, admin());
    let mut registry = ts::take_shared<ObjectRegistry>(scenario);
    let acl = ts::take_shared<AdminACL>(scenario);
    let character = test_helpers::create_character(
        &mut registry,
        &acl,
        CHARACTER_ITEM_ID,
        tenant(),
        100,
        user_a(),
        utf8(b"Access Tester"),
        scenario.ctx(),
    );
    let id = character.id();
    entity::share(character);
    ts::return_shared(registry);
    ts::return_shared(acl);
    id
}

#[test]
fun owner_grant_is_deterministic_and_recipient_can_relinquish() {
    let mut scenario = ts::begin(governor());
    test_helpers::setup_world(&mut scenario);
    let character_id = create_character(&mut scenario);

    ts::next_tx(&mut scenario, user_a());
    let mut registry = ts::take_shared<ObjectRegistry>(&scenario);
    let mut access_registry = ts::take_shared<AssemblyAccessRegistry>(&scenario);
    let character = ts::take_shared_by_id<Entity>(&scenario, character_id);
    let owner_cap = ts::take_from_sender<AccessCap>(&scenario);
    assembly_access::create_policy(
        &mut registry,
        &mut access_registry,
        character_id,
        &character,
        &owner_cap,
        scenario.ctx(),
    );
    let policy_id = object::id_from_address(
        derived_object::derive_address(
            object::id(&access_registry),
            assembly_access::policy_key(character_id),
        ),
    );
    ts::return_to_sender(&scenario, owner_cap);
    ts::return_shared(character);
    ts::return_shared(registry);
    ts::return_shared(access_registry);

    ts::next_tx(&mut scenario, user_a());
    let clock = clock::create_for_testing(scenario.ctx());
    let mut registry = ts::take_shared<ObjectRegistry>(&scenario);
    let mut policy = ts::take_shared_by_id<AssemblyAccessPolicy>(&scenario, policy_id);
    let character = ts::take_shared_by_id<Entity>(&scenario, character_id);
    let owner_cap = ts::take_from_sender<AccessCap>(&scenario);
    assembly_access::grant_by_owner(
        &mut registry,
        &mut policy,
        &character,
        &owner_cap,
        GRANT_ID,
        assembly_access::player_principal(),
        CHARACTER_ITEM_ID.to_string(),
        assembly_access::gui_view_capability() | assembly_access::manage_access_capability(),
        0,
        b"".to_string(),
        10_000,
        true,
        2,
        &clock,
        scenario.ctx(),
    );
    let grant_id = object::id_from_address(
        derived_object::derive_address(
            policy_id,
            assembly_access::grant_key(policy_id, GRANT_ID),
        ),
    );
    assert_eq!(assembly_access::policy_revision(&policy), 2);
    ts::return_to_sender(&scenario, owner_cap);
    ts::return_shared(character);
    ts::return_shared(policy);
    ts::return_shared(registry);
    clock.destroy_for_testing();

    ts::next_tx(&mut scenario, user_a());
    let mut policy = ts::take_shared_by_id<AssemblyAccessPolicy>(&scenario, policy_id);
    let mut grant = ts::take_shared_by_id<AssemblyAccessGrant>(&scenario, grant_id);
    let character = ts::take_shared_by_id<Entity>(&scenario, character_id);
    assert_eq!(assembly_access::grant_identifier(&grant), GRANT_ID);
    assert_eq!(assembly_access::grant_policy_id(&grant), policy_id);
    assert_eq!(assembly_access::grant_assembly_id(&grant), character_id);
    assert_eq!(assembly_access::recipient_kind(&grant), assembly_access::player_principal());
    assert_eq!(assembly_access::recipient_id(&grant), CHARACTER_ITEM_ID.to_string());
    assembly_access::revoke_by_character(
        &mut policy,
        &mut grant,
        &character,
        2,
        1,
        scenario.ctx(),
    );
    assert!(assembly_access::is_revoked(&grant), 0);
    assert_eq!(assembly_access::policy_revision(&policy), 3);
    assert_eq!(assembly_access::grant_revision(&grant), 2);
    ts::return_shared(character);
    ts::return_shared(grant);
    ts::return_shared(policy);
    scenario.end();
}

#[test]
fun owner_action_is_deterministic_and_claimed_from_the_shared_chain_queue() {
    let mut scenario = ts::begin(governor());
    test_helpers::setup_world(&mut scenario);
    let character_id = create_character(&mut scenario);

    ts::next_tx(&mut scenario, user_a());
    let clock = clock::create_for_testing(scenario.ctx());
    let mut access_registry = ts::take_shared<AssemblyAccessRegistry>(&scenario);
    let character = ts::take_shared_by_id<Entity>(&scenario, character_id);
    let owner_cap = ts::take_from_sender<AccessCap>(&scenario);
    assembly_access::queue_action(
        &mut access_registry,
        character_id,
        character_id,
        &character,
        &owner_cap,
        ACTION_ID,
        b"intelligence.remote-scan.execute",
        b"{}",
        x"1111111111111111111111111111111111111111111111111111111111111111",
        100,
        258,
        10_000,
        &clock,
        scenario.ctx(),
    );
    let action_object_id = object::id_from_address(
        derived_object::derive_address(
            object::id(&access_registry),
            assembly_access::action_key(ACTION_ID),
        ),
    );
    ts::return_to_sender(&scenario, owner_cap);
    ts::return_shared(character);
    ts::return_shared(access_registry);
    clock.destroy_for_testing();

    ts::next_tx(&mut scenario, user_a());
    let clock = clock::create_for_testing(scenario.ctx());
    let character = ts::take_shared_by_id<Entity>(&scenario, character_id);
    let mut action = ts::take_shared_by_id<AssemblyAction>(&scenario, action_object_id);
    let owner_cap = ts::take_from_sender<AccessCap>(&scenario);
    assert_eq!(assembly_access::action_id(&action), ACTION_ID);
    assert_eq!(assembly_access::action_status(&action), assembly_access::action_queued_status());
    assembly_access::claim_action(
        &mut action,
        &character,
        &owner_cap,
        1_000,
        &clock,
        scenario.ctx(),
    );
    assert_eq!(assembly_access::action_status(&action), assembly_access::action_claimed_status());
    ts::return_to_sender(&scenario, owner_cap);
    ts::return_shared(action);
    ts::return_shared(character);
    clock.destroy_for_testing();
    scenario.end();
}

/// A grant exposed as an actual v1 action, rather than a fabricated test request.
fun grant_fixture(scenario: &mut ts::Scenario): (ID, ID, ID) {
    test_helpers::setup_world(scenario);
    let character_id = create_character(scenario);
    ts::next_tx(scenario, user_a());
    let mut registry = ts::take_shared<ObjectRegistry>(scenario);
    let mut access_registry = ts::take_shared<AssemblyAccessRegistry>(scenario);
    let character = ts::take_shared_by_id<Entity>(scenario, character_id);
    let owner_cap = ts::take_from_sender<AccessCap>(scenario);
    assembly_access::create_policy(
        &mut registry,
        &mut access_registry,
        character_id,
        &character,
        &owner_cap,
        scenario.ctx(),
    );
    let policy_id = object::id_from_address(
        derived_object::derive_address(
            object::id(&access_registry),
            assembly_access::policy_key(character_id),
        ),
    );
    ts::return_to_sender(scenario, owner_cap);
    ts::return_shared(character);
    ts::return_shared(registry);
    ts::return_shared(access_registry);
    ts::next_tx(scenario, user_a());
    let clock = clock::create_for_testing(scenario.ctx());
    let mut registry = ts::take_shared<ObjectRegistry>(scenario);
    let mut policy = ts::take_shared_by_id<AssemblyAccessPolicy>(scenario, policy_id);
    let mut character = ts::take_shared_by_id<Entity>(scenario, character_id);
    let owner_cap = ts::take_from_sender<AccessCap>(scenario);
    assembly_access::grant_by_owner(
        &mut registry,
        &mut policy,
        &character,
        &owner_cap,
        GRANT_ID,
        assembly_access::player_principal(),
        CHARACTER_ITEM_ID.to_string(),
        assembly_access::inventory_withdraw_capability() | assembly_access::gui_view_capability(),
        0,
        b"".to_string(),
        10_000,
        false,
        0,
        &clock,
        scenario.ctx(),
    );
    let grant_id = object::id_from_address(
        derived_object::derive_address(policy_id, assembly_access::grant_key(policy_id, GRANT_ID)),
    );
    assembly_access::bind_storage_unit(&policy, &mut character, &owner_cap, scenario.ctx());
    let act = action::new(vector[
        assembly_access::grant_requirement(
            &policy,
            assembly_access::inventory_withdraw_capability(),
        ),
    ]);
    let mut req = character.enable_action(b"grant_check".to_string(), act, scenario.ctx());
    character.verify_owner(&mut req, &owner_cap);
    character.complete_request(req);
    ts::return_to_sender(scenario, owner_cap);
    ts::return_shared(character);
    ts::return_shared(policy);
    ts::return_shared(registry);
    clock.destroy_for_testing();
    (character_id, policy_id, grant_id)
}

fun authorize_grant(
    scenario: &mut ts::Scenario,
    character_id: ID,
    policy_id: ID,
    grant_id: ID,
    capability: u64,
) {
    ts::next_tx(scenario, user_a());
    let clock = clock::create_for_testing(scenario.ctx());
    let mut character = ts::take_shared_by_id<Entity>(scenario, character_id);
    let policy = ts::take_shared_by_id<AssemblyAccessPolicy>(scenario, policy_id);
    let grant = ts::take_shared_by_id<AssemblyAccessGrant>(scenario, grant_id);
    let mut req = character.interact(b"grant_check".to_string(), scenario.ctx());
    assembly_access::authorize_character(
        &mut req,
        &character,
        &policy,
        &grant,
        &character,
        capability,
        &clock,
        scenario.ctx(),
    );
    character.complete_request(req);
    ts::return_shared(character);
    ts::return_shared(policy);
    ts::return_shared(grant);
    clock.destroy_for_testing();
}

#[test]
fun direct_grant_satisfies_a_v1_action_request() {
    let mut scenario = ts::begin(governor());
    let (character_id, policy_id, grant_id) = grant_fixture(&mut scenario);
    authorize_grant(
        &mut scenario,
        character_id,
        policy_id,
        grant_id,
        assembly_access::inventory_withdraw_capability(),
    );
    scenario.end();
}

#[test]
#[expected_failure(abort_code = assembly_access::EPolicyMismatch)]
fun caller_cannot_substitute_a_weaker_capability_for_the_rule() {
    let mut scenario = ts::begin(governor());
    let (character_id, policy_id, grant_id) = grant_fixture(&mut scenario);
    authorize_grant(
        &mut scenario,
        character_id,
        policy_id,
        grant_id,
        assembly_access::gui_view_capability(),
    );
    scenario.end();
}

#[test]
#[expected_failure(abort_code = assembly_access::ENotAssemblyOwner)]
fun revoking_entity_access_invalidates_previously_issued_grants() {
    let mut scenario = ts::begin(governor());
    let (character_id, policy_id, grant_id) = grant_fixture(&mut scenario);
    ts::next_tx(&mut scenario, admin());
    let mut character = ts::take_shared_by_id<Entity>(&scenario, character_id);
    let acl = ts::take_shared<AdminACL>(&scenario);
    let mut req = character.revoke_access(scenario.ctx());
    admin_service::verify_admin(&mut req, &acl, scenario.ctx());
    character.complete_request(req);
    ts::return_shared(character);
    ts::return_shared(acl);
    authorize_grant(
        &mut scenario,
        character_id,
        policy_id,
        grant_id,
        assembly_access::inventory_withdraw_capability(),
    );
    scenario.end();
}

fun rotate_policy_cap(scenario: &mut ts::Scenario, character_id: ID, policy_id: ID) {
    ts::next_tx(scenario, admin());
    let mut character = ts::take_shared_by_id<Entity>(scenario, character_id);
    let acl = ts::take_shared<AdminACL>(scenario);
    let mut req = character.mint_access(user_a(), false, scenario.ctx());
    admin_service::verify_admin(&mut req, &acl, scenario.ctx());
    character.complete_request(req);
    ts::return_shared(character);
    ts::return_shared(acl);
    ts::next_tx(scenario, user_a());
    let character = ts::take_shared_by_id<Entity>(scenario, character_id);
    let cap = ts::take_from_sender_by_id<AccessCap>(
        scenario,
        character.access_cap_id().destroy_some(),
    );
    let mut policy = ts::take_shared_by_id<AssemblyAccessPolicy>(scenario, policy_id);
    assembly_access::rebind_policy(&mut policy, &character, &cap, 2);
    assert_eq!(assembly_access::policy_generation(&policy), 2);
    assert_eq!(assembly_access::policy_revision(&policy), 3);
    ts::return_shared(character);
    ts::return_shared(policy);
    ts::return_to_sender(scenario, cap);
}

#[test]
#[expected_failure(abort_code = assembly_access::EPolicyMismatch)]
fun rebind_never_reactivates_the_previous_owners_grants() {
    let mut scenario = ts::begin(governor());
    let (character_id, policy_id, grant_id) = grant_fixture(&mut scenario);
    rotate_policy_cap(&mut scenario, character_id, policy_id);
    authorize_grant(
        &mut scenario,
        character_id,
        policy_id,
        grant_id,
        assembly_access::inventory_withdraw_capability(),
    );
    scenario.end();
}

#[test]
fun current_owner_can_rebind_and_issue_new_grants() {
    let mut scenario = ts::begin(governor());
    let (character_id, policy_id, _) = grant_fixture(&mut scenario);
    rotate_policy_cap(&mut scenario, character_id, policy_id);
    ts::next_tx(&mut scenario, user_a());
    let character = ts::take_shared_by_id<Entity>(&scenario, character_id);
    let cap = ts::take_from_sender_by_id<AccessCap>(
        &scenario,
        character.access_cap_id().destroy_some(),
    );
    let mut policy = ts::take_shared_by_id<AssemblyAccessPolicy>(&scenario, policy_id);
    let mut registry = ts::take_shared<ObjectRegistry>(&scenario);
    let clock = clock::create_for_testing(scenario.ctx());
    let fresh_id = x"33333333333343338333333333333333";
    assembly_access::grant_by_owner(
        &mut registry,
        &mut policy,
        &character,
        &cap,
        fresh_id,
        assembly_access::player_principal(),
        CHARACTER_ITEM_ID.to_string(),
        assembly_access::inventory_withdraw_capability(),
        0,
        b"".to_string(),
        10000,
        false,
        0,
        &clock,
        scenario.ctx(),
    );
    let grant_id = object::id_from_address(
        derived_object::derive_address(policy_id, assembly_access::grant_key(policy_id, fresh_id)),
    );
    ts::return_to_sender(&scenario, cap);
    ts::return_shared(character);
    ts::return_shared(policy);
    ts::return_shared(registry);
    clock.destroy_for_testing();
    authorize_grant(
        &mut scenario,
        character_id,
        policy_id,
        grant_id,
        assembly_access::inventory_withdraw_capability(),
    );
    scenario.end();
}

#[test]
#[expected_failure(abort_code = assembly_access::ESubjectUnauthorized)]
fun same_numeric_character_id_from_another_tenant_cannot_revoke_grant() {
    let mut scenario = ts::begin(governor());
    let (_, policy_id, grant_id) = grant_fixture(&mut scenario);
    ts::next_tx(&mut scenario, admin());
    let mut registry = ts::take_shared<ObjectRegistry>(&scenario);
    let acl = ts::take_shared<AdminACL>(&scenario);
    let character = test_helpers::create_character(
        &mut registry,
        &acl,
        CHARACTER_ITEM_ID,
        b"other".to_string(),
        100,
        user_a(),
        b"other".to_string(),
        scenario.ctx(),
    );
    let other_id = character.id();
    entity::share(character);
    ts::return_shared(registry);
    ts::return_shared(acl);
    ts::next_tx(&mut scenario, user_a());
    let character = ts::take_shared_by_id<Entity>(&scenario, other_id);
    let mut policy = ts::take_shared_by_id<AssemblyAccessPolicy>(&scenario, policy_id);
    let mut grant = ts::take_shared_by_id<AssemblyAccessGrant>(&scenario, grant_id);
    assembly_access::revoke_by_character(&mut policy, &mut grant, &character, 2, 1, scenario.ctx());
    abort 0
}
