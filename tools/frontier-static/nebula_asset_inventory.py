"""Read-only asset dependency inventory for the Nebula 2703993 donor."""

from collections import defaultdict
import csv
import hashlib
import io
import json
from pathlib import Path
import re


DONOR = Path("clientbuilds/EVE Frontier Phase 4 Closed Alpha - Mod/nebula")
TARGET = Path("clientbuilds/EF-3712181/EVE Frontier/stillness")
INDEXES = ("resfileindex.txt", "resfileindex_Windows.txt", "resfileindex_prefetch.txt")
PINS = {
    DONOR / INDEXES[0]: "7206e372c7c34a4323672a24bb4ab76c81b99158c3e995d821d941aebace2aaf",
    DONOR / INDEXES[1]: "833404f14b43e83fabbfe7fb390e4247ab0db14ef01952f4938cfe9ed3d2dda8",
    DONOR / INDEXES[2]: "223d48f806e81fdf2c17643b3d4e3d769e053e8fa60d511f7ba5fe9f81220f34",
    DONOR / "resfiledependencies.yaml": "dc13649615ac124d0063c79c979e01b2e8f1d192223a93b55c3cbc5f0601983f",
    TARGET / INDEXES[0]: "f67c0390847c1136a4ffa153d388d763985d4c2a1fffceb33aa0e6f11f3842b8",
    TARGET / INDEXES[1]: "cdf3022d4f64c63b0b809298e2c40b77192f906020ea555eb800d24761655903",
    TARGET / INDEXES[2]: "5fbb0103cfd490665884bcd5757410c98fa4f6cd5e856467b988bdcc32a31d1e",
}
SOF_ROOT = "res:/dx9/model/spaceobjectfactory"
ASSET_FIELDS = {
    "iconID": "icons", "graphicID": "graphics", "graphicLocationID": "graphicLocations",
    "sofMaterialSetID": "graphicMaterialSets",
}
KINDS = {
    "icons": "icon", "graphics": "graphic", "groupGraphics": "group-graphic",
    "graphicLocations": "graphic-location", "graphicMaterialSets": "graphic-material-set",
}
TEXTURE_SUFFIXES = (".png", ".dds", ".jpg", ".jpeg", ".tga", ".webp")


def resource_key(path):
    tail = re.sub(r"/+", "/", path[5:]).lstrip("/")
    parts = tail.split("/")
    if (not path.casefold().startswith("res:/") or "\\" in path or ":" in tail
            or any(not part or not part.rstrip(" .") or part.rstrip(" .") != part for part in parts)):
        raise ValueError(f"Invalid logical Windows resource path {path!r}")
    return "res:/" + tail.casefold()


def index_resources(indexes):
    entries = {}
    for name, data in indexes:
        seen = set()
        for line in csv.reader(io.StringIO(data.decode("utf-8-sig"))):
            if not line:
                continue
            path, cache, md5, size, _ = line
            key = resource_key(path)
            row = {"path": path, "cachePath": cache.casefold(), "md5": md5.casefold(), "bytes": int(size)}
            if (key in seen or not re.fullmatch(r"[0-9a-f]{2}/[0-9a-f_]+", row["cachePath"])
                    or not re.fullmatch(r"[0-9a-f]{32}", row["md5"]) or row["bytes"] < 0):
                raise ValueError(f"Invalid or duplicate resource index entry {name} {path}")
            seen.add(key)
            previous = entries.setdefault(key, row)
            if any(previous[field] != row[field] for field in ("cachePath", "md5", "bytes")):
                raise ValueError(f"Conflicting resource index entries for {path}")
    return entries


def parse_dependencies(data):
    # The pinned export uses block sequences, empty lists, and explicit long keys.
    graph = {}
    current = None
    explicit = None
    for number, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
        if not line:
            continue
        if line.startswith("- res:/") and current is not None:
            graph[current].add(resource_key(line[2:]))
        elif line.startswith("? res:/") and explicit is None:
            explicit = resource_key(line[2:])
            current = None
        else:
            match = re.fullmatch(r"(res:/.*):(?: \[\])?", line)
            if match and explicit is None:
                current = resource_key(match.group(1))
            elif explicit is not None and line in (":", ": []"):
                current, explicit = explicit, None
            else:
                raise ValueError(f"Unrecognized dependency YAML at line {number}")
            if current in graph:
                raise ValueError(f"Duplicate dependency key {current}")
            graph[current] = set()
    if explicit is not None:
        raise ValueError(f"Missing value for dependency key {explicit}")
    return graph


