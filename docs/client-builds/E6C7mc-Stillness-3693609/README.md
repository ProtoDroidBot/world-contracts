# Stillness 3693609 source evidence

Recorded 2026-11-12 from
`clientbuilds/E6C7mc-Stillness-3693609/stillness`, with its sibling `ResFiles`
and parent `index_stillness.txt`. The supplied installation is a source input;
these checks do not patch or launch it.

[source-manifest.json](source-manifest.json) records selected source/native/CA
hashes, all indexed static payload receipts, every duplicate ZIP occurrence,
and bytecode evidence for handshake and wallet selection. The original plan's
start.ini, archive, blue.pyd, Destiny and collision hashes match this installation.

Confirmed identity and scope:

| Observation | Evidence |
| --- | --- |
| Build/sync 3693609, version 20.04, cycle-7, `//frontier/cycle-7`, FRONTIER | `start.ini` |
| MachoNet 489 | `LOAD_CONST 489; STORE_NAME machoVersion` in `eve/common/script/net/eveMachoNetVersion.pyc` |
| Handshake birthday/secret 170472 | Literal assignment to `GPSTransport._GPSTransport__HANDSHAKE_SECRET_KEY` in `carbon/common/script/net/GPS.pyc` |
| Sui consuming wallet implementation | Wallet service imports provider, signer client and zkLogin messenger; provider allows connect, personal-message signing, transaction signing/execution and sponsored transaction signing |
| Archive 12,340 entries / 12,335 distinct names / 949 `_pb2.pyc` members | All ZIP occurrences read independently with CRC and hashes |
| Static payloads 120/120 present and MD5/size verified | Target `resfileindex.txt` and matching sibling cache only |
| `mapObjects.db` absent; no indexed static geography/landscape family | Source file and resource-index inventory |

[cfsd-coverage.json](cfsd-coverage.json) records the standalone reader's complete
modern-FSD inventory: all 108 indexed binaries pass size, MD5, header, and
content-hash checks; 101 decode with named layouts and seven remain unsupported
in normal mode. Eight readers are fingerprint-scoped; the 93 additions require exact resource SHA256s,
including five proven empty maps whose future record schemas remain unknown.
The opt-in [physical coverage report](cfsd-physical-coverage.json) reaches 108/108,
with seven explicitly offset-labelled projections. Physical views preserve
unknown field names as byte offsets; the space-component view also retains
unknown scalar types as raw storage words. These views do not claim complete
semantic schemas.

[cfsd-layout-findings.json](cfsd-layout-findings.json) records the remaining gaps
and validation scope. Twenty-one normalized catalogs match previously recorded
whole-file hashes, as shown in
[cfsd-normalized-catalog-comparison.json](cfsd-normalized-catalog-comparison.json).
Both complete dungeon outputs also match their recorded hashes; audio matches
the independently shipped source JSON. The comparison explicitly qualifies
`agenttypes`: its older recorded normalizer discarded scalar values, while the
standalone reader preserves them. No generated `.pyd` loader was read or executed
for this work. This establishes current-source read coverage; it does not
establish native compiler/write verification or complete snapshot support.
Creation parts now reproduce the recorded 47-row, 96,010-byte output exactly:
optional cells account for the corrected later presence bits and 51 hardpoints.
The seven physical views have independent whole-resource struct comparisons;
epoch fields include 24,015 records and 329,195 numeric values.
The space-component view covers 9,209 records and accounts for every nonzero
byte of the 13,232,952-byte body, without claiming binary reconstruction from JSON.
The [unsupported-file parse attempt](cfsd-unsupported-parse-attempt.json) records
actual exports of all seven normal-mode failures and their hash/JSONL checks.
Separate stdlib research readers also decoded seven legacy FSD datasets (4,474
rows) and four SQLite static datasets (125 values), including both empty tables.
Those exports preserve source/schema receipts and do not change production
snapshot family support.
See [standalone reader instructions](../../../tools/cfsd_reader/README.md).

Five names have differing duplicate payloads: `const.pyc`,
`eveLocalization/__init__.pyc`, and `more_itertools/{__init__,more,recipes}.pyc`.
The inspector records every occurrence and rejects differing duplicates when
requested for bytecode decoding. Their actual client-loader selection remains
an open gap. Every handshake/wallet member used here is unique.

Compared with saved exact 3640684 static receipts, 64 target resources have
unchanged MD5s, 48 changed, eight were added and two were removed. Additions are
Creation connector kinds and recipe/property derivation/yield families. Removed
resources are `landscape.fsdbinary` and `locationcache.static`. These are payload
comparisons, not decoded schema or gameplay equivalence. The exact baseline
archive is unavailable in this checkout, so module/contract semantic comparison
against that archive remains pending.

The saved 3640684 feature and galaxy audit documents do retain 30 distinct
member SHA-256 receipts. All 30 names are present in the target archive: 29
have changed bytes and `const.pyc` has differing duplicate occurrences. The
manifest records both source-document hashes and every comparison. These
receipts cannot reconstruct the full baseline member list or bytecode; changed
headers, embedded source paths and other packaging changes also affect hashes.
No complete module add/remove or behavioral equivalence claim follows from
this subset.

Reproduce from the repository root using CPython 3.12 x64:

```powershell
$python312 = 'C:\Users\sebor\AppData\Local\Programs\Python\Python312\python.exe'
& $python312 tools/frontier-contracts/inspect_frontier_source.py `
  --client-root clientbuilds/E6C7mc-Stillness-3693609 `
  --out docs/client-builds/E6C7mc-Stillness-3693609/source-manifest.json `
  --inventory-out _local/frontier-evidence/3693609/archive-inventory.json `
  --baseline docs/client-builds/evidence/baseline-3640684.json `
  --module-baseline docs/FRONTIER_BUILD_3640684_FEATURE_EVIDENCE.json `
  --module-baseline docs/FRONTIER_BUILD_3640684_GALAXY_EVIDENCE.json

New-Item -ItemType Directory -Force _local/test-temp | Out-Null
$env:TEMP = (Resolve-Path _local/test-temp).Path
$env:TMP = $env:TEMP
& $python312 -m unittest discover -s tools/frontier-contracts/test -p test_source_evidence.py
```

The inspector uses only Python's standard library. It unmarshals/disassembles
selected code objects without importing or executing client modules. The full
occurrence inventory stays under `_local`; its digest is recorded in the source
manifest. Native compatibility, gameplay, wallet authorization/signing, decoded
catalogs and the selected world composition require separate acceptance.

Validation: six focused inspector tests pass under CPython 3.12.10 x64.
Two complete exports to separate `_local` destinations produce byte-identical
manifests and inventories, and match the checked-in manifest. This checks
repeatability of the recorded inputs and extraction policy.
