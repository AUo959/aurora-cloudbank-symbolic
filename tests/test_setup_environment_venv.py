"""setup_environment.sh repairs or replaces an unusable .venv instead of failing silently (#465)."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "setup_environment.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash required")


def _run_setup_venv(workdir: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "SKIP_PIP_UPGRADE": "1"}
    return subprocess.run(
        ["bash", "-c", f'source "{SCRIPT}" && setup_venv && echo "VENV=$VENV_DIR"'],
        cwd=workdir,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_corrupt_venv_is_repaired_in_place(tmp_path):
    venv = tmp_path / ".venv"
    (venv / "include").mkdir(parents=True)
    (venv / "junk.txt").write_text("not a venv")
    result = _run_setup_venv(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "VENV=.venv" in result.stdout
    assert (venv / "bin" / "activate").is_file()
    assert not (venv / "junk.txt").exists()


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root ignores directory permissions")
def test_unwritable_venv_falls_back_with_remediation(tmp_path):
    venv = tmp_path / ".venv"
    venv.mkdir()
    venv.chmod(0o555)
    try:
        result = _run_setup_venv(tmp_path)
    finally:
        venv.chmod(0o755)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "VENV=.venv.local" in result.stdout
    assert "chown" in result.stdout
    assert (tmp_path / ".venv.local" / "bin" / "activate").is_file()


def test_functional_venv_is_kept(tmp_path):
    subprocess.run(["python3", "-m", "venv", str(tmp_path / ".venv")], check=True, timeout=120)
    marker = tmp_path / ".venv" / "marker"
    marker.write_text("keep")
    result = _run_setup_venv(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "already exists and is functional" in result.stdout
    assert marker.exists()


@pytest.mark.skipif(shutil.which("make") is None, reason="make required")
@pytest.mark.parametrize(
    "present,expected",
    [([], ".venv"), ([".venv.local"], ".venv.local"), ([".venv", ".venv.local"], ".venv")],
)
def test_make_uses_the_environment_setup_created(tmp_path, present, expected):
    """The Makefile follows setup's fallback, and prefers .venv whenever it is usable."""
    for name in present:
        (tmp_path / name / "bin").mkdir(parents=True)
        (tmp_path / name / "bin" / "activate").touch()
    makefile = SCRIPT.parents[1] / "Makefile"
    command = ["make", "-s", "-f", str(makefile), "--eval", "show-venv: ; @echo $(VENV_DIR)", "show-venv"]
    result = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert result.stdout.strip() == expected, result.stderr
