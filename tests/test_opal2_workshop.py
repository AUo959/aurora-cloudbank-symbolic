"""Tests for the OPAL2 workshop, artifact registry and queue-backed workers (#1304, Phase 4)."""

import json
import time
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from modules.opal2.artifact_registry import ArtifactRegistry, DirectoryStorage, RegistryError
from modules.opal2.tool_isolation import isolation_support
from modules.opal2.tool_package import verify_opaltool_package
from modules.opal2.tool_trust import PackageSigner, TrustStore, key_id_for, public_key_text
from modules.opal2.worker_queue import WorkerQueue, work_once
from modules.opal2.workshop import (
    WorkshopError,
    build,
    check_built_package,
    check_source,
    load_tool,
    main,
    publish,
    run_package,
)

NEEDS_ISOLATION = pytest.mark.skipif(not isolation_support()[0], reason=isolation_support()[1])
PUBLISHER = "acme.tools"


def _store(key, revoked=False):
    key_id = key_id_for(key.public_key())
    revocations = [
        {
            "key_id": key_id,
            "publisher_id": PUBLISHER,
            "revoked_at": "2026-12-24T00:00:00Z",
            "reason": "test",
            "recorded_by": "test",
        }
    ]
    return TrustStore.from_mapping(
        {
            "trust_store_version": 1,
            "publishers": {PUBLISHER: {"keys": {key_id: public_key_text(key.public_key())}}},
            "revocations": revocations if revoked else [],
        }
    )


def _scaffolded(tmp_path):
    source = tmp_path / "echo"
    assert main(["scaffold", "acme.text.echo", "Acme Echo", str(source)]) == 0
    return source


def _allowed(path):
    """An activation decision stand-in for registry unit tests (the real gates are tested elsewhere)."""
    digest = verify_opaltool_package(path).archive_sha256
    trust = SimpleNamespace(archive_sha256=digest, publisher_id=PUBLISHER, key_id="k")
    return SimpleNamespace(allowed=True, trust=trust, to_dict=lambda: {"allowed": True, "gates": {}})


