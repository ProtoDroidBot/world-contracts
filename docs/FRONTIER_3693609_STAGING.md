# Build 3693609 Windows staging

Recorded 2026-11-12. This milestone derives the native patch and prepares an
isolated file-stage candidate from the supplied Stillness installation. Native
client launch, login, rendering and gameplay remain separate acceptance gates.

## Exact native profile

The [3693609 profile](../tools/frontier-client/blue-pyd.3693609.patch.json)
was derived from this target's PE, rather than relocating an older offset.

| Item | Target evidence |
| --- | --- |
| Source `blue.pyd` | 6,690,992 bytes; SHA-256 `d07af4826292d545ebc3d51a96d386eab29e78ed7d78f4e46bd5b6bbd7127797` |
| Patched `blue.pyd` | 6,680,576 bytes; SHA-256 `8d17dba6c0f7317e0a241eb89cb90032fda5ea847452a7b18dafd79b5f45823c` |
| Instruction | File offset `0x1c81c1`, RVA `0x1c8dc1`; `0f95c0` → `b00190` |
| Verifier wrapper | Unwind-bounded RVA `0x1c8bd0–0x1c8e59` |
| Manifest consumer | Unwind-bounded RVA `0x1cdcb0–0x1cea70`; wrapper call at `0x1ce942` |
| PE normalization | Strip the exact EOF certificate overlay, clear the security directory, recompute checksum `0x661db5` |

The derivation starts with the target's unique manifest-signature failure
string and its executable RIP-relative reference, then locates the containing
unwind-bounded caller and the verifier wrapper. It validates the signature call,
`test eax`, `jns` to result normalization, output-byte initialization/store, and
the caller's error-string/result-byte consumers. Negative verifier errors retain
their existing path and bypass the three-byte replacement.

The [PE evidence](client-builds/E6C7mc-Stillness-3693609/native-pe-evidence.json),
[disassembly](../tools/frontier-client/evidence/blue-pyd.3693609.disassembly.txt)
and [offline native verification](client-builds/E6C7mc-Stillness-3693609/native-pe-verification.json)
record 19 instruction/reference checks and two function/unwind fingerprints.
Disposable native/cache copies pass patch, check, repeat and restore; altered
source, altered target, partial patch and wrong-build profiles reject.

The profile also pins exact build/sync, version, branch, channel and eight
installation receipts, including the archive and resource index. Stage checks
reject changed retail inputs even if a stage marker has been rewritten to
claim those changed hashes. Resource copies and protected file identities are
checked independently of marker labels.

## Selected archive changes

The exact code plan uses only the target's verified base docking and feature
changes. No functions are injected.

| Archive member | Change |
| --- | --- |
| `menucheckers/celestialCheckers.pyc` | Set the audited `DOCKING_DISABLED` assignment from true to false |
| `frontier/beta.pyc` | Rewrite only the six audited disabling assignments |
| `frontier/shell/common/const.pyc` | Rewrite the remaining audited disabling assignment |

The [adapter receipt](client-builds/E6C7mc-Stillness-3693609/code-adapter-receipt.json)
and [adapter audit](client-builds/E6C7mc-Stillness-3693609/code-adapter-audit.md)
record exact source and patched module hashes and the disposition of ten
older optional adapters. Those optional modules need a target-specific semantic
audit; none is admitted by build ordering or by copying the old patch list.
The old fitting adapter's `frontier/hud/leap_hint.pyc` member is absent.

All 12,340 ZIP occurrences retain their order and non-content metadata. Exactly
three member payloads change; 12,337 remain unchanged, including all five differing
duplicate-name pairs. The existing duplicate-loader selection gap remains,
but staging preserves the original occurrences and does not select those
ambiguous names for modification.

These flags expose client UI paths for later integration. The server's four
3693609 gameplay capability gates remain disabled. A staged feature flag is
not evidence that its server contract or gameplay path has been ported.

## Isolation and repeatability

The target's default Windows staging base is now worktree-local:

```text
D:\carbonengine-stuff_EF\EveJS-Frontier\_local\frontier-client-stage\3693609
```

3693609 requires a real copied `ResFiles` directory. Its source contains
56,945 cache files totaling 21,526,684,058 bytes, plus 437 installed files.
The copy uses 16 Robocopy workers, rejects negative interruption codes as well
as failure codes above seven, and publishes a marked stage only after copying
finishes. Failure cleanup remains limited to the verified initializer directory.
New markers declare `sourceSync: null`; existing markers without that optional
field remain readable by the stage wrapper.

`PlayFrontier.ps1` and `StopFrontier.ps1` use the same local stage when build
3693609 is explicitly selected. Historical build defaults remain unchanged.
The retail installation, resource cache, world selection and player data are
separate inputs; this workflow does not synchronize staged changes into retail.

TLS uses worktree-local game certificates. Initial file preparation used
`--skip-root-trust`, verifying local chains against the staged bundles. After
explicit user authorization, the exact local CA was installed in
`CurrentUser\Root` and the normal Windows stage check passed without the skip
option. The store changed from 49 to 50 certificates: only thumbprint
`6B21BFCC42657EB7EF3B3238B522751AE9AACD66` was added; no existing entries were removed.
The CA DER SHA-256 is
`0e4e690579febc29604f4342ff672c49a7b8b751607db8bd72747dd0ec53b56d`.
Private keys are restricted to the current SID. Both staged
CA bundles retain their original content and append the local CA once. The
signed `exefile.exe` remains byte-identical to retail.

