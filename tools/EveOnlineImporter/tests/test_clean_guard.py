from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("powershell") is None, reason="Windows PowerShell cleaner")
@pytest.mark.parametrize("journal_content", [json.dumps({"state": "active"}), json.dumps({"state": "rollback-failed"}), "broken JSON", "{}"])
def test_shipping_cleaner_preserves_interrupted_transaction_backups(tmp_path, journal_content):
    source = Path(__file__).resolve().parents[2] / "ElysianToolSuite" / "Clean-For-Shipping.ps1"
    tools_root = tmp_path / "tools"
    script = tools_root / "ElysianToolSuite" / source.name
    script.parent.mkdir(parents=True)
    shutil.copy2(source, script)
    journal = tools_root / ".elysian" / "runtime" / "transactions" / "interrupted" / "journal.json"
    journal.parent.mkdir(parents=True)
    journal.write_text(journal_content, "utf-8")
    backup = journal.parent / "0000.backup"
    backup.write_bytes(b"irreplaceable original client bytes")
    result = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Yes"],
                            capture_output=True, text=True, timeout=30,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert result.returncode == 2, result.stdout + result.stderr
    assert "interrupted Elysian operation needs recovery" in result.stdout
    assert journal.read_text("utf-8") == journal_content
    assert backup.read_bytes() == b"irreplaceable original client bytes"
