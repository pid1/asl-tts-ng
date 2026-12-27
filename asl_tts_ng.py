#!/usr/bin/python3 -I
"""asl-tts-ng: a drop-in replacement for AllStarLink 3's asl-tts that
speaks with ElevenLabs voices and falls back to the stock asl-tts (Piper) on
any failure.

Usage (identical to asl-tts):
    asl-tts-ng -n NODE -t "TEXT" [ -f FILE ] [ -v VOICE ] [ -cp ]

Extra commands:
    asl-tts-ng list-voices [SEARCH]
    asl-tts-ng usage
    asl-tts-ng build-soundpack [--dest DIR] [--source DIR] [--dry-run] [--force]
    asl-tts-ng cache-clear
    asl-tts-ng check-config
    asl-tts-ng --version | --help

Python 3 standard library only. See README.md.

Copyright (c) 2026, Jonathan Roemer. BSD 3-Clause License; see LICENSE.
SPDX-License-Identifier: BSD-3-Clause
"""

from __future__ import annotations

import configparser
import hashlib
import json
import logging
import logging.handlers
import os
import pwd
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

VERSION = "0.1.0"
PROG = "asl-tts-ng"
CACHE_FORMAT = 1

DEFAULT_CONFIG_PATH = "/etc/asl-tts-ng.conf"

# Where the stock asl-tts keeps its Piper voices.
PIPER_VOICE_DIR = "/var/lib/piper-tts"
# asl-tts 3.0 takes these names for -v, besides the name of an installed voice. The value is
# the voice's file; "custom" is whatever asl-tts's own config says, so it has none here.
PIPER_PRESETS = {
    "female": "en_US-kristin-medium.onnx",
    "male": "en_US-john-medium.onnx",
    "custom": None,
}
# A Piper voice name, such as en_US-joe-medium. ElevenLabs voice IDs are letters and digits only.
_PIPER_NAME = re.compile(r"[a-z]{2,3}_[A-Z]{2}-[^/]+")

# Every setting, its default, and the environment variable that overrides it.
# Environment variables win over the config file.
DEFAULTS: dict[str, str] = {
    "api_key": "",
    "voice_id": "pqHfZKP75CvOlQylNhV4",  # "Bill", an ElevenLabs premade voice
    "model_id": "eleven_flash_v2_5",  # 0.5 credits/char, ~100 ms latency
    "stability": "0.5",
    "similarity_boost": "0.75",
    "style": "0.0",
    "speed": "1.0",
    "use_speaker_boost": "true",
    "timeout": "15",
    "api_base": "https://api.elevenlabs.io",
    "fallback": "/usr/bin/asl-tts",
    "fallback_voice": "",  # Piper .onnx; empty = whatever the caller passed
    "asterisk": "/usr/sbin/asterisk",
    "cache_dir": "/var/cache/asl-tts-ng",
    "cache_max_mb": "200",
    "trim_silence": "true",
    "gain_db": "0",
    "log_level": "INFO",
}
ENV_OVERRIDES: dict[str, str] = {
    "api_key": "ELEVENLABS_API_KEY",
    **{k: "ASL_TTS_NG_" + k.upper() for k in DEFAULTS if k != "api_key"},
}
CONFIG_ENV = "ASL_TTS_NG_CONFIG"

log = logging.getLogger(PROG)


class TTSError(Exception):
    """Anything that should send us to the fallback."""


class UsageError(Exception):
    """Arguments asl-tts itself would reject; let asl-tts print its message."""


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------


class Config:
    def __init__(self, values: dict[str, str], path: str | None, path_error: str | None):
        self.values = values
        self.path = path
        self.path_error = path_error

    def __getitem__(self, key: str) -> str:
        return self.values[key]

    def get_float(self, key: str) -> float:
        try:
            return float(self.values[key])
        except ValueError as exc:
            raise TTSError(f"config {key} is not a number") from exc

    def get_bool(self, key: str) -> bool:
        return self.values[key].strip().lower() in ("1", "true", "yes", "on")

    @property
    def api_key(self) -> str:
        return self.values["api_key"].strip()

    def voice_settings(self) -> dict:
        return {
            "stability": self.get_float("stability"),
            "similarity_boost": self.get_float("similarity_boost"),
            "style": self.get_float("style"),
            "speed": self.get_float("speed"),
            "use_speaker_boost": self.get_bool("use_speaker_boost"),
        }


