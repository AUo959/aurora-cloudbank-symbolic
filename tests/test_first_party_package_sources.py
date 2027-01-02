"""Keep first-party packages from resolving to unrelated PyPI projects.

``aurora-sdk`` on PyPI belongs to another project, so a version range on that
name makes plain pip install outside code. Dependabot reads the same index.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.unit
@pytest.mark.security
def test_cli_takes_the_sdk_from_this_repository() -> None:
    """Require a direct reference to this repository's SDK."""
    project = tomllib.loads((REPO_ROOT / "cli" / "pyproject.toml").read_text(encoding="utf-8"))
    sdk = [item for item in project["project"]["dependencies"] if item.startswith("aurora-sdk")]
    if sdk != ["aurora-sdk @ git+https://github.com/AUo959/aurora-cloudbank-symbolic@main#subdirectory=sdk/python"]:
        pytest.fail(f"aurora-sdk must come from this repository, not PyPI: {sdk}")


@pytest.mark.unit
@pytest.mark.security
def test_dependabot_ignores_the_sdk_name() -> None:
    """Require Dependabot to skip the PyPI package that shares the name."""
    config = yaml.safe_load((REPO_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    cli = next(entry for entry in config["updates"] if entry["directory"] == "/cli")
    ignored = {rule["dependency-name"] for rule in cli.get("ignore", [])}
    if "aurora-sdk" not in ignored:
        pytest.fail("Dependabot must ignore aurora-sdk in /cli")
