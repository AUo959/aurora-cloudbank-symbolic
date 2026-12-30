"""Regression checks for scripts previously skipped by CodeQL."""

import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def test_reported_scripts_compile():
    for name in ("aurora_review.py", "final_gumas_enhancement_report.py", "nexus_phase3_init.py"):
        path = SCRIPTS / name
        compile(path.read_text(encoding="utf-8"), str(path), "exec")


def test_invalid_officer_input_is_not_echoed():
    sentinel = "NOT_A_VALID_OFFICER_SENTINEL"
    cmd = [sys.executable, str(SCRIPTS / "aurora_review.py"), "--officers", sentinel]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=10)
    assert result.returncode == 1
    assert "Invalid officer codes" in result.stderr
    assert "Valid codes:" in result.stdout
    assert sentinel not in result.stdout + result.stderr
    