def load_config(env: dict[str, str] | None = None) -> Config:
    """Read the INI config (all sections are merged), then apply env overrides."""
    env = os.environ if env is None else env
    values = dict(DEFAULTS)
    path = env.get(CONFIG_ENV) or DEFAULT_CONFIG_PATH
    path_error = None
    parser = configparser.ConfigParser(interpolation=None)
    try:
        with open(path, encoding="utf-8") as fh:
            parser.read_file(fh)
        for section in parser.sections():
            for key, value in parser.items(section):
                if key in values:
                    values[key] = value.strip().strip('"').strip("'")
    except FileNotFoundError:
        path_error = "not found"
    except PermissionError:
        path_error = "permission denied"
    except (configparser.Error, UnicodeDecodeError) as exc:
        path_error = f"unparseable ({type(exc).__name__})"
    for key, var in ENV_OVERRIDES.items():
        if env.get(var):
            values[key] = env[var]
    return Config(values, path, path_error)


def setup_logging(level_name: str = "INFO") -> None:
    """Warnings and errors go to stderr; everything at log_level goes to syslog.

    Nothing logged by this program ever contains the API key.
    """
    log.handlers.clear()
    log.propagate = False
    level = getattr(logging, str(level_name).upper(), logging.INFO)
    log.setLevel(level)
    err = logging.StreamHandler(sys.stderr)
    err.setLevel(logging.WARNING)
    err.setFormatter(logging.Formatter(f"{PROG}: %(message)s"))
    log.addHandler(err)
    if os.path.exists("/dev/log"):
        try:
            sh = logging.handlers.SysLogHandler(address="/dev/log")
            sh.setFormatter(logging.Formatter(f"{PROG}[%(process)d]: %(message)s"))
            log.addHandler(sh)
        except OSError:
            pass


# --------------------------------------------------------------------------
# asl-tts compatible argument parsing (bash getopts "f:n:t:v:cp")
# --------------------------------------------------------------------------


def parse_args(argv: list[str]) -> dict:
    opts: dict = {"f": None, "n": None, "t": None, "v": None, "c": False, "p": False}
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--":
            break
        if not arg.startswith("-") or arg == "-":
            break
        j = 1
        while j < len(arg):
            ch = arg[j]
            if ch in "fntv":
                val = arg[j + 1 :]
                if not val:
                    i += 1
                    if i >= len(argv):
                        raise UsageError(f"option requires an argument -- {ch}")
                    val = argv[i]
                opts[ch] = val
                break
            if ch == "c":
                opts["c"] = True
            elif ch == "p":
                opts["p"] = True
            else:
                raise UsageError(f"illegal option -- {ch}")
            j += 1
        i += 1
    return opts


def normalize_text(text: str) -> str:
    # asl-tts runs `echo ${TEXT}` unquoted, which collapses all whitespace.
    return " ".join(text.split())


def is_piper_voice(voice: str | None) -> bool:
    """Whether -v names a voice for asl-tts, not an ElevenLabs voice ID."""
    if not voice:
        return False
    return (
        voice.endswith(".onnx")
        or voice in PIPER_PRESETS
        or _PIPER_NAME.fullmatch(voice) is not None
    )


def fallback_voice_file(voice: str | None) -> str | None:
    """The -v to give asl-tts for the caller's -v, or None to let it use its default.

    A file name is passed on as it is. The names asl-tts 3.0 added become the
    voice's file name, which older versions take too, and only when that voice
    is installed: asl-tts says nothing at all when it can't find a voice.
    """
    if not is_piper_voice(voice):
        return None
    if voice.endswith(".onnx"):
        return voice
    name = PIPER_PRESETS[voice] if voice in PIPER_PRESETS else voice + ".onnx"
    if name and os.path.exists(os.path.join(PIPER_VOICE_DIR, name)):
        return name
    return None


# --------------------------------------------------------------------------
# mu-law helpers (Python 3.13 removed audioop, so do it by hand)
# --------------------------------------------------------------------------

_ULAW_BIAS = 0x84
_ULAW_CLIP = 32635


def _ulaw_decode(byte: int) -> int:
    u = ~byte & 0xFF
    sign = u & 0x80
    exponent = (u >> 4) & 0x07
    mantissa = u & 0x0F
    magnitude = (((mantissa << 3) + _ULAW_BIAS) << exponent) - _ULAW_BIAS
    return -magnitude if sign else magnitude


