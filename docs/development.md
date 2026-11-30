# Development

asl-tts-ng is one Python file, `asl_tts_ng.py`, with no runtime
dependencies. Development uses [uv](https://docs.astral.sh/uv/) for the test
and lint tools only.

## Setup

```sh
git clone https://github.com/pid1/asl-tts-ng && cd asl-tts-ng
uv sync
```

## Tests and lint

```sh
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

CI runs exactly these three on every push and pull request
(`.github/workflows/tests.yml`). `uv run ruff format .` and
`uv run ruff check --fix .` fix most problems.

Without uv, the tests also run under the standard library:

```sh
python3 -m unittest discover -s tests -v
```

The tests mock the ElevenLabs API and never touch the network. They cover
argument parsing, the request sent, caching, every fallback path (no key, bad
key, no credits, rate limit, network down, a hang past the deadline, empty
audio, bad config, unwritable output), μ-law processing and the sound pack.

## Rules

- **Fallback is never weakened.** Any failure must end in `/usr/bin/asl-tts`
  with the caller's arguments. A new failure mode gets a fallback test.
- **Standard library only** at runtime. The node has no pip packages.
- **The API key is never logged**, printed or committed. Tests check this
  with a fake key.
- **asl-tts compatibility.** The flags and output are the stock script's:
  `-n NODE -t TEXT [-f FILE] [-v VOICE] [-cp]`, writing `FILE.ul`.

## Trying it on a node

Copy the file over and run it with a separate config, so the installed one
is untouched:

```sh
ASL_TTS_NG_CONFIG=/tmp/test.conf python3 asl_tts_ng.py -n 123456 -t "Test." -f /tmp/t
```
