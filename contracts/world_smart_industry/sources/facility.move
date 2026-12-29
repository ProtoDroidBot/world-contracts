/// Industry type marker on the current core Entity. Power state belongs to the
/// upstream PowerGrid; this component never duplicates its online/offline state.
module world_smart_industry::facility;

use core::{component, entity::Entity, request::Request};
use std::internal;

public struct Facility has store { type_id: u64 }

#[error(code = 0)]
const EInvalidType: vector<u8> = b"Facility type must be nonzero";

public fun component_id(): u64 { component::id_from_name(b"frontier.industry") }

public fun install(entity: &mut Entity, type_id: u64, ctx: &mut TxContext): Request {
    assert!(type_id > 0, EInvalidType);
    entity.install(
        component_id(),
        option::none(),
        Facility { type_id },
        1,
        internal::permit<Facility>(),
        ctx,
    )
}

public fun uninstall(entity: &mut Entity, ctx: &mut TxContext): Request {
    let (component, request) = entity.uninstall<Facility>(
        component_id(),
        internal::permit<Facility>(),
        ctx,
    );
    let Facility { type_id: _ } = component.unwrap(internal::permit<Facility>());
    request
}

public fun type_id(entity: &Entity): u64 {
    entity.component_ref(component_id(), internal::permit<Facility>()).inner().type_id
}
