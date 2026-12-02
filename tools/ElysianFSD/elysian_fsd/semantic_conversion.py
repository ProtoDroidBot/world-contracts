from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Iterable


class SemanticConversionError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class RecordConversionPlan:
    key: Any
    template_key: Any
    template: Any
    projected: Any
    updates: tuple[tuple[tuple[str | int, ...], Any], ...]
    ignored_paths: tuple[str, ...]


def _path_text(path: tuple[str | int, ...]) -> str:
    if not path:
        return "$"
    return "$" + "".join(
        f"[{component}]" if isinstance(component, int) else f".{component}"
        for component in path
    )


def _distance_shape(value: Any, depth: int = 0) -> tuple:
    """Return the exact structural information used by ``_shape_distance``.

    Integers and floats are deliberately treated as one family because their
    structural distance is zero. Mapping keys retain their type so two
    otherwise unusual JSON-like mappings cannot be grouped merely because
    their keys have the same display text.
    """

    if depth >= 12:
        return ("depth",)
    if isinstance(value, dict):
        children = [
            (
                (type(key).__module__, type(key).__qualname__, repr(key)),
                _distance_shape(child, depth + 1),
            )
            for key, child in value.items()
        ]
        children.sort(key=lambda item: item[0])
        return ("dict", tuple(children))
    if isinstance(value, list):
        return (
            "list",
            len(value),
            tuple(_distance_shape(child, depth + 1) for child in value[:16]),
        )
    if isinstance(value, bool):
        return ("bool",)
    if isinstance(value, (int, float)):
        return ("number",)
    return (type(value).__module__, type(value).__qualname__)


def _shape_distance(left: Any, right: Any, depth: int = 0) -> int:
    if depth >= 12:
        return 0
    if isinstance(left, dict) and isinstance(right, dict):
        left_keys = set(left)
        right_keys = set(right)
        distance = len(left_keys ^ right_keys) * 8
        for key in left_keys & right_keys:
            distance += _shape_distance(left[key], right[key], depth + 1)
        return distance
    if isinstance(left, list) and isinstance(right, list):
        distance = abs(len(left) - len(right)) * 3
        for before, after in zip(left[:16], right[:16]):
            distance += _shape_distance(before, after, depth + 1)
        return distance
    if isinstance(left, bool) or isinstance(right, bool):
        return 0 if type(left) is type(right) else 6
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return 0
    return 0 if type(left) is type(right) else 6


def _copyable_scalar(source: Any, target: Any) -> bool:
    if isinstance(source, bool) or isinstance(target, bool):
        return type(source) is type(target)
    if isinstance(source, (int, float)) and isinstance(target, (int, float)):
        return True
    return isinstance(source, str) and isinstance(target, str)


def _uint32_list(value: Any) -> bool:
    return isinstance(value, list) and all(
        isinstance(item, int)
        and not isinstance(item, bool)
        and 0 <= item <= 0xFFFFFFFF
        for item in value
    )


def _project_value(
    source: Any,
    source_template: Any,
    target_template: Any,
    path: tuple[str | int, ...],
    ignored: set[str],
) -> Any:
    """Project one source value onto a known-good destination value.

    Destination-only fields retain the template's native defaults. Source-only
    fields are recorded as ignored because the destination loader has no slot
    for them. Only value families the destination compiler can rewrite are
    copied into the projected record.
    """

    if (
        isinstance(source, dict)
        and isinstance(source_template, dict)
        and isinstance(target_template, dict)
    ):
        projected = copy.deepcopy(target_template)
        for key in source:
            child_path = (*path, str(key))
            if key not in target_template:
                ignored.add(_path_text(child_path))
                continue
            before = source_template.get(key, source[key])
            projected[key] = _project_value(
                source[key], before, target_template[key], child_path, ignored
            )
        return projected

    if (
        isinstance(source, list)
        and isinstance(source_template, list)
        and isinstance(target_template, list)
    ):
        if len(source) == len(target_template):
            return [
                _project_value(
                    child,
                    source_template[index]
                    if index < len(source_template)
                    else child,
                    target_template[index],
                    (*path, index),
                    ignored,
                )
                for index, child in enumerate(source)
            ]
        if (
            target_template
            and len(source) > len(source_template)
            and source[: len(source_template)] == source_template
            and _uint32_list(source)
            and _uint32_list(target_template)
        ):
            return [*target_template, *source[len(source_template) :]]
        ignored.add(_path_text(path))
        return copy.deepcopy(target_template)

    if _copyable_scalar(source, target_template):
        return copy.deepcopy(source)
    if source != source_template:
        ignored.add(_path_text(path))
    return copy.deepcopy(target_template)


