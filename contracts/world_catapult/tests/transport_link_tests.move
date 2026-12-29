#[test_only]
module world_catapult::transport_link_tests;

use core::{
    access_cap::AccessCap,
    action,
    admin_service::{Self, AdminACL},
    entity::{Self, Entity},
    object_registry::ObjectRegistry,
    proof,
    test_helpers
};
use power::power_grid;
use std::{string::String, type_name, unit_test::assert_eq};
use sui::{clock::{Self, Clock}, test_scenario as ts};
use world_catapult::transport;
use world_spatial::location;

const OWNER: address = @0xB;
const HASH: vector<u8> = x"1111111111111111111111111111111111111111111111111111111111111111";
const OTHER_HASH: vector<u8> = x"2222222222222222222222222222222222222222222222222222222222222222";

fun create_gate(
    registry: &mut ObjectRegistry,
    acl: &AdminACL,
    id: u64,
    tenant: String,
    gate_type: u64,
    clock: &Clock,
    ctx: &mut TxContext,
): Entity {
    let (mut gate, mut req) = entity::new(registry, id, tenant);
    admin_service::verify_admin(&mut req, acl, ctx);
    gate.complete_request(req);
    let mut req = power_grid::install(&mut gate, false, clock, ctx);
    admin_service::verify_admin(&mut req, acl, ctx);
    gate.complete_request(req);
    let mut req = transport::install(
        &mut gate,
        gate_type,
        1000,
        option::none(),
        1,
        false,
        clock,
        ctx,
    );
    admin_service::verify_admin(&mut req, acl, ctx);
    gate.complete_request(req);
    let mut req = location::install(&mut gate, HASH, ctx);
    admin_service::verify_admin(&mut req, acl, ctx);
    gate.complete_request(req);
    let mut req = gate.mint_access(OWNER, true, ctx);
    admin_service::verify_admin(&mut req, acl, ctx);
    gate.complete_request(req);
    let mut req = gate.enable_admin_action(
        b"link".to_string(),
        action::new(vector[transport::link_requirement()]),
        ctx,
    );
    admin_service::verify_admin(&mut req, acl, ctx);
    gate.complete_request(req);
    let mut req = gate.enable_admin_action(
        b"unlink".to_string(),
        action::new(vector[transport::unlink_requirement()]),
        ctx,
    );
    admin_service::verify_admin(&mut req, acl, ctx);
    gate.complete_request(req);
    gate
}

fun setup(scenario: &mut ts::Scenario, target_tenant: String, target_type: u64): (ID, ID) {
    test_helpers::setup(scenario);
    ts::next_tx(scenario, test_helpers::admin());
    let mut registry = ts::take_shared<ObjectRegistry>(scenario);
    let acl = ts::take_shared<AdminACL>(scenario);
    let clock = clock::create_for_testing(scenario.ctx());
    let source = create_gate(
        &mut registry,
        &acl,
        1,
        b"test".to_string(),
        84955,
        &clock,
        scenario.ctx(),
    );
    let target = create_gate(
        &mut registry,
        &acl,
        2,
        target_tenant,
        target_type,
        &clock,
        scenario.ctx(),
    );
    let source_id = source.id();
    let target_id = target.id();
    source.share();
    target.share();
    ts::return_shared(registry);
    ts::return_shared(acl);
    clock.destroy_for_testing();
    (source_id, target_id)
}

