"""Validator tests using fictional, nonmedical definitions."""

import unittest

from mena_medical.assessment.definition import ALLOWED_OPERATORS, parse_pathway
from mena_medical.errors import PathwayDefinitionError
from tests.helpers import plant_definition, robot_definition


def minimal():
    return {
        "pathway_id": "synthetic.tiny", "version": "1", "title": "[SYNTHETIC] tiny",
        "content_class": "synthetic", "is_synthetic": True, "start": "q_a",
        "nodes": [
            {"id": "q_a", "type": "question", "prompt": "[SYNTHETIC] pretend?", "answer_type": "boolean"},
            {"id": "t_yes", "type": "terminal", "prompt": "[SYNTHETIC] yes"},
            {"id": "t_no", "type": "terminal", "prompt": "[SYNTHETIC] no"},
        ],
        "transitions": [
            {"from": "q_a", "priority": 1, "when": {"op": "eq", "question": "q_a", "value": True}, "to": "t_yes"},
            {"from": "q_a", "priority": 0, "when": {"op": "always"}, "to": "t_no"},
        ],
        "escalations": [],
    }


class DefinitionValidationTests(unittest.TestCase):
    def assertInvalid(self, d, fragment=None):
        with self.assertRaises(PathwayDefinitionError) as ctx:
            parse_pathway(d)
        if fragment:
            joined = " ".join(ctx.exception.problems) + str(ctx.exception)
            self.assertIn(fragment, joined)

    def test_shipped_definitions_valid(self):
        for d in (robot_definition(), plant_definition(), minimal()):
            p = parse_pathway(d)
            self.assertTrue(p.is_synthetic)

    def test_operator_allowlist_is_closed(self):
        self.assertEqual(ALLOWED_OPERATORS, {"always", "eq", "neq", "in", "gte", "lte", "answered", "unknown",
                                             "all", "any", "not"})
        for op in ("eval", "exec", "python", "sql", "regex", "__import__"):
            d = minimal()
            d["transitions"][0]["when"] = {"op": op, "question": "q_a", "value": True}
            self.assertInvalid(d, "not allowed")

    def test_code_like_strings_are_inert_data(self):
        d = minimal()
        d["nodes"][0]["prompt"] = "__import__('os').system('echo pwned')"
        p = parse_pathway(d)  # prompt is text, never executed
        self.assertIn("__import__", p.nodes["q_a"].prompt)

    def test_not_an_object_and_missing_or_unknown_fields(self):
        self.assertInvalid([], "JSON object")
        d = minimal(); del d["start"]
        self.assertInvalid(d, "missing")
        d = minimal(); d["script"] = "x"
        self.assertInvalid(d, "unknown")
        d = minimal(); d["nodes"][0]["on_enter"] = "x"
        self.assertInvalid(d, "unknown fields")

    def test_class_flag_disagreement(self):
        d = minimal(); d["is_synthetic"] = False
        self.assertInvalid(d, "must agree")

    def test_unknown_references(self):
        d = minimal(); d["start"] = "q_missing"
        self.assertInvalid(d, "start")
        d = minimal(); d["transitions"][0]["to"] = "t_missing"
        self.assertInvalid(d, "unknown node")
        d = minimal(); d["transitions"][0]["when"]["question"] = "q_missing"
        self.assertInvalid(d, "unknown question")

    def test_type_mismatches(self):
        d = minimal(); d["transitions"][0]["when"]["value"] = "true"
        self.assertInvalid(d, "true/false")
        d = minimal(); d["transitions"][0]["when"] = {"op": "gte", "question": "q_a", "value": 1}
        self.assertInvalid(d, "integer")
        d = robot_definition(); d["transitions"][0]["when"]["value"] = "sideways"
        self.assertInvalid(d, "not an option")
        d = robot_definition(); d["escalations"][1]["when"]["value"] = 99
        self.assertInvalid(d, "range")

    def test_default_branch_rules(self):
        d = minimal(); d["transitions"].pop()
        self.assertInvalid(d, "default")
        d = minimal(); d["transitions"][1]["priority"] = 5
        self.assertInvalid(d, "lowest priority")
        d = minimal(); d["transitions"][1]["priority"] = 1
        self.assertInvalid(d, "duplicate priorities")

    def test_cycles_and_reachability(self):
        d = minimal()
        d["nodes"].append({"id": "q_b", "type": "question", "prompt": "[SYNTHETIC] b", "answer_type": "boolean"})
        d["transitions"][1]["to"] = "q_b"
        d["transitions"].append({"from": "q_b", "priority": 0, "when": {"op": "always"}, "to": "q_a"})
        self.assertInvalid(d, "cycle")
        d = minimal()
        d["nodes"].append({"id": "t_orphan", "type": "terminal", "prompt": "[SYNTHETIC] orphan"})
        self.assertInvalid(d, "unreachable")

    def test_terminal_rules(self):
        d = minimal()
        d["transitions"].append({"from": "t_yes", "priority": 0, "when": {"op": "always"}, "to": "t_no"})
        self.assertInvalid(d, "terminal")
        d = minimal(); d["nodes"] = [d["nodes"][0]]; d["transitions"] = []
        self.assertInvalid(d, "no terminal")

    def test_escalation_rules(self):
        d = robot_definition(); d["escalations"][0]["target"] = "t_end"
        self.assertInvalid(d, "critical")
        d = robot_definition(); d["escalations"][0]["when"] = {"op": "always"}
        self.assertInvalid(d, "unconditional")
        d = robot_definition(); d["escalations"][1]["priority"] = d["escalations"][0]["priority"]
        self.assertInvalid(d, "unique integer")
        d = robot_definition(); d["escalations"][0]["reason"] = ""
        self.assertInvalid(d, "reason")

    def test_critical_nodes_cannot_lead_to_ordinary_nodes(self):
        d = robot_definition()
        for t in d["transitions"]:
            if t["from"] == "c_sandbox":
                t["to"] = "t_end"
        self.assertInvalid(d, "critical node may only lead")

    def test_choice_options_rules(self):
        d = robot_definition(); d["nodes"][0]["options"].append({"value": "unknown", "label": "?"})
        self.assertInvalid(d, "reserved")
        d = robot_definition(); d["nodes"][0]["options"] = [{"value": "on", "label": "On"}]
        self.assertInvalid(d, "two options")
        d = robot_definition(); d["nodes"][1]["min"] = 30
        self.assertInvalid(d, "min <= max")

    def test_unknown_predicate_requires_allow_unknown(self):
        d = minimal(); d["transitions"][0]["when"] = {"op": "unknown", "question": "q_a"}
        self.assertInvalid(d, "does not allow unknown")

    def test_nested_predicates_and_depth_limit(self):
        d = minimal()
        d["transitions"][0]["when"] = {"op": "all", "of": [{"op": "answered", "question": "q_a"},
                                                           {"op": "not", "of": [{"op": "eq", "question": "q_a",
                                                                                 "value": False}]}]}
        parse_pathway(d)
        deep = {"op": "eq", "question": "q_a", "value": True}
        for _ in range(12):
            deep = {"op": "not", "of": [deep]}
        d["transitions"][0]["when"] = deep
        self.assertInvalid(d, "too deep")
        d = minimal(); d["transitions"][0]["when"] = {"op": "any", "of": []}
        self.assertInvalid(d)
