# Sound pack for saytime-weather-rb

[saytime-weather-rb](https://github.com/hardenedpenguin/saytime_weather_rb)
builds the hourly time and weather from stock word clips
(`digits/7.ulaw`, `wx/cloudy.ulaw`, ...), not live TTS. `build-soundpack`
records those words in your ElevenLabs voice, so the hourly announcement
matches the alerts.

## Build the pack

```sh
sudo asl-tts-ng build-soundpack --dry-run    # list clips and a credit estimate
sudo asl-tts-ng build-soundpack
```

It copies `digits/`, `letters/`, `silence/`, `wx/`, `rpt/` and the top-level
`hours.ulaw` from `/usr/share/asterisk/sounds/en` into
`/var/lib/asl-tts-ng/sounds/en`. Then it re-records about 160 words there:
about 1,200 characters, so roughly 600 credits once with the default model.
Re-runs only record what changed.

**The stock files are never modified.** Clips it doesn't re-record keep the
stock recording. The pack's clips come out about 3 to 4 dB quieter than the
stock clips, matching the ElevenLabs and Piper alert audio.

Options: `--source DIR`, `--dest DIR`, `--voice VOICE_ID`, `--dry-run` and
`--force` (re-record everything).

## Use it with saytime

saytime.rb has its own `--sound-dir` option. These steps set up the hourly
announcement and an optional DTMF command. Replace `LAT,LON` with your
location and `NODE` with your node number.

### 1. A wrapper script

Cron and DTMF both run one small wrapper, so the options live in one place.
Create `/usr/local/bin/saytime-asl-tts-ng`:

```sh
#!/bin/sh
exec /usr/sbin/saytime.rb -l LAT,LON -n NODE -u -m playback \
    --sound-dir=/var/lib/asl-tts-ng/sounds/en "$@"
```

```sh
sudo chmod 0755 /usr/local/bin/saytime-asl-tts-ng
saytime-asl-tts-ng --dry-run
```

`--dry-run` shows what a run would play. Check that nothing still comes from
the stock directory.

### 2. A cron line

Create `/etc/cron.d/saytime-asl-tts-ng` to announce at the top of each hour:

```
0 * * * * asterisk /usr/local/bin/saytime-asl-tts-ng
```

If saytime-weather-rb installed its own cron entry, disable it so the hour
isn't announced twice.

### 3. An optional DTMF function

Add the command in a custom rpt include rather than editing the stock
`rpt.conf`. ASL3's `rpt.conf` pulls in `/etc/asterisk/custom/rpt/*.conf` near
the end. Create, for example, `/etc/asterisk/custom/rpt/saytime.conf`:

```ini
[functions](+)
88 = cmd,/usr/local/bin/saytime-asl-tts-ng
```

`[functions](+)` appends to the existing `[functions]` stanza instead of
replacing it, so every other DTMF function keeps working. Then `*88` plays
the time and weather. Pick any code that isn't already used, and define it
once only: don't also add it to `rpt.conf`.

If SkywarnPlus-NG is installed, it ships a `functions-skydescribe` template.
You can inherit it in the same stanza:

```ini
[functions](+,functions-skydescribe)
88 = cmd,/usr/local/bin/saytime-asl-tts-ng
```

Then restart Asterisk: `sudo systemctl restart asterisk`.

### 4. Set saytime_play_delay

saytime deletes its combined announcement file `saytime_play_delay` seconds
after it asks Asterisk to play it (5 by default). If Asterisk is slow to get
to it (another announcement is queued, an alert is playing, or storage is
slow), the file is gone before Asterisk opens it, and nothing plays. If the
command runs but nothing is heard, this is almost always why.

Add this to the `[weather]` section of `/etc/asterisk/local/weather.ini`:

```ini
saytime_play_delay = 60
```

## Change or remove the pack

To rebuild in a new voice, change `voice_id` and run
`sudo asl-tts-ng build-soundpack --force`.

To go back to the stock voice, remove `--sound-dir` from the wrapper.