def _ulaw_encode(sample: int) -> int:
    sign = 0x80 if sample < 0 else 0
    if sample < 0:
        sample = -sample
    sample = min(sample, _ULAW_CLIP) + _ULAW_BIAS
    exponent = 7
    mask = 0x4000
    while exponent > 0 and not (sample & mask):
        exponent -= 1
        mask >>= 1
    mantissa = (sample >> (exponent + 3)) & 0x0F
    return ~(sign | (exponent << 4) | mantissa) & 0xFF


ULAW_DECODE = [_ulaw_decode(b) for b in range(256)]


def strip_wav_header(data: bytes) -> bytes:
    """Return the raw samples if ElevenLabs ever wraps the mu-law in a WAV."""
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return data
    pos = 12
    while pos + 8 <= len(data):
        chunk_id = data[pos : pos + 4]
        size = int.from_bytes(data[pos + 4 : pos + 8], "little")
        body = pos + 8
        if chunk_id == b"fmt ":
            fmt_tag = int.from_bytes(data[body : body + 2], "little")
            channels = int.from_bytes(data[body + 2 : body + 4], "little")
            rate = int.from_bytes(data[body + 4 : body + 8], "little")
            if fmt_tag != 7 or channels != 1 or rate != 8000:
                raise TTSError(f"unexpected WAV format tag={fmt_tag} ch={channels} rate={rate}")
        if chunk_id == b"data":
            return data[body : body + size]
        pos = body + size + (size & 1)
    raise TTSError("WAV response has no data chunk")


def trim_silence(
    data: bytes, threshold: int = 400, lead_ms: int = 120, tail_ms: int = 200
) -> bytes:
    """Cut leading/trailing near-silence from 8 kHz mu-law, keeping some padding."""
    if not data:
        return data
    loud = bytes(1 if abs(ULAW_DECODE[b]) > threshold else 0 for b in range(256))
    flags = data.translate(loud)
    first = flags.find(b"\x01")
    if first < 0:
        return data  # all quiet; leave it alone rather than return nothing
    last = flags.rfind(b"\x01")
    start = max(0, first - lead_ms * 8)
    end = min(len(data), last + 1 + tail_ms * 8)
    return data[start:end]


def apply_gain(data: bytes, gain_db: float) -> bytes:
    if not gain_db:
        return data
    factor = 10 ** (gain_db / 20.0)
    table = bytes(_ulaw_encode(int(round(ULAW_DECODE[b] * factor))) for b in range(256))
    return data.translate(table)


# --------------------------------------------------------------------------
# ElevenLabs API
# --------------------------------------------------------------------------


