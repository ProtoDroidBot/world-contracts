from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .native import NativeSofRunner


def verify_installed_native_models(
    repository_root: Path,
    compiled_sof_report: Path,
    output_path: Path,
) -> dict[str, Any]:
    repository_root = Path(repository_root).resolve()
    compiled_report = json.loads(
        Path(compiled_sof_report).read_text("utf-8")
    )
    expected = compiled_report["nativeModelMatrix"]["models"]
    dnas = [str(item["dna"]) for item in expected]
    native_output = Path(output_path).resolve().with_name(
        Path(output_path).stem + "-native-runtime.json"
    )
    native = NativeSofRunner(repository_root).inspect(
        native_output,
        include_names=True,
        build_dnas=dnas,
    )
    actual = native.get("builtModels", [])
    checks: list[dict[str, Any]] = []
    for index, expected_model in enumerate(expected):
        actual_model = actual[index] if index < len(actual) else {}
        expected_type = str(expected_model["blueType"])
        actual_type = str(actual_model.get("blueType") or "")
        checks.append(
            {
                "typeID": int(expected_model["typeID"]),
                "dna": expected_model["dna"],
                "expectedBlueType": expected_type,
                "actualBlueType": actual_type,
                "boundingSphereRadius": actual_model.get(
                    "boundingSphereRadius"
                ),
                "passed": (
                    actual_model.get("dna") == expected_model["dna"]
                    and actual_type == expected_type
                    and float(
                        actual_model.get("boundingSphereRadius", 0)
                        or 0
                    )
                    > 0
                ),
            }
        )
    report = {
        "format": "elysian-serenity-installed-native-model-matrix",
        "version": 1,
        "targetBuild": int(compiled_report["targetBuild"]),
        "modelCount": len(checks),
        "shipModelCount": sum(
            check["actualBlueType"] == "trinity.EveShip2"
            for check in checks
        ),
        "stationWreckModelCount": sum(
            check["actualBlueType"] == "trinity.EveStation2"
            for check in checks
        ),
        "checks": checks,
        "nativeRuntimeOutput": str(native_output),
    }
    report["passed"] = bool(
        len(actual) == len(expected)
        and all(check["passed"] for check in checks)
    )
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        "utf-8",
    )
    return report
