from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .cfsd_shadow import cfsd_content_hash
from .item_encoding import ITEM_COMPILER_ID, ItemCloneRequest, ItemFsdEncoder
from .models import BuildProfile
from .native_loader import NativeLoaderHost
from .paths import RUNTIME_ROOT


PROOF_TABLES = (
    "types",
    "typedogma",
    "requiredskillsfortypes",
    "typematerials",
    "iconids",
    "dynamicitemattributes",
    "typelist",
    "manufacturableitems",
)
DYNAMIC_WARP_RECORDS = (47729, 47730, 47731, 85643, 85644, 85645)


@dataclass(slots=True)
class ItemEncoderVerification:
    success: bool
    compiler_id: str = ITEM_COMPILER_ID
    deterministic: bool = False
    real_content_hashes: bool = False
    native_tables: dict[str, bool] = field(default_factory=dict)
    assertions: dict[str, bool] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    proof_path: str | None = None


def _proof_path(profile: BuildProfile) -> Path:
    return RUNTIME_ROOT / "verification" / f"item-compiler-{profile.build}.json"


def _fingerprints(profile: BuildProfile) -> dict[str, dict[str, str]]:
    return {
        name: {
            "schemaFingerprint": profile.table(name).schema_fingerprint,
            "resourceMd5": profile.table(name).resource_md5,
        }
        for name in PROOF_TABLES
    }


def load_item_encoder_proof(profile: BuildProfile) -> dict[str, Any] | None:
    path = _proof_path(profile)
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text("utf-8"))
        if (
            value.get("format") != "elysian-item-encoder-proof"
            or value.get("compilerId") != ITEM_COMPILER_ID
            or int(value.get("build", 0)) != profile.build
            or value.get("fingerprints") != _fingerprints(profile)
            or not value.get("success")
            or not value.get("deterministic")
            or not value.get("realContentHashes")
            or not all(value.get("nativeTables", {}).get(name) for name in PROOF_TABLES)
            or not all(value.get("assertions", {}).values())
        ):
            return None
        return value
    except (OSError, ValueError, TypeError):
        return None


def _atomic_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(value, indent=2, ensure_ascii=False) + "\n", "utf-8"
    )
    os.replace(temporary, path)


def _probe(report, key: Any) -> dict[str, Any]:
    for value in report.probes:
        if value.get("key") == key:
            return value
    return {}


