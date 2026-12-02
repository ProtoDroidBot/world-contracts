from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from .hashing import md5_bytes, sha256_bytes, stable_value_hash
from .models import BuildProfile, CompatibilityState, CompiledResource, FsdDocument, VerificationState

if TYPE_CHECKING:
    from .documents import DocumentLoader
    from .native_loader import NativeLoaderHost


class CompilerUnavailableError(RuntimeError):
    pass


Encoder = Callable[[FsdDocument, bytes], bytes]
_BUILD_ENCODERS: dict[tuple[int, str], tuple[str, str, Encoder]] = {}
_OBJECT_ROOT_TABLES = {"audiometadata", "seasonselection"}


def register_build_encoder(
    build: int,
    table_name: str,
    schema_fingerprint: str,
    compiler_id: str,
    encoder: Encoder,
) -> None:
    """Register a fingerprint-bound encoder for a concrete client build."""
    _BUILD_ENCODERS[(build, table_name.casefold())] = (
        schema_fingerprint.casefold(),
        compiler_id,
        encoder,
    )


class FsdCompiler:
    """Build-profiled compiler registry.

    An encoder is never considered deployable until its table profile has passed
    native-loader mutation verification. This deliberately keeps the GUI useful
    during format research without allowing a partially understood table to be
    installed.
    """

    def __init__(
        self,
        profile: BuildProfile,
        *,
        documents: "DocumentLoader | None" = None,
        native: "NativeLoaderHost | None" = None,
    ) -> None:
        self.profile = profile
        self._encoders: dict[str, tuple[str, Encoder]] = {}
        for table in profile.tables.values():
            registered = _BUILD_ENCODERS.get((profile.build, table.name.casefold()))
            if registered and registered[0] == table.schema_fingerprint.casefold():
                self._encoders[table.name.casefold()] = (registered[1], registered[2])
                from .compiler_proofs import apply_compiler_proof

                apply_compiler_proof(profile, table.name, registered[1])
        from .discovery import build_has_encoder_profile

        if build_has_encoder_profile(profile):
            from .compiler_proofs import apply_compiler_proof
            from .general_compiler import (
                GENERAL_COMPILER_ID,
                OBJECT_COMPILER_ID,
                GeneralCfsdDocumentEncoder,
                ObjectCfsdDocumentEncoder,
            )

            general = GeneralCfsdDocumentEncoder(
                profile,
                documents=documents,
                native=native,
            )
            object_compiler = ObjectCfsdDocumentEncoder(
                profile,
                documents=documents,
                native=native,
            )
            for table in profile.tables.values():
                normalized = table.name.casefold()
                if normalized in self._encoders:
                    continue
                if normalized in _OBJECT_ROOT_TABLES:
                    self._encoders[normalized] = (
                        OBJECT_COMPILER_ID,
                        object_compiler.encoder,
                    )
                    apply_compiler_proof(
                        profile, table.name, OBJECT_COMPILER_ID
                    )
                else:
                    self._encoders[normalized] = (
                        GENERAL_COMPILER_ID,
                        general.encoder,
                    )
                    apply_compiler_proof(
                        profile, table.name, GENERAL_COMPILER_ID
                    )

    def register_encoder(self, table_name: str, compiler_id: str, encoder: Encoder) -> None:
        self._encoders[table_name.casefold()] = (compiler_id, encoder)

    def has_encoder(self, table_name: str) -> bool:
        return table_name.casefold() in self._encoders

    def compile(self, document: FsdDocument, *, require_verified: bool = True) -> CompiledResource:
        table = self.profile.table(document.table_name)
        registered = self._encoders.get(table.name.casefold())
        if registered is None:
            raise CompilerUnavailableError(
                f"{table.name} has no native cFSD encoder for build {self.profile.build}."
            )
        if require_verified and table.verification_state != VerificationState.MUTATION_VERIFIED:
            raise CompilerUnavailableError(
                f"{table.name} is not mutation-verified through {table.loader_module}."
            )
        compiler_id, encoder = registered
        source = table.resource_path.read_bytes()
        payload = encoder(document, source)
        return CompiledResource(
            table_name=table.name,
            logical_path=table.logical_path,
            payload=payload,
            sha256=sha256_bytes(payload),
            md5=md5_bytes(payload),
            schema_fingerprint=payload[:16].hex(),
            compiler_id=compiler_id,
            change_set_hash=stable_value_hash(
                document.change_set.to_dict()
            ),
        )

    def release_gate_issues(self, table_names=None) -> list[str]:
        """Require proofs for each resource that an operation will compile.

        With no selection this reports the whole build. Unrelated empty or
        unproven tables do not prevent a proven table from being deployed.
        """
        issues: list[str] = []
        if self.profile.compatibility != CompatibilityState.SUPPORTED:
            issues.append(f"Build {self.profile.build} does not match its installed profile.")
        names = sorted(self.profile.tables if table_names is None else set(table_names))
        if not names:
            issues.append("No FSD tables selected.")
        for name in names:
            table = self.profile.table(name)
            if table.name.casefold() not in self._encoders:
                issues.append(f"{table.name}: no encoder")
            elif table.verification_state != VerificationState.MUTATION_VERIFIED:
                issues.append(f"{table.name}: mutation verification has not passed")
        return issues
