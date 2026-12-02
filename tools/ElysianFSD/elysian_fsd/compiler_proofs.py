from __future__ import annotations

import json
import os
from pathlib import Path

from .models import BuildProfile, VerificationState
from .paths import PROFILES_ROOT


def proof_path(profile: BuildProfile, table_name: str) -> Path:
    return (
        PROFILES_ROOT
        / f"build-{profile.build}"
        / "compiler-proofs"
        / f"{table_name.casefold()}.json"
    )


def load_compiler_proof(
    profile: BuildProfile, table_name: str, compiler_id: str
) -> dict | None:
    table = profile.table(table_name)
    path = proof_path(profile, table.name)
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text("utf-8"))
        if (
            value.get("format") != "elysian-fsd-compiler-proof"
            or int(value.get("build", 0)) != profile.build
            or str(value.get("table", "")).casefold() != table.name.casefold()
            or value.get("schemaFingerprint") != table.schema_fingerprint
            or value.get("compilerId") != compiler_id
            or not value.get("deterministic")
            or not value.get("noopParity")
            or not value.get("mutationParity")
        ):
            return None
        # resourceMd5 identifies the baseline content used to create the proof,
        # not the cFSD layout that the encoder targets. A merged or previously
        # modified client legitimately has a different content digest. Build
        # discovery independently requires the profiled logical path, generated
        # loader, and schema fingerprint to match before this proof is applied.
        return value
    except (OSError, ValueError, TypeError):
        return None


def save_compiler_proof(profile: BuildProfile, table_name: str, proof: dict) -> Path:
    table = profile.table(table_name)
    path = proof_path(profile, table.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    value = {
        "format": "elysian-fsd-compiler-proof",
        "version": 1,
        "build": profile.build,
        "table": table.name,
        "schemaFingerprint": table.schema_fingerprint,
        "resourceMd5": table.resource_md5,
        **proof,
    }
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", "utf-8")
    os.replace(temporary, path)
    return path


def apply_compiler_proof(profile: BuildProfile, table_name: str, compiler_id: str) -> bool:
    proof = load_compiler_proof(profile, table_name, compiler_id)
    if not proof:
        return False
    table = profile.table(table_name)
    table.verification_state = VerificationState.MUTATION_VERIFIED
    table.diagnostic = f"Verified encoder: {compiler_id}"
    return True
