from __future__ import annotations

import copy
import json
import math
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from elysian_fsd.compiler import FsdCompiler
from elysian_fsd.documents import DocumentLoader
from elysian_fsd.hashing import stable_value_hash
from elysian_fsd.item_encoding import ItemCloneRequest, ItemFsdEncoder
from elysian_fsd.item_verification import ensure_item_encoder_verified
from elysian_fsd.models import ChangeOperation, FsdChange, FsdDocument
from elysian_fsd.resource_index import ResourceIndex

from .allocation import CLIENT_DUST_TYPE_MIN, allocate_pack
from .catalog import ClientCatalog
from .dependencies import DependencyReport, discover_dependencies
from .icons import forge_icon, validate_icon
from .localization import used_message_ids
from .market_adapter import default_market_database
from .models import ItemPack
from .server_adapter import ServerCompileResult, compile_server_documents
from .server_runtime import server_runtime_issues


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    code: str
    message: str
    blocking: bool = True
    item_id: str | None = None


@dataclass(slots=True)
class ItemForgeIntent:
    documents: dict[str, FsdDocument]
    icons: dict[str, bytes]
    dependencies: dict[str, DependencyReport]
    server: ServerCompileResult | None
    parity: list[dict[str, Any]]
    clone_requests: list[ItemCloneRequest] = field(default_factory=list)
    dynamic_memberships: dict[int, list[tuple[int, int]]] = field(
        default_factory=dict
    )
    type_list_memberships: dict[int, list[tuple[int, int]]] = field(
        default_factory=dict
    )
    manufacturable_sources: set[int] = field(default_factory=set)


@dataclass(slots=True)
class ValidationReport:
    issues: list[ValidationIssue] = field(default_factory=list)

    @property
    def packageable(self) -> bool:
        return not any(issue.blocking for issue in self.issues)


def _native_values_match(actual: Any, expected: Any) -> bool:
    """Compare native values while allowing the client's float32 rounding."""
    if isinstance(actual, dict) and isinstance(expected, dict):
        # Only the native projection marks nested map keys with type tokens.
        projected = {(str(key)[2:] if str(key).startswith(("i:", "s:"))
                      and str(key) not in expected else str(key)): value
                     for key, value in actual.items()}
        wanted = {str(key): value for key, value in expected.items()}
        return projected.keys() == wanted.keys() and all(
            _native_values_match(projected[key], value) for key, value in wanted.items())
    if isinstance(actual, (list, tuple)) and isinstance(expected, (list, tuple)):
        return len(actual) == len(expected) and all(
            _native_values_match(a, b) for a, b in zip(actual, expected))
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        if isinstance(actual, bool) or isinstance(expected, bool):
            return actual == expected
        if isinstance(actual, float) or isinstance(expected, float):
            return math.isclose(actual, expected, rel_tol=1e-6, abs_tol=1e-8)
    return actual == expected


def _extend_type_membership(
    value: Any,
    source_type_id: int,
    target_type_id: int,
    field_name: str = "",
) -> tuple[bool, bool]:
    """Append a parallel type membership without replacing existing semantics."""
    changed = False
    unsupported_scalar = False
    if isinstance(value, dict):
        for key, item in list(value.items()):
            normalized = str(key).casefold()
            type_field = "type" in normalized
            if type_field and isinstance(item, list) and source_type_id in item:
                if target_type_id not in item:
                    item.append(target_type_id)
                    changed = True
                continue
            if type_field and isinstance(item, dict) and (
                source_type_id in item or str(source_type_id) in item
            ):
                source_key = (
                    source_type_id if source_type_id in item else str(source_type_id)
                )
                target_key = (
                    target_type_id if isinstance(source_key, int) else str(target_type_id)
                )
                if target_key not in item:
                    item[target_key] = copy.deepcopy(item[source_key])
                    changed = True
                continue
            if type_field and item == source_type_id:
                unsupported_scalar = True
                continue
            nested_changed, nested_unsupported = _extend_type_membership(
                item, source_type_id, target_type_id, normalized
            )
            changed = changed or nested_changed
            unsupported_scalar = unsupported_scalar or nested_unsupported
    elif isinstance(value, list):
        if "type" in field_name and source_type_id in value:
            if target_type_id not in value:
                value.append(target_type_id)
                changed = True
        else:
            for item in value:
                nested_changed, nested_unsupported = _extend_type_membership(
                    item, source_type_id, target_type_id, field_name
                )
                changed = changed or nested_changed
                unsupported_scalar = unsupported_scalar or nested_unsupported
    return changed, unsupported_scalar