class ItemEncoderVerifier:
    """Mutation proof for the complete client-side item adapter set."""

    def __init__(
        self, profile: BuildProfile, native_host: NativeLoaderHost | None = None
    ) -> None:
        self.profile = profile
        self.native = native_host or NativeLoaderHost(profile)

    def verify(self) -> ItemEncoderVerification:
        result = ItemEncoderVerification(False)
        target_id = 999_999
        icon_id = 999_999
        request = ItemCloneRequest(
            source_type_id=447,
            target_type_id=target_id,
            name_message_id=2_999_998,
            description_message_id=2_999_999,
            icon_id=icon_id,
            market_group_id=1936,
            published=True,
            source_icon_id=3433,
            dogma_overrides={54: 9_001.0, 105: 3.0},
            custom_icon_file=f"res:/ui/texture/icons/elysian/{icon_id}.png",
        )
        memberships = {key: [target_id] for key in DYNAMIC_WARP_RECORDS}
        try:
            encoder = ItemFsdEncoder(self.profile)
            first = encoder.compile(
                [request],
                dynamic_memberships=memberships,
                type_list_memberships={220: [(3756, target_id)]},
                manufacturable_sources={447},
            )
            second = encoder.compile(
                [request],
                dynamic_memberships=memberships,
                type_list_memberships={220: [(3756, target_id)]},
                manufacturable_sources={447},
            )
            first_hashes = {
                name: hashlib.sha256(payload).hexdigest()
                for name, payload in first.resources.items()
            }
            second_hashes = {
                name: hashlib.sha256(payload).hexdigest()
                for name, payload in second.resources.items()
            }
            result.deterministic = first_hashes == second_hashes
            result.real_content_hashes = all(
                int.from_bytes(payload[16:24], "little")
                == cfsd_content_hash(payload[32:])
                and int.from_bytes(payload[24:32], "little") == len(payload) - 32
                for payload in first.resources.values()
            )
            with tempfile.TemporaryDirectory(
                prefix="elysian-item-encoder-proof-"
            ) as temporary:
                root = Path(temporary)
                reports = {}
                for table_name, payload in first.resources.items():
                    path = root / f"{table_name}.fsdbinary"
                    path.write_bytes(payload)
                    if table_name in {
                        "types",
                        "typedogma",
                        "requiredskillsfortypes",
                        "typematerials",
                        "iconids",
                    }:
                        probes = [{"key": 447}, {"key": target_id}]
                        if table_name == "iconids":
                            probes = [{"key": 3433}, {"key": icon_id}]
                    elif table_name == "dynamicitemattributes":
                        probes = [{"key": key} for key in DYNAMIC_WARP_RECORDS]
                    elif table_name == "typelist":
                        probes = [{"key": 220}]
                    else:
                        probes = [
                            {
                                "key": "ManufacturableItems",
                                "keyBytes": True,
                                "contains": target_id,
                            }
                        ]
                    report = self.native.verify_table(
                        table_name,
                        resource_path=path,
                        probes=probes,
                        persist=False,
                        semantic=False,
                    )
                    reports[table_name] = report
                    result.native_tables[table_name] = report.success

                types = _probe(reports["types"], target_id).get("value") or {}
                result.assertions["typesIdentity"] = bool(
                    types.get("typeID") == target_id
                    and types.get("typeNameID") == 2_999_998
                    and types.get("descriptionID") == 2_999_999
                    and types.get("iconID") == icon_id
                    and types.get("marketGroupID") == 1936
                    and types.get("published") == 1
                )
                dogma_source = _probe(reports["typedogma"], 447).get("value") or {}
                dogma_target = (
                    _probe(reports["typedogma"], target_id).get("value") or {}
                )
                attributes = {
                    int(value["attributeID"]): value["value"]
                    for value in dogma_target.get("dogmaAttributes", [])
                }
                result.assertions["dogmaOverrides"] = bool(
                    attributes.get(54) == 9_001.0 and attributes.get(105) == 3.0
                )
                result.assertions["effectsPreserved"] = (
                    dogma_target.get("dogmaEffects")
                    == dogma_source.get("dogmaEffects")
                    and [
                        value.get("effectID")
                        for value in dogma_target.get("dogmaEffects", [])
                    ]
                    == [13, 16, 3174, 5934]
                )
                for table_name, assertion in (
                    ("requiredskillsfortypes", "skillsPreserved"),
                    ("typematerials", "materialsPreserved"),
                ):
                    result.assertions[assertion] = (
                        _probe(reports[table_name], target_id).get("value")
                        == _probe(reports[table_name], 447).get("value")
                    )
                icon = _probe(reports["iconids"], icon_id).get("value") or {}
                result.assertions["iconMapping"] = icon.get("iconFile") == (
                    f"res:/ui/texture/icons/elysian/{icon_id}.png"
                )
                result.assertions["dynamicMemberships"] = all(
                    target_id
                    in (
                        _probe(reports["dynamicitemattributes"], key)
                        .get("value", {})
                        .get("inputOutputMapping", [{}])[0]
                        .get("applicableTypes", [])
                    )
                    for key in DYNAMIC_WARP_RECORDS
                )
                result.assertions["typeListMembership"] = target_id in (
                    _probe(reports["typelist"], 220)
                    .get("value", {})
                    .get("includedTypeIDs", [])
                )
                manufacture_probe = reports["manufacturableitems"].probes[0]
                result.assertions["manufacturableMembership"] = bool(
                    manufacture_probe.get("present")
                    and manufacture_probe.get("contains")
                )

            result.success = bool(
                result.deterministic
                and result.real_content_hashes
                and all(result.native_tables.get(name) for name in PROOF_TABLES)
                and result.assertions
                and all(result.assertions.values())
            )
            if not result.success:
                result.errors.append("One or more item encoder proof assertions failed")
        except Exception as exc:
            result.errors.append(str(exc))

        path = _proof_path(self.profile)
        proof = {
            "format": "elysian-item-encoder-proof",
            "version": 1,
            "build": self.profile.build,
            "compilerId": ITEM_COMPILER_ID,
            "fingerprints": _fingerprints(self.profile),
            "success": result.success,
            "deterministic": result.deterministic,
            "realContentHashes": result.real_content_hashes,
            "nativeTables": result.native_tables,
            "assertions": result.assertions,
            "errors": result.errors,
        }
        _atomic_json(path, proof)
        result.proof_path = str(path)
        return result


def ensure_item_encoder_verified(profile: BuildProfile) -> ItemEncoderVerification:
    cached = load_item_encoder_proof(profile)
    if cached:
        return ItemEncoderVerification(
            success=True,
            compiler_id=ITEM_COMPILER_ID,
            deterministic=True,
            real_content_hashes=True,
            native_tables=dict(cached["nativeTables"]),
            assertions=dict(cached["assertions"]),
            proof_path=str(_proof_path(profile)),
        )
    return ItemEncoderVerifier(profile).verify()
