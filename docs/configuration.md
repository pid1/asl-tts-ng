# Configuration

`/etc/asl-tts-ng.conf` is an INI file. Section names are only for
readability; any key may go in any section. `asl-tts-ng.conf.example` has
every key with its default and a comment.

Every key can be overridden by an environment variable, which wins over the
file: `ASL_TTS_NG_<KEY>` (for example `ASL_TTS_NG_VOICE_ID`). The API key can
also be set as `ELEVENLABS_API_KEY`. `ASL_TTS_NG_CONFIG` selects a different
config file.

`asl-tts-ng check-config` prints the settings in effect and checks that the
fallback is executable.

## Keys

### ElevenLabs

| key | default | meaning |
|---|---|---|
| `api_key` | empty | ElevenLabs API key. Empty means always use Piper. Env: `ELEVENLABS_API_KEY` |
| `voice_id` | `pqHfZKP75CvOlQylNhV4` | ElevenLabs voice ("Bill", premade). `asl-tts-ng list-voices` lists IDs |
| `model_id` | `eleven_flash_v2_5` | ElevenLabs model. See [Credits and cost](#credits-and-cost) |
| `stability` | `0.5` | Voice setting. Higher is steadier and less expressive |
| `similarity_boost` | `0.75` | Voice setting |
| `style` | `0.0` | Voice setting |
| `speed` | `1.0` | Voice setting |
| `use_speaker_boost` | `true` | Voice setting |
| `timeout` | `15` | Seconds to wait for ElevenLabs before falling back. Covers DNS, connecting and downloading together |
| `api_base` | `https://api.elevenlabs.io` | API endpoint, an `http` or `https` URL. Only change it for testing |

### Audio

| key | default | meaning |
|---|---|---|
| `trim_silence` | `true` | Cut long silences off the start and end of each clip |
| `gain_db` | `0` | Volume change in dB, if ElevenLabs sounds louder or quieter than the stock clips |

### Cache

| key | default | meaning |
|---|---|---|
| `cache_dir` | `/var/cache/asl-tts-ng` | Where generated clips are kept |
| `cache_max_mb` | `200` | Size cap. The least recently used clips go first. `0` means no cap |

### System

| key | default | meaning |
|---|---|---|
| `fallback` | `/usr/bin/asl-tts` | The stock ASL3 script, run whenever ElevenLabs can't be used |
| `fallback_voice` | empty | Piper voice for the fallback, a file in `/var/lib/piper-tts`. Empty means use the caller's `-v` |
| `asterisk` | `/usr/sbin/asterisk` | Used to play audio when `-f` isn't given |
| `log_level` | `INFO` | `INFO` logs each request to syslog. Warnings (fallbacks) also go to stderr |

Changing the voice, model, any voice setting, `trim_silence` or `gain_db`
starts a fresh set of cache entries.

## Keeping the key safe

Keep the key in that file only. It is root:asterisk 0640, so only root and
the asterisk user (which SkywarnPlus-NG runs as) can read it.
`check-config` warns if it is world-readable. The program never logs the
key, and `.gitignore` ignores `*.conf`.

## How fallback works

Every call either produces ElevenLabs audio or `exec`s the `fallback` program
with the same arguments, so the caller sees exactly what stock ASL3 would do.
It falls back when:

- there is no API key, or the config file is missing or unreadable;
- ElevenLabs doesn't finish within `timeout` seconds, so a dead uplink can't
  stall an alert;
- the network is down or DNS fails;
- the API returns any error: a bad key or one without the Text to Speech
  permission (401), out of credits (402), rate limited (429), a server error
  (5xx), and so on;
- the response is empty or too short, or the output can't be written;
- a config value is invalid, such as a non-numeric `stability`;
- the arguments are something `asl-tts` would reject (`asl-tts` then prints
  its own usage message);
- anything unexpected, including a bug in this program.

Each fallback is logged to stderr and syslog with the reason.

If `-v` names an ElevenLabs voice ID instead of a [Piper voice](voices.md#piper-fallback),
that voice is used for ElevenLabs and `-v` is dropped for the fallback, so Piper
uses its default. It is also dropped for a Piper voice given without `.onnx`
that isn't installed. If `fallback_voice` is set, it replaces the caller's `-v`
for the fallback.

The worst-case delay before Piper speaks is `timeout`. SkywarnPlus-NG allows
180 seconds for the whole call.

## Credits and cost

ElevenLabs bills API text-to-speech per character of text, in credits. As of
November 2026:

| model_id | credits per character | notes |
|---|---|---|
| `eleven_flash_v2_5` (default) | 0.5 | ~100 ms latency, lowest cost |
| `eleven_flash_v2` | 0.5 | English only |
| `eleven_multilingual_v2` | 1 | richer delivery, slower |
| `eleven_v3`, `eleven_v4` | 1 | most expressive |

With the default model, a 120-character alert title costs about 60 credits
and a 1,500-character SkyDescribe description about 750. Check current prices
at <https://elevenlabs.io/pricing>. `asl-tts-ng usage` shows your plan's
credits.

What costs nothing:

- **Cache hits.** Clips are keyed by a SHA-256 of the text, voice, model,
  voice settings and trim and gain settings. The same sentence with the same
  settings is generated once. NWS alert wording changes a lot, but
  all-clears, titles and test messages repeat. 200 MB is around 7 hours of
  audio.
- **Fallbacks.** Failed requests, including when you're out of credits, use
  Piper.
