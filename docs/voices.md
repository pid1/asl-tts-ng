# Voices

There are two voices to pick: the ElevenLabs voice and model used normally,
and the Piper voice the stock `asl-tts` uses when ElevenLabs can't be reached.

## Defaults

These were chosen by listening to samples on a node:

| role | choice | why |
|---|---|---|
| primary | ElevenLabs **Bill** (`pqHfZKP75CvOlQylNhV4`, premade, "wise, mature, balanced" American male) on **`eleven_flash_v2_5`** | A calm, authoritative read that stays clear at 8 kHz. Flash v2.5 rendered a 290-character tornado warning in about 0.55 to 0.6 s. Multilingual v2 took about 1.4 s for no audible gain on a radio channel, at twice the credits. |
| fallback | Piper **`en_US-hfc_male-medium`** (piper-voices `v1.0.0`) | A clear male voice, much less robotic than the stock `en_US-amy-low`. About 2.7 s to render an alert on a Raspberry Pi 5. The "high" voices took about 16 s, too slow for warnings. |

The output format is `ulaw_8000`: ElevenLabs returns 8 kHz μ-law that
Asterisk plays as-is, so nothing is transcoded.

## ElevenLabs

Set `voice_id` and `model_id` in `/etc/asl-tts-ng.conf`.
`asl-tts-ng list-voices` lists the IDs, and `asl-tts-ng list-voices NAME`
searches. `eleven_flash_v2_5` is the default: it is the cheapest (0.5 credits
per character) and the fastest, and on an 8 kHz radio channel the difference
from the 1-credit models is small. Changing either setting starts a new set
of cache entries.

A caller can also pass an ElevenLabs voice ID as `-v`. It is used for that
call, and dropped for the fallback. A Piper voice in `-v` never changes the
ElevenLabs voice: `voice_id` is used.

ElevenLabs voices fall under your ElevenLabs plan's terms.

## Piper fallback

The fallback voice is whatever `-v` the caller passes. For SkywarnPlus-NG
that's `audio.tts.voice`. To force a fallback voice regardless of the caller,
set `fallback_voice` in `/etc/asl-tts-ng.conf`.

`-v` can be a file name (`en_US-joe-medium.onnx`), or a name `asl-tts` 3.0
added: `male`, `female`, or an installed voice without `.onnx`. The fallback
gets that voice's file if it is in `/var/lib/piper-tts`, and otherwise `asl-tts`
uses its default voice, so the announcement is still heard. `-v custom` also
falls back to the default voice; to use your custom voice there, set
`fallback_voice = custom`.

Piper voices live in `/var/lib/piper-tts` as a `NAME.onnx` and
`NAME.onnx.json` pair. Medium-quality voices sound clearly better than the
stock `en_US-amy-low` and still render within a few seconds on a Raspberry
Pi 5.

### Download from the v1.0.0 revision

Download Piper voices from the **`v1.0.0` revision** of
[rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices), not
`main`. ASL3 ships Piper 1.2.0, and some voice files on `main` (amy-medium
and joe-medium, for example) now use multi-codepoint phonemes. Piper 1.2.0
crashes on them with `Phonemes must be one codepoint`.

```sh
V=en_US-joe-medium; B=https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/joe/medium
sudo curl -fL -o /var/lib/piper-tts/$V.onnx      $B/$V.onnx
sudo curl -fL -o /var/lib/piper-tts/$V.onnx.json $B/$V.onnx.json
echo "Testing the fallback voice." | piper --model /var/lib/piper-tts/$V.onnx --output_file /tmp/t.wav
```

## Licences

Check each Piper voice's licence in its `MODEL_CARD` on Hugging Face before
you broadcast with it.

`en_US-hfc_male-medium` is trained on the Hi-Fi CAPTAIN dataset, licensed
[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)
(non-commercial). Amateur radio is non-commercial by rule, so that's fine for
a ham node. If you need a voice without that restriction, these medium voices
are public domain or CC0, per their model cards:

- `en_US-kristin-medium`: female, public domain (LibriVox)
- `en_US-norman-medium`: male, public domain (LibriVox)
- `en_US-joe-medium`: male, CC0 (NabuCasa)