def _call_with_deadline(fn, timeout: float):
    """Run fn() in a thread and give up after `timeout` seconds of wall time.

    urllib's own timeout is per socket operation and doesn't cover DNS, so a
    dead uplink can otherwise hang far longer than we want.
    """
    box: dict = {}

    def runner():
        try:
            box["value"] = fn()
        except BaseException as exc:  # noqa: BLE001 - re-raised in caller
            box["error"] = exc

    worker = threading.Thread(target=runner, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        raise TTSError(f"ElevenLabs did not answer within {timeout:g}s")
    if "error" in box:
        raise box["error"]
    return box["value"]


def _describe_http_error(exc: urllib.error.HTTPError) -> str:
    code = ""
    message = ""
    try:
        body = json.loads(exc.read(4096).decode("utf-8", "replace"))
        detail = body.get("detail") if isinstance(body, dict) else None
        if isinstance(detail, dict):
            code = detail.get("code") or detail.get("status") or ""
            message = detail.get("message") or ""
        elif isinstance(detail, list) and detail:
            message = str(detail[0].get("msg", ""))
    except Exception:  # noqa: BLE001 - best effort only
        pass
    finally:
        exc.close()
    text = f"HTTP {exc.code}"
    if code:
        text += f" {code}"
    if message:
        text += f": {message[:160]}"
    if code == "missing_permissions":
        text += " (give the API key the Text to Speech permission)"
    return text


def _open_http(req: urllib.request.Request, timeout: float):
    """Like urlopen, but with only http and https handlers.

    urlopen also opens file://, ftp:// and data: URLs, which a bad api_base must not reach.
    """
    opener = urllib.request.OpenerDirector()
    for handler in (
        urllib.request.ProxyHandler(),
        urllib.request.UnknownHandler(),
        urllib.request.HTTPHandler(),
        urllib.request.HTTPSHandler(),
        urllib.request.HTTPDefaultErrorHandler(),
        urllib.request.HTTPRedirectHandler(),
        urllib.request.HTTPErrorProcessor(),
    ):
        opener.add_handler(handler)
    return opener.open(req, timeout=timeout)


def api_request(
    cfg: Config,
    method: str,
    path: str,
    *,
    query: dict | None = None,
    body: dict | None = None,
    accept: str = "application/json",
    timeout: float | None = None,
) -> bytes:
    if not cfg.api_key:
        raise TTSError("no ElevenLabs API key configured")
    timeout = cfg.get_float("timeout") if timeout is None else timeout
    url = cfg["api_base"].rstrip("/") + path
    if query:
        url += "?" + urllib.parse.urlencode(query)
    headers = {
        "xi-api-key": cfg.api_key,
        "Accept": accept,
        "User-Agent": f"{PROG}/{VERSION}",
    }
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)

    def do():
        try:
            with _open_http(req, timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            raise TTSError(_describe_http_error(exc)) from None
        except urllib.error.URLError as exc:
            raise TTSError(f"network error: {exc.reason}") from None
        except (OSError, ValueError) as exc:
            raise TTSError(f"network error: {exc}") from None

    return _call_with_deadline(do, timeout)


def synthesize_ulaw(cfg: Config, text: str, voice_id: str) -> bytes:
    """Ask ElevenLabs for 8 kHz mu-law directly. Returns raw headerless samples."""
    body = {
        "text": text,
        "model_id": cfg["model_id"],
        "voice_settings": cfg.voice_settings(),
    }
    raw = api_request(
        cfg,
        "POST",
        f"/v1/text-to-speech/{urllib.parse.quote(voice_id, safe='')}",
        query={"output_format": "ulaw_8000"},
        body=body,
        accept="audio/basic",
    )
    audio = strip_wav_header(raw)
    if len(audio) < 800:  # under 0.1 s of audio is not a real answer
        raise TTSError(f"ElevenLabs returned only {len(audio)} bytes of audio")
    return audio


# --------------------------------------------------------------------------
# Cache
# --------------------------------------------------------------------------


def cache_key(cfg: Config, text: str, voice_id: str, post: dict) -> str:
    material = {
        "format": CACHE_FORMAT,
        "text": text,
        "voice_id": voice_id,
        "model_id": cfg["model_id"],
        "voice_settings": cfg.voice_settings(),
        "output": "ulaw_8000",
        "post": post,
    }
    blob = json.dumps(material, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def cache_path(cfg: Config, key: str) -> str:
    return os.path.join(cfg["cache_dir"], key[:2], key + ".ul")


def cache_get(cfg: Config, key: str) -> bytes | None:
    path = cache_path(cfg, key)
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    if not data:
        return None
    try:
        os.utime(path)  # LRU-ish: pruning removes the least recently used
    except OSError:
        pass
    return data


def _atomic_write(path: str, data: bytes, mode: int = 0o644) -> None:
    directory = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def cache_put(cfg: Config, key: str, data: bytes) -> None:
    path = cache_path(cfg, key)
    try:
        os.makedirs(os.path.dirname(path), mode=0o2775, exist_ok=True)
        _atomic_write(path, data, 0o664)
    except OSError as exc:
        log.info("cache write skipped: %s", exc)
        return
    cache_prune(cfg)


def cache_prune(cfg: Config) -> None:
    try:
        limit = int(float(cfg["cache_max_mb"]) * 1024 * 1024)
    except ValueError:
        return
    if limit <= 0:
        return
    entries = []
    total = 0
    for root, _dirs, files in os.walk(cfg["cache_dir"]):
        for name in files:
            if not name.endswith(".ul"):
                continue
            path = os.path.join(root, name)
            try:
                st = os.stat(path)
            except OSError:
                continue
            entries.append((st.st_mtime, st.st_size, path))
            total += st.st_size
    if total <= limit:
        return
    entries.sort()
    target = int(limit * 0.9)
    for _mtime, size, path in entries:
        if total <= target:
            break
        try:
            os.unlink(path)
            total -= size
        except OSError:
            pass


# --------------------------------------------------------------------------
# Speech: cache -> API -> post-processing
# --------------------------------------------------------------------------


def get_speech(
    cfg: Config, text: str, voice_id: str, *, lead_ms: int = 120, tail_ms: int = 200
) -> tuple[bytes, bool]:
    """Return (mu-law bytes, from_cache)."""
    trim = cfg.get_bool("trim_silence")
    gain = cfg.get_float("gain_db")
    post = {"trim": [lead_ms, tail_ms] if trim else None, "gain_db": gain}
    key = cache_key(cfg, text, voice_id, post)
    cached = cache_get(cfg, key)
    if cached is not None:
        return cached, True
    audio = synthesize_ulaw(cfg, text, voice_id)
    if trim:
        audio = trim_silence(audio, lead_ms=lead_ms, tail_ms=tail_ms)
    audio = apply_gain(audio, gain)
    cache_put(cfg, key, audio)
    return audio, False


# --------------------------------------------------------------------------
# asl-tts mode
# --------------------------------------------------------------------------


def current_user() -> str:
    try:
        return pwd.getpwuid(os.geteuid()).pw_name
    except KeyError:
        return os.environ.get("USER", "unknown")


def fallback_argv(cfg: Config, argv: list[str], opts: dict | None) -> list[str]:
    """The arguments to give asl-tts.

    Normally the caller's arguments unchanged. -v is dropped when it named an
    ElevenLabs voice (Piper can't use it) or a Piper voice that isn't
    installed, and replaced when fallback_voice is set in the config.
    """
    caller_v = opts.get("v") if opts else None
    voice = cfg["fallback_voice"].strip() or fallback_voice_file(caller_v)
    if opts is None or voice == caller_v:
        return list(argv)
    out: list[str] = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "-v":
            i += 2
            continue
        if arg.startswith("-v") and len(arg) > 2:
            i += 1
            continue
        out.append(arg)
        i += 1
    if voice:
        out += ["-v", voice]
    return out


def run_fallback(cfg: Config, argv: list[str], opts: dict | None, reason: str) -> int:
    fallback = cfg["fallback"]
    args = fallback_argv(cfg, argv, opts)
    log.warning("falling back to %s: %s", fallback, reason)
    for handler in log.handlers:
        handler.flush()
    try:
        os.execv(fallback, [fallback] + args)
    except OSError as exc:
        log.error("could not run fallback %s: %s", fallback, exc)
        return 1
    return 0  # not reached in real use; execv replaces this process


def speak(cfg: Config, opts: dict, audio: bytes) -> None:
    """Play on the node the way asl-tts does: write FILE.ul, then rpt localplay."""
    spool = f"/tmp/{PROG}-{current_user()}"
    os.makedirs(spool, mode=0o755, exist_ok=True)
    fd, base = tempfile.mkstemp(dir=spool)
    os.close(fd)
    os.unlink(base)
    ul_path = base + ".ul"
    _atomic_write(ul_path, audio, 0o644)
    playtype = "playback" if opts["p"] else "localplay"
    asterisk = (
        cfg["asterisk"]
        if os.path.exists(cfg["asterisk"])
        else (shutil.which("asterisk") or "asterisk")
    )
    subprocess.run([asterisk, "-rx", f"rpt {playtype} {opts['n']} {base}"], check=False)
    if opts["c"]:
        time.sleep(len(audio) / 8000.0)
        try:
            os.unlink(ul_path)
        except OSError:
            pass


def tts_main(argv: list[str], cfg: Config) -> int:
    opts = None
    try:
        opts = parse_args(argv)
        node = opts["n"]
        if not node or not node.isdigit() or int(node) < 1:
            raise UsageError("-n {NODE} must be a number greater than 0")
        text = normalize_text(opts["t"] or "")
        if not text:
            raise UsageError("missing or zero-length text in -t")
    except UsageError as exc:
        return run_fallback(cfg, argv, opts, f"argument problem ({exc})")

    if cfg.path_error and not cfg.api_key:
        log.info("config %s: %s", cfg.path, cfg.path_error)
    voice_id = cfg["voice_id"]
    if opts["v"] and not is_piper_voice(opts["v"]):
        voice_id = opts["v"]

    try:
        started = time.monotonic()
        audio, from_cache = get_speech(cfg, text, voice_id)
        if opts["f"]:
            out = opts["f"] + ".ul"
            parent = os.path.dirname(out)
            if parent:
                os.makedirs(parent, exist_ok=True)
            _atomic_write(out, audio, 0o644)
            if not os.path.getsize(out):
                raise TTSError("wrote an empty output file")
        log.info(
            "%s %d chars, %.1fs audio, voice %s, model %s, %.2fs",
            "cache hit" if from_cache else "generated",
            len(text),
            len(audio) / 8000.0,
            voice_id,
            cfg["model_id"],
            time.monotonic() - started,
        )
    except Exception as exc:  # noqa: BLE001 - any failure means fallback
        reason = str(exc) if isinstance(exc, TTSError) else f"{type(exc).__name__}: {exc}"
        return run_fallback(cfg, argv, opts, reason)

    if not opts["f"]:
        speak(cfg, opts, audio)
    return 0


# --------------------------------------------------------------------------
# Sound pack for saytime-weather-rb
# --------------------------------------------------------------------------

_ONES = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
_TENS = {
    20: "twenty",
    30: "thirty",
    40: "forty",
    50: "fifty",
    60: "sixty",
    70: "seventy",
    80: "eighty",
    90: "ninety",
}
_ORD_ONES = [
    "",
    "first",
    "second",
    "third",
    "fourth",
    "fifth",
    "sixth",
    "seventh",
    "eighth",
    "ninth",
    "tenth",
    "eleventh",
    "twelfth",
    "thirteenth",
    "fourteenth",
    "fifteenth",
    "sixteenth",
    "seventeenth",
    "eighteenth",
    "nineteenth",
]
_ORD_TENS = {
    20: "twentieth",
    30: "thirtieth",
    40: "fortieth",
    50: "fiftieth",
    60: "sixtieth",
    70: "seventieth",
    80: "eightieth",
    90: "ninetieth",
}
_DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
_MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]

# Spoken text for wx/ files whose names don't read naturally.
_WX_OVERRIDES = {
    "dewpoint": "dew point",
    "uv-index": "U V index",
    "feels-like": "feels like",
    "hectopascals": "hectopascals",
}


def soundpack_manifest(source: str) -> dict[str, str]:
    """Map pack-relative path -> words to speak, for the clips saytime uses."""
    m: dict[str, str] = {}
    for n in range(20):
        m[f"digits/{n}.ulaw"] = _ONES[n]
    for n, word in _TENS.items():
        m[f"digits/{n}.ulaw"] = word
    for n in range(1, 20):
        m[f"digits/h-{n}.ulaw"] = _ORD_ONES[n]
    for n, word in _ORD_TENS.items():
        m[f"digits/h-{n}.ulaw"] = word
    for word in ("hundred", "thousand", "million", "billion"):
        m[f"digits/{word}.ulaw"] = word
        m[f"digits/h-{word}.ulaw"] = word + "th"
    for i, day in enumerate(_DAYS):
        m[f"digits/day-{i}.ulaw"] = day
    for i, month in enumerate(_MONTHS):
        m[f"digits/mon-{i}.ulaw"] = month
    m.update(
        {
            "digits/a-m.ulaw": "A.M.",
            "digits/p-m.ulaw": "P.M.",
            "digits/oclock.ulaw": "o'clock",
            "digits/oh.ulaw": "oh",
            "digits/minus.ulaw": "minus",
            "digits/at.ulaw": "at",
            "digits/today.ulaw": "today",
            "digits/tomorrow.ulaw": "tomorrow",
            "digits/yesterday.ulaw": "yesterday",
            "digits/dollars.ulaw": "dollars",
            "letters/o.ulaw": "oh",
            "hours.ulaw": "hours",  # top level, used by the 24-hour clock
            "rpt/goodmorning.ulaw": "Good morning.",
            "rpt/goodafternoon.ulaw": "Good afternoon.",
            "rpt/goodevening.ulaw": "Good evening.",
            "rpt/thetimeis.ulaw": "The time is",
            "rpt/thetemperatureis.ulaw": "The temperature is",
            "rpt/thewindis.ulaw": "The wind is",
        }
    )
    wx_dir = os.path.join(source, "wx")
    if os.path.isdir(wx_dir):
        for name in sorted(os.listdir(wx_dir)):
            if name.endswith(".ulaw"):
                stem = name[: -len(".ulaw")]
                m[f"wx/{name}"] = _WX_OVERRIDES.get(stem, stem.replace("-", " "))
    return m


SOUNDPACK_DIRS = ("digits", "letters", "silence", "wx", "rpt")
# Clips saytime looks up at the top of the sound directory.
SOUNDPACK_TOPLEVEL = ("hours.ulaw",)


def build_soundpack(cfg: Config, args: list[str]) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog=f"{PROG} build-soundpack")
    ap.add_argument(
        "--source",
        default="/usr/share/asterisk/sounds/en",
        help="stock sounds to copy from (never modified)",
    )
    ap.add_argument(
        "--dest",
        default="/var/lib/asl-tts-ng/sounds/en",
        help="where to build the pack; pass to saytime.rb --sound-dir",
    )
    ap.add_argument("--voice", default=None, help="ElevenLabs voice ID (default: config voice_id)")
    ap.add_argument("--dry-run", action="store_true", help="list clips and estimated credits only")
    ap.add_argument("--force", action="store_true", help="re-record clips even if present")
    ns = ap.parse_args(args)

    source = os.path.abspath(ns.source)
    dest = os.path.abspath(ns.dest)
    if dest == source or dest.startswith(source + os.sep):
        print("refusing to build the pack inside the stock sound directory", file=sys.stderr)
        return 2
    voice_id = ns.voice or cfg["voice_id"]
    manifest = soundpack_manifest(source)
    manifest = {k: v for k, v in manifest.items() if os.path.exists(os.path.join(source, k))}
    chars = sum(len(v) for v in manifest.values())
    rate = 0.5 if ("flash" in cfg["model_id"] or "turbo" in cfg["model_id"]) else 1.0
    print(
        f"{len(manifest)} clips, {chars} characters, about {int(chars * rate)} credits "
        f"with {cfg['model_id']} (cached clips cost nothing)"
    )
    if ns.dry_run:
        for rel, text in manifest.items():
            print(f"  {rel:40s} {text}")
        return 0
    if not cfg.api_key:
        print("no ElevenLabs API key configured", file=sys.stderr)
        return 1

    # 1. Copy every stock clip so anything we don't re-record still plays.
    for sub in SOUNDPACK_DIRS:
        src_dir = os.path.join(source, sub)
        if not os.path.isdir(src_dir):
            continue
        dst_dir = os.path.join(dest, sub)
        os.makedirs(dst_dir, mode=0o755, exist_ok=True)
        for name in os.listdir(src_dir):
            src = os.path.join(src_dir, name)
            dst = os.path.join(dst_dir, name)
            if os.path.isfile(src) and (ns.force or not os.path.exists(dst)):
                shutil.copyfile(src, dst)
                os.chmod(dst, 0o644)

    os.makedirs(dest, mode=0o755, exist_ok=True)
    for name in SOUNDPACK_TOPLEVEL:
        src = os.path.join(source, name)
        dst = os.path.join(dest, name)
        if os.path.isfile(src) and (ns.force or not os.path.exists(dst)):
            shutil.copyfile(src, dst)
            os.chmod(dst, 0o644)

    # 2. Re-record the words. Tight trimming so concatenated words flow.
    done = failed = 0
    state_path = os.path.join(dest, ".asl-tts-ng.json")
    try:
        with open(state_path, encoding="utf-8") as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        state = {}
    recorded = state.get("clips", {})
    for rel, text in manifest.items():
        tag = f"{voice_id}|{cfg['model_id']}|{text}"
        if not ns.force and recorded.get(rel) == tag:
            continue
        try:
            audio, _cached = get_speech(cfg, text, voice_id, lead_ms=10, tail_ms=40)
        except TTSError as exc:
            print(f"  failed {rel}: {exc}", file=sys.stderr)
            failed += 1
            if "HTTP 401" in str(exc) or "HTTP 402" in str(exc):
                break
            continue
        _atomic_write(os.path.join(dest, rel), audio, 0o644)
        recorded[rel] = tag
        done += 1
        print(f"  {rel:40s} {text}")
    state = {
        "voice_id": voice_id,
        "model_id": cfg["model_id"],
        "source": source,
        "built": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "version": VERSION,
        "clips": recorded,
    }
    _atomic_write(state_path, json.dumps(state, indent=1).encode("utf-8"), 0o644)
    print(f"recorded {done}, failed {failed}, pack at {dest}")
    print(f"use it with: saytime.rb ... --sound-dir={dest}")
    print("restore the stock voice by removing --sound-dir; stock files were not touched")
    return 1 if failed else 0


