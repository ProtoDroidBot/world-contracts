"""A partial import, written down once and read by every build command.

A build is five separate processes -- `compile-sof`, `compile-fsd`,
`compile-auxiliary`, `compile-server`, `prepare-bundle` -- and each one
re-runs the auditor from scratch. `prepare_serenity_bundle` then cross-checks
all four compiled reports against its own audit
(`acceptance_gate_failures`), so a selection that reached only some of them
does not produce a partial pack; it produces a blocked build. That gate is
worth keeping, which is why the selection is a file the whole run points at
rather than a list of flags repeated per command.

The file records the build pair it was made against. A selection is a set of
Serenity type IDs, and those IDs only mean anything relative to the source
build that defines them and the target build that lacks them -- so a selection
carried to a different pair is refused rather than silently reinterpreted.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import ImportAudit

SELECTION_FORMAT = "serenity-importer/selection"
SELECTION_VERSION = 1


class SelectionError(RuntimeError):
    """A selection file that cannot be applied to the audit in hand."""


@dataclass(frozen=True, slots=True)
class TypeSelection:
    """The modelled type IDs a build should carry, and the pair they came from.

    `source_build` and `target_build` are the staleness guard. They are
    optional only so a selection can be written by hand for a one-off CLI run;
    the GUI always records them.

    `target_hull_liveries` sits BESIDE the type-ID list rather than inside it.
    The Serenity liveries for hulls the target already has are not Serenity
    types, and putting a target hull ID in `type_ids` would make it selectable
    by the back door -- `restrict_to` would then have to tell two kinds of ID
    apart, and the modelled and module filters would quietly change meaning.
    It travels in the same file for the same reason the type IDs do: every one
    of the five build stages has to see the same scope, or the acceptance gate
    fires after a long compile. Carried to a different build pair it is
    refused with the rest of the file.
    """

    type_ids: frozenset[int]
    source_build: int | None = None
    target_build: int | None = None
    target_hull_liveries: bool = False

    @classmethod
    def of(
        cls,
        audit: ImportAudit,
        type_ids: object,
        *,
        target_hull_liveries: bool = False,
    ) -> "TypeSelection":
        return cls(
            type_ids=frozenset(int(value) for value in type_ids),  # type: ignore[union-attr]
            source_build=audit.source.build,
            target_build=audit.target.build,
            target_hull_liveries=bool(target_hull_liveries),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": SELECTION_FORMAT,
            "version": SELECTION_VERSION,
            "sourceBuild": self.source_build,
            "targetBuild": self.target_build,
            "typeIDs": sorted(self.type_ids),
            "targetHullLiveries": self.target_hull_liveries,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "TypeSelection":
        if value.get("format") != SELECTION_FORMAT:
            raise SelectionError(
                f"Not a Serenity selection file: format is "
                f"{value.get('format')!r}, expected {SELECTION_FORMAT!r}"
            )
        if int(value.get("version", 0)) != SELECTION_VERSION:
            raise SelectionError(
                f"Unsupported selection version {value.get('version')!r}; "
                f"this build reads version {SELECTION_VERSION}"
            )
        raw = value.get("typeIDs")
        if not isinstance(raw, list):
            raise SelectionError("Selection file has no typeIDs list")
        source = value.get("sourceBuild")
        target = value.get("targetBuild")
        return cls(
            type_ids=frozenset(int(entry) for entry in raw),
            source_build=int(source) if source is not None else None,
            target_build=int(target) if target is not None else None,
            # Absent means off, which is what a file written before this
            # feature existed means. The version is unchanged because that is
            # the whole compatibility story: an older tool reading a newer file
            # ignores the key and builds without the liveries, which is the
            # same build it would have made anyway.
            target_hull_liveries=bool(value.get("targetHullLiveries", False)),
        )

    @classmethod
    def read(cls, path: Path) -> "TypeSelection":
        try:
            payload = json.loads(Path(path).read_text("utf-8"))
        except OSError as exc:
            raise SelectionError(f"Cannot read selection {path}: {exc}") from exc
        except ValueError as exc:
            raise SelectionError(f"Malformed selection {path}: {exc}") from exc
        if not isinstance(payload, dict):
            raise SelectionError(f"Malformed selection {path}: not an object")
        return cls.from_dict(payload)

    def write(self, path: Path) -> Path:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n",
            "utf-8",
        )
        return destination

    def restrict(self, audit: ImportAudit) -> ImportAudit:
        """Narrow `audit` to this selection, refusing a mismatched pair.

        An empty selection is refused here rather than downstream. Every
        compile stage would succeed on nothing and `prepare-bundle` would
        produce a bundle that installs no types but still takes ownership of
        the target -- a layer that has to be rolled back to remove and carries
        no benefit for having been applied.
        """

        for label, expected, actual in (
            ("source", self.source_build, audit.source.build),
            ("target", self.target_build, audit.target.build),
        ):
            if expected is not None and expected != actual:
                raise SelectionError(
                    f"Selection was made against {label} build {expected}, "
                    f"but this audit reads {label} build {actual}. Re-run the "
                    "audit and choose again."
                )
        if not self.type_ids:
            raise SelectionError(
                "Selection is empty. A build with no types selected would "
                "still take ownership of the target."
            )
        try:
            return audit.restrict_to(
                self.type_ids,
                target_hull_liveries=self.target_hull_liveries,
            )
        except ValueError as exc:
            raise SelectionError(str(exc)) from exc


def apply_selection(audit: ImportAudit, path: Path | None) -> ImportAudit:
    """The audit a command should work from, given its `--selection` argument.

    No selection means the whole audit, so an existing full-import run and its
    reports are unchanged by this feature.
    """

    if path is None:
        return audit
    return TypeSelection.read(path).restrict(audit)


def selection_summary(audit: ImportAudit) -> dict[str, Any]:
    """What a report should say about the scope it was built at.

    Recorded in the bundle so that an operator holding a pack -- or reading a
    rollback later -- can tell a partial import from a full one without the
    selection file, which lives in runtime state and does not travel.
    """

    counts: dict[str, int] = {}
    for entry in audit.modelled:
        counts[str(entry.category_id)] = counts.get(str(entry.category_id), 0) + 1
    return {
        "typeIDs": sorted(entry.source_type_id for entry in audit.modelled),
        "typeCount": len(audit.modelled),
        "typeCountByCategory": dict(sorted(counts.items())),
        "moduleTypeIDs": sorted(
            module.source_type_id for module in audit.modules
        ),
        # The other half of the scope, recorded for the same reason: an
        # operator holding a pack should be able to tell what it carries
        # without the selection file, which lives in runtime state and does
        # not travel with the bundle.
        "targetHullLiveries": audit.target_hull_liveries,
        "targetHullLiverySkinIDs": sorted(
            skin.skin_id
            for skin in audit.skins_in_scope
            if "target-hull" in skin.origins
        ),
    }
