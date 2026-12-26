"""Isolated producer-to-reader tests; no world advancement or framework activation."""
import importlib
import json
import sys
import tempfile
import types
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = "awareness_publisher_fixture"
package = types.ModuleType(PACKAGE)
package.__path__ = [str(ROOT / "src/aurora_orchestrator")]
sys.modules[PACKAGE] = package
reader = importlib.import_module(PACKAGE + ".operational_awareness")
publisher = importlib.import_module(PACKAGE + ".operational_awareness_publishers")
NOW = datetime(2026, 12, 26, 21, 0, tzinfo=timezone.utc)
OLD = NOW - timedelta(hours=2)


def stamp(layer, channel, scope, observed=NOW, sequence=1):
    """Source-owned fixture stamp; revision is illustrative only."""
    return publisher.SourceStamp(layer, channel, scope, "a" * 40, sequence, observed)


def snapshot(observed=NOW):
    """Shape from build_sensor_snapshot; deliberately includes extra fields."""
    return {"source": "persisted_run_ledger", "run_id": "run-1",
            "physical_hardware_feed": False, "live_within_simulation": True,
            "reading": {"sensor_id": "internal.l1_runtime", "layer": "L1",
                        "timestamp": observed.isoformat(), "provider_bound": True,
                        "values": {"tick": 2.0, "station_cycle_minute": 12.0,
                                   "event_count": 3.0, "queued_communication_count": 1.0,
                                   "delivered_communication_count": 4.0, "crew_biometrics": 900},
                        "reported_metrics": ["tick", "station_cycle_minute", "event_count",
                                             "queued_communication_count", "delivered_communication_count",
                                             "crew_biometrics"], "defaulted_metrics": []}}


def registered(run_id="a", timestamp=OLD, sha="b" * 64):
    """Accepted, noncanonical Canon Operations run read-model row."""
    return {"kind": "run", "layer": "L2", "status": "ACCEPTED", "timestamp": timestamp.isoformat(),
            "source": {"path": f"runs/{run_id}/receipt.json", "sha256": sha}}