# --------------------------------------------------------------------------
# Other commands
# --------------------------------------------------------------------------


def cmd_list_voices(cfg: Config, args: list[str]) -> int:
    query = {"page_size": "100"}
    if args:
        query["search"] = " ".join(args)
    try:
        data = json.loads(api_request(cfg, "GET", "/v2/voices", query=query, timeout=30))
    except TTSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for voice in data.get("voices", []):
        labels = voice.get("labels") or {}
        extra = ", ".join(str(v) for v in labels.values() if v)
        print(
            f"{voice.get('voice_id', ''):24s} {voice.get('name', ''):28s} "
            f"{voice.get('category', ''):12s} {extra}"
        )
    return 0


def cmd_usage(cfg: Config, _args: list[str]) -> int:
    try:
        sub = json.loads(api_request(cfg, "GET", "/v1/user/subscription", timeout=30))
    except TTSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    used = sub.get("character_count")
    limit = sub.get("character_limit")
    reset = sub.get("next_character_count_reset_unix")
    print(f"tier: {sub.get('tier')}  status: {sub.get('status')}")
    if isinstance(used, int) and isinstance(limit, int):
        print(f"credits used: {used} of {limit} ({max(limit - used, 0)} left)")
    else:
        print("credits: not reported (the key may lack the User: Read permission)")
    if reset:
        print("resets: " + time.strftime("%Y-%m-%d %H:%M %Z", time.localtime(reset)))
    return 0


