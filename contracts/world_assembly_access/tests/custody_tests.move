#[test_only]
module world_assembly_access::custody_tests;

use core::{
    access,
    access_cap::AccessCap,
    action,
    admin_service::{Self, AdminACL},
    entity::{Self, Entity},
    object_registry::ObjectRegistry
};
use inventory::inventory;
use power::{grid_load, power_grid};
use sui::{clock, derived_object, test_scenario as ts};
use variant::variant::{Self, Variant, VariantRegistry};
use world_assembly_access::assembly_access::{
    Self,
    AssemblyAccessRegistry,
    AssemblyAccessPolicy,
    AssemblyAccessGrant,
};
use world_npc::test_helpers::{Self, admin, tenant, user_a};

const SLOT: u64 = 10;
const ACTOR: u32 = 999;
const ITEM: u64 = 55;
const GRANT: vector<u8> = x"11111111111141118111111111111111";
const OPERATION: vector<u8> = x"22222222222242228222222222222222";

fun build_inventory(
    registry: &mut ObjectRegistry,
    acl: &AdminACL,
    game_id: u64,
    scenario: &mut ts::Scenario,
): Entity {
    let (mut e, mut req) = entity::new(registry, game_id, tenant());
    admin_service::verify_admin(&mut req, acl, scenario.ctx());
    e.complete_request(req);
    let clock = clock::create_for_testing(scenario.ctx());
    let mut req = power_grid::install(&mut e, true, &clock, scenario.ctx());
    admin_service::verify_admin(&mut req, acl, scenario.ctx());
    e.complete_request(req);
    // A zero-draw module still has to be desired-online on a switched-on grid.
    let mut req = inventory::install(
        &mut e,
        SLOT,
        1,
        option::none(),
        1000,
        0,
        power_grid::firm(),
        0,
        0,
        true,
        &clock,
        scenario.ctx(),
    );
    admin_service::verify_admin(&mut req, acl, scenario.ctx());
    e.complete_request(req);
    let mut req = e.mint_access(user_a(), false, scenario.ctx());
    admin_service::verify_admin(&mut req, acl, scenario.ctx());
    e.complete_request(req);
    clock.destroy_for_testing();
    e
}

fun configure(scenario: &mut ts::Scenario, entity_id: ID): (ID, ID) {
    ts::next_tx(scenario, user_a());
    let mut registry = ts::take_shared<ObjectRegistry>(scenario);
    let mut access_registry = ts::take_shared<AssemblyAccessRegistry>(scenario);
    let e = ts::take_shared_by_id<Entity>(scenario, entity_id);
    let cap = ts::take_from_sender_by_id<AccessCap>(scenario, e.access_cap_id().destroy_some());
    assembly_access::create_policy(
        &mut registry,
        &mut access_registry,
        e.id(),
        &e,
        &cap,
        scenario.ctx(),
    );
    let policy_id = object::id_from_address(
        derived_object::derive_address(
            object::id(&access_registry),
            assembly_access::policy_key(entity_id),
        ),
    );
    ts::return_to_sender(scenario, cap);
    ts::return_shared(e);
    ts::return_shared(registry);
    ts::return_shared(access_registry);

    ts::next_tx(scenario, user_a());
    let mut registry = ts::take_shared<ObjectRegistry>(scenario);
    let mut e = ts::take_shared_by_id<Entity>(scenario, entity_id);
    let cap = ts::take_from_sender_by_id<AccessCap>(scenario, e.access_cap_id().destroy_some());
    let mut policy = ts::take_shared_by_id<AssemblyAccessPolicy>(scenario, policy_id);
    let clock = clock::create_for_testing(scenario.ctx());
    assembly_access::grant_by_owner(
        &mut registry,
        &mut policy,
        &e,
        &cap,
        GRANT,
        assembly_access::player_principal(),
        ACTOR.to_string(),
        assembly_access::inventory_deposit_capability() | assembly_access::inventory_withdraw_capability(),
        0,
        b"".to_string(),
        10000,
        false,
        0,
        &clock,
        scenario.ctx(),
    );
    let grant_id = object::id_from_address(
        derived_object::derive_address(policy_id, assembly_access::grant_key(policy_id, GRANT)),
    );
    assembly_access::bind_storage_unit(&policy, &mut e, &cap, scenario.ctx());
    let any = option::none();
    let mut req = e.enable_action(
        b"withdraw".to_string(),
        action::new(vector[inventory::withdraw_requirement(SLOT, any, any, any, any)]),
        scenario.ctx(),
    );
    e.verify_owner(&mut req, &cap);
    e.complete_request(req);
    let mut req = e.enable_action(
        b"deposit".to_string(),
        action::new(vector[inventory::deposit_requirement(SLOT, any, any, any, any)]),
        scenario.ctx(),
    );
    e.verify_owner(&mut req, &cap);
    e.complete_request(req);
    let mut req = e.enable_action(
        b"bridge".to_string(),
        action::new(vector[inventory::bridge_in_requirement(SLOT, any, any, any, any)]),
        scenario.ctx(),
    );
    e.verify_owner(&mut req, &cap);
    e.complete_request(req);
    ts::return_to_sender(scenario, cap);
    ts::return_shared(e);
    ts::return_shared(policy);
    ts::return_shared(registry);
    clock.destroy_for_testing();
    (policy_id, grant_id)
}

