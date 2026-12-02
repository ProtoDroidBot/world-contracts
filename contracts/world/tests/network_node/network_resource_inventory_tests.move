#[test_only]
module world::network_resource_inventory_tests;

use std::unit_test::assert_eq;
use sui::{event, test_scenario as ts};
use world::{
    access::{Self, AdminACL, OwnerCap},
    character::Character,
    network_node::{Self, NetworkNode},
    network_resource_tests::{anchor_node, approve_peer, create_character},
    network_resources::{Self, InventoryOffer, ResourceInformationPublished},
    object_registry::ObjectRegistry,
    test_helpers::{Self, admin, governor, user_a, user_b},
};

public struct TestAsset has key, store {
    id: UID,
    quantity: u64,
}

public struct Peers has drop {
    source: ID,
    source_owner: ID,
    peer: ID,
    peer_owner: ID,
}

fun approved_peers(ts: &mut ts::Scenario): Peers {
    test_helpers::setup_world(ts);
    ts.next_tx(admin());
    let mut registry = ts.take_shared<ObjectRegistry>();
    let acl = ts.take_shared<AdminACL>();
    let source_owner = create_character(&mut registry, &acl, 101, user_a(), ts.ctx());
    let peer_owner = create_character(&mut registry, &acl, 102, user_b(), ts.ctx());
    ts::return_shared(registry);
    ts::return_shared(acl);

    ts.next_tx(admin());
    let mut registry = ts.take_shared<ObjectRegistry>();
    let acl = ts.take_shared<AdminACL>();
    let source_character = ts.take_shared_by_id<Character>(source_owner);
    let peer_character = ts.take_shared_by_id<Character>(peer_owner);
    let source_node = anchor_node(&mut registry, &acl, &source_character, 5000, ts.ctx());
    let peer_node = anchor_node(&mut registry, &acl, &peer_character, 5001, ts.ctx());
    let source = source_node.id();
    let peer = peer_node.id();
    source_node.share_network_node(&acl, ts.ctx());
    peer_node.share_network_node(&acl, ts.ctx());
    ts::return_shared(source_character);
    ts::return_shared(peer_character);
    ts::return_shared(registry);
    ts::return_shared(acl);

    approve_peer(ts, source_owner, user_a(), source, peer);
    approve_peer(ts, peer_owner, user_b(), peer, source);
    Peers { source, source_owner, peer, peer_owner }
}

fun publish_and_offer(ts: &mut ts::Scenario, ids: &Peers): ID {
    ts.next_tx(user_a());
    let source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let peer = ts.take_shared_by_id<NetworkNode>(ids.peer);
    let mut character = ts.take_shared_by_id<Character>(ids.source_owner);
    let ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(source.owner_cap_id());
    let (cap, receipt) = character.borrow_owner_cap(ticket, ts.ctx());
    let scope = network_node::direct_resource_connection(&source, &peer);
    network_resources::publish_information(&scope, true, &cap, b"inventory ready");
    assert_eq!(event::events_by_type<ResourceInformationPublished>().length(), 1);
    let asset = TestAsset { id: object::new(ts.ctx()), quantity: 42 };
    let asset_id = object::id(&asset);
    network_resources::offer_inventory(&scope, true, &cap, asset, ts.ctx());
    character.return_owner_cap(cap, receipt);
    ts::return_shared(character);
    ts::return_shared(source);
    ts::return_shared(peer);
    asset_id
}

fun assert_and_destroy_asset(asset: TestAsset, expected: ID) {
    assert_eq!(object::id(&asset), expected);
    let TestAsset { id, quantity } = asset;
    assert_eq!(quantity, 42);
    id.delete();
}

#[test]
fun approved_peer_claims_the_offered_asset() {
    let mut ts = ts::begin(governor());
    let ids = approved_peers(&mut ts);
    let asset_id = publish_and_offer(&mut ts, &ids);

    ts.next_tx(user_b());
    let offer = ts.take_shared<InventoryOffer<NetworkNode, TestAsset>>();
    let source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let peer = ts.take_shared_by_id<NetworkNode>(ids.peer);
    let mut character = ts.take_shared_by_id<Character>(ids.peer_owner);
    let ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(peer.owner_cap_id());
    let (cap, receipt) = character.borrow_owner_cap(ticket, ts.ctx());
    let scope = network_node::direct_resource_connection(&source, &peer);
    assert_and_destroy_asset(network_resources::claim_inventory(offer, &scope, &cap), asset_id);
    character.return_owner_cap(cap, receipt);
    ts::return_shared(character);
    ts::return_shared(source);
    ts::return_shared(peer);
    ts.end();
}

#[test]
#[expected_failure(abort_code = network_resources::EResourceOwnerCap)]
fun duplicate_cap_for_the_recipient_cannot_claim_the_asset() {
    let mut ts = ts::begin(governor());
    let ids = approved_peers(&mut ts);
    let asset_id = publish_and_offer(&mut ts, &ids);

    ts.next_tx(admin());
    let offer = ts.take_shared<InventoryOffer<NetworkNode, TestAsset>>();
    let source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let peer = ts.take_shared_by_id<NetworkNode>(ids.peer);
    let acl = ts.take_shared<AdminACL>();
    let duplicate = access::create_owner_cap(&acl, &peer, ts.ctx());
    let scope = network_node::direct_resource_connection(&source, &peer);
    assert_and_destroy_asset(network_resources::claim_inventory(offer, &scope, &duplicate), asset_id);
    access::delete_owner_cap(duplicate, &acl, ts.ctx());
    ts::return_shared(acl);
    ts::return_shared(source);
    ts::return_shared(peer);
    ts.end();
}

#[test]
fun sender_can_cancel_after_revoking_the_connection() {
    let mut ts = ts::begin(governor());
    let ids = approved_peers(&mut ts);
    let asset_id = publish_and_offer(&mut ts, &ids);

    ts.next_tx(user_a());
    let offer = ts.take_shared<InventoryOffer<NetworkNode, TestAsset>>();
    let mut source = ts.take_shared_by_id<NetworkNode>(ids.source);
    let mut character = ts.take_shared_by_id<Character>(ids.source_owner);
    let ticket = ts::receiving_ticket_by_id<OwnerCap<NetworkNode>>(source.owner_cap_id());
    let (cap, receipt) = character.borrow_owner_cap(ticket, ts.ctx());
    source.revoke_resource_peer(ids.peer, &cap);
    assert_and_destroy_asset(network_resources::cancel_inventory(offer, &cap), asset_id);
    character.return_owner_cap(cap, receipt);
    ts::return_shared(character);
    ts::return_shared(source);
    ts.end();
}
