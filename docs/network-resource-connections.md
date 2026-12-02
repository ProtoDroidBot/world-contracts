# Network resource connections

The 3712181 World supports direct connections between Network Nodes and separate connections from a Network Node to a Smart Assembly. Each connection covers one exact pair of endpoints. If two nodes connect to the same Storage Unit, each node can exchange resources with that Storage Unit on its own connection. A node-to-node exchange requires the two nodes' direct connection, even when both are connected to the same assembly.

## Open a connection

For a direct connection, each owner calls `network_node::approve_resource_peer` with their own node, the other node, and the canonical `OwnerCap<NetworkNode>` for their node. Both nodes must be distinct, anchored, and from the same tenant. Owners can approve in separate transactions. A wallet using a Character-held cap borrows it with `character::borrow_owner_cap` and returns it with `character::return_owner_cap` in that transaction.

In the transaction that uses the connection, call `network_node::direct_resource_connection(&node, &peer)` after both approvals are in place. The call checks each node's approval against both current location revisions. Either owner can remove their approval with `network_node::revoke_resource_peer`, using the other node's ID and their own canonical cap.

For an assembly connection, call `resource_connection(&assembly, &node)` in the assembly's Move module. `assembly`, `gate`, `storage_unit`, and `turret` support their primary and confirmed additional node bindings. Every scope identifies the Network Node first and the other endpoint second. `network_node::resource_connection_endpoints` returns their two IDs.

## Exchange resources

| Resource | Move calls | Result |
| --- | --- | --- |
| Information | `network_resources::publish_information` | The canonical cap holder for the sending endpoint publishes bytes in a public on-chain event scoped to the two endpoints. |
| Inventory | `network_resources::offer_inventory`, `claim_inventory`, `cancel_inventory` | The sender escrows a typed Sui asset with `key + store`. The recipient claims it using a current connection and their canonical cap. The sender may recover an unclaimed asset with their canonical cap. |
| Power | `network_node::set_resource_power_limit`, `checkout_resource_power`, `assert_resource_power`, `return_resource_power` | The supplying node lends spare stock capacity for a workload executed within one transaction. |

For information and inventory, `from_node = true` sends from the first endpoint and `from_node = false` sends from the second. Pass the sending endpoint's cap. The `ResourceInventoryOffered` event includes the shared offer object's ID. At claim, pass the offer, a current scope with the endpoints in the same order, and the recipient cap. For cancellation, pass the offer and sender cap. Both claim and cancellation return the asset to the transaction for delivery. Existing Storage Unit inventory remains controlled by the Storage Unit's own permissions. To share an asset from it, first withdraw the asset through the storage interface using the required authorization.

## Use power in a transaction

1. Check `network_node::is_resource_power_supported`. Power sharing requires a World first published with the resource power guards.
2. The supplier sets a limit for the current connection with their node's canonical cap. A zero limit clears the authorization. After disconnecting, the supplier can clear an obsolete limit by peer ID with `clear_resource_power_limit`. For power in the other direction on a direct connection, put the other node first when building the scope and have its owner set a limit.
3. In the workload transaction, rebuild the scope and call `checkout_resource_power` with the supplying node, the scope, the recipient's canonical cap, the amount, `FuelConfig`, and `Clock`. The supplier must be online, have fuel, and have enough unreserved stock capacity after accounting for other outstanding checkouts.
4. The workload checks the loan with `assert_resource_power`, specifying the supplier ID, recipient ID, and minimum amount. Return the loan to its original supplier with `return_resource_power` before the transaction ends.

The loan is transaction-local. Ordinary assembly onlining continues to use its primary node's stock energy accounting.
