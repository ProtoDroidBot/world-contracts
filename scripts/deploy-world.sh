#!/usr/bin/env bash
# Deploy the world Move packages (core, then the rest in dependency order) to a deployment env.
# Currency is separate: ./scripts/deploy-currency.sh
# Assumes the target node is already running (for localnet, start it separately).
#
# Usage: ./scripts/deploy-world.sh [localnet|dev|test|uat|ptu|live] [deploy|publish|upgrade]
source "$(dirname "$0")/lib.sh"

# Packages in dependency order. creation and variant depend on core; power on core and creation;
# inventory and generic_module on core and power; killmail on core and character.
PACKAGES=(core character metadata creation variant power inventory generic_module killmail)

setup
ENV=$(get_env "${1:-}")
pnpm clean
rm -rf contracts/*/Pub.*.toml
mkdir -p "deployments/$ENV"
start_logging "$ENV" "deploy-world"

# `deploy` (workflow term for a new lineage) is a synonym for `publish`.
case "$MODE" in
    deploy|publish) MODE="publish" ;;
    upgrade) ;;
    *) echo "Usage: $0 [localnet|dev|test|uat|ptu|live] [deploy|publish|upgrade]" >&2; exit 1 ;;
esac

ensure_client_env "$ENV" "$(get_rpc "$ENV")"

echo "--- publish feature packages ---"
SHARED_LOCALNET_PUBFILE="../world/Pub.localnet.toml"
publish world_npc "deployments/$ENV/world_npc_package.json" "$ENV" "$SHARED_LOCALNET_PUBFILE"
publish world_catapult "deployments/$ENV/world_catapult_package.json" "$ENV" "$SHARED_LOCALNET_PUBFILE"
publish world_smart_industry "deployments/$ENV/world_smart_industry_package.json" "$ENV" "$SHARED_LOCALNET_PUBFILE"
publish world_transponder "deployments/$ENV/world_transponder_package.json" "$ENV" "$SHARED_LOCALNET_PUBFILE"
publish world_assembly_access "deployments/$ENV/world_assembly_access_package.json" "$ENV" "$SHARED_LOCALNET_PUBFILE"
publish world_action_queue "deployments/$ENV/world_action_queue_package.json" "$ENV" "$SHARED_LOCALNET_PUBFILE"
publish world_industry_actions "deployments/$ENV/world_industry_actions_package.json" "$ENV" "$SHARED_LOCALNET_PUBFILE"
publish world_logistics_actions "deployments/$ENV/world_logistics_actions_package.json" "$ENV" "$SHARED_LOCALNET_PUBFILE"
publish world_infrastructure_actions "deployments/$ENV/world_infrastructure_actions_package.json" "$ENV" "$SHARED_LOCALNET_PUBFILE"
publish world_automation "deployments/$ENV/world_automation_package.json" "$ENV" "$SHARED_LOCALNET_PUBFILE"

echo "--- extract-object-ids ---"
export SUI_NETWORK="$ENV"
pnpm exec tsx ts-scripts/utils/extract-object-ids.ts

echo "--- write-npc-deployment ---"
pnpm exec tsx ts-scripts/utils/write-npc-deployment.ts

echo "Deployed world to $ENV. Output: deployments/$ENV/"
echo "Log: deployments/$ENV/deploy.log"