fun transfer_fixture(dock: bool) {
    let mut scenario = ts::begin(admin());
    test_helpers::setup_world(&mut scenario);
    assembly_access::init_for_testing(scenario.ctx());
    variant::init_for_testing(scenario.ctx());
    ts::next_tx(&mut scenario, admin());
    let mut registry = ts::take_shared<ObjectRegistry>(&scenario);
    let mut acl = ts::take_shared<AdminACL>(&scenario);
    admin_service::add_sponsors(&mut acl, vector[user_a()], scenario.ctx());
    let actor = test_helpers::create_character(
        &mut registry,
        &acl,
        ACTOR,
        tenant(),
        100,
        user_a(),
        b"pilot".to_string(),
        scenario.ctx(),
    );
    let actor_id = actor.id();
    entity::share(actor);
    let mut source = build_inventory(&mut registry, &acl, 1001, &mut scenario);
    let mut destination = build_inventory(&mut registry, &acl, 1002, &mut scenario);
    if (dock) {
        let (mut destination_req, mut source_req) = destination.dock(&mut source);
        admin_service::verify_admin(&mut destination_req, &acl, scenario.ctx());
        admin_service::verify_admin(&mut source_req, &acl, scenario.ctx());
        destination.complete_request(destination_req);
        source.complete_request(source_req);
    };
    let source_id = source.id();
    let destination_id = destination.id();
    entity::share(source);
    entity::share(destination);
    ts::return_shared(registry);
    ts::return_shared(acl);
    let mut variants = ts::take_shared<VariantRegistry>(&scenario);
    let variant_id = variants.register_for_testing(
        tenant(),
        ITEM,
        0,
        variant::units(),
        1,
        vector[],
        vector[],
        vector[],
    );
    ts::return_shared(variants);
    let (source_policy_id, source_grant_id) = configure(&mut scenario, source_id);
    let (destination_policy_id, destination_grant_id) = configure(&mut scenario, destination_id);

    ts::next_tx(&mut scenario, user_a());
    let mut source = ts::take_shared_by_id<Entity>(&scenario, source_id);
    let cap = ts::take_from_sender_by_id<AccessCap>(
        &scenario,
        source.access_cap_id().destroy_some(),
    );
    let acl = ts::take_shared<AdminACL>(&scenario);
    let variant = ts::take_immutable_by_id<Variant>(&scenario, variant_id);
    let mut req = source.interact(b"bridge".to_string(), scenario.ctx());
    inventory::game_item_to_chain_inventory(&mut source, &mut req, &variant, 20);
    admin_service::verify_sponsor(&mut req, &acl, scenario.ctx());
    let clock = clock::create_for_testing(scenario.ctx());
    grid_load::assert_online(&mut source, &mut req, &clock);
    access::verify_owner(&source, &mut req, &cap);
    source.complete_request(req);
    ts::return_to_sender(&scenario, cap);
    ts::return_shared(source);
    ts::return_shared(acl);
    ts::return_immutable(variant);
    clock.destroy_for_testing();

    ts::next_tx(&mut scenario, user_a());
    let actor = ts::take_shared_by_id<Entity>(&scenario, actor_id);
    let mut source = ts::take_shared_by_id<Entity>(&scenario, source_id);
    let mut destination = ts::take_shared_by_id<Entity>(&scenario, destination_id);
    let source_policy = ts::take_shared_by_id<AssemblyAccessPolicy>(&scenario, source_policy_id);
    let source_grant = ts::take_shared_by_id<AssemblyAccessGrant>(&scenario, source_grant_id);
    let destination_policy = ts::take_shared_by_id<AssemblyAccessPolicy>(
        &scenario,
        destination_policy_id,
    );
    let destination_grant = ts::take_shared_by_id<AssemblyAccessGrant>(
        &scenario,
        destination_grant_id,
    );
    let mut source_req = source.interact(b"withdraw".to_string(), scenario.ctx());
    let mut destination_req = destination.interact(b"deposit".to_string(), scenario.ctx());
    let clock = clock::create_for_testing(scenario.ctx());
    let key = variant::new_key(tenant(), ITEM, 0);
    assembly_access::move_open_between_storage_units(
        &source_policy,
        &source_grant,
        &mut source,
        &mut source_req,
        &destination_policy,
        &destination_grant,
        &mut destination,
        &mut destination_req,
        &actor,
        OPERATION,
        key,
        7,
        &clock,
        scenario.ctx(),
    );
    source.complete_request(source_req);
    destination.complete_request(destination_req);
    assert!(inventory::balance_of(&source, SLOT, key) == 13, 0);
    assert!(inventory::balance_of(&destination, SLOT, key) == 7, 0);
    ts::return_shared(actor);
    ts::return_shared(source);
    ts::return_shared(destination);
    ts::return_shared(source_policy);
    ts::return_shared(source_grant);
    ts::return_shared(destination_policy);
    ts::return_shared(destination_grant);
    clock.destroy_for_testing();
    scenario.end();
}

#[test]
fun grants_move_inventory_between_docked_v1_entities() { transfer_fixture(true); }

#[test]
#[expected_failure(abort_code = entity::ENotDocked)]
fun grants_cannot_bypass_upstream_docking_checks() { transfer_fixture(false); }
