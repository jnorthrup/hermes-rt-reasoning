"""Tests for rt_decoder and the plugin hooks/commands. No network. Run: python -m unittest discover -s tests -t ."""

import base64
import bz2
import gzip
import lzma
import os
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import rt_decoder as rt  # noqa: E402

# Truncated sample as seen on screen (the full payload has not been captured yet).
SAMPLE = ("rt1.0.6iavVnYXFu/65VVoo/WGho634tcuHNhK0WqXMfFEXD9QhjsGBwW1DIUbLQ8QLrYk4yckvlEbK8CyczHP8o+LD3/z1ZV82L5xfAdysTCPuPMjtnDz"
          "...URlEMl6kPY1vlrejFdrY3v0pk8Te9fNhTvPR56MNeu9TQaflnS5axC")

TEXT = "The model reasoned about the trikeshed curation pipeline. " * 4


def frame(raw: bytes) -> str:
    return rt.PREFIX + base64.b64encode(raw).decode()


class ChannelTests(unittest.TestCase):
    def test_is_channel(self):
        self.assertTrue(rt.is_channel(SAMPLE))
        self.assertTrue(rt.is_channel("   rt1.0.abcd"))
        self.assertFalse(rt.is_channel("rt2.0.abcd"))
        self.assertFalse(rt.is_channel("see rt1.0.abcd"))
        self.assertFalse(rt.is_channel(None))
        self.assertFalse(rt.is_channel(b"rt1.0.abcd"))

    def test_parse_sample_returns_envelope(self):
        env = rt.parse(SAMPLE)
        self.assertIsNotNone(env)
        self.assertEqual(env.version, "1.0")
        self.assertTrue(env.payload_b64.startswith("6iavVnYXFu"))
        self.assertIsInstance(env.raw_bytes, bytes)

    def test_parse_non_frame_is_none_not_raise(self):
        self.assertIsNone(rt.parse("hello"))
        self.assertIsNone(rt.parse("rt1.0."))
        self.assertIsNone(rt.parse(None))
        self.assertIsNone(rt.parse("rt1.0.!!!!"))

    def test_parse_handles_both_alphabets_and_padding(self):
        std = rt.parse(rt.PREFIX + base64.b64encode(b"\xfb\xff\xfe\x01").decode())
        self.assertEqual(std.raw_bytes, b"\xfb\xff\xfe\x01")
        url = rt.parse(rt.PREFIX + base64.urlsafe_b64encode(b"\xfb\xff\xfe\x01").decode().rstrip("="))
        self.assertEqual(url.raw_bytes, b"\xfb\xff\xfe\x01")

    def test_truncated_length_mod4_one_is_trimmed_with_note(self):
        env = rt.parse(rt.PREFIX + "QUJDR" )  # len 5 -> len % 4 == 1
        self.assertIsNotNone(env)
        result = rt.decode(rt.PREFIX + "QUJDR")
        self.assertTrue(any("length % 4" in n for n in result.notes))


