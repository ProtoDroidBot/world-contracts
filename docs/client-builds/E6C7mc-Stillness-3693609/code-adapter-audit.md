# 3693609 staged code adapter audit

Recorded 2026-11-12 for the supplied Stillness `code.ccp`, SHA-256
`8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512`.
The [machine-readable receipt](code-adapter-receipt.json) records exact source
and patched member/code hashes, assignment offsets and the optional adapter
inventory. Inspection used CPython 3.12 marshal/disassembly; no client module
was imported or executed. Changes apply to a disposable staged copy.

## Baseline selection

The target still assigns `DOCKING_DISABLED = True` in the unique
`menucheckers/celestialCheckers.pyc`. Its `True` constant has one bytecode
reference. The exact target profile changes this assignment to `False`,
preserving all target docking predicates and function bodies. Calling this
target's source docking state “native enabled” would be incorrect.

The target also retains the seven narrow hidden/disabled switches used by
the existing 3640684 baseline. Exact target feature profiles change only:

- `FRONTIER_BETA_HIDE_SKILLS`
- `FRONTIER_BETA_HIDE_MAPVIEW_MARKERS`
- `FRONTIER_BETA_DISABLE_SAFE_LOGOFF`
- `FRONTIER_BETA_HIDE_HUD_SYSTEM_INFO_PANEL`
- `FRONTIER_BETA_HIDE_HUD_ROUTE_PANEL`
- `FRONTIER_BETA_HIDE_HUD_SEARCH_PANEL`
- `HIDE_SHELL_IMPLANT_SYSTEM`

All seven source assignments are `True`; each patched assignment is `False`.
The shell module's normalized code signature matches 3640684, while the beta
module's signature differs. Both use independently recorded 3693609 member
and code hashes. Other feature switches remain unchanged, including the
already enabled raiment surface. No runtime function is injected by these
two patchers, so they introduce no new exception handling or mutation path.

The staging plan may therefore select the exact `docking` and `features`
adapters for baseline station access and existing UI exposure. This is a
staging choice, not proof of the target's RPC, catalog, gameplay or chain
compatibility. Server capability gates and native acceptance remain separate.

## Older custom adapters

All ten additional 3502403 patchers were inspected against target member
presence and their exact old fingerprints. None of the 35 referenced member
fingerprints matches. These are member-level comparisons: a changed pyc
header alone can change a member hash, so this does not prove all underlying
behavior changed. Complete 3502403 bytecode is unavailable locally for a full
semantic comparison. The fitting wrapper also references a target member
that no longer exists.

| Adapter | Referenced members | Target finding | Decision and remaining acceptance |
| --- | ---: | --- | --- |
| Industry/storage | 7 | Present; exact old fingerprints differ | Deferred. Audit target facility/job/storage contracts and lane/blueprint behavior before deriving a new wrapper. |
| Map lifecycle/scene | 2 | Present; exact old fingerprints differ | Deferred. Check docked map priming, ballpark lifecycle, dungeon visibility and scene restoration in the target. |
| Fitting/actions | 11 | 10 present; `frontier/hud/leap_hint.pyc` absent | Deferred. Derive command/menu/Creation/action-bar/aimed-weapon integrations separately; the old whole patch list is inapplicable. |
| Inventory view | 2 | Present; exact old fingerprints differ | Deferred. Check target inventory toggle, overlay restoration, transfer authorization and client view lifecycle. |
| Creation transforms | 3 | Present; exact old fingerprints differ | Deferred. Check target mirror/flip validation, persisted transforms and preset presentation. |
| Collision VFX | 1 | Present; exact old fingerprint differs | Deferred. Check target contact notification shape and native effect lifetime before applying contact cleanup. |
| Asteroid visual scale | 1 | Present; exact old fingerprint differs | Deferred. Check target dungeon asteroid radius/render scaling and resource data. |
| Dungeon hologram | 1 | Present; exact old fingerprint differs | Deferred. Check target Michelle/hologram behavior and the shared Physics Gun interpolation hook. |
| Physics Gun | 6 | Present; exact old fingerprints differ | Deferred. Port custom profile/type/Dogma/localization/Creation overlays with target catalogs and server actions. |
| Turret tracking | 1 | Present; exact old fingerprint differs | Deferred. Check target fitted-weapon tracking and aimed-weapon separation. |

“Deferred” retains each feature in the port scope. It does not assert that the
target natively replaces the adapter or that the feature is permanently
unsupported. None is silently enabled through a build-number range or a
copied 3502403 wrapper.

## Verification

The target test module is:

```powershell
_local/frontier-contract-python312/Scripts/python.exe -I -B tools/frontier-client/test/test_frontier_3693609_code_patches.py -v
```

It checks exact source hashes and boolean changes, rejects altered/ambiguous
selected members and unsupported builds, and patches a full copy twice to
verify idempotency. Its archive comparison retains ordered occurrences,
payload hashes and ZIP metadata for every unrelated member, including all
five differing duplicate-name pairs. The original source archive hash must
remain unchanged. Native station rendering/docking and UI behavior require
their separate Windows acceptance checks.
