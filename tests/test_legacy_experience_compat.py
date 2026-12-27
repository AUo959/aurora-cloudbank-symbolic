"""Tests for the #1531 legacy GameMode, EduSim and MLTM compatibility report."""

import json

import pytest

from tools.salvage import legacy_experience_compat as compat


@pytest.fixture(scope="module")
def report():
    return compat.build_report()


def test_every_declared_feature_is_classified_on_purpose(report):
    for config in report["configs"]:
        for row in config["features"]:
            assert row["feature"] in compat.CAPABILITY_MAP, row["feature"]
            assert row["classification"] in compat.CLASSES


def test_configs_are_lineage_inputs_not_runtime_proof(report):
    assert {c["status"] for c in report["configs"]} == {"lineage_input"}
    assert not any(c["runtime_proof"] for c in report["configs"])
    assert all(c["counts"]["preserved"] == 0 for c in report["configs"])


def test_missing_loaders_are_reported_and_not_recreated(report):
    loaders = {d["file"]: d for c in report["configs"] for d in c["dependencies"]}
    for name in ("aurora_gamemode_loader.py", "aurora_game_engine_loader.py", "aurora_mltm_runtime.py"):
        assert loaders[name]["present"] is False
        assert loaders[name]["classification"] == "orphaned"
        assert not list(compat.REPO_ROOT.rglob(name))


def test_every_named_successor_exists(report):
    for config in report["configs"]:
        for row in config["features"]:
            if row["successor"]:
                assert (compat.REPO_ROOT / row["successor"]).is_file(), row


def test_unknown_feature_and_missing_successor_need_review(tmp_path, monkeypatch):
    legacy = tmp_path / "config" / "examples"
    legacy.mkdir(parents=True)
    (legacy / "x.json").write_text(json.dumps({
        "module_name": "X", "features": {"new_thing": True, "level_2_simulation": True},
        "entry_point": "x_loader.py", "dependencies": [],
    }), encoding="utf-8")
    result = compat.analyze("config/examples/x.json", root=tmp_path, present=set())
    rows = {r["feature"]: r for r in result["features"]}
    assert rows["new_thing"]["classification"] == "requires_review"
    assert rows["level_2_simulation"]["classification"] == "requires_review"
    assert rows["level_2_simulation"]["successor"] is None
    assert result["dependencies"][0]["classification"] == "orphaned"


def test_report_is_deterministic_and_never_overwrites(report, tmp_path):
    assert compat.build_report() == report
    out = tmp_path / "report.json"
    assert compat.main(["--output", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8")) == report
    with pytest.raises(FileExistsError):
        compat.main(["--output", str(out)])