def row_digest(row):
    encoded = json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def resource_paths(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key != "folder":
                yield from resource_paths(child)
    elif isinstance(value, list):
        for child in value:
            yield from resource_paths(child)
    elif isinstance(value, str) and value.casefold().startswith("res:/"):
        yield resource_key(value)


class AssetInventory:
    def __init__(self, root, source, target, *, evidence=None):
        self.root = Path(root)
        self.source = source
        self.target = target
        self.input_fingerprints = {}
        self.indexes = {}
        self.assets = {}
        self.resource_proofs = {}
        self.closures = {}
        self.cache_roots = {"donor": (self.root / DONOR.parent / "ResFiles").resolve(),
                            "target": (self.root / TARGET.parent / "ResFiles").resolve()}
        for build, channel in (("donor", DONOR), ("target", TARGET)):
            self.indexes[build] = index_resources(
                (name, self._pinned(channel / name, evidence)) for name in INDEXES
            )
        self.graph = parse_dependencies(self._pinned(DONOR / "resfiledependencies.yaml", evidence))
        self.target_cache_paths = defaultdict(set)
        for key, row in self.indexes["target"].items():
            self.target_cache_paths[row["cachePath"]].add(key)

    def _pinned(self, relative, evidence):
        path = self.root / relative
        if evidence is not None:
            data = evidence.checked_bytes(path, sha=PINS[relative])
        else:
            data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != PINS[relative]:
            raise ValueError(f"Unexpected audited asset input SHA-256 for {relative.as_posix()}")
        self.input_fingerprints[relative.as_posix()] = {"sha256": digest, "bytes": len(data)}
        return data

    def _lookup(self, build, path):
        index = self.indexes[build]
        if path.endswith(".red"):
            alternate = path.removesuffix(".red") + ".black"
        elif path.endswith(".black"):
            alternate = path.removesuffix(".black") + ".red"
        else:
            return index.get(path), False
        if path in index and alternate in index:
            return None, True
        return index.get(path) or index.get(alternate), False

    def _icon_bytes(self, build, row):
        if row is None:
            return None
        cache = self.cache_roots[build]
        asset = (cache / row["cachePath"]).resolve()
        try:
            if not asset.is_relative_to(cache):
                return None
            data = asset.read_bytes()
        except OSError:
            return None
        if len(data) != row["bytes"] or hashlib.md5(data).hexdigest() != row["md5"]:
            return None
        return hashlib.sha256(data).hexdigest()

    def _resource(self, path, verify_bytes=False):
        proof = self.resource_proofs.get(path)
        if proof is None:
            source, source_ambiguous = self._lookup("donor", path)
            target, target_ambiguous = self._lookup("target", path)
            occupied = sorted(self.target_cache_paths[source["cachePath"]]) if source else []
            if source_ambiguous or target_ambiguous:
                status = "ambiguous-alias"
            elif source is None:
                status = "missing-donor-resource"
            elif target is not None:
                status = ("same-indexed-payload" if (source["md5"], source["bytes"]) == (target["md5"], target["bytes"])
                          else "occupied-logical-path-with-different-payload")
            elif occupied or (self.cache_roots["target"] / source["cachePath"]).exists():
                status = "occupied-target-cache-path"
            else:
                status = "donor-only-path"
            proof = {"logicalPath": path, "source": source, "target": target, "status": status}
            if occupied and target is None:
                proof["targetCachePathBindings"] = occupied
            self.resource_proofs[path] = proof
        if verify_bytes and "sourceSha256" not in proof:
            proof["sourceSha256"] = self._icon_bytes("donor", proof["source"])
            proof["targetSha256"] = self._icon_bytes("target", proof["target"])
        return proof

    def _closure(self, path):
        if path not in self.closures:
            visited = set()
            pending = [path]
            while pending:
                key = pending.pop()
                if key in visited:
                    continue
                visited.add(key)
                graph_key = key[:-6] + ".red" if key.endswith(".black") else key
                pending.extend(sorted(self.graph.get(graph_key, ())))
            self.closures[path] = visited
        return self.closures[path]

    def _asset(self, table, key):
        asset_key = f"{KINDS[table]}:{key}"
        if asset_key in self.assets:
            return self.assets[asset_key]
        source = self.source.get(table, {}).get(key)
        target = self.target.get(table, {}).get(key)
        roots = set(resource_paths(source))
        dependencies = []
        if source and table == "graphics":
            for field, folder in (("sofHullName", "hulls"), ("sofRaceName", "races"), ("sofFactionName", "factions")):
                if source.get(field):
                    roots.add(resource_key(f"{SOF_ROOT}/{folder}/{source[field]}.red"))
            for field in ("graphicLocationID", "sofMaterialSetID"):
                if type(source.get(field)) is int:
                    dependencies.append(self._asset(ASSET_FIELDS[field], source[field]))
        if source and table == "groupGraphics":
            dependencies.extend(self._asset("graphics", graphic) for graphic in source.get("graphicIDs", ()))

        paths = sorted(set().union(*(self._closure(root) for root in roots)))
        plain_icon = table == "icons" and len(roots) == len(paths) == 1 and paths[0].endswith(TEXTURE_SUFFIXES)
        resources = [self._resource(path, verify_bytes=plain_icon) for path in paths]
        reasons = []
        conflict = target is not None and source != target
        if conflict:
            reasons.append("existing-target-definition-differs")
        if source is None:
            reasons.append("missing-donor-definition")
        if table not in self.source or table not in self.target:
            reasons.append("asset-catalog-not-covered")
        if source and source.get("_unreadableFields"):
            reasons.append("unreadable-donor-definition-fields")
        if any(proof["status"] == "occupied-logical-path-with-different-payload" for proof in resources):
            conflict = True
            reasons.append("existing-target-resource-differs")
        if any(proof["status"] in {"ambiguous-alias", "missing-donor-resource", "occupied-target-cache-path"}
               for proof in resources):
            reasons.append("indexed-resource-closure-unresolved")
        if any(asset["disposition"] == "conflict" for asset in dependencies):
            conflict = True
            reasons.append("dependent-asset-definition-conflict")
        if any(asset["disposition"] == "unresolved" for asset in dependencies):
            reasons.append("dependent-asset-unresolved")
        if not plain_icon and table in {"icons", "graphics", "groupGraphics", "graphicMaterialSets", "graphicLocations"}:
            reasons.append("requires-native-asset-closure")
        if plain_icon:
            proof = resources[0]
            if not proof["sourceSha256"] or (proof["target"] and proof["sourceSha256"] != proof["targetSha256"]):
                reasons.append("icon-cache-byte-verification-unresolved")
            if target is not None and proof["status"] != "same-indexed-payload":
                reasons.append("existing-target-definition-without-matching-payload")

        disposition = "conflict" if conflict else "unresolved" if reasons else "reuse" if target is not None else "new-candidate"
        result = {
            "assetKey": asset_key, "kind": KINDS[table], "assetID": key, "disposition": disposition,
            "definitionStatus": "missing-donor" if source is None else "donor-only" if target is None
                                else "same" if source == target else "different",
            "sourceDefinition": source, "targetDefinition": target,
            "sourceDefinitionSha256": row_digest(source) if source is not None else None,
            "targetDefinitionSha256": row_digest(target) if target is not None else None,
            "rootPaths": sorted(roots), "resourcePaths": paths, "assetDependencies": [row["assetKey"] for row in dependencies],
            "reasons": reasons,
        }
        self.assets[asset_key] = result
        return result

    def item_bindings(self, type_row, group_row=None, category_row=None):
        bindings = []
        for origin, row in (("type", type_row), ("group", group_row), ("category", category_row)):
            if row is None:
                continue
            for field, table in ASSET_FIELDS.items():
                if type(row.get(field)) is int:
                    asset = self._asset(table, row[field])
                    bindings.append({key: asset[key] for key in ("assetKey", "assetID", "kind", "disposition")}
                                    | {"origin": origin, "field": field})
        group_id = type_row.get("groupID")
        if (type_row.get("graphicID") is None and type(group_id) is int
                and any(group_id in catalogs.get("groupGraphics", {}) for catalogs in (self.source, self.target))):
            asset = self._asset("groupGraphics", group_id)
            bindings.append({key: asset[key] for key in ("assetKey", "assetID", "kind", "disposition")}
                            | {"origin": "group", "field": "graphicIDs"})
        return bindings

    def definitions(self):
        return [self.assets[key] for key in sorted(self.assets)]

    def resources(self):
        return [self.resource_proofs[key] for key in sorted(self.resource_proofs)]