def _collect_updates(
    before: Any,
    after: Any,
    path: tuple[str | int, ...] = (),
) -> list[tuple[tuple[str | int, ...], Any]]:
    if before == after:
        return []
    if isinstance(before, dict) and isinstance(after, dict) and set(before) == set(after):
        updates: list[tuple[tuple[str | int, ...], Any]] = []
        for key in sorted(before, key=str):
            updates.extend(_collect_updates(before[key], after[key], (*path, key)))
        return updates
    if isinstance(before, list) and isinstance(after, list):
        if len(before) == len(after):
            updates = []
            for index, value in enumerate(before):
                updates.extend(_collect_updates(value, after[index], (*path, index)))
            return updates
        if before and len(after) > len(before) and after[: len(before)] == before:
            if _uint32_list(before) and _uint32_list(after):
                return [(path, copy.deepcopy(after))]
        return []
    if _copyable_scalar(after, before):
        return [(path, copy.deepcopy(after))]
    return []


def plan_integer_record_conversions(
    root_records: dict[Any, Any],
    source_records: dict[Any, Any],
    keys: Iterable[Any],
) -> tuple[RecordConversionPlan, ...]:
    """Plan source records as destination-layout edits.

    A key present in both datasets is a real cross-version correspondence: its
    source value describes the old layout and its root value describes the
    destination layout. For each source-only row, the closest such pair is used
    as a destination template. This avoids inventing defaults and keeps every
    emitted record structurally native to the destination client.
    """

    shared = tuple(sorted(set(root_records) & set(source_records)))
    if not shared:
        raise SemanticConversionError(
            "the datasets have no shared keys from which to learn the destination layout"
        )

    requested = tuple(sorted(set(keys)))
    # Structural distance depends only on record shape.  Large tables such as
    # typeDogma contain thousands of shared rows but comparatively few shapes.
    # Keep the lowest key for each shape (the existing deterministic tie-break)
    # and compare each requested shape with those representatives once.  The
    # previous all-shared-row scan dominated cross-build conversion runtime.
    shared_templates: dict[tuple, tuple[Any, Any]] = {}
    for candidate in shared:
        signature = _distance_shape(source_records[candidate])
        current = shared_templates.get(signature)
        if current is None or candidate < current[0]:
            shared_templates[signature] = (candidate, source_records[candidate])
    cache: dict[tuple, Any] = {}
    plans: list[RecordConversionPlan] = []
    for key in requested:
        if key not in source_records:
            raise SemanticConversionError(f"source record {key} is missing")
        if key in root_records:
            raise SemanticConversionError(f"destination record {key} already exists")
        source = source_records[key]
        signature = _distance_shape(source)
        template_key = cache.get(signature)
        if template_key is None:
            template_key = min(
                shared_templates.values(),
                key=lambda candidate: (
                    _shape_distance(source, candidate[1]),
                    candidate[0],
                ),
            )[0]
            cache[signature] = template_key
        ignored: set[str] = set()
        # Plans treat templates as immutable.  ``_project_value`` creates the
        # writable projected copy, and the compiler copies a template only at
        # the point of insertion.  Avoid retaining a second deep copy of every
        # destination-shaped record for the lifetime of a large conversion.
        template = root_records[template_key]
        projected = _project_value(
            source,
            source_records[template_key],
            template,
            (),
            ignored,
        )
        plans.append(
            RecordConversionPlan(
                key,
                template_key,
                template,
                projected,
                tuple(_collect_updates(template, projected)),
                tuple(sorted(ignored)),
            )
        )
    return tuple(plans)