class PublisherTests(unittest.TestCase):
    """Exercise exact intake and producer in a temporary bound directory."""

    def setUp(self):
        """Bind only the selected fixture sources."""
        self.tmp = tempfile.TemporaryDirectory()
        self.directory = Path(self.tmp.name)
        self.bindings = {"L1.station_runtime": "run-1", "L2.observatory_registry": "registry-1",
                         "L3.axiomera": "ethics-scope", "L3.caelion": "anchor-scope",
                         "L3.velatrix": "exchange-scope"}
        (self.directory / "bindings.json").write_text(json.dumps(self.bindings))

    def tearDown(self):
        """Remove temporary fixture files, not runtime assets."""
        self.tmp.cleanup()

    def read(self, layer, channel):
        """Read an exact scoped projection through the existing consumer."""
        return reader.read_operational_awareness(NOW, self.directory)["layers"][layer][channel]

    def publish(self, receipt):
        """Publish only into the temporary owner-controlled directory."""
        return publisher.publish(self.directory, receipt, now=NOW)

    def test_l1_exact_snapshot_to_intake(self):
        """Current selected ledger counters reach the reader."""
        data = publisher.project_l1_snapshot(stamp("L1", "station_runtime", "run-1"),
                                             snapshot(), "ACTIVE", NOW)
        self.assertEqual(self.publish(data), "published")
        result = self.read("L1", "station_runtime")
        self.assertEqual(result["measurements"]["tick"], 2)
        self.assertEqual(result["coverage"], "reported_complete")
        self.assertNotIn("crew_biometrics", result["measurements"])

    def test_l1_missing_metric_not_defaulted(self):
        """Unavailable or default-filled telemetry is not an invented zero."""
        s = snapshot()
        s["reading"]["defaulted_metrics"] = ["event_count"]
        data = publisher.project_l1_snapshot(stamp("L1", "station_runtime", "run-1"),
                                             s, "PAUSED", NOW)
        self.assertEqual(data["coverage"], "partial")
        self.assertNotIn("event_count", data["measurements"])
        self.assertEqual(data["lifecycle"], "paused")

    def test_l1_historical_timestamp_remains_stale(self):
        """A published historical snapshot does not become current."""
        data = publisher.project_l1_snapshot(stamp("L1", "station_runtime", "run-1", OLD),
                                             snapshot(OLD), "PAUSED", NOW)
        self.publish(data)
        self.assertEqual(self.read("L1", "station_runtime")["freshness"], "stale")
        with self.assertRaises(ValueError):
            publisher.project_l1_snapshot(stamp("L1", "station_runtime", "run-1"),
                                          snapshot(OLD), "PAUSED", NOW)

    def test_l1_wrong_run_and_unbound_provider(self):
        """Do not substitute an unrelated run or unbound sensor."""
        with self.assertRaises(ValueError):
            publisher.project_l1_snapshot(stamp("L1", "station_runtime", "another"),
                                          snapshot(), "ACTIVE", NOW)
        data = snapshot()
        data["reading"]["provider_bound"] = False
        r = publisher.project_l1_snapshot(stamp("L1", "station_runtime", "run-1"),
                                          data, "ACTIVE", NOW)
        self.assertEqual(r["measurements"], {})
        self.assertEqual(r["lifecycle"], "unavailable")

    def test_l2_archived_registration_not_live_heartbeat(self):
        """Accepted completions remain historical partial evidence."""
        data = publisher.project_l2_registrations(stamp("L2", "observatory_registry", "registry-1"),
            {"synthetic": False, "records": [registered(), registered(), registered("b")]}, NOW)
        self.publish(data)
        result = self.read("L2", "observatory_registry")
        self.assertEqual(result["freshness"], "stale")
        self.assertEqual(result["measurements"], {"completed_instances": 2})
        self.assertEqual(result["coverage"], "partial")
        self.assertNotIn("active_instances", result["measurements"])

    def test_l2_synthetic_and_conflicting_replays(self):
        """Synthetic fixtures and conflicting receipts do not become observations."""
        s = stamp("L2", "observatory_registry", "registry-1")
        result = publisher.project_l2_registrations(s, {"synthetic": True,
                                                        "records": [registered()]}, NOW)
        self.assertEqual(result["measurements"], {})
        with self.assertRaises(ValueError):
            publisher.project_l2_registrations(s, {"synthetic": False,
                "records": [registered(), registered(sha="c" * 64)]}, NOW)

    def test_axiomera_and_caelion_partial(self):
        """Cumulative real-summary fields do not establish scoped clearance."""
        a = publisher.project_axiomera(stamp("L3", "axiomera", "ethics-scope"),
            {"entity_id": "Axiomera (FWK_002)",
             "ethics_status": {"evaluations_performed": 7, "operations_blocked": 1}}, NOW, lifecycle="active")
        c = publisher.project_caelion(stamp("L3", "caelion", "anchor-scope"),
            {"entity_id": "Caelion (FWK_001)",
             "anchor_status": {"validations_performed": 9, "continuity_breaks": 2}}, NOW, lifecycle="idle")
        self.publish(a)
        self.publish(c)
        awareness = reader.read_operational_awareness(NOW, self.directory)
        checks = reader.attention_checks(awareness)
        self.assertIs(checks["L3.operational_axiomera_findings"], True)
        self.assertIsNone(checks["L3.operational_caelion_findings"])
        self.assertNotIn("invalid_anchors", c["measurements"])
        for name in ("sentari", "glyphon", "harmion"):
            self.assertEqual(awareness["layers"]["L3"][name]["binding_status"], "unbound")
            self.assertIsNone(checks[f"L3.operational_{name}_findings"])

    def test_velatrix_scoped_audit_and_historical_age(self):
        """Only actual exchange evaluation rows count, with original record time."""
        st = stamp("L3", "velatrix", "exchange-scope")
        rows = [{"audit_id": 1, "kind": "evaluation", "outcome": "refused",
                 "body": {"codes": ["XCH-E302"]}, "recorded_at": OLD.isoformat()},
                {"audit_id": 2, "kind": "response", "outcome": "accepted",
                 "body": {}, "recorded_at": NOW.isoformat()}]
        data = publisher.project_velatrix_exchange(st, rows, NOW)
        self.publish(data)
        self.assertEqual(data["measurements"], {"checks": 1, "violations": 1})
        self.assertEqual(self.read("L3", "velatrix")["freshness"], "stale")

    def test_zero_partial_never_clears(self):
        """No unresolved-status field is manufactured by Axiomera's summary."""
        a = publisher.project_axiomera(stamp("L3", "axiomera", "ethics-scope"),
            {"entity_id": "Axiomera", "ethics_status": {"evaluations_performed": 0,
             "operations_blocked": 0}}, NOW, lifecycle="idle")
        self.publish(a)
        self.assertIsNone(reader.attention_checks(
            reader.read_operational_awareness(NOW, self.directory))["L3.operational_axiomera_findings"])

    def test_idempotent_retry_does_not_rejuvenate(self):
        """Stable receipt id excludes publication time; retry leaves bytes unchanged."""
        st = stamp("L1", "station_runtime", "run-1", OLD)
        a = publisher.project_l1_snapshot(st, snapshot(OLD), "PAUSED", OLD)
        self.publish(a)
        before = (self.directory / "L1.station_runtime.json").read_bytes()
        b = publisher.project_l1_snapshot(st, snapshot(OLD), "PAUSED", NOW)
        self.assertEqual(a["receipt_id"], b["receipt_id"])
        self.assertEqual(self.publish(b), "unchanged")
        self.assertEqual(before, (self.directory / "L1.station_runtime.json").read_bytes())

    def test_sequence_and_observed_time_regression_rejected(self):
        """A delayed write cannot replace a newer source observation."""
        st = stamp("L1", "station_runtime", "run-1", NOW, 4)
        self.publish(publisher.project_l1_snapshot(st, snapshot(), "ACTIVE", NOW))
        for sequence in (3, 4, 5):
            older = replace(st, observed_at=OLD, sequence=sequence)
            with self.assertRaises(ValueError):
                self.publish(publisher.project_l1_snapshot(older, snapshot(OLD), "PAUSED", NOW))

    def test_unbound_and_symlink_denied(self):
        """No implicit binding and no overwriting symlink files."""
        s = stamp("L3", "glyphon", "missing")
        with self.assertRaises(ValueError):
            self.publish(publisher.unavailable(s, NOW))
        target = self.directory / "untouched"
        target.write_text("preserve")
        (self.directory / "L1.station_runtime.json").symlink_to(target)
        with self.assertRaises(OSError):
            self.publish(publisher.project_l1_snapshot(stamp("L1", "station_runtime", "run-1"),
                                                      snapshot(), "ACTIVE", NOW))
        self.assertEqual(target.read_text(), "preserve")

    def test_content_digest_and_future_time_rejected(self):
        """Publisher does not accept a changed digest or future publication."""
        st = stamp("L1", "station_runtime", "run-1")
        data = publisher.project_l1_snapshot(st, snapshot(), "ACTIVE", NOW)
        data["measurements"]["tick"] = 99
        with self.assertRaises(ValueError):
            self.publish(data)
        data = publisher.project_l1_snapshot(st, snapshot(), "ACTIVE", NOW + timedelta(seconds=1))
        with self.assertRaises(ValueError):
            self.publish(data)

    def test_wrong_framework_rejected(self):
        """Historical IDs conflict; a supplied name must still match its channel."""
        with self.assertRaises(ValueError):
            publisher.project_axiomera(stamp("L3", "axiomera", "ethics-scope"),
                {"entity_id": "Caelion (FWK_001)"}, NOW, lifecycle="active")

    def test_bound_unavailable_fails_closed(self):
        """Bound missing observation is explicit and not favorable."""
        self.publish(publisher.unavailable(stamp("L3", "axiomera", "ethics-scope"), NOW))
        r = self.read("L3", "axiomera")
        self.assertEqual(r["coverage"], "unmeasured")
        self.assertEqual(r["measurements"], {})
        self.assertEqual(r["lifecycle"], "unavailable")


if __name__ == "__main__":
    unittest.main()
