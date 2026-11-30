"""Malformed values anywhere in a pathway definition (or fixture file) must
raise the domain error, never TypeError/KeyError/etc. Synthetic data only."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from mena_medical.assessment.definition import parse_pathway
from mena_medical.db.connection import MEMORY, open_database
from mena_medical.db.fixtures import load_synthetic_fixtures
from mena_medical.db.migrations import migrate
from mena_medical.errors import FixtureError, PathwayDefinitionError
from tests.helpers import FIXTURES, load_json, plant_definition, robot_definition

JUNK = ([], {}, None, 1.5, ["q_power"], {"id": "q_power"}, True, 7, "")


def positions(obj, path=()):
    if path:
        yield path
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from positions(v, path + (k,))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from positions(v, path + (i,))


def replaced(obj, path, value):
    out = copy.deepcopy(obj)
    target = out
    for p in path[:-1]:
        target = target[p]
    target[path[-1]] = copy.deepcopy(value)
    return out


class ParserFuzzTests(unittest.TestCase):
    def assert_only_domain_errors(self, definition):
        try:
            parse_pathway(definition)
        except PathwayDefinitionError:
            pass  # expected for nearly every mutation
        # any other exception type propagates and fails the test

    def test_unhashable_ids_named_explicitly(self):
        base = robot_definition()
        for value in ([], {}, None, ["q_power"], {"id": "x"}):
            for path in (("start",), ("transitions", 0, "from"), ("transitions", 0, "to"),
                         ("escalations", 0, "target"), ("escalations", 0, "id"), ("nodes", 0, "id"),
                         ("transitions", 0, "when", "question"), ("nodes", 0, "options", 0, "value"),
                         ("escalations", 0, "when", "value"), ("transitions", 4, "when", "values", 0),
                         ("pathway_id",), ("version",), ("content_class",), ("escalations", 0, "on_unknown"),
                         ("transitions", 0, "when", "op")):
                with self.assertRaises(PathwayDefinitionError, msg=f"{path}={value!r}"):
                    parse_pathway(replaced(base, path, value))

    def test_every_position_every_junk_value(self):
        count = 0
        for base in (robot_definition(), plant_definition()):
            for path in list(positions(base)):
                for junk in JUNK:
                    count += 1
                    with self.subTest(path=path, junk=junk):
                        self.assert_only_domain_errors(replaced(base, path, junk))
        self.assertGreater(count, 2000)

    def test_junk_keys_and_containers(self):
        base = robot_definition()
        for mutate in (lambda d: d["nodes"].append([]), lambda d: d["nodes"].append(None),
                       lambda d: d["transitions"].append({"from": [], "to": {}, "priority": [], "when": []}),
                       lambda d: d.__setitem__("nodes", {}), lambda d: d.__setitem__("escalations", None),
                       lambda d: d["nodes"][0].__setitem__("options", [[], {}, None])):
            d = copy.deepcopy(base)
            mutate(d)
            with self.assertRaises(PathwayDefinitionError):
                parse_pathway(d)
        for top in ([], None, "x", 3, [base]):
            with self.assertRaises(PathwayDefinitionError):
                parse_pathway(top)


class FixtureFuzzTests(unittest.TestCase):
    def test_reference_fixture_junk_values_raise_fixture_error(self):
        ref = load_json("synthetic_reference_fixtures.json")
        paths = (FIXTURES / "synthetic_assessment_pathways.json").read_text(encoding="utf-8")
        targets = [("release", "release_id"), ("source", "source_id"), ("categories", 0, "category_id"),
                   ("topics", 0, "category_id"), ("topics", 0, "topic_id"), ("records", 0, "topic_id"),
                   ("records", 0, "record_id"), ("topics", 0, "sort_order"), ("records", 0, "sort_order"),
                   ("topics", 0, "aliases")]
        with tempfile.TemporaryDirectory() as tmp:
            pfile = Path(tmp) / "p.json"
            pfile.write_text(paths, encoding="utf-8")
            for path in targets:
                for junk in ([], {}, None, 1.5, [[]], [None]):
                    if path[-1] == "aliases" and junk == []:
                        continue  # an empty alias list is valid
                    if path[-1] != "aliases" and junk in ([[]], [None]):
                        continue
                    rfile = Path(tmp) / "r.json"
                    rfile.write_text(json.dumps(replaced(ref, path, junk)), encoding="utf-8")
                    conn = open_database(MEMORY)
                    migrate(conn)
                    try:
                        with self.assertRaises((FixtureError, PathwayDefinitionError), msg=f"{path}={junk!r}"):
                            load_synthetic_fixtures(conn, rfile, pfile)
                    finally:
                        conn.close()


if __name__ == "__main__":
    unittest.main()
