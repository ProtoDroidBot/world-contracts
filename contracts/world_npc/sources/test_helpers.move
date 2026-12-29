#[test_only]
module world_npc::test_helpers;

use character::identity;
use core::{
    admin_service::{Self, AdminACL},
    entity::{Self, Entity},
    object_registry::{Self, ObjectRegistry}
};
use metadata::metadata;
use std::string::String;
use sui::test_scenario as ts;

public fun governor(): address { @0xA }

public fun admin(): address { @0xA }

public fun user_a(): address { @0xB }

public fun user_b(): address { @0xC }

public fun tenant(): String { b"test".to_string() }

public fun setup_world(scenario: &mut ts::Scenario) {
    object_registry::init_for_testing(scenario.ctx());
    admin_service::init_for_testing(scenario.ctx());
}

public fun create_character(
    registry: &mut ObjectRegistry,
    acl: &AdminACL,
    id: u32,
    tenant: String,
    tribe_id: u32,
    owner: address,
    name: String,
    ctx: &mut TxContext,
): Entity {
    let (mut character, mut req) = entity::new(registry, id as u64, tenant);
    admin_service::verify_admin(&mut req, acl, ctx);
    character.complete_request(req);
    let mut req = identity::install(&mut character, tribe_id, owner, ctx);
    admin_service::verify_admin(&mut req, acl, ctx);
    character.complete_request(req);
    let mut req = metadata::install(&mut character, name, b"".to_string(), b"".to_string(), ctx);
    admin_service::verify_admin(&mut req, acl, ctx);
    character.complete_request(req);
    let mut req = character.mint_access(owner, false, ctx);
    admin_service::verify_admin(&mut req, acl, ctx);
    character.complete_request(req);
    character
}
