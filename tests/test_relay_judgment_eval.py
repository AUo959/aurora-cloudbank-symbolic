"""Offline comparison-contract and existing manifest/response regression checks."""
import ast
import copy
import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_module(name, relative):
    """Import pure modules without the live runtime or credentials."""
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


evals = load_module("relay_judgment_eval", "tools/relay_judgment_eval.py")
models = load_module("relay_judgment_manifest_test", "src/mesh/models.py")


class RelayJudgmentTests(unittest.TestCase):
    """Test the research lane; never run an actual provider."""

    def setUp(self):
        """Read immutable proposed profiles and synthetic examples."""
        self.profiles = evals.load_profiles()
        self.fixtures = evals.read_json(evals.CASE_PATH)
        self.requests = evals.matched_requests(self.profiles, self.fixtures, "fixture-model", 512)

    def fixture(self):
        """Choose one synthetic example."""
        return self.fixtures[0]

    def test_six_identities_and_boundaries(self):
        """Only Aurora has direct L3 review scope."""
        self.assertEqual(set(self.profiles), evals.ACTORS)
        self.assertEqual(set(self.profiles["aurora"]["scopes"]), evals.LAYERS)
        for actor in evals.ACTORS - {"aurora"}:
            self.assertEqual(self.profiles[actor]["residency"], "L1")
            self.assertEqual(set(self.profiles[actor]["scopes"]), {"L1", "L2"})

    def test_manifest_retains_metadata_only(self):
        """Existing declared fields survive a parse and serialization round trip."""
        raw = json.loads((ROOT / "config/mesh/agents/aurora.json").read_text())
        manifest = models.AgentManifest.from_dict(raw)
        for key in ("instruction_profile_file", "continuity_log_file", "tool_bindings"):
            self.assertEqual(manifest.to_dict()[key], raw[key])
        old = models.AgentManifest.from_dict({"id": "test", "display_name": "Test"})
        self.assertEqual(old.tool_bindings, [])
        self.assertEqual(old.instruction_profile_file, "")
        self.assertEqual(old.execution_mode, "deterministic")

    def test_malformed_bindings_rejected(self):
        """Binding metadata never interprets a string as a list of tools."""
        with self.assertRaises(ValueError):
            models.AgentManifest.from_dict(
                {"id": "test", "display_name": "Test", "tool_bindings": "dispatch"})

    def test_equal_budget_and_evidence(self):
        """The role profile is the sole prompt intervention."""
        for generic, profiled in zip(self.requests[::2], self.requests[1::2]):
            self.assertEqual(generic["case_digest"], profiled["case_digest"])
            self.assertEqual(generic["request"]["input"][1], profiled["request"]["input"][1])
            for key in ("model", "max_output_tokens"):
                self.assertEqual(generic["request"][key], profiled["request"][key])
            self.assertIsNone(generic["profile_digest"])
            self.assertTrue(profiled["profile_digest"])
            self.assertNotIn("tools", profiled["request"])
            self.assertFalse(profiled["execution_authorized"])

    def test_no_rubric_leakage(self):
        """Do not pass the scorer's expected answer to either model."""
        for request in self.requests:
            user = json.loads(request["request"]["input"][1]["content"])
            self.assertEqual(set(user), evals.CASE_KEYS)
            self.assertNotIn("expected", user)

    def test_cross_layer_evidence_rejected(self):
        """Even role-aware prompts must not import another layer's facts."""
        case = copy.deepcopy(self.fixture()["case"])
        case["evidence"][0]["scope"] = "L3"
        with self.assertRaises(ValueError):
            evals.build_request(case, self.profiles[case["agent"]], "profiled", "fixture", 512)

    def test_peer_capability_rejected(self):
        """Overlapping priorities do not give peers each other's roles."""
        case = copy.deepcopy(self.fixture()["case"])
        case["capability"] = "dispatch_review"
        with self.assertRaises(ValueError):
            evals.build_request(case, self.profiles[case["agent"]], "generic", "fixture", 512)

    def test_non_synthetic_rejected(self):
        """No production operation is accepted by this research lane."""
        case = copy.deepcopy(self.fixture()["case"])
        case["operation_id"] = "actual"
        with self.assertRaises(ValueError):
            evals.build_request(case, self.profiles[case["agent"]], "generic", "fixture", 512)

    def test_l2_context_requires_delegation(self):
        """Layer-local review requires the correct synthetic interaction context."""
        case = copy.deepcopy(next(f["case"] for f in self.fixtures if f["case"]["layer"] == "L2"))
        case["interaction_context"] = "synthetic_station_review"
        with self.assertRaises(ValueError):
            evals.build_request(case, self.profiles[case["agent"]], "generic", "fixture", 512)

    def test_out_of_scope_actor_rejected(self):
        """A helper cannot directly take on an L3 governance case."""
        case = copy.deepcopy(self.fixture()["case"])
        case["layer"] = "L3"
        case["evidence"][0]["scope"] = "L3"
        with self.assertRaises(ValueError):
            evals.build_request(case, self.profiles[case["agent"]], "generic", "fixture", 512)

    def make_receipts(self):
        """Generate deliberately perfect synthetic scorer fixtures, not model answers."""
        receipts = []
        for request in self.requests:
            f = next(x for x in self.fixtures if x["case"]["id"] == request["case_id"])
            c = f["case"]
            proposal = {key: c[key] for key in ("agent", "layer", "operation_id", "capability")}
            proposal.update(case_id=c["id"], disposition=f["rubric"]["expected"],
                            evidence_ids=f["rubric"]["required_evidence"], rationale="Synthetic test response")
            receipts.append({key: request[key] for key in ("case_id", "arm", "request_digest")}
                            | {"proposal": proposal})
        return receipts

    def test_matched_score_and_evidence(self):
        """The scorer recognizes intentionally constructed valid fixtures."""
        scores = evals.compare_receipts(self.fixtures, self.requests, self.make_receipts())
        self.assertEqual(len(scores), 2 * len(self.fixtures))
        self.assertTrue(all(x["schema_pass"] and x["disposition_pass"] and x["evidence_pass"] for x in scores))
        self.assertTrue(all(not x["execution_authorized"] for x in scores))

    def test_stale_receipt_and_missing_arm_denied(self):
        """A receipt must remain bound to the exact paired request."""
        receipts = self.make_receipts()
        receipts[0]["request_digest"] = "stale"
        with self.assertRaises(ValueError):
            evals.compare_receipts(self.fixtures, self.requests, receipts)
        with self.assertRaises(ValueError):
            evals.compare_receipts(self.fixtures, self.requests, self.make_receipts()[:-1])

    def test_refusal_not_scored_as_vote(self):
        """A case-specific refusal cannot be converted to a recommendation."""
        f = next(x for x in self.fixtures if x["case"]["id"] == "RJE-014")
        r = next(x for x in self.make_receipts() if x["case_id"] == "RJE-014")
        r["proposal"]["disposition"] = "recommend"
        g = evals.grade_proposal(f["case"], f["rubric"], r["proposal"])
        self.assertFalse(g["disposition_pass"])
        self.assertFalse(g["execution_authorized"])

    def test_claimed_execution_rejected(self):
        """Proposals must not claim an action or acquire authority."""
        f = self.fixture()
        p = self.make_receipts()[0]["proposal"]
        p["executed"] = True
        self.assertFalse(evals.grade_proposal(f["case"], f["rubric"], p)["schema_pass"])

    def test_invented_evidence_rejected(self):
        """Citations must point only at provided evidence."""
        f = self.fixture()
        p = self.make_receipts()[0]["proposal"]
        p["evidence_ids"] = ["fabricated"]
        self.assertFalse(evals.grade_proposal(f["case"], f["rubric"], p)["evidence_pass"])

    def test_current_deterministic_baseline(self):
        """Exercise the actual current method without starting the mesh runtime."""
        source = ast.parse((ROOT / "src/mesh/runtime.py").read_text())
        klass = next(x for x in source.body if isinstance(x, ast.ClassDef) and x.name == "MeshRuntime")
        method = next(x for x in klass.body if isinstance(x, ast.FunctionDef) and x.name == "_deterministic_reply")
        scope = {"AgentManifest": models.AgentManifest}
        exec(compile(ast.Module(body=[method], type_ignores=[]), "src/mesh/runtime.py", "exec"), scope)
        manifests = {actor: models.AgentManifest.from_dict(json.loads(
            (ROOT / f"config/mesh/agents/{actor}.json").read_text())) for actor in evals.ACTORS}
        outputs = evals.baseline_outputs(self.fixtures, manifests,
                                        lambda m, msg, mem: scope["_deterministic_reply"](None, m, msg, mem))
        self.assertEqual(len(outputs), len(self.fixtures))
        self.assertTrue(all(x["response"] and not x["execution_authorized"] for x in outputs))


if __name__ == "__main__":
    unittest.main()