class DecodePayloadTests(unittest.TestCase):
    def test_gzip_text(self):
        r = rt.decode(frame(gzip.compress(TEXT.encode())))
        self.assertEqual(r.kind, "text")
        self.assertEqual(r.text, TEXT)
        self.assertTrue(any("peeled gzip" in n for n in r.notes))

    def test_zlib_text(self):
        r = rt.decode(frame(zlib.compress(TEXT.encode())))
        self.assertEqual(r.kind, "text")
        self.assertTrue(any("peeled zlib" in n for n in r.notes))

    def test_raw_deflate_text(self):
        c = zlib.compressobj(9, zlib.DEFLATED, -15)
        raw = c.compress(TEXT.encode()) + c.flush()
        r = rt.decode(frame(raw))
        self.assertEqual(r.kind, "text")
        self.assertTrue(any("peeled deflate" in n for n in r.notes))

    def test_bz2_text(self):
        r = rt.decode(frame(bz2.compress(TEXT.encode())))
        self.assertEqual(r.kind, "text")
        self.assertTrue(any("peeled bz2" in n for n in r.notes))

    def test_lzma_text(self):
        r = rt.decode(frame(lzma.compress(TEXT.encode())))
        self.assertEqual(r.kind, "text")
        self.assertTrue(any("peeled lzma/xz" in n for n in r.notes))

    def test_nested_layers(self):
        r = rt.decode(frame(gzip.compress(zlib.compress(TEXT.encode()))))
        self.assertEqual(r.kind, "text")
        self.assertEqual(r.text, TEXT)

    def test_plain_utf8_text_without_container(self):
        r = rt.decode(frame(TEXT.encode()))
        self.assertEqual(r.kind, "text")

    def test_binary_falls_back_to_hex_with_entropy(self):
        data = bytes(range(256)) * 4
        r = rt.decode(frame(data))
        self.assertEqual(r.kind, "hex")
        self.assertIn("00000000  00 01 02", r.hex)
        self.assertTrue(any("entropy" in n for n in r.notes))
        self.assertTrue(any(f"{len(data)} bytes" in n for n in r.notes))
        self.assertEqual(r.payload_b64, base64.b64encode(data).decode())

    def test_sample_is_not_claimed_decoded(self):
        r = rt.decode(SAMPLE)
        self.assertEqual(r.kind, "hex")
        self.assertIsNotNone(r.payload_b64)
        self.assertIn("entropy", " ".join(r.notes))

    def test_render_keeps_raw_blob(self):
        r = rt.decode(SAMPLE)
        out = rt.render(r)
        self.assertIn("raw payload (base64, copyable):", out)
        self.assertIn(r.payload_b64, out)

    def test_bare_base64_accepted(self):
        r = rt.decode(base64.b64encode(gzip.compress(TEXT.encode())).decode())
        self.assertEqual(r.kind, "text")
        self.assertTrue(any("bare base64" in n for n in r.notes))

    def test_empty_and_garbage_never_raise(self):
        self.assertEqual(rt.decode("").kind, "error")
        self.assertEqual(rt.decode("   ").kind, "error")
        self.assertEqual(rt.decode("!!!").kind, "error")
        self.assertEqual(rt.decode(None).kind, "error")

    def test_zstd_magic_without_module_is_noted(self):
        r = rt.decode_payload(b"\x28\xb5\x2f\xfd" + b"\x00" * 20)
        self.assertEqual(r.kind, "hex")


class PluginTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["HERMES_HOME"] = self.tmp.name
        # __init__.py uses a relative import, so load the repo as a package named rt_reasoning_pkg.
        self.plugin = self._load("rt_reasoning_pkg")

    def tearDown(self):
        os.environ.pop("HERMES_HOME", None)
        self.tmp.cleanup()

    def _load(self, name):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            name, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod

    def test_register_wires_command_and_hook(self):
        calls = {}

        class Ctx:
            def register_command(self, name, handler, **kw):
                calls["command"] = (name, handler, kw)

            def register_hook(self, name, cb):
                calls["hook"] = (name, cb)

        self.plugin.register(Ctx())
        self.assertEqual(calls["command"][0], "rt")
        self.assertIn("args_hint", calls["command"][2])
        self.assertEqual(calls["hook"][0], "post_api_request")

    def test_slash_handler_renders_sample(self):
        out = self.plugin.handle_slash(SAMPLE)
        self.assertIn("raw payload (base64, copyable):", out)
        self.assertIn(SAMPLE.split(".", 2)[2].split("...")[0], out)

    def test_slash_usage_on_empty(self):
        self.assertIn("usage:", self.plugin.handle_slash(""))

    def test_hook_appends_log_for_response_dict(self):
        kwargs = {
            "session_id": "s1", "model": "m1",
            "response": {"assistant_message": {"role": "assistant",
                                               "content": frame(gzip.compress(TEXT.encode()))}},
        }
        self.plugin.on_post_api_request(**kwargs)
        log = Path(self.tmp.name) / "rt-reasoning" / "decode.log"
        self.assertTrue(log.exists())
        body = log.read_text(encoding="utf-8")
        self.assertIn("session=s1", body)
        self.assertIn(TEXT.strip()[:40], body)

    def test_hook_ignores_non_channel_and_never_raises(self):
        self.plugin.on_post_api_request(response={"assistant_message": {"content": "plain"}})
        self.plugin.on_post_api_request(response=object(), assistant_message=SimpleNamespace(content=None))
        self.plugin.on_post_api_request()
        self.assertFalse((Path(self.tmp.name) / "rt-reasoning" / "decode.log").exists())

    def test_hook_reads_raw_assistant_message_object(self):
        msg = SimpleNamespace(content=SAMPLE)
        self.plugin.on_post_api_request(assistant_message=msg, response=None)
        self.assertTrue((Path(self.tmp.name) / "rt-reasoning" / "decode.log").exists())


if __name__ == "__main__":
    unittest.main()
