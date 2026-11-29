#!/usr/bin/env bash
# Reuse the existing Localnet publication, including its original UpgradeCaps.
source "$(dirname "$0")/lib.sh"

setup
MODE="${1:---plan}"
case "$MODE" in --plan|--record|--execute) ;; *)
    echo "Usage: $0 [--plan|--record|--execute]" >&2
    exit 1
esac
[[ $# -le 1 ]] || { echo "Specify only one travel rollout mode." >&2; exit 1; }

TSX="$REPO_ROOT/node_modules/.bin/tsx"
[[ -x "$TSX" ]] || {
    echo "Install the locked world-contracts dependencies in the efctl environment first." >&2
    exit 1
}
# Keep the two dependent upgrades and their metadata publication serialized.
if [[ "$MODE" != "--plan" ]]; then
    exec 9>deployments/localnet/.travel-upgrade.lock
    flock -n 9 || { echo "A Localnet travel rollout is already running." >&2; exit 1; }
fi
"$TSX" ts-scripts/utils/upgrade-travel-localnet.ts "$MODE"
