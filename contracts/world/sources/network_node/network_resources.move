/// Information and inventory exchange between two authorized resource endpoints.
module world::network_resources;

use sui::event;
use world::{
    access::{Self, OwnerCap},
    network_node::{Self, ResourceConnection},
};

#[error(code = 0)]
const EResourceOwnerCap: vector<u8> = b"The canonical resource endpoint OwnerCap is required";
#[error(code = 1)]
const EResourceConnection: vector<u8> = b"The inventory offer belongs to another resource connection";

public struct InventoryOffer<phantom Peer: key, Asset: key + store> has key {
    id: UID,
    node: ID,
    peer: ID,
    from_node: bool,
    sender_cap: ID,
    recipient_cap: ID,
    asset: Asset,
}

public struct ResourceInformationPublished has copy, drop {
    sender: ID,
    recipient: ID,
    payload: vector<u8>,
}

public struct ResourceInventoryOffered has copy, drop {
    offer: ID,
    sender: ID,
    recipient: ID,
    asset: ID,
}

/// The payload is visible to chain observers. Send encrypted bytes for private data.
public fun publish_information<Peer: key, Sender: key>(
    connection: &ResourceConnection<Peer>,
    from_node: bool,
    sender_cap: &OwnerCap<Sender>,
    payload: vector<u8>,
) {
    let (node, peer) = network_node::resource_connection_endpoints(connection);
    let (node_cap, peer_cap) = network_node::resource_connection_caps(connection);
    let (sender, recipient, expected_cap) = if (from_node) (node, peer, node_cap) else (peer, node, peer_cap);
    assert_owner_cap(sender_cap, sender, expected_cap);
    event::emit(ResourceInformationPublished { sender, recipient, payload });
}

/// Escrow a caller-owned asset until the other endpoint accepts or the sender cancels.
public fun offer_inventory<Peer: key, Sender: key, Asset: key + store>(
    connection: &ResourceConnection<Peer>,
    from_node: bool,
    sender_cap: &OwnerCap<Sender>,
    asset: Asset,
    ctx: &mut TxContext,
) {
    let (node, peer) = network_node::resource_connection_endpoints(connection);
    let (node_cap, peer_cap) = network_node::resource_connection_caps(connection);
    let (sender, recipient, expected_cap, recipient_cap) = if (from_node) {
        (node, peer, node_cap, peer_cap)
    } else {
        (peer, node, peer_cap, node_cap)
    };
    assert_owner_cap(sender_cap, sender, expected_cap);
    let asset_id = object::id(&asset);
    let offer = InventoryOffer<Peer, Asset> {
        id: object::new(ctx), node, peer, from_node, sender_cap: expected_cap, recipient_cap, asset,
    };
    event::emit(ResourceInventoryOffered { offer: object::id(&offer), sender, recipient, asset: asset_id });
    transfer::share_object(offer);
}

public fun claim_inventory<Peer: key, Recipient: key, Asset: key + store>(
    offer: InventoryOffer<Peer, Asset>,
    connection: &ResourceConnection<Peer>,
    recipient_cap: &OwnerCap<Recipient>,
): Asset {
    let (node, peer) = network_node::resource_connection_endpoints(connection);
    let recipient = if (offer.from_node) peer else node;
    assert!(offer.node == node && offer.peer == peer, EResourceConnection);
    assert_owner_cap(recipient_cap, recipient, offer.recipient_cap);
    take_inventory(offer)
}

/// The sender can recover the asset after a connection is revoked or detached.
public fun cancel_inventory<Peer: key, Sender: key, Asset: key + store>(
    offer: InventoryOffer<Peer, Asset>,
    sender_cap: &OwnerCap<Sender>,
): Asset {
    let sender = if (offer.from_node) offer.node else offer.peer;
    assert_owner_cap(sender_cap, sender, offer.sender_cap);
    take_inventory(offer)
}

fun take_inventory<Peer: key, Asset: key + store>(offer: InventoryOffer<Peer, Asset>): Asset {
    let InventoryOffer { id, asset, .. } = offer;
    id.delete();
    asset
}

fun assert_owner_cap<T: key>(cap: &OwnerCap<T>, endpoint: ID, canonical_cap: ID) {
    assert!(object::id(cap) == canonical_cap && access::is_authorized(cap, endpoint), EResourceOwnerCap);
}
