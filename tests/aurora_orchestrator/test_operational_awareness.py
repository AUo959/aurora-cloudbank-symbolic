"""Observe-only cross-layer receipt tests; no model, run or deployment started."""
import hashlib
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from src.aurora_orchestrator import live_readings, noticing, operational_awareness as oa


NOW = datetime(2026, 12, 26, 10, 30, tzinfo=timezone.utc)


class OperationalAwarenessTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bindings = {
            f"{layer}.{name}": f"scope-{name}"
            for layer, channels in oa.CHANNELS.items()
            for name in channels
        }
        self.write("bindings.json", self.bindings)

    def write(self, name, value):
        (self.root / name).write_text(json.dumps(value), encoding="utf-8")

    def receipt(self, layer, channel, /, age=0, **changes):
        value = {
            "schema": oa.SCHEMA,
            "layer": layer,
            "channel": channel,
            "scope_id": self.bindings[f"{layer}.{channel}"],
            "source_revision": "b" * 40,
            "sequence": 1,
            "observed_at": (NOW - timedelta(seconds=age)).isoformat(),
            "published_at": NOW.isoformat(),
            "lifecycle": "active",
            "coverage": "reported_complete",
            "measurements": {name: 0 for name in oa.CHANNELS[layer][channel]},
        }
        value.update(changes)
        # Independent fixture calculation: do not use the implementation under test.
        core = {key: val for key, val in value.items() if key not in {"receipt_id", "published_at"}}
        value.setdefault("receipt_id", hashlib.sha256(
            json.dumps(core, sort_keys=True, separators=(",", ":")).encode()).hexdigest())
        self.write(f"{layer}.{channel}.json", value)
        return value

    def observations(self):
        return oa.read_operational_awareness(NOW, self.root)

    def test_no_configuration_has_three_planes_and_six_explicit_unbound_frameworks(self):
        with patch.dict(os.environ, {oa.SETTING: ""}):
            reading = oa.read_operational_awareness(NOW)
        self.assertFalse(reading["configured"])
        self.assertEqual(set(reading["layers"]), {"L1", "L2", "L3"})
        self.assertEqual(set(reading["layers"]["L3"]), set(oa.CHANNELS["L3"]))
        self.assertTrue(all(r["binding_status"] == "unbound" for r in reading["layers"]["L3"].values()))
        self.assertTrue(all(v is None for v in oa.attention_checks(reading).values()))

    def test_all_three_planes_publish_independent_receipts_without_side_effects(self):
        for layer, channels in oa.CHANNELS.items():
            for name in channels:
                self.receipt(layer, name)
        original = {p.name: p.read_bytes() for p in self.root.iterdir()}
        reading = self.observations()
        self.assertTrue(all(value is False for value in oa.attention_checks(reading).values()))
        for layer in reading["layers"].values():
            for receipt in layer.values():
                self.assertEqual(receipt["freshness"], "fresh")
                self.assertEqual(receipt["authority"], "source_report_only")
        self.assertEqual(original, {p.name: p.read_bytes() for p in self.root.iterdir()})

    def test_recent_publication_does_not_refresh_old_observation(self):
        self.receipt("L1", "station_runtime", age=121, modeled_tick=14)
        reading = self.observations()
        self.assertEqual(reading["layers"]["L1"]["station_runtime"]["freshness"], "stale")
        self.assertTrue(oa.attention_checks(reading)["L1.operational_station_runtime"])

    def test_fresh_paused_station_does_not_need_advancement(self):
        self.receipt("L1", "station_runtime", lifecycle="paused", modeled_tick=14)
        reading = self.observations()
        self.assertFalse(oa.attention_checks(reading)["L1.operational_station_runtime"])
        self.assertEqual(reading["layers"]["L1"]["station_runtime"]["modeled_tick"], 14)

    def test_l2_registry_heartbeat_independent_of_experiment_lifecycle(self):
        self.receipt("L2", "observatory_registry", lifecycle="idle")
        self.assertFalse(oa.attention_checks(self.observations())["L2.operational_observatory_registry"])

    def test_l3_scope_mismatch_does_not_discard_other_frameworks(self):
        self.receipt("L3", "axiomera", scope_id="other-scope")
        self.receipt("L3", "caelion")
        reading = self.observations()
        self.assertEqual(reading["layers"]["L3"]["axiomera"]["binding_status"], "invalid_receipt")
        self.assertEqual(reading["layers"]["L3"]["caelion"]["freshness"], "fresh")

    def test_rejects_cross_layer_future_unknown_free_text_and_unwarranted_complete(self):
        channel = "axiomera"
        bad = (
            {"layer": "L2"},
            {"observed_at": (NOW + timedelta(seconds=1)).isoformat()},
            {"published_at": (NOW + timedelta(seconds=1)).isoformat()},
            {"source_revision": "unverified"},
            {"instructions": "do something"},
            {"measurements": {"evaluations": 0}},
            {"measurements": {"evaluations": True, "blocked": 0, "unresolved": 0}},
            {"modeled_tick": 1},
        )
        for changes in bad:
            with self.subTest(changes=changes):
                self.receipt("L3", channel, **changes)
                self.assertEqual(self.observations()["layers"]["L3"][channel]["binding_status"], "invalid_receipt")

    def test_missing_invalid_and_unmeasured_are_not_zero_clearance(self):
        self.receipt("L3", "sentari", lifecycle="unavailable", coverage="unmeasured", measurements={})
        reading = self.observations()
        self.assertEqual(reading["layers"]["L3"]["harmion"]["binding_status"], "unavailable")
        checks = oa.attention_checks(reading)
        self.assertTrue(checks["L3.operational_sentari"])
        self.assertIsNone(checks["L3.operational_sentari_findings"])
        self.assertIsNone(checks["L3.operational_harmion_findings"])

    def test_framework_objections_survive_lost_or_partial_reading(self):
        self.receipt("L3", "axiomera", coverage="partial", measurements={"blocked": 1})
        self.assertTrue(oa.attention_checks(self.observations())["L3.operational_axiomera_findings"])
        self.receipt("L3", "axiomera", coverage="partial", measurements={"blocked": 0})
        self.assertIsNone(oa.attention_checks(self.observations())["L3.operational_axiomera_findings"])

    def test_reader_rejects_structurally_valid_changed_source_content(self):
        changed_fields = (
            {"measurements": {name: 2 for name in oa.CHANNELS["L1"]["station_runtime"]}},
            {"source_revision": "d" * 40},
            {"observed_at": (NOW - timedelta(seconds=1)).isoformat()},
            {"sequence": 2},
            {"lifecycle": "paused"},
            {"coverage": "partial"},
            {"modeled_tick": 15},
            {"receipt_id": "f" * 40},
        )
        for change in changed_fields:
            with self.subTest(change=change):
                record = self.receipt("L1", "station_runtime", modeled_tick=14)
                record.update(change)
                self.write("L1.station_runtime.json", record)
                reading = self.observations()["layers"]["L1"]["station_runtime"]
                self.assertEqual(reading["binding_status"], "invalid_receipt")
                self.assertNotIn("measurements", reading)

    def test_publication_time_is_transport_metadata_not_source_freshness(self):
        record = self.receipt("L1", "station_runtime", age=121)
        record["published_at"] = (NOW - timedelta(seconds=1)).isoformat()
        self.write("L1.station_runtime.json", record)
        reading = self.observations()["layers"]["L1"]["station_runtime"]
        self.assertEqual(reading["binding_status"], "receipt_read")
        self.assertEqual(reading["freshness"], "stale")

    def test_changed_l3_receipt_cannot_clear_previous_finding(self):
        record = self.receipt("L3", "axiomera",
                              measurements={"evaluations": 2, "blocked": 1, "unresolved": 0})
        concern = "L3.operational_axiomera_findings"
        context = {"layers": {"L1": {"station": None}, "L2": {"gumas_runs": None},
                              "L3": {"drift": None, "ethics": None}}}
        before = live_readings.find_attention({**context, "operational_awareness": self.observations()})
        self.assertIn(concern, before)
        record["measurements"]["blocked"] = 0
        self.write("L3.axiomera.json", record)
        after = self.observations()
        self.assertIsNone(oa.attention_checks(after)[concern])
        self.assertIn(concern, live_readings.find_attention(
            {**context, "operational_awareness": after}, before))

    def test_invalid_binding_does_not_silently_default_to_unbound(self):
        self.write("bindings.json", {"L3.unknown": "scope"})
        self.assertTrue(all(v["binding_status"] == "invalid_binding"
                            for v in self.observations()["layers"]["L3"].values()))

    def test_oversized_and_symlink_sources_rejected(self):
        file = self.root / "L3.axiomera.json"
        file.write_bytes(b"x" * (oa.MAX_BYTES + 1))
        self.assertEqual(self.observations()["layers"]["L3"]["axiomera"]["binding_status"], "invalid_receipt")
        file.unlink()  # temporary test fixture only
        file.symlink_to(self.root / "bindings.json")
        self.assertEqual(self.observations()["layers"]["L3"]["axiomera"]["binding_status"], "invalid_receipt")

    def test_awareness_entrypoint_and_notice_carry_L3_separately(self):
        self.receipt("L1", "station_runtime")
        self.receipt("L2", "observatory_registry")
        self.receipt("L3", "glyphon", coverage="partial", measurements={"drift_alerts": 2})
        with patch.dict(os.environ, {oa.SETTING: str(self.root)}), \
                patch.object(live_readings, "utc_now", return_value=NOW), \
                patch.object(live_readings, "SOURCES", {
                    "L1": {"station": lambda: None},
                    "L2": {"gumas_runs": lambda: None},
                    "L3": {"drift": lambda: None, "ethics": lambda: None},
                }), patch.object(live_readings, "PLATFORM_SOURCES", {"requests": lambda: None, "memory": lambda: None}), \
                patch.object(live_readings, "read_repositories", return_value=None):
            observed = live_readings.collect_readings()
        concern = "L3.operational_glyphon_findings"
        self.assertIn(concern, live_readings.find_attention(observed))
        self.assertNotIn("L1.operational_station_runtime", live_readings.find_attention(observed))
        self.assertNotIn("L2.operational_observatory_registry", live_readings.find_attention(observed))
        _, detail, _ = noticing.describe(concern, observed)
        self.assertIn("drift_alerts", detail)
        self.assertNotIn("station_runtime", detail)
        self.assertEqual(live_readings.find_attention(
            {**observed, "operational_awareness": {}}, [concern]), [concern])


if __name__ == "__main__":
    unittest.main()
