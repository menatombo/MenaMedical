import struct
import tempfile
import unittest
from pathlib import Path

from mena_medical.inference.adapter import (STATE_UNAVAILABLE, ExplanationRequest, InferenceAdapter,
                                            UnavailableInferenceAdapter, build_inference_adapter)
from mena_medical.inference.model_files import inspect_model_file

POINTER = (b"version https://git-lfs.github.com/spec/v1\n"
           b"oid sha256:0000000000000000000000000000000000000000000000000000000000000000\nsize 123\n")


def fake_gguf(path: Path, size: int):
    with path.open("wb") as fh:
        fh.write(b"GGUF" + struct.pack("<IQQ", 3, 7, 11))
        fh.truncate(size)


class ModelFileTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="model dir ")
        self.d = Path(self.dir.name)

    def tearDown(self):
        self.dir.cleanup()

    def test_missing(self):
        r = inspect_model_file(self.d / "absent.gguf")
        self.assertFalse(r.exists)
        self.assertFalse(r.looks_usable)

    def test_lfs_pointer(self):
        p = self.d / "pointer.gguf"
        p.write_bytes(POINTER)
        r = inspect_model_file(p)
        self.assertTrue(r.is_lfs_pointer)
        self.assertFalse(r.looks_usable)

    def test_not_gguf_and_truncated(self):
        p = self.d / "junk.gguf"
        p.write_bytes(b"\x00" * 4096)
        self.assertFalse(inspect_model_file(p).is_gguf)
        p.write_bytes(b"GGUF\x03")
        self.assertFalse(inspect_model_file(p).looks_usable)

    def test_small_gguf_header_is_not_usable(self):
        p = self.d / "tiny.gguf"
        fake_gguf(p, 1024)
        r = inspect_model_file(p)
        self.assertTrue(r.is_gguf)
        self.assertEqual((r.gguf_version, r.tensor_count, r.metadata_kv_count), (3, 7, 11))
        self.assertFalse(r.looks_usable)

    def test_sparse_large_gguf_header_is_usable_but_adapter_stays_unavailable(self):
        p = self.d / "fake model.gguf"
        fake_gguf(p, 2 * 1024 * 1024)
        self.assertTrue(inspect_model_file(p).looks_usable)
        adapter = build_inference_adapter(p, ai_requested=True)
        a = adapter.availability()
        self.assertEqual(a.state, STATE_UNAVAILABLE)
        self.assertFalse(a.available)
        self.assertIn("not enabled", a.detail)
        self.assertIn("ignored", a.detail)


class AdapterTests(unittest.TestCase):
    def test_missing_model_gives_unavailable_adapter(self):
        adapter = build_inference_adapter(Path(tempfile.gettempdir()) / "no model here.gguf")
        self.assertIsInstance(adapter, UnavailableInferenceAdapter)
        self.assertIsInstance(adapter, InferenceAdapter)
        self.assertFalse(adapter.availability().available)
        self.assertIn("works without it", adapter.availability().detail)

    def test_explain_returns_error_not_text(self):
        adapter = UnavailableInferenceAdapter("test")
        res = adapter.explain(ExplanationRequest("pretend question", (("synthetic.x", "placeholder"),)))
        self.assertFalse(res.ok)
        self.assertIsNone(res.text)
        self.assertTrue(res.is_model_generated)
        self.assertIn("Reference content remains available", res.error)
        adapter.shutdown()

    def test_adapter_interface_is_abstract(self):
        with self.assertRaises(TypeError):
            InferenceAdapter()

    def test_adapter_has_no_engine_or_store_handles(self):
        adapter = UnavailableInferenceAdapter("test")
        for attr in vars(adapter):
            self.assertNotIn("engine", attr)
            self.assertNotIn("repo", attr)
            self.assertNotIn("conn", attr)
