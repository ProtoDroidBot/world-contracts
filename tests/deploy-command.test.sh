#!/usr/bin/env bash
# Exercise the real deployment helper with a fake Sui CLI; no chain is contacted.
set -euo pipefail
TEST_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$TEST_DIR/../scripts/lib.sh"

# Optional portable runtime, useful when running these shell tests through WSL.
if [[ -n "${NODE_BINARY:-}" ]]; then
    node() { "$NODE_BINARY" "$@"; }
fi

fixture=$(mktemp -d)
trap 'rm -rf -- "$fixture"' EXIT
mkdir -p "$fixture/contracts/example" "$fixture/deployments/test"
cd "$fixture"
output="deployments/test/example.publish.json"

sui() {
    case "$FAKE_MODE" in
        success) printf '{"effects":{"status":{"status":"success"}}}\n' ;;
        whitespace) printf '\n  {"effects":{"status":{"status":"success"}}}\n' ;;
        nonzero) printf '{"effects":{"status":{"status":"success"}}}\n'; return 9 ;;
        aborted) printf '{"effects":{"status":{"status":"failure","error":"MoveAbort"}}}\n' ;;
        malformed) printf '{invalid json\n' ;;
        no_effects) printf '{"error":"No transaction executed"}\n' ;;
        *) return 99 ;;
    esac
}

expect_failure() {
    local mode=$1 expected=$2 actual=0
    printf 'previous deployment\n' > "$output"
    ( FAKE_MODE="$mode" _run_pkg_cmd example test Publish "$output" sui client publish ) \
        > "$fixture/stdout" 2> "$fixture/stderr" || actual=$?
    [[ "$actual" == "$expected" ]] || {
        echo "$mode: expected exit $expected, got $actual" >&2; exit 1;
    }
    [[ "$(cat "$output")" == "previous deployment" ]] || {
        echo "$mode: failed command replaced the deployment record" >&2; exit 1;
    }
}

expect_failure nonzero 9
expect_failure aborted 1
expect_failure malformed 1
expect_failure no_effects 1
for mode in success whitespace; do
    FAKE_MODE="$mode" _run_pkg_cmd example test Publish "$output" sui client publish
    node -e 'const v=JSON.parse(require("node:fs").readFileSync(0,"utf8")); if(v.effects.status.status!=="success")process.exit(1)' < "$output"
done
echo "Deployment command tests passed: 4 failures preserve the prior record, 2 successes replace it."