def cmd_cache_clear(cfg: Config, _args: list[str]) -> int:
    removed = 0
    for root, _dirs, files in os.walk(cfg["cache_dir"]):
        for name in files:
            if name.endswith(".ul"):
                try:
                    os.unlink(os.path.join(root, name))
                    removed += 1
                except OSError:
                    pass
    print(f"removed {removed} cached clips from {cfg['cache_dir']}")
    return 0


def cmd_check_config(cfg: Config, _args: list[str]) -> int:
    print(f"config file: {cfg.path} ({cfg.path_error or 'read ok'})")
    if cfg.path and not cfg.path_error:
        mode = os.stat(cfg.path).st_mode & 0o777
        if mode & 0o004:
            print(f"  warning: {cfg.path} is world-readable (mode {mode:o}); use 0640")
    print(f"api key: {'set' if cfg.api_key else 'NOT SET'}")
    for key in (
        "voice_id",
        "model_id",
        "timeout",
        "cache_dir",
        "cache_max_mb",
        "trim_silence",
        "gain_db",
        "fallback",
        "fallback_voice",
    ):
        print(f"{key}: {cfg[key]}")
    print(f"voice_settings: {json.dumps(cfg.voice_settings())}")
    ok = os.access(cfg["fallback"], os.X_OK)
    print(f"fallback executable: {'yes' if ok else 'NO'}")
    return 0 if ok else 1


