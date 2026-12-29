#!/usr/bin/env bash
# Upgrade one v1 feature using the same Published.toml and world.json workflow
# as deploy-world.sh. A build is the default; submission requires --execute.
source "$(dirname "$0")/lib.sh"

setup
FEATURE="${1:-}"
ENV=$(get_env "${2:-localnet}")
MODE="${3:---dry-run}"
case "$FEATURE" in
    spatial|npc|smart_industry|catapult|transponder|assembly_access|action_queue|automation|logistics_actions|infrastructure_actions|industry_actions) ;;
    *) echo "Usage: $0 <feature> [dev|test|uat|ptu|live] [--dry-run|--execute]" >&2; exit 1 ;;
esac
[[ "$MODE" == "--dry-run" || "$MODE" == "--execute" ]] || {
    echo "Upgrade mode must be --dry-run or --execute" >&2; exit 1;
}
if [[ "$ENV" == "localnet" ]]; then
    echo "Localnet uses ephemeral test-publish; redeploy with scripts/deploy-world.sh localnet." >&2
    exit 1
fi

PKG="world_$FEATURE"
DEPLOY_DIR="deployments/$ENV"
require_world_json "$ENV"
[[ -f "contracts/$PKG/Published.toml" ]] || {
    echo "Missing Published.toml for $PKG; publish this v1 feature before upgrading it." >&2
    exit 1
}

# Building does not switch the active Sui environment or submit a transaction.
sui move build --build-env "$ENV" --path "contracts/$PKG"
if [[ "$MODE" != "--execute" ]]; then
    echo "Build complete for $PKG ($ENV). Pass --execute to submit an upgrade."
    exit 0
fi

start_logging "$ENV" "upgrade-feature ($PKG)"
ensure_client_env "$ENV" "$(get_rpc "$ENV")"
upgrade "$PKG" "$ENV" "$DEPLOY_DIR/$PKG.publish.json"
CHAIN_ID=$(chain_id)
pnpm exec tsx ts-scripts/build-manifest.ts "$DEPLOY_DIR" "$ENV" "$CHAIN_ID" "$PKG"
echo "Upgraded $PKG. Manifest: $DEPLOY_DIR/world.json"
