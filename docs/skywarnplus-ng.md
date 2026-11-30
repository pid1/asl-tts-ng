# SkywarnPlus-NG

[SkywarnPlus-NG](https://github.com/hardenedpenguin/SkywarnPlus-NG) already
supports `asl-tts`. Point it at asl-tts-ng instead. Only
`audio.tts.asl_tts_binary` changes.

Leave `audio.tts.voice` as a Piper voice, such as
`en_US-hfc_male-medium.onnx` (see [Voices](voices.md)). SkywarnPlus-NG checks
that the file exists in `/var/lib/piper-tts` and passes it as `-v`, which is
the voice the fallback uses. The ElevenLabs voice comes from `voice_id` in
`/etc/asl-tts-ng.conf`.

```yaml
audio:
  tts:
    engine: asl-tts
    voice: en_US-hfc_male-medium.onnx    # Piper voice, used for fallback
    asl_tts_binary: /usr/local/bin/asl-tts-ng
    output_format: ulaw
```

Then run `sudo systemctl restart skywarnplus-ng`.

To go back to stock, set `asl_tts_binary: asl-tts` and restart.

## Timing

SkywarnPlus-NG allows 180 seconds for each TTS call. asl-tts-ng gives
ElevenLabs at most `timeout` seconds (15 by default) before it hands over to
Piper, so a fallback still has plenty of time.

## Cost

Alert titles and all-clears repeat and come from the cache for free. Long
SkyDescribe descriptions are the expensive part: about 750 credits for 1,500
characters with the default model. See
[Credits and cost](configuration.md#credits-and-cost).

## Licensing

SkywarnPlus-NG is GPLv3. asl-tts-ng is a separate program that it runs as an
external command, exactly as it runs the stock `asl-tts`. asl-tts-ng contains
no SkywarnPlus-NG code, and SkywarnPlus-NG is not modified.
