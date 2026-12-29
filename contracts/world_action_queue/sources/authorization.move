/// Authenticate a sidecar operation against the current v1 Entity capability.
module world_action_queue::authorization;

use core::{access_cap::{Self, AccessCap}, entity::Entity, request};

#[error(code = 0)]
const EWrongEntity: vector<u8> = b"Entity does not own this sidecar";

/// Private request issuer; callers cannot manufacture its authorship permit.
public struct Authorization() has drop;

/// Bind the sidecar's recorded entity to a current, non-revoked AccessCap.
/// Verifying Caller through Entity also checks both entity and cap versions.
public fun assert_owner(entity: &Entity, cap: &AccessCap, expected_entity_id: ID) {
    assert!(entity.id() == expected_entity_id, EWrongEntity);
    let mut req = request::new_for(
        internal::permit<Authorization>(),
        vector[access_cap::caller_requirement()],
    );
    entity.verify_caller(&mut req, cap);
    request::complete_for(req, internal::permit<Authorization>());
}