Without `--skip-root-trust`, the Windows patch wrapper requests approval to add
only this checkout's exact public CA to `CurrentUser\Root` and preserves other
development roots. Windows displays a security dialog that the user must handle.
The file-only report exposes `caTrustedCurrentUser: false` and
`windowsRootTrustRequiredBeforeLaunch: true` when that approval is pending.
`PlayFrontier.ps1` retains its Windows trust requirement; it does not accept
the skip option. Independent bundle validation does not establish OS trust.
Trust checks open a fresh native certificate-store handle, avoiding stale
PowerShell certificate-provider snapshots after an import.

## Reproduce

Use Node 24 and native CPython 3.12 x64. Compile the repository tools first.
The standard-library-only patch/check/verifier scripts use the local Python
environment; PE rederivation additionally requires Capstone 5.0.9 and
pefile 2024.8.26.

```powershell
$python312 = 'C:\Users\sebor\AppData\Local\Programs\Python\Python312\python.exe'
& $python312 -m venv _local/frontier-python312
$env:EVEJS_FRONTIER_NATIVE_PYTHON312 = (Resolve-Path _local/frontier-python312/Scripts/python.exe).Path
npm run build

npm run frontier:stage -- --build 3693609 `
  --source-root clientbuilds/E6C7mc-Stillness-3693609 `
  --staging-base _local/frontier-client-stage --copy-resfiles

# Repeating this command verifies/reuses the owned completed stage.
npm run frontier:stage -- --build 3693609 `
  --source-root clientbuilds/E6C7mc-Stillness-3693609

npm run frontier:host -- client check --build 3693609 `
  --staged-root _local/frontier-client-stage/3693609

npm run test:frontier-3693609-stage
```

To inspect an unpatched isolated copy before the transaction, add `--no-patch`
to the first stage command. To deliberately rebuild an existing owned stage
from retail, add `--clean`; retain its patch backups when rollback evidence is
needed. Staging does not require generated world or server databases.
For file-only preparation without modifying Windows trust, add
`--skip-root-trust` to stage and check commands. Native launch still requires
the CA to be trusted by the current Windows user.

The stage test runner requires the actual installation and completed stage;
missing inputs fail before tests can silently skip the target oracle. Optional
overrides are `FRONTIER_3693609_CLIENT_ROOT` (the parent containing `stillness`)
and `FRONTIER_3693609_STAGED_ROOT`. Large local receipts are written to
`_local/frontier-evidence/3693609/staging-receipt.json`.

## Validation scope

The independent stage verifier checks all installed and cached file copies,
distinct file identities, indexed MD5/size, every archive occurrence, exact
patched member outputs, approved PE spans/checksum, manifest digest spans and
preserved trailer, and the executable's native Windows Authenticode status.
TLS is checked through native Node X.509 issuer/signature/date/server-auth and
DNS/IP checks, plus Python OpenSSL parsing of both complete staged bundles.
It explicitly distinguishes offline certificate verification from a live TLS
connection. Disposable native/archive copies provide repeat/restore probes.

The [actual-stage receipt](client-builds/E6C7mc-Stillness-3693609/staging-receipt.json)
records successful independent verification of all 437 installed files and
56,945 cache files, totaling 21,526,684,058 cache bytes. All 49,514 indexed cache
payloads match MD5/size; every cache-file identity is distinct from its source.
The cache inventory/content digest is
`7474fcf0e80dba3455e4c0dc9af852f483ddb07a9d3252715f0b29645eb67292`.
All 16 source-manifest receipts match before and after verification. The normal
host stage/check path passes, and repeated checks retain the native, archive,
manifest, executable and backup hashes. The six-file transaction backup remains
under the stage's `.evejs-backups` directory.

Native client launch, live TLS traffic, world decoding, login and gameplay are
not established by these file-stage checks. The subsequent
[native validation record](FRONTIER_3693609_NATIVE_VALIDATION.md) documents
human login and the imported UR7-5FN space scene, with separate remaining
gameplay and control limitations.

Validation recorded for this milestone:

| Check | Result |
| --- | --- |
| TypeScript typecheck/build | All four projects pass |
| Native derivation | Identical regeneration, 19 instruction/reference checks, two function/unwind checks |
| Focused 3693609 Python tests | 19 pass, zero skips, including actual target PE/archive inputs |
| Affected Windows Node regressions | 35 pass, zero skips |
| Host client dispatch | 10 pass, two Linux-only skips |
| Existing `test:frontier-3693609` | 59 Node checks pass, one platform skip; both six-test Python suites pass |
| Independent actual-stage verifier | Pass; every installed/cache copy and indexed hash checked, repeat/restore probes pass |
| Standard Windows stage/check | Pass with the exact CA trusted; repeat hashes/backup unchanged |

The new stage runner's components were executed individually, including its
full actual-cache oracle, to avoid repeating a complete 21.5 GB source/cache
comparison solely for orchestration. Existing broad-suite limitations in the
first milestone report remain separately recorded.

Regression work also repaired a pre-existing dApp PID-marker cleanup race:
cleanup now tolerates only genuine missing-file races and rechecks marker
identity, preserving changed/foreign markers and permission/reparse failures.
Deterministic tests cover twelve cleanup scenarios. The lifecycle fixture now
waits for its child PID file to match the newly published marker, avoiding a
stale prior-process PID during readiness assertions.
