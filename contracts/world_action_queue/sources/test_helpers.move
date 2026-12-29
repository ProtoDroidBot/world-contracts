#[test_only]
module world_action_queue::test_helpers;

use core::{
    admin_service::{Self, AdminACL},
    entity,
    object_registry::ObjectRegistry,
    test_helpers as core_helpers
};
use sui::test_scenario as ts;

public fun admin(): address { @0xA }

public fun governor(): address { admin() }

public fun server_admin(): address { @0xC }

public fun user_a(): address { @0xB }

public fun setup_world(scenario: &mut ts::Scenario) {
    core_helpers::setup(scenario);
}

public fun register_server_address(scenario: &mut ts::Scenario) {
    ts::next_tx(scenario, admin());
    let mut acl = ts::take_shared<AdminACL>(scenario);
    admin_service::add_admins(&mut acl, vector[server_admin()], scenario.ctx());
    ts::return_shared(acl);
}

/// Creates a genuine v1 entity and sends its current cap to the test owner.
public fun create_entity(scenario: &mut ts::Scenario, item_id: u64): ID {
    ts::next_tx(scenario, admin());
    let mut registry = ts::take_shared<ObjectRegistry>(scenario);
    let acl = ts::take_shared<AdminACL>(scenario);
    let mut e = core_helpers::claim(&mut registry, &acl, item_id, scenario.ctx());
    let mut req = e.mint_access(user_a(), true, scenario.ctx());
    admin_service::verify_admin(&mut req, &acl, scenario.ctx());
    e.complete_request(req);
    let id = e.id();
    entity::share(e);
    ts::return_shared(acl);
    ts::return_shared(registry);
    id
}
