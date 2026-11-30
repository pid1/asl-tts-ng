<p align="center">
  <a href="LICENSE"><img alt="license: BSD 3-Clause" src="https://img.shields.io/badge/license-BSD%203--Clause-15191f"></a>
  <a href="https://github.com/pid1/asl-tts-ng/actions/workflows/tests.yml"><img alt="tests" src="https://img.shields.io/github/actions/workflow/status/pid1/asl-tts-ng/tests.yml?branch=main&label=tests&color=15191f"></a>
</p>

<p align="center">
  <a href="docs/installation.md">Install</a> •
  <a href="docs/configuration.md">Configure</a> •
  <a href="docs/voices.md">Voices</a> •
  <a href="docs/skywarnplus-ng.md">SkywarnPlus-NG</a> •
  <a href="docs/soundpack.md">Sound pack</a> •
  <a href="docs/development.md">Develop</a>
</p>

<p align="center"><em>ElevenLabs voices for your AllStarLink node, with Piper standing by.</em></p>

## What is asl-tts-ng?

asl-tts-ng is a drop-in replacement for AllStarLink 3's `asl-tts`. It takes
the same arguments and writes the same 8 kHz mono μ-law `.ul` file, but the
speech comes from [ElevenLabs](https://elevenlabs.io). If anything goes wrong,
it runs the stock `/usr/bin/asl-tts` (Piper) with the same arguments. An
announcement never goes silent because the internet, the API or your credit
balance did.

It was built for [SkywarnPlus-NG](https://github.com/hardenedpenguin/SkywarnPlus-NG)
weather alerts. Anything that calls `asl-tts` can use it.

asl-tts-ng is an independent project. It is not part of, or endorsed by,
AllStarLink, Inc.

## What it does

- **Speaks with ElevenLabs.** It asks for `ulaw_8000`, so Asterisk plays the
  audio as-is. No ffmpeg, sox or transcoding.
- **Falls back to Piper on any failure:** no key, no network, a timeout, an
  API error, no credits, bad audio, or a bug in this program.
- **Caches on disk.** A phrase you've heard before costs nothing the second
  time.
- **Re-records saytime-weather-rb's word clips** with `build-soundpack`, so
  the hourly time and weather match the alert voice. The stock files are
  never touched.
- **One Python file, standard library only.** Tested on Python 3.13, the
  version ASL3 nodes run.

## Quick start

On the node:

```sh
git clone https://github.com/pid1/asl-tts-ng && cd asl-tts-ng
sudo ./install.sh
sudoedit /etc/asl-tts-ng.conf      # paste your api_key
asl-tts-ng check-config
sudo -u asterisk asl-tts-ng -n 123456 -t "This is a test."
```

Replace `123456` with your node number. The last line plays on the node.
`journalctl -t asl-tts-ng -n 20` shows what it did.

To use it from SkywarnPlus-NG, set `audio.tts.asl_tts_binary:
/usr/local/bin/asl-tts-ng`. See [SkywarnPlus-NG](docs/skywarnplus-ng.md).

## How fallback works

Every call either produces ElevenLabs audio or `exec`s `/usr/bin/asl-tts` with
the same arguments, so the caller sees exactly what stock ASL3 would do. The
ElevenLabs request has a hard deadline (`timeout`, 15 seconds by default) that
covers DNS, connecting and downloading together. Each fallback is logged with
its reason, never with the key:

```
asl-tts-ng: falling back to /usr/bin/asl-tts: HTTP 402 insufficient_credits: ...
```

The full list of causes is in [Configuration](docs/configuration.md#how-fallback-works).

## Documentation

- [Installation](docs/installation.md): install, API key permissions, first
  test, upgrading from asl-tts-elevenlabs
- [Configuration](docs/configuration.md): every config key, fallback, cache
  and credits
- [Voices](docs/voices.md): choosing ElevenLabs and Piper voices, licences
- [SkywarnPlus-NG](docs/skywarnplus-ng.md): weather alerts
- [Sound pack](docs/soundpack.md): saytime-weather-rb in the same voice
- [Development](docs/development.md): tests and lint

## Licence

BSD 3-Clause, see [LICENSE](LICENSE). asl-tts-ng is a separate program.
SkywarnPlus-NG (GPLv3) runs it as an external command, exactly as it runs the
stock `asl-tts`, and it contains no SkywarnPlus-NG code. Nothing in
SkywarnPlus-NG, saytime-weather-rb or ASL3 is patched or forked.