COMMANDS = {
    "list-voices": cmd_list_voices,
    "usage": cmd_usage,
    "build-soundpack": build_soundpack,
    "cache-clear": cmd_cache_clear,
    "check-config": cmd_check_config,
}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("--version", "version"):
        print(f"{PROG} {VERSION}")
        return 0
    if argv and argv[0] in ("--help", "help"):
        print(__doc__.strip())
        return 0
    try:
        cfg = load_config()
        setup_logging(cfg["log_level"])
    except Exception as exc:  # noqa: BLE001 - never let config break alerts
        cfg = Config(dict(DEFAULTS), None, str(exc))
        setup_logging()
    if argv and argv[0] in COMMANDS:
        return COMMANDS[argv[0]](cfg, argv[1:])
    return tts_main(argv, cfg)


def _last_resort(argv: list[str]) -> None:
    """A bug in this program must never silence an alert: hand over to asl-tts."""
    fallback = os.environ.get("ASL_TTS_NG_FALLBACK") or DEFAULTS["fallback"]
    print(f"{PROG}: internal error, running {fallback}", file=sys.stderr)
    os.execv(fallback, [fallback] + argv)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception:  # noqa: BLE001
        if sys.argv[1:2] and sys.argv[1] in COMMANDS:
            raise
        _last_resort(sys.argv[1:])