/// mode: 0 valid, 1 wrong target ID, 2 wrong target hash, 3 out of range,
/// 4 expired signed envelope, 5 wrong source hash, 6 revoked target cap.
fun exercise_link(mode: u8, target_tenant: String, target_type: u64) {
    let mut scenario = ts::begin(test_helpers::admin());
    let (source_id, target_id) = setup(&mut scenario, target_tenant, target_type);
    if (mode == 6) {
        ts::next_tx(&mut scenario, test_helpers::admin());
        let mut target = ts::take_shared_by_id<Entity>(&scenario, target_id);
        let acl = ts::take_shared<AdminACL>(&scenario);
        let mut req = target.revoke_access(scenario.ctx());
        admin_service::verify_admin(&mut req, &acl, scenario.ctx());
        target.complete_request(req);
        ts::return_shared(target);
        ts::return_shared(acl);
    };
    ts::next_tx(&mut scenario, OWNER);
    let mut source = ts::take_shared_by_id<Entity>(&scenario, source_id);
    let mut target = ts::take_shared_by_id<Entity>(&scenario, target_id);
    let source_cap = ts::take_from_sender_by_id<AccessCap>(
        &scenario,
        source.access_cap_id().destroy_some(),
    );
    // After source cap is removed, the remaining cap is the target's, even if revoked.
    let target_cap = ts::take_from_sender<AccessCap>(&scenario);
    let mut source_req = source.interact(b"link".to_string(), scenario.ctx());
    let mut target_req = target.interact(b"link".to_string(), scenario.ctx());
    let clock = clock::create_for_testing(scenario.ctx());
    let payload = transport::distance_payload(
        source_id,
        if (mode == 1) object::id_from_address(@0xDEAD) else target_id,
        if (mode == 5) OTHER_HASH else HASH,
        if (mode == 2) OTHER_HASH else HASH,
        if (mode == 3) 1001 else 900,
    );
    if (mode == 4) {
        let acl = ts::take_shared<AdminACL>(&scenario);
        let proof_bytes = proof::proof_bytes_for_testing(
            test_helpers::admin(),
            OWNER,
            type_name::with_original_ids<transport::DistanceBetween>().into_string().into_bytes(),
            clock.timestamp_ms(),
            payload,
            vector[],
        );
        transport::link_gates(
            &mut source,
            &mut source_req,
            &mut target,
            &mut target_req,
            &acl,
            proof_bytes,
            &clock,
            scenario.ctx(),
        );
        ts::return_shared(acl);
    } else {
        transport::link_gates_for_testing(
            &mut source,
            &mut source_req,
            &mut target,
            &mut target_req,
            payload,
            &clock,
        );
    };
    source.verify_owner(&mut source_req, &source_cap);
    target.verify_owner(&mut target_req, &target_cap);
    source.complete_request(source_req);
    target.complete_request(target_req);
    assert_eq!(transport::linked_gate_id(&source), option::some(target_id));
    assert_eq!(transport::linked_gate_id(&target), option::some(source_id));
    let mut source_req = source.interact(b"unlink".to_string(), scenario.ctx());
    let mut target_req = target.interact(b"unlink".to_string(), scenario.ctx());
    transport::unlink_gates(&mut source, &mut source_req, &mut target, &mut target_req);
    source.verify_owner(&mut source_req, &source_cap);
    target.verify_owner(&mut target_req, &target_cap);
    source.complete_request(source_req);
    target.complete_request(target_req);
    assert!(transport::linked_gate_id(&source).is_none(), 0);
    assert!(transport::linked_gate_id(&target).is_none(), 0);
    ts::return_to_sender(&scenario, source_cap);
    ts::return_to_sender(&scenario, target_cap);
    ts::return_shared(source);
    ts::return_shared(target);
    clock.destroy_for_testing();
    scenario.end();
}

#[test]
fun links_and_unlinks_both_gates_under_current_owner_caps() {
    exercise_link(0, b"test".to_string(), 84955);
}

#[test]
#[expected_failure(abort_code = transport::EPairMismatch)]
fun rejects_another_target_id() { exercise_link(1, b"test".to_string(), 84955); }

#[test]
#[expected_failure(abort_code = transport::EPairMismatch)]
fun rejects_another_target_location() { exercise_link(2, b"test".to_string(), 84955); }

#[test]
#[expected_failure(abort_code = transport::EPairMismatch)]
fun rejects_another_source_location() { exercise_link(5, b"test".to_string(), 84955); }

#[test]
#[expected_failure(abort_code = transport::EOutOfRange)]
fun rejects_out_of_range_pair() { exercise_link(3, b"test".to_string(), 84955); }

#[test]
#[expected_failure(abort_code = proof::EDeadlineExpired)]
fun rejects_expired_proof_through_production_entrypoint() {
    exercise_link(4, b"test".to_string(), 84955);
}

#[test]
#[expected_failure(abort_code = transport::EGateTenantMismatch)]
fun rejects_cross_tenant_pair() { exercise_link(0, b"another".to_string(), 84955); }

#[test]
#[expected_failure(abort_code = transport::EGateTypeMismatch)]
fun rejects_cross_type_pair() { exercise_link(0, b"test".to_string(), 84956); }

#[test]
#[expected_failure(abort_code = entity::EStaleAccessCap)]
fun rejects_revoked_target_owner_cap() { exercise_link(6, b"test".to_string(), 84955); }
