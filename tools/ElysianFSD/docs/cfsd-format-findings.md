# Modern cFSD format findings - build 3444265

These findings are confirmed by the 149-table native mutation matrix. They are
implemented in `elysian_fsd/cfsd_shadow.py` and exercised through the real
generated loaders.

## Header

Every resource begins with:

| Offset | Size | Meaning |
|---:|---:|---|
| `0x00` | 16 | Schema fingerprint expected by the generated loader |
| `0x10` | 8 | Little-endian cFSD content hash |
| `0x18` | 8 | Little-endian body length (`file length - 32`) |

The build-3444265 content hash is:

```text
h = 37
for byte in body:
    h = ((h * 0xD32B) ^ (byte * 0x12CA3)) mod 2^64
```

## Optimized mapping roots

147 tables have an optimized keyed-map root:

```text
uint64 bucketOffsetArray
uint64 rowCount
uint64 bucketCount
uint64 bucketOffsets[bucketCount]
```

Integer keys select `key % bucketCount`.

String keys use UTF-8 and the sampled 32-bit hash:

```text
h = 0x811C9DC5
step = utf8Length // 10 + 1
for each signed byte at indexes 0, step, 2*step, ...:
    h = ((h * 0x01000193) ^ signedByte) mod 2^32
```

The remaining two tables, `audiometadata` and `seasonselection`, have
singleton-object roots.

## Vectors and offsets

- Generated-loader offsets are observed on four-byte boundaries, even in
  packed records.
- A vector's element/byte count is the QWORD immediately before its data
  pointer.
- UTF-8 strings are vectors with their byte length in the preceding QWORD.
- Nested references point into a bucket's nested graph, not into sibling fixed
  records.
- Integer map keys, packed scalar flags, vector counts, and payload bytes can
  numerically resemble offsets. The v4 relocator therefore:
  - reads candidates from an immutable snapshot;
  - restricts relocation to nested-graph ranges;
  - requires aligned pointers with plausible preceding counts;
  - protects copied `pointer - 8` count locations;
  - protects schema-known integer mapping keys;
  - relocates existing and cloned graphs by provenance rather than using an
    ambiguous global segment map.

These rules were recovered from concrete failures including:

- an ASCII trailing byte interpreted as offset `115`;
- root key `1000` rewritten as an offset;
- billboard scalar `52` rewritten as a pointer;
- list length `112` rewritten as a pointer;
- adjacent boolean flags forming QWORD `256`;
- nested map keys such as `2272` and `2288` rewritten as offsets;
- a one-bucket table whose duplicate graphs initially cross-linked.

Each failure now has a native collision-neighbor preservation check.

## Writer model

The writer is deterministic and append-only:

1. retain the untouched schema fingerprint and baseline body;
2. append a private replacement bucket/vector graph;
3. relocate only proven nested references;
4. update the optimized root bucket pointer and row count;
5. refresh body length and the real content hash.

This copy-on-write representation is accepted by the same generated loaders as
the baseline and avoids shifting unrelated baseline offsets. No client code
injection or generated-loader replacement is used.

## Carbon clue

The repository's `carbon.json` names
`github.com/ccpgames/carbon-fsd/v1.0.3-0-gca3219e`, but that package is not in
the public Carbon Engine sources. Public Carbon Resources documents Resource
Groups as an evolution of EVE's `resfileindex.txt`; it confirms the
content-addressed delivery/index model but provides no FSD writer. The exact
cFSD writer above was therefore recovered from the shipped resources,
generated loaders, `_pyfsd.dll` behavior, and native mutation oracles.

## Boundary

The profile compiles existing build-3444265 schemas. A brand-new field or
client concept still requires a new generated loader/client implementation.
Root CRUD and existing primitive/string leaves are generic. Nested container
topology changes require a schema-specific adapter; the item adapters cover
the tables needed for complete custom-item clones.