@pytest.mark.unit
@pytest.mark.opal2
def test_scaffold_build_and_source_test_work_without_isolation(tmp_path, capsys):
    """An author can scaffold, check in process and build a signed package from the CLI."""
    source = _scaffolded(tmp_path)
    assert check_source(source)["passed"]
    key_file = tmp_path / "key.pem"
    key_file.write_bytes(Ed25519PrivateKey.generate().private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    capsys.readouterr()
    package = tmp_path / "echo.opaltool"
    args = ["build", str(source), str(package), "--key", str(key_file), "--publisher", PUBLISHER]
    assert main(args) == 0
    built = json.loads(capsys.readouterr().out)
    assert built["entrypoint"] == "modules.opal2.tools.acme_text_echo:AcmeTextEchoTool"
    assert verify_opaltool_package(package).package_manifest["publisher"]["publisher_id"] == PUBLISHER
    assert main(["build", str(source), str(tmp_path / "x.opaltool"), "--key", str(key_file)]) == 1


@pytest.mark.unit
@pytest.mark.opal2
def test_load_tool_refuses_ambiguous_or_shadowing_sources(tmp_path):
    """A source directory needs exactly one module, one tool class and a name no built-in uses."""
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(WorkshopError):
        load_tool(empty)
    shadow = tmp_path / "shadow"
    shadow.mkdir()
    (shadow / "regex_workshop.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(WorkshopError, match="built-in"):
        load_tool(shadow)
    none = tmp_path / "none"
    none.mkdir()
    (none / "plain.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(WorkshopError, match="exactly one Opal2Tool"):
        load_tool(none)


@pytest.mark.unit
@pytest.mark.opal2
def test_registry_publishes_once_and_checks_digests(tmp_path):
    """Records are immutable per version, refused decisions are not stored and tampered blobs are caught."""
    source = _scaffolded(tmp_path)
    first = tmp_path / "first.opaltool"
    build(source, first)
    registry = ArtifactRegistry(DirectoryStorage(tmp_path / "registry"))
    with pytest.raises(RegistryError) as refused:
        registry.publish(first, SimpleNamespace(allowed=False, trust=None), {})
    assert refused.value.code == "OPR-R001"
    record = registry.publish(first, _allowed(first), {"passed": True})
    assert registry.publish(first, _allowed(first), {"passed": True}) == record
    assert [item.archive_sha256 for item in registry.records()] == [record.archive_sha256]
    fixture = source / "fixtures" / "basic.json"
    fixture.write_text(json.dumps({"input": {"text": "Vega"}, "expected": {"text": "Vega", "length": 4}}))
    second = tmp_path / "second.opaltool"
    build(source, second)
    with pytest.raises(RegistryError) as conflict:
        registry.publish(second, _allowed(second), {"passed": True})
    assert conflict.value.code == "OPR-R002"
    blob = tmp_path / "registry" / "blobs" / "sha256" / f"{record.archive_sha256}.opaltool"
    blob.write_bytes(blob.read_bytes() + b"tampered")
    with pytest.raises(RegistryError) as tampered:
        registry.fetch(record.archive_sha256, tmp_path / "out.opaltool")
    assert tampered.value.code == "OPR-R004"
    with pytest.raises(RegistryError) as unsafe:
        DirectoryStorage(tmp_path / "r2").get("../escape")
    assert unsafe.value.code == "OPR-R005"


@pytest.mark.unit
@pytest.mark.opal2
def test_queue_leases_retries_and_gives_up(tmp_path):
    """An expired lease is claimed again, a lost lease cannot finish, and attempts are bounded."""
    queue = WorkerQueue(tmp_path / "jobs.db", lease_seconds=0.01, max_attempts=2)
    job_id = queue.enqueue("a" * 64, [{"text": "x"}])
    first = queue.claim("w1")
    assert first.job_id == job_id
    time.sleep(0.05)
    second = queue.claim("w2")
    assert second.job_id == job_id and second.attempts == 2
    assert not queue.finish(first, "w1", "succeeded", {})
    time.sleep(0.05)
    calls = []

    def execute(job, registry, trust_store):
        calls.append(job.job_id)
        return "succeeded", {}

    assert work_once(queue, None, None, worker_id="w3", execute=execute) == job_id
    assert calls == []
    status = queue.status(job_id)
    assert status["status"] == "failed" and status["result"]["code"] == "OPQ-Q003"
    assert work_once(queue, None, None, execute=execute) is None


@NEEDS_ISOLATION
@pytest.mark.integration
@pytest.mark.opal2
def test_full_workshop_loop_publishes_and_runs_through_the_queue(tmp_path):
    """Scaffold, build, clean-room test, run, publish, enqueue and work; a revoked key stops new runs."""
    source = _scaffolded(tmp_path)
    key = Ed25519PrivateKey.generate()
    package = tmp_path / "echo.opaltool"
    build(source, package, PackageSigner(PUBLISHER, key))
    assert check_built_package(package)["passed"]
    run = run_package(package, [{"text": "Orion"}])
    assert run["results"][0]["output"] == {"text": "Orion", "length": 5}

    registry = ArtifactRegistry(DirectoryStorage(tmp_path / "registry"))
    unknown = publish(package, registry, _store(Ed25519PrivateKey.generate()))
    assert unknown["published"] is False and registry.records() == []
    published = publish(package, registry, _store(key))
    assert published["published"] is True
    digest = published["record"]["archive_sha256"]

    queue = WorkerQueue(tmp_path / "jobs.db")
    job_id = queue.enqueue(digest, [{"text": "Vega"}])
    assert work_once(queue, registry, _store(key)) == job_id
    done = queue.status(job_id)
    assert done["status"] == "succeeded"
    assert done["result"]["results"][0]["output"] == {"text": "Vega", "length": 4}

    revoked = queue.enqueue(digest, [{"text": "Vega"}])
    work_once(queue, registry, _store(key, revoked=True))
    assert queue.status(revoked)["result"]["code"] == "OPQ-Q002"
    missing = queue.enqueue("b" * 64, [{"text": "Vega"}])
    work_once(queue, registry, _store(key))
    assert queue.status(missing)["result"]["code"] == "OPQ-Q001"
