import json
import unittest

from mena_medical import CLINICAL_CONTENT_SUPPORTED
from mena_medical.config import ContentGate, Settings, load_settings, parse_settings
from tests.helpers import TempAppRoot


def clinical_settings(**overrides):
    base = {"content_channel": "clinical", "clinical_release_id": "test-release-1",
            "clinical_content_acknowledged": True}
    base.update(overrides)
    return parse_settings({k: v for k, v in base.items() if v is not None})


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TempAppRoot(copy_config=False)
        (self.tmp.root / "config").mkdir()
        self.settings_file = self.tmp.root / "config" / "settings.json"
        self.local_file = self.tmp.root / "config" / "settings.local.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_files_give_synthetic_defaults(self):
        s = load_settings(self.settings_file, self.local_file)
        self.assertEqual(s.content_channel, "synthetic")
        self.assertFalse(s.clinical_content_acknowledged)
        self.assertTrue(ContentGate.from_settings(s).is_synthetic)

    def test_malformed_json_fails_closed(self):
        self.settings_file.write_text("{ not json", encoding="utf-8")
        s = load_settings(self.settings_file, self.local_file)
        self.assertEqual(s.content_channel, "synthetic")
        self.assertTrue(any("could not be read" in w for w in s.warnings))

    def test_non_object_json_fails_closed(self):
        self.settings_file.write_text(json.dumps(["clinical"]), encoding="utf-8")
        self.assertEqual(load_settings(self.settings_file).content_channel, "synthetic")

    def test_unknown_keys_and_wrong_types_ignored(self):
        s = parse_settings({"content_channel": 7, "surprise": 1, "clinical_content_acknowledged": "true",
                            "font_scale": True})
        self.assertEqual(s.content_channel, "synthetic")
        self.assertFalse(s.clinical_content_acknowledged)
        self.assertEqual(s.font_scale, 1.0)
        self.assertGreaterEqual(len(s.warnings), 3)

    def test_unrecognised_channel_fails_closed(self):
        self.assertEqual(parse_settings({"content_channel": "Clinical"}).content_channel, "synthetic")
        self.assertEqual(parse_settings({"content_channel": ""}).content_channel, "synthetic")

    def test_local_overrides_cannot_crash_loading(self):
        self.settings_file.write_text(json.dumps({"content_channel": "synthetic"}), encoding="utf-8")
        self.local_file.write_bytes(b"\xff\xfe\x00garbage")
        s = load_settings(self.settings_file, self.local_file)
        self.assertEqual(s.content_channel, "synthetic")


class ContentGateTests(unittest.TestCase):
    def test_build_does_not_support_clinical_content(self):
        self.assertFalse(CLINICAL_CONTENT_SUPPORTED)

    def test_none_and_default_settings_are_synthetic(self):
        for s in (None, Settings(), parse_settings({})):
            gate = ContentGate.from_settings(s)
            self.assertEqual(gate.content_class, "synthetic")
            self.assertTrue(gate.development_labeling_required)
            self.assertIsNone(gate.clinical_release_id)

    def test_fully_specified_clinical_request_is_refused_by_this_build(self):
        gate = ContentGate.from_settings(clinical_settings())  # uses build default
        self.assertTrue(gate.is_synthetic)
        self.assertIn("does not support", gate.reason)

    def test_clinical_requires_every_value_even_when_supported(self):
        self.assertEqual(ContentGate.from_settings(clinical_settings(), clinical_supported=True).content_class,
                         "clinical")
        for missing in ({"clinical_release_id": None}, {"clinical_release_id": "  "},
                        {"clinical_content_acknowledged": None}, {"clinical_content_acknowledged": False},
                        {"content_channel": None}):
            gate = ContentGate.from_settings(clinical_settings(**missing), clinical_supported=True)
            self.assertTrue(gate.is_synthetic, missing)

    def test_truthy_non_bool_support_flag_is_not_enough(self):
        gate = ContentGate.from_settings(clinical_settings(), clinical_supported=1)
        self.assertTrue(gate.is_synthetic)

    def test_string_acknowledgement_rejected(self):
        s = parse_settings({"content_channel": "clinical", "clinical_release_id": "r",
                            "clinical_content_acknowledged": "yes"})
        self.assertTrue(ContentGate.from_settings(s, clinical_supported=True).is_synthetic)

    def test_environment_cannot_change_channel(self):
        import os
        os.environ["MENA_MEDICAL_CONTENT_CHANNEL"] = "clinical"
        try:
            self.assertTrue(ContentGate.from_settings(parse_settings({})).is_synthetic)
        finally:
            del os.environ["MENA_MEDICAL_CONTENT_CHANNEL"]