class ItemForgeCompiler:
    def __init__(self, catalog: ClientCatalog, fsd_compiler: FsdCompiler | None = None) -> None:
        self.catalog = catalog
        self.index = ResourceIndex.load(catalog.profile.tq_root)
        self.fsd_compiler = fsd_compiler or FsdCompiler(catalog.profile)

    def allocate(self, pack: ItemPack) -> None:
        for item in pack.items:
            source = self.catalog.by_type_id.get(item.source_type_id)
            item.inherit_no_icon = bool(
                self.catalog.profile.is_frontier and source is not None
                and source.icon_id is None and item.native_icon_id is None
                and item.icon_master is None
            )
            if item.inherit_no_icon:
                item.target_icon_id = None
        allocate_pack(pack, self.catalog, used_message_ids(self.index))

    def build_intent(self, pack: ItemPack, *, scan_dependencies: bool = False) -> ItemForgeIntent:
        for item in pack.items:
            source = self.catalog.by_type_id.get(item.source_type_id)
            if (
                source is not None
                and item.native_icon_id is None
                and item.icon_master is None
                and item.target_icon_id is None
            ):
                item.native_icon_id = source.icon_id
        self.allocate(pack)
        loader = DocumentLoader(self.catalog.profile, self.catalog.export_root)
        documents = {
            name: loader.load(name) for name in ("types", "typedogma")
        }
        icons: dict[str, bytes] = {}
        dependencies: dict[str, DependencyReport] = {}
        clone_requests: list[ItemCloneRequest] = []
        dynamic_memberships: dict[int, list[tuple[int, int]]] = {}
        type_list_memberships: dict[int, list[tuple[int, int]]] = {}
        manufacturable_sources: set[int] = set()

        for item in pack.items:
            source = self.catalog.by_type_id[item.source_type_id]
            if scan_dependencies:
                dependency = discover_dependencies(self.catalog, source)
            else:
                dependency = DependencyReport(
                    source.type_id,
                    identity_tables=["types", "typedogma"],
                    structural_references={
                        "groupID": source.group_id,
                        "categoryID": source.category_id,
                        **(
                            {"marketGroupID": source.market_group_id}
                            if source.market_group_id is not None
                            else {}
                        ),
                    },
                    warnings=[f"Full {len(self.catalog.profile.tables)}-table dependency scan has not been run."],
                )
            dependencies[item.item_id] = dependency
            if item.market_group_id is None:
                item.market_group_id = source.market_group_id
            if item.presentation_type_id is None:
                item.presentation_type_id = source.type_id
            type_record = copy.deepcopy(source.client_record)
            type_record.update(item.field_overrides)
            type_record.update(
                {
                    "typeID": item.target_type_id,
                    "typeNameID": item.name_message_id,
                    "descriptionID": item.description_message_id,
                    **({"iconID": item.effective_icon_id} if not item.inherit_no_icon else {}),
                    "published": 1 if item.published else 0,
                }
            )
            if item.market_group_id is not None:
                type_record["marketGroupID"] = item.market_group_id
            if self.catalog.profile.is_frontier:
                documents["types"].clone_record(item.source_type_id, item.target_type_id)
                documents["types"].update_value(item.target_type_id, (), type_record)
            else:
                documents["types"].insert_record(item.target_type_id, type_record)

            dogma_record = copy.deepcopy(source.dogma_record or {
                "dogmaAttributes": [],
                "dogmaEffects": [],
            })
            by_attribute = {
                int(value["attributeID"]): value
                for value in dogma_record.get("dogmaAttributes", [])
            }
            if item.required_skills:
                requirements = sorted(
                    (int(skill_id), int(level))
                    for skill_id, level in item.required_skills.items()
                )
                if any(
                    skill_id <= 0 or level < 1 or level > 5
                    for skill_id, level in requirements
                ):
                    raise ValueError(
                        f"{item.name} has an invalid required skill or level"
                    )
                skill_slots = (
                    (182, 277),
                    (183, 278),
                    (184, 279),
                    (1285, 1286),
                    (1289, 1287),
                    (1290, 1288),
                )
                inherited_slots = [
                    pair
                    for pair in skill_slots
                    if pair[0] in by_attribute and pair[1] in by_attribute
                ]
                if len(requirements) > len(inherited_slots):
                    raise ValueError(
                        f"{item.name} has {len(requirements)} required skills, "
                        f"but its inherited dogma layout exposes only "
                        f"{len(inherited_slots)} skill slots"
                    )
                for index, (skill_attribute, level_attribute) in enumerate(
                    inherited_slots
                ):
                    if index < len(requirements):
                        skill_id, level = requirements[index]
                    else:
                        skill_id, level = 0, 0
                    item.dogma_overrides[skill_attribute] = float(skill_id)
                    item.dogma_overrides[level_attribute] = float(level)
            for attribute_id, value in item.dogma_overrides.items():
                if attribute_id in by_attribute:
                    by_attribute[attribute_id]["value"] = value
                else:
                    dogma_record.setdefault("dogmaAttributes", []).append(
                        {"attributeID": attribute_id, "value": value}
                    )
            dogma_record["dogmaAttributes"] = sorted(
                dogma_record.get("dogmaAttributes", []),
                key=lambda value: int(value["attributeID"]),
            )
            if self.catalog.profile.is_frontier and item.source_type_id in documents["typedogma"].records:
                documents["typedogma"].clone_record(item.source_type_id, item.target_type_id)
                if documents["typedogma"].records[item.target_type_id] != dogma_record:
                    documents["typedogma"].update_value(item.target_type_id, (), dogma_record)
            else:
                documents["typedogma"].insert_record(item.target_type_id, dogma_record)
            skills_source_type_id: int | None = None
            if item.required_skills:
                if "requiredskillsfortypes" not in documents:
                    documents["requiredskillsfortypes"] = loader.load(
                        "requiredskillsfortypes"
                    )
                skills_document = documents["requiredskillsfortypes"]
                expected_skills = {
                    int(skill_id): int(level)
                    for skill_id, level in item.required_skills.items()
                }
                donors = [
                    int(type_id)
                    for type_id, value in skills_document.records.items()
                    if isinstance(value, dict)
                    and {
                        int(skill_id): int(level)
                        for skill_id, level in value.items()
                    }
                    == expected_skills
                ]
                # Reuse an identical native row when one exists. Otherwise
                # route this table through Workbench's fully verified general
                # compiler; arbitrary skill maps must not be restricted to a
                # coincidental donor shipped by CCP.
                skills_source_type_id = min(donors) if donors else 0
                skills_document.insert_record(
                    item.target_type_id,
                    copy.deepcopy(expected_skills),
                )
            custom_icon_file: str | None = None
            if item.native_icon_id is None and not item.inherit_no_icon:
                if item.target_icon_id is None:
                    raise ValueError(f"{item.name} has no allocated custom icon ID")
                custom_icon_file = (
                    f"res:/ui/texture/icons/elysian/{item.target_icon_id}.png"
                )
                if "iconids" not in documents:
                    documents["iconids"] = loader.load("iconids")
                icon_record = copy.deepcopy(self.catalog.icons.get(source.icon_id, {}))
                icon_record["iconFile"] = custom_icon_file
                if self.catalog.profile.is_frontier and source.icon_id in documents["iconids"].records:
                    documents["iconids"].clone_record(source.icon_id, item.target_icon_id)
                    documents["iconids"].update_value(item.target_icon_id, (), icon_record)
                else:
                    documents["iconids"].insert_record(item.target_icon_id, icon_record)
                source_payload = (
                    Path(item.icon_master).read_bytes()
                    if item.icon_master and Path(item.icon_master).is_file()
                    else self.catalog.icon_payload(item.source_type_id)
                )
                if source_payload is None:
                    raise FileNotFoundError(f"No source icon for {item.name}")
                icons[item.item_id] = forge_icon(source_payload)
                validate_icon(icons[item.item_id])
            clone_requests.append(
                ItemCloneRequest(
                    source_type_id=item.source_type_id,
                    target_type_id=int(item.target_type_id),
                    name_message_id=int(item.name_message_id),
                    description_message_id=int(item.description_message_id),
                    icon_id=int(item.effective_icon_id) if item.effective_icon_id is not None else None,
                    market_group_id=item.market_group_id,
                    published=item.published,
                    source_icon_id=source.icon_id,
                    skills_source_type_id=skills_source_type_id,
                    dogma_overrides=dict(item.dogma_overrides),
                    field_overrides=dict(item.field_overrides),
                    custom_icon_file=custom_icon_file,
                )
            )
            for table_name in dependency.identity_tables:
                normalized_table = table_name.casefold()
                if normalized_table in {"types", "typedogma", "iconids"}:
                    continue
                if (
                    normalized_table == "requiredskillsfortypes"
                    and item.required_skills
                ):
                    continue
                if table_name not in documents:
                    documents[table_name] = loader.load(table_name)
                document = documents[table_name]
                if not isinstance(document.records, dict) or item.source_type_id not in document.records:
                    dependency.required_client_adapters.append(
                        f"{table_name} (identity record is not a keyed root)"
                    )
                    continue
                document.clone_record(item.source_type_id, item.target_type_id)
            for table_name in dependency.membership_tables:
                normalized = table_name.casefold()
                if normalized not in {
                    "dynamicitemattributes",
                    "manufacturableitems",
                    "typelist",
                }:
                    continue
                if table_name not in documents:
                    documents[table_name] = loader.load(table_name)
                document = documents[table_name]
                if not isinstance(document.records, dict):
                    dependency.required_client_adapters.append(
                        f"{table_name} membership root is not keyed"
                    )
                    continue
                if normalized == "manufacturableitems":
                    key = "ManufacturableItems"
                    record = document.records.get(key)
                    values = record if isinstance(record, list) else None
                    if not isinstance(values, list) or item.source_type_id not in values:
                        dependency.required_client_adapters.append(
                            "manufacturableitems membership record is incompatible"
                        )
                        continue
                    # A list append is represented as a whole-record update so
                    # migration can still validate the previous semantic hash.
                    before = copy.deepcopy(values)
                    values.append(item.target_type_id)
                    document.change_set.changes.append(
                        FsdChange(
                            ChangeOperation.UPDATE,
                            key,
                            (),
                            copy.deepcopy(values),
                            stable_value_hash(before),
                        )
                    )
                    manufacturable_sources.add(item.source_type_id)
                elif normalized in {"typelist", "dynamicitemattributes"}:
                    changed = False
                    for key, record in document.records.items():
                        if not isinstance(record, dict):
                            continue
                        before = copy.deepcopy(record)
                        record_changed, unsupported = _extend_type_membership(
                            record, item.source_type_id, item.target_type_id
                        )
                        if unsupported:
                            dependency.required_client_adapters.append(
                                f"{table_name} contains a scalar type reference requiring an explicit record adapter"
                            )
                        if record_changed:
                            document.change_set.changes.append(
                                FsdChange(
                                    ChangeOperation.UPDATE,
                                    key,
                                    (),
                                    copy.deepcopy(record),
                                    stable_value_hash(before),
                                )
                            )
                            changed = True
                            if normalized == "dynamicitemattributes":
                                dynamic_memberships.setdefault(int(key), []).append(
                                    (
                                        int(item.source_type_id),
                                        int(item.target_type_id),
                                    )
                                )
                            elif normalized == "typelist":
                                type_list_memberships.setdefault(int(key), []).append(
                                    (
                                        int(item.source_type_id),
                                        int(item.target_type_id),
                                    )
                                )
                    if not changed:
                        dependency.required_client_adapters.append(
                            f"{table_name} membership was reported but no compatible list was found"
                        )

        server = None if self.catalog.profile.is_frontier else compile_server_documents(pack, self.catalog)
        return ItemForgeIntent(
            documents,
            icons,
            dependencies,
            server,
            server.parity if server else [],
            clone_requests,
            dynamic_memberships,
            type_list_memberships,
            manufacturable_sources,
        )

    def validate(self, pack: ItemPack, intent: ItemForgeIntent | None = None) -> ValidationReport:
        report = ValidationReport()
        profile = self.catalog.profile
        if pack.build != profile.build:
            report.issues.append(
                ValidationIssue(
                    "project-build",
                    f"This pack targets build {pack.build}, but the configured "
                    f"client is build {profile.build}. Migrate or recreate the "
                    "pack before packaging.",
                )
            )
        if profile.compatibility.value != "supported":
            # Without the diagnostics this reads as an unexplained refusal, and
            # the reasons range from "no profile for this build" to a single
            # renamed loader.
            detail = "; ".join(profile.diagnostics[:5]) or "no diagnostic recorded"
            if len(profile.diagnostics) > 5:
                detail += f"; (+{len(profile.diagnostics) - 5} more)"
            report.issues.append(
                ValidationIssue(
                    "build",
                    f"Build {profile.build} does not match an exact writable "
                    f"profile: {detail}",
                )
            )
        selected_tables = [name for name, document in intent.documents.items()
                           if document.change_set.changes] if intent else ["types", "typedogma"]
        release_gate = (self.fsd_compiler.release_gate_issues(selected_tables)
                        if profile.is_frontier else self.fsd_compiler.release_gate_issues())
        if release_gate:
            report.issues.append(
                ValidationIssue(
                    "fsd-release-gate",
                    "The FSD Workbench release gate is not complete "
                    f"({len(release_gate)} table issue(s)); compilation requires these proofs. "
                    + "; ".join(release_gate[:5]),
                )
            )
        proof = None if profile.is_frontier else ensure_item_encoder_verified(profile)
        if proof is not None and not proof.success:
            report.issues.append(
                ValidationIssue(
                    "item-encoder-proof",
                    f"The build-{profile.build} item encoder failed native mutation proof: "
                    + "; ".join(proof.errors or ["unknown proof failure"]),
                )
            )
        if not pack.items:
            report.issues.append(ValidationIssue("empty", "The item pack has no custom items."))
        market_items = [
            item
            for item in pack.items
            if item.published and item.market_group_id is not None
        ]
        market_path = default_market_database(self.catalog.server_root)
        if not profile.is_frontier and market_items and not market_path.is_file():
            report.issues.append(
                ValidationIssue(
                    "market-database",
                    "Published market items require the EveJS market database. "
                    "Run tools\\market-seederv2\\BuildMarketSeedV2.bat first. "
                    f"Expected: {market_path}",
                )
            )
        for issue in ([] if profile.is_frontier else server_runtime_issues(self.catalog.server_root)):
            report.issues.append(
                ValidationIssue(
                    "server-runtime-adapter",
                    issue,
                )
            )
        seen_types: set[int] = set()
        seen_icons: set[int] = set()
        for item in pack.items:
            if item.source_type_id not in self.catalog.by_type_id:
                report.issues.append(
                    ValidationIssue("source", f"Published source type {item.source_type_id} is unavailable.", item_id=item.item_id)
                )
                continue
            if not item.name.strip():
                report.issues.append(ValidationIssue("name", "Custom name cannot be empty.", item_id=item.item_id))
            for skill_type_id, level in item.required_skills.items():
                skill = self.catalog.by_type_id.get(int(skill_type_id))
                if not skill or skill.category_id != 16:
                    report.issues.append(
                        ValidationIssue(
                            "required-skill",
                            f"Required skill type {skill_type_id} is unavailable.",
                            item_id=item.item_id,
                        )
                    )
                if int(level) < 1 or int(level) > 5:
                    report.issues.append(
                        ValidationIssue(
                            "required-skill-level",
                            f"Required skill {skill_type_id} has invalid level {level}.",
                            item_id=item.item_id,
                        )
                    )
            if item.target_type_id in seen_types or (
                item.native_icon_id is None and not item.inherit_no_icon and item.target_icon_id in seen_icons
            ):
                report.issues.append(ValidationIssue("collision", "Pack contains duplicate allocated IDs.", item_id=item.item_id))
            if item.target_type_id is not None:
                seen_types.add(item.target_type_id)
                if not profile.is_frontier and item.target_type_id >= CLIENT_DUST_TYPE_MIN:
                    report.issues.append(
                        ValidationIssue(
                            "client-icon-route",
                            f"Type ID {item.target_type_id} is at or above the "
                            f"client's DUST routing boundary "
                            f"({CLIENT_DUST_TYPE_MIN}).",
                            item_id=item.item_id,
                        )
                    )
            if item.native_icon_id is None and item.target_icon_id is not None:
                seen_icons.add(item.target_icon_id)
            if item.cloned_dependencies:
                report.issues.append(
                    ValidationIssue(
                        "dependency-clone",
                        "Explicit dependency cloning is not implemented for: "
                        + ", ".join(item.cloned_dependencies),
                        item_id=item.item_id,
                    )
                )
        if intent:
            for item_id, dependency in intent.dependencies.items():
                for missing in dependency.required_client_adapters:
                    report.issues.append(
                        ValidationIssue("client-adapter", f"Missing client adapter: {missing}", item_id=item_id)
                    )
                for missing in ([] if profile.is_frontier else dependency.required_server_adapters):
                    report.issues.append(
                        ValidationIssue("server-adapter", f"Missing server adapter: {missing}", item_id=item_id)
                    )
                for warning in dependency.warnings:
                    report.issues.append(
                        ValidationIssue("dependency-warning", warning, False, item_id)
                    )
        return report

    def compile_verified_client(self, intent: ItemForgeIntent) -> dict[str, bytes]:
        if self.catalog.profile.is_frontier:
            return self._compile_frontier_client(intent)
        compiled = ItemFsdEncoder(self.catalog.profile).compile(
            intent.clone_requests,
            dynamic_memberships=intent.dynamic_memberships,
            type_list_memberships=intent.type_list_memberships,
            manufacturable_sources=intent.manufacturable_sources,
        )
        resources = dict(compiled.resources)
        expected = {
            name.casefold()
            for name, document in intent.documents.items()
            if document.change_set.changes
        }
        actual = {name.casefold() for name in resources}
        missing = sorted(expected - actual)
        # The shadow encoder handles the high-volume item identity tables while
        # the Workbench's fingerprint-bound general compiler handles discovered
        # identity and membership tables, notably typeList for renderable ships.
        documents_by_name = {
            name.casefold(): document
            for name, document in intent.documents.items()
        }
        for table_name in missing:
            document = documents_by_name[table_name]
            resource = self.fsd_compiler.compile(document)
            resources[resource.table_name] = resource.payload
        return resources

    def _compile_frontier_client(self, intent: ItemForgeIntent) -> dict[str, bytes]:
        """Encode the actual Frontier schema and verify each changed native row.

        The legacy shadow cloner hard-codes EVE Online offsets and strides.
        Frontier uses Workbench's schema-derived encoder for every document.
        """
        from elysian_fsd.native_loader import NativeLoaderHost

        native = NativeLoaderHost(self.catalog.profile)
        resources: dict[str, bytes] = {}
        with tempfile.TemporaryDirectory(prefix="elysian-frontier-items-") as temporary:
            for name, document in intent.documents.items():
                if not document.change_set.changes:
                    continue
                compiled = self.fsd_compiler.compile(document)
                path = Path(temporary) / f"{name}.fsdbinary"
                path.write_bytes(compiled.payload)
                keys = list(dict.fromkeys(change.key for change in document.change_set.changes))
                changed_keys = set(keys)
                unchanged_keys = [key for key in document.records if key not in changed_keys]
                probes = [{"key": key} for key in keys] + [{"keysDigest": unchanged_keys}]
                report = native.verify_table(name, resource_path=path, probes=probes,
                                             persist=False, semantic=False)
                if not report.success:
                    raise ValueError(f"Frontier {name} failed native verification: {report.error}")
                actual = {probe["key"]: probe for probe in report.probes if "key" in probe}
                for key in keys:
                    probe = actual.get(key, {})
                    if not probe.get("present") or not _native_values_match(probe.get("value"), document.records[key]):
                        raise ValueError(f"Frontier {name}[{key}] native values differ from the item intent")
                baseline = native.verify_table(name, probes=[{"keysDigest": unchanged_keys}],
                                               persist=False, semantic=False)
                unchanged = report.probes[-1]
                original = baseline.probes[0] if baseline.probes else {}
                if (not baseline.success or unchanged.get("keysDigestCount") != len(unchanged_keys)
                        or original.get("keysDigestCount") != len(unchanged_keys)
                        or unchanged.get("keysDigestSha256") != original.get("keysDigestSha256")):
                    raise ValueError(f"Frontier {name} changed rows outside the item intent")
                intent.parity.append({"table": name, "clientOnly": True,
                                      "changedKeys": keys, "nativeValuesMatch": True,
                                      "preservedRows": len(unchanged_keys),
                                      "preservedDigest": unchanged["keysDigestSha256"]})
                resources[name] = compiled.payload
        return resources

    def write_preview(self, pack: ItemPack, destination: Path) -> Path:
        """Write auditable intent files without claiming they are deployable binaries."""
        intent = self.build_intent(pack)
        destination.mkdir(parents=True, exist_ok=True)
        for name, document in intent.documents.items():
            (destination / f"{name}.changes.json").write_text(
                json.dumps(document.change_set.to_dict(), indent=2, ensure_ascii=False) + "\n",
                "utf-8",
            )
        (destination / "server-parity.json").write_text(
            json.dumps(intent.parity, indent=2, ensure_ascii=False) + "\n",
            "utf-8",
        )
        for item_id, payload in intent.icons.items():
            (destination / f"{item_id}.png").write_bytes(payload)
        return destination
