from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path
from typing import Callable, Iterable

from .compiler import FsdCompiler
from .discovery import discover_build_profile
from .encoder_verification import EncoderVerifier
from .models import BuildProfile, VerificationState


def _verify_one(client_root: str, table_name: str) -> dict:
    profile = discover_build_profile(Path(client_root))
    compiler = FsdCompiler(profile)
    report = EncoderVerifier(profile, compiler).verify(table_name)
    return asdict(report)


def verify_encoder_matrix(
    profile: BuildProfile,
    table_names: Iterable[str] | None = None,
    *,
    max_workers: int = 4,
    include_verified: bool = False,
    on_result: Callable[[dict], None] | None = None,
) -> list[dict]:
    """Run the native rewrite/mutation matrix with isolated loader hosts.

    Compiler proofs are one immutable file per table, so workers never share a
    writable verification document. The caller's profile is refreshed from
    those fingerprint-bound proofs as results arrive.
    """
    compiler = FsdCompiler(profile)
    selected = [
        profile.table(name).name
        for name in (
            table_names
            if table_names is not None
            else sorted(profile.tables)
        )
        if include_verified
        or profile.table(name).verification_state
        != VerificationState.MUTATION_VERIFIED
    ]
    if not selected:
        return []
    results: list[dict] = []
    with ProcessPoolExecutor(max_workers=max(1, min(max_workers, 8))) as pool:
        futures = {
            pool.submit(_verify_one, str(profile.tq_root), name): name
            for name in selected
        }
        for future in as_completed(futures):
            name = futures[future]
            try:
                result = future.result()
            except Exception as exc:
                result = {
                    "table_name": name,
                    "success": False,
                    "errors": [str(exc)],
                }
            results.append(result)
            registered = compiler._encoders.get(name.casefold())
            if result.get("success") and registered:
                from .compiler_proofs import apply_compiler_proof

                apply_compiler_proof(profile, name, registered[0])
            if on_result:
                on_result(result)
    return sorted(results, key=lambda item: item["table_name"].casefold())


def main() -> int:
    import argparse
    import json

    parser = argparse.ArgumentParser(
        description="Verify every registered cFSD encoder through native loaders"
    )
    parser.add_argument("client", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--all", action="store_true", dest="include_verified")
    arguments = parser.parse_args()
    profile = discover_build_profile(arguments.client)

    def emit(result: dict) -> None:
        print(
            json.dumps(
                {
                    "table": result["table_name"],
                    "success": result.get("success", False),
                    "errors": result.get("errors", []),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )

    results = verify_encoder_matrix(
        profile,
        max_workers=arguments.workers,
        include_verified=arguments.include_verified,
        on_result=emit,
    )
    failures = [item for item in results if not item.get("success")]
    compiler = FsdCompiler(profile)
    print(
        json.dumps(
            {
                "verified": sum(
                    table.verification_state
                    == VerificationState.MUTATION_VERIFIED
                    for table in profile.tables.values()
                ),
                "total": len(profile.tables),
                "failures": len(failures),
                "releaseGateIssues": compiler.release_gate_issues(),
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
