"""Tests for asl-tts-ng. The ElevenLabs API is always mocked.

Run with:  uv run pytest  (or: python3 -m unittest discover -s tests -v)
"""

from __future__ import annotations

import importlib.util
import io
import json
import logging
import os
import socket
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("ng", ROOT / "asl_tts_ng.py")
ng = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ng)

FAKE_KEY = "sk_test_DO_NOT_LOG_0123456789abcdef"


def tone_ulaw(seconds: float = 0.5, silence: float = 0.0) -> bytes:
    """Silence + a loud square wave + silence, as 8 kHz mu-law."""
    quiet = bytes([0xFF]) * int(8000 * silence)
    loud = bytes(
        ng._ulaw_encode(8000 if (i // 10) % 2 else -8000) for i in range(int(8000 * seconds))
    )
    return quiet + loud + quiet


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def http_error(code: int, detail: dict) -> urllib.error.HTTPError:
    body = io.BytesIO(json.dumps({"detail": detail}).encode())
    return urllib.error.HTTPError("https://api.elevenlabs.io/x", code, "err", {}, body)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.conf = self.dir / "asl-tts-ng.conf"
        self.conf.write_text(
            "[elevenlabs]\n"
            f"api_key = {FAKE_KEY}\n"
            "voice_id = VOICE123\n"
            f"cache_dir = {self.dir / 'cache'}\n"
            "timeout = 2\n"
            "fallback = /usr/bin/asl-tts\n"
        )
        self.env = {ng.CONFIG_ENV: str(self.conf)}
        self.log_stream = io.StringIO()
        ng.log.handlers.clear()
        handler = logging.StreamHandler(self.log_stream)
        ng.log.addHandler(handler)
        ng.log.setLevel(logging.DEBUG)
        ng.log.propagate = False
        self.execv = mock.patch.object(ng.os, "execv").start()
        self.addCleanup(mock.patch.stopall)
        self.addCleanup(self.tmp.cleanup)

    def cfg(self, **env):
        return ng.load_config({**self.env, **env})

    def run_tts(self, argv, cfg=None, urlopen=None):
        cfg = cfg or self.cfg()
        if urlopen is None:
            urlopen = mock.Mock(return_value=FakeResponse(tone_ulaw()))
        with mock.patch.object(ng, "_open_http", urlopen):
            rc = ng.tts_main(argv, cfg)
        return rc, urlopen

    def assert_fell_back(self, argv):
        self.execv.assert_called_once()
        path, args = self.execv.call_args[0]
        self.assertEqual(path, "/usr/bin/asl-tts")
        self.assertEqual(args, ["/usr/bin/asl-tts"] + argv)

    def assert_key_not_logged(self):
        self.assertNotIn(FAKE_KEY, self.log_stream.getvalue())


class ArgParsing(unittest.TestCase):
    def test_skywarnplus_invocation(self):
        o = ng.parse_args(
            [
                "-n",
                "123456",
                "-t",
                "hello  world",
                "-v",
                "en_US-amy-low.onnx",
                "-f",
                "/tmp/x/tts_out",
            ]
        )
        self.assertEqual(
            (o["n"], o["t"], o["v"], o["f"]),
            ("123456", "hello  world", "en_US-amy-low.onnx", "/tmp/x/tts_out"),
        )
        self.assertFalse(o["c"] or o["p"])

    def test_bundled_flags_like_getopts(self):
        o = ng.parse_args(["-cp", "-n123456", "-thi"])
        self.assertTrue(o["c"] and o["p"])
        self.assertEqual((o["n"], o["t"]), ("123456", "hi"))

    def test_bad_option(self):
        with self.assertRaises(ng.UsageError):
            ng.parse_args(["-x"])
        with self.assertRaises(ng.UsageError):
            ng.parse_args(["-n"])

    def test_whitespace_collapses_like_echo(self):
        self.assertEqual(ng.normalize_text("  a\n\tb   c "), "a b c")


class Synthesis(Base):
    def test_writes_ul_and_sends_expected_request(self):
        base = self.dir / "out" / "tts_out"
        rc, urlopen = self.run_tts(
            ["-n", "123456", "-t", "Tornado warning", "-v", "en_US-amy-low.onnx", "-f", str(base)]
        )
        self.assertEqual(rc, 0)
        self.execv.assert_not_called()
        data = (self.dir / "out" / "tts_out.ul").read_bytes()
        self.assertGreater(len(data), 800)
        req = urlopen.call_args[0][0]
        self.assertIn("/v1/text-to-speech/VOICE123", req.full_url)
        self.assertIn("output_format=ulaw_8000", req.full_url)
        self.assertEqual(req.get_header("Xi-api-key"), FAKE_KEY)
        body = json.loads(req.data)
        self.assertEqual(body["text"], "Tornado warning")
        self.assertEqual(body["model_id"], "eleven_flash_v2_5")
        self.assertIn("stability", body["voice_settings"])
        self.assert_key_not_logged()

    def test_piper_voice_names_use_the_configured_elevenlabs_voice(self):
        for voice in ("male", "female", "custom", "en_US-joe-medium", "en_US-amy-low.onnx"):
            with self.subTest(voice=voice):
                _, urlopen = self.run_tts(
                    ["-n", "1", "-t", f"x {voice}", "-v", voice, "-f", str(self.dir / "o")]
                )
                self.assertIn("/v1/text-to-speech/VOICE123", urlopen.call_args[0][0].full_url)

    def test_piper_voice_is_ignored_and_elevenlabs_voice_used(self):
        _, urlopen = self.run_tts(
            ["-n", "1", "-t", "x", "-v", "OTHERVOICE", "-f", str(self.dir / "o")]
        )
        self.assertIn("/v1/text-to-speech/OTHERVOICE", urlopen.call_args[0][0].full_url)

    def test_cache_hit_skips_api(self):
        args = ["-n", "1", "-t", "The all clear", "-f", str(self.dir / "a")]
        self.run_tts(args)
        rc, urlopen = self.run_tts(
            args, urlopen=mock.Mock(side_effect=AssertionError("API called"))
        )
        self.assertEqual(rc, 0)
        self.execv.assert_not_called()
        self.assertTrue((self.dir / "a.ul").exists())
        self.assertIn("cache hit", self.log_stream.getvalue())

    def test_cache_key_changes_with_settings(self):
        c1 = self.cfg()
        c2 = self.cfg(ASL_TTS_NG_STABILITY="0.9")
        c3 = self.cfg(ASL_TTS_NG_MODEL_ID="eleven_multilingual_v2")
        keys = {ng.cache_key(c, "hi", "V", {}) for c in (c1, c2, c3)}
        self.assertEqual(len(keys), 3)
        self.assertNotEqual(ng.cache_key(c1, "hi", "V", {}), ng.cache_key(c1, "hi", "W", {}))

    def test_wav_wrapped_response_is_unwrapped(self):
        raw = tone_ulaw()
        fmt = (
            (7).to_bytes(2, "little")
            + (1).to_bytes(2, "little")
            + (8000).to_bytes(4, "little")
            + (8000).to_bytes(4, "little")
            + (1).to_bytes(2, "little")
            + (8).to_bytes(2, "little")
        )
        wav = (
            b"RIFF"
            + (4 + 8 + len(fmt) + 8 + len(raw)).to_bytes(4, "little")
            + b"WAVE"
            + b"fmt "
            + len(fmt).to_bytes(4, "little")
            + fmt
            + b"data"
            + len(raw).to_bytes(4, "little")
            + raw
        )
        self.assertEqual(ng.strip_wav_header(wav), raw)
        self.assertEqual(ng.strip_wav_header(raw), raw)

    def test_env_overrides_file(self):
        cfg = self.cfg(ELEVENLABS_API_KEY="from-env", ASL_TTS_NG_VOICE_ID="ENVVOICE")
        self.assertEqual(cfg.api_key, "from-env")
        self.assertEqual(cfg["voice_id"], "ENVVOICE")


class Fallback(Base):
    ARGS = [
        "-n",
        "123456",
        "-t",
        "Tornado warning for Example County",
        "-v",
        "en_US-amy-low.onnx",
        "-f",
        "/tmp/x/tts_out",
    ]

    def test_no_key(self):
        self.conf.write_text("[elevenlabs]\nvoice_id = V\n")
        rc, urlopen = self.run_tts(self.ARGS)
        urlopen.assert_not_called()
        self.assert_fell_back(self.ARGS)
        self.assertIn("no ElevenLabs API key", self.log_stream.getvalue())

    def test_missing_config_file(self):
        self.run_tts(self.ARGS, cfg=ng.load_config({ng.CONFIG_ENV: str(self.dir / "nope.conf")}))
        self.assert_fell_back(self.ARGS)

    def test_bad_key_401(self):
        err = http_error(
            401,
            {
                "type": "authentication_error",
                "code": "invalid_api_key",
                "message": "Invalid API key",
            },
        )
        self.run_tts(self.ARGS, urlopen=mock.Mock(side_effect=err))
        self.assert_fell_back(self.ARGS)
        self.assertIn("HTTP 401 invalid_api_key", self.log_stream.getvalue())
        self.assert_key_not_logged()

    def test_key_without_tts_permission(self):
        err = http_error(
            401,
            {
                "status": "missing_permissions",
                "message": "The API key you used is missing the permission text_to_speech to execute this operation.",
            },
        )
        self.run_tts(self.ARGS, urlopen=mock.Mock(side_effect=err))
        self.assert_fell_back(self.ARGS)
        self.assertIn("Text to Speech permission", self.log_stream.getvalue())

    def test_quota_exhausted_402(self):
        err = http_error(
            402,
            {"type": "payment_required", "code": "insufficient_credits", "message": "no credits"},
        )
        self.run_tts(self.ARGS, urlopen=mock.Mock(side_effect=err))
        self.assert_fell_back(self.ARGS)
        self.assertIn("insufficient_credits", self.log_stream.getvalue())

    def test_legacy_quota_exceeded_401(self):
        err = http_error(401, {"status": "quota_exceeded", "message": "quota"})
        self.run_tts(self.ARGS, urlopen=mock.Mock(side_effect=err))
        self.assert_fell_back(self.ARGS)

    def test_rate_limited_429(self):
        self.run_tts(
            self.ARGS,
            urlopen=mock.Mock(side_effect=http_error(429, {"code": "rate_limit_exceeded"})),
        )
        self.assert_fell_back(self.ARGS)

    def test_network_down(self):
        err = urllib.error.URLError(socket.gaierror(-3, "Temporary failure in name resolution"))
        self.run_tts(self.ARGS, urlopen=mock.Mock(side_effect=err))
        self.assert_fell_back(self.ARGS)

    def test_non_http_api_base_is_refused(self):
        secret = self.dir / "secret.txt"
        secret.write_text("not for the network")
        cfg = self.cfg(ASL_TTS_NG_API_BASE=self.dir.as_uri())
        with self.assertRaisesRegex(ng.TTSError, "unknown url type"):
            ng.api_request(cfg, "GET", "/secret.txt")
        args = ["-n", "1", "-t", "hi", "-f", str(self.dir / "out")]
        ng.tts_main(args, cfg)  # the real opener, not a mock
        self.assert_fell_back(args)
        self.assertIn("unknown url type: file", self.log_stream.getvalue())
        self.assert_key_not_logged()

    def test_hang_is_cut_off_by_deadline(self):
        def hang(*_a, **_k):
            time.sleep(10)

        started = time.monotonic()
        self.run_tts(self.ARGS, cfg=self.cfg(ASL_TTS_NG_TIMEOUT="0.3"), urlopen=hang)
        self.assertLess(time.monotonic() - started, 3)
        self.assert_fell_back(self.ARGS)
        self.assertIn("did not answer", self.log_stream.getvalue())

    def test_empty_audio(self):
        self.run_tts(self.ARGS, urlopen=mock.Mock(return_value=FakeResponse(b"")))
        self.assert_fell_back(self.ARGS)

    def test_bad_config_value(self):
        self.run_tts(self.ARGS, cfg=self.cfg(ASL_TTS_NG_STABILITY="high"))
        self.assert_fell_back(self.ARGS)

    def test_unwritable_output(self):
        args = ["-n", "1", "-t", "hi", "-f", "/proc/definitely/not/writable/out"]
        self.run_tts(args)
        self.assert_fell_back(args)

    def test_usage_errors_go_to_asl_tts(self):
        for args in (["-t", "no node"], ["-n", "1"], ["-n", "abc", "-t", "x"], ["-z"]):
            self.execv.reset_mock()
            self.run_tts(args)
            self.assert_fell_back(args)

    def test_elevenlabs_voice_id_is_dropped_for_piper(self):
        args = ["-n", "1", "-t", "hi", "-v", "VOICEABC", "-f", "/tmp/o"]
        self.run_tts(args, urlopen=mock.Mock(side_effect=http_error(500, {})))
        _path, called = self.execv.call_args[0]
        self.assertEqual(called, ["/usr/bin/asl-tts", "-n", "1", "-t", "hi", "-f", "/tmp/o"])


class FallbackPiperNames(Base):
    """The -v names asl-tts 3.0 added."""

    def fall_back(self, voice, installed=()):
        voices = self.dir / "piper-tts"
        voices.mkdir(exist_ok=True)
        for name in installed:
            (voices / name).touch()
        with mock.patch.object(ng, "PIPER_VOICE_DIR", str(voices)):
            self.run_tts(
                ["-n", "1", "-t", "hi", "-v", voice, "-f", "/tmp/o"],
                urlopen=mock.Mock(side_effect=http_error(500, {})),
            )

    def test_installed_voice_is_passed_as_its_file(self):
        for voice, file in (
            ("male", "en_US-john-medium.onnx"),
            ("female", "en_US-kristin-medium.onnx"),
            ("en_US-joe-medium", "en_US-joe-medium.onnx"),
        ):
            with self.subTest(voice=voice):
                self.execv.reset_mock()
                self.fall_back(voice, installed=[file])
                self.assert_fell_back(["-n", "1", "-t", "hi", "-f", "/tmp/o", "-v", file])

    def test_missing_voice_is_dropped_so_the_default_speaks(self):
        for voice in ("male", "female", "custom", "en_US-joe-medium"):
            with self.subTest(voice=voice):
                self.execv.reset_mock()
                self.fall_back(voice)
                self.assert_fell_back(["-n", "1", "-t", "hi", "-f", "/tmp/o"])

    def test_options_only_asl_tts_3_has_go_to_it_unchanged(self):
        for args in (["-n", "1", "-i", "alert.txt"], ["-n", "1", "-t", "hi", "-l", "0.9"]):
            with self.subTest(args=args):
                self.execv.reset_mock()
                self.run_tts(args)
                self.assert_fell_back(args)


class FallbackVoice(Base):
    def test_fallback_voice_replaces_caller_voice(self):
        self.conf.write_text("[x]\nvoice_id = V\n")
        cfg = ng.load_config({**self.env, "ASL_TTS_NG_FALLBACK_VOICE": "en_US-joe-medium.onnx"})
        args = ["-n", "1", "-t", "hi", "-v", "en_US-amy-low.onnx", "-f", "/tmp/o"]
        self.run_tts(args, cfg=cfg)
        _path, called = self.execv.call_args[0]
        self.assertEqual(
            called,
            [
                "/usr/bin/asl-tts",
                "-n",
                "1",
                "-t",
                "hi",
                "-f",
                "/tmp/o",
                "-v",
                "en_US-joe-medium.onnx",
            ],
        )

    def test_fallback_voice_added_when_caller_gave_none(self):
        self.conf.write_text("[x]\nvoice_id = V\n")
        cfg = ng.load_config({**self.env, "ASL_TTS_NG_FALLBACK_VOICE": "en_US-joe-medium.onnx"})
        self.run_tts(["-n", "1", "-t", "hi"], cfg=cfg)
        _path, called = self.execv.call_args[0]
        self.assertEqual(called[-2:], ["-v", "en_US-joe-medium.onnx"])


class Speak(Base):
    def test_speak_mode_plays_on_node(self):
        with (
            mock.patch.object(ng.subprocess, "run") as run,
            mock.patch.object(ng.tempfile, "mkstemp", wraps=tempfile.mkstemp) as _mk,
            mock.patch.object(ng, "current_user", return_value=f"test-{os.getpid()}"),
        ):
            rc, _ = self.run_tts(["-n", "123456", "-t", "hello", "-p"])
        self.assertEqual(rc, 0)
        cmd = run.call_args[0][0]
        self.assertEqual(cmd[1], "-rx")
        self.assertTrue(cmd[2].startswith("rpt playback 123456 /tmp/asl-tts-ng-test-"))
        self.assertTrue(os.path.exists(cmd[2].split()[-1] + ".ul"))
        os.unlink(cmd[2].split()[-1] + ".ul")


class Audio(unittest.TestCase):
    def test_ulaw_roundtrip(self):
        for b in range(256):
            if b == 0x7F:  # +0 and -0 both decode to 0
                continue
            self.assertEqual(ng._ulaw_encode(ng.ULAW_DECODE[b]), b)

    def test_trim(self):
        data = tone_ulaw(0.5, silence=1.0)
        out = ng.trim_silence(data, lead_ms=100, tail_ms=100)
        self.assertAlmostEqual(len(out) / 8000, 0.7, delta=0.05)
        quiet = bytes([0xFF]) * 8000
        self.assertEqual(ng.trim_silence(quiet), quiet)

    def test_gain(self):
        data = tone_ulaw(0.1)
        louder = ng.apply_gain(data, 6)
        self.assertGreater(abs(ng.ULAW_DECODE[louder[15]]), abs(ng.ULAW_DECODE[data[15]]) * 1.8)
        self.assertEqual(ng.apply_gain(data, 0), data)


class CachePrune(Base):
    def test_prune_removes_oldest(self):
        cfg = self.cfg(ASL_TTS_NG_CACHE_MAX_MB="0.01")  # ~10 KB
        for i in range(5):
            key = f"{i:064x}"
            path = Path(ng.cache_path(cfg, key))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"\xff" * 4000)
            os.utime(path, (1000 + i, 1000 + i))
        ng.cache_prune(cfg)
        left = sorted(p.name for p in (self.dir / "cache").rglob("*.ul"))
        self.assertEqual(len(left), 2)
        self.assertTrue(left[-1].startswith(f"{4:064x}"))


class Soundpack(Base):
    def test_manifest_and_build_never_touches_source(self):
        src = self.dir / "sounds"
        for rel in (
            "digits/7.ulaw",
            "digits/a-m.ulaw",
            "wx/dewpoint.ulaw",
            "wx/east-northeast.ulaw",
            "rpt/thetimeis.ulaw",
            "silence/1.ulaw",
            "letters/o.ulaw",
            "rpt/other.gsm",
            "hours.ulaw",
        ):
            p = src / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"stock")
        before = {p: p.read_bytes() for p in src.rglob("*") if p.is_file()}
        m = ng.soundpack_manifest(str(src))
        self.assertEqual(m["wx/dewpoint.ulaw"], "dew point")
        self.assertEqual(m["wx/east-northeast.ulaw"], "east northeast")
        self.assertEqual(m["digits/h-20.ulaw"], "twentieth")

        dest = self.dir / "pack"
        urlopen = mock.Mock(side_effect=lambda *a, **k: FakeResponse(tone_ulaw()))
        with (
            mock.patch.object(ng, "_open_http", urlopen),
            mock.patch("sys.stdout", new_callable=io.StringIO),
        ):
            rc = ng.build_soundpack(self.cfg(), ["--source", str(src), "--dest", str(dest)])
        self.assertEqual(rc, 0)
        self.assertEqual(urlopen.call_count, 7)  # silence and .gsm are copied, not recorded
        self.assertNotEqual((dest / "hours.ulaw").read_bytes(), b"stock")
        self.assertEqual((dest / "silence/1.ulaw").read_bytes(), b"stock")
        self.assertNotEqual((dest / "digits/7.ulaw").read_bytes(), b"stock")
        self.assertEqual({p: p.read_bytes() for p in src.rglob("*") if p.is_file()}, before)

        # A rebuild records nothing new.
        urlopen.reset_mock()
        with (
            mock.patch.object(ng, "_open_http", urlopen),
            mock.patch("sys.stdout", new_callable=io.StringIO),
        ):
            ng.build_soundpack(self.cfg(), ["--source", str(src), "--dest", str(dest)])
        urlopen.assert_not_called()

    def test_refuses_dest_inside_source(self):
        with mock.patch("sys.stderr", new_callable=io.StringIO):
            rc = ng.build_soundpack(
                self.cfg(), ["--source", str(self.dir), "--dest", str(self.dir / "x")]
            )
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
