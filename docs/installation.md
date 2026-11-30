# Installation

asl-tts-ng runs on an AllStarLink 3 node. It needs the stock `asl-tts`
package (it is the fallback), Python 3, and an ElevenLabs API key.

## Install

On the node:

```sh
git clone https://github.com/pid1/asl-tts-ng && cd asl-tts-ng
sudo ./install.sh
sudoedit /etc/asl-tts-ng.conf      # paste your api_key, optionally pick a voice_id
asl-tts-ng check-config
```

`install.sh` does three things, and is safe to re-run:

- installs the program as `/usr/local/bin/asl-tts-ng`;
- creates `/etc/asl-tts-ng.conf` (root:asterisk, 0640) from
  `asl-tts-ng.conf.example` if it doesn't exist. An existing config is never
  overwritten; only its owner and mode are reset to root:asterisk 0640;
- creates the cache directory `/var/cache/asl-tts-ng` (asterisk:asterisk,
  2775).

It never touches `/usr/bin/asl-tts` or any file a package owns. Set `PREFIX`
to install somewhere other than `/usr/local`.

To update, `git pull` and run `sudo ./install.sh` again.

## API key permissions

Create the key at <https://elevenlabs.io/app/settings/api-keys>. A restricted
key is a good idea. It needs:

| permission | needed for |
|---|---|
| **Text to Speech** | all speech. Without it every request gets HTTP 401 `missing_permissions` and falls back to Piper |
| Voices: Read | `list-voices` |
| User: Read | `usage` (credit balance) |

You can also set a monthly credit limit on the key itself. When it's reached,
the API refuses requests and announcements fall back to Piper.

## Try it

Run it as root or asterisk, like `asl-tts`. Replace `123456` with your node
number.

```sh
sudo -u asterisk asl-tts-ng -n 123456 -t "This is a test." -f /tmp/test
ls -l /tmp/test.ul                                    # 8 kHz mono mu-law
sudo -u asterisk asl-tts-ng -n 123456 -t "This is a test."   # plays on the node
journalctl -t asl-tts-ng -n 20                        # what it did
```

## Other commands

```sh
asl-tts-ng list-voices              # your voices and the premade ones
asl-tts-ng list-voices george       # search by name
asl-tts-ng usage                    # credits used and left, reset date
asl-tts-ng cache-clear              # empty the cache
asl-tts-ng check-config             # show the settings in effect
asl-tts-ng build-soundpack --help   # see soundpack.md
```

These read the key from the config, so run them with `sudo` or as asterisk.

## Upgrading from asl-tts-elevenlabs

asl-tts-ng was called asl-tts-elevenlabs before its public release. Nothing
reads the old names, so move things by hand:

| old | new |
|---|---|
| `/usr/local/bin/asl-tts-elevenlabs` | `/usr/local/bin/asl-tts-ng` |
| `/etc/asl-tts-elevenlabs.conf` | `/etc/asl-tts-ng.conf` |
| `/var/cache/asl-tts-elevenlabs` | `/var/cache/asl-tts-ng` |
| `/var/lib/asl-tts-elevenlabs/sounds/en` | `/var/lib/asl-tts-ng/sounds/en` |
| `ASL_TTS_ELEVENLABS_<KEY>`, `ASL_TTS_ELEVENLABS_CONFIG` | `ASL_TTS_NG_<KEY>`, `ASL_TTS_NG_CONFIG` |
| `journalctl -t asl-tts-elevenlabs` | `journalctl -t asl-tts-ng` |

`ELEVENLABS_API_KEY` is unchanged.

1. Run `sudo ./install.sh` from the new checkout.
2. Copy your settings: `sudo cp -p /etc/asl-tts-elevenlabs.conf /etc/asl-tts-ng.conf`,
   then `sudo ./install.sh` again to reset its mode. If it sets `cache_dir`,
   change it to `/var/cache/asl-tts-ng`.
3. Optionally keep the cache: `sudo cp -a /var/cache/asl-tts-elevenlabs/. /var/cache/asl-tts-ng/`.
4. Move the sound pack:
   `sudo mv /var/lib/asl-tts-elevenlabs /var/lib/asl-tts-ng`.
5. Point every caller at the new paths: SkywarnPlus-NG's `asl_tts_binary`,
   any saytime wrapper's `--sound-dir`, cron files and DTMF functions.
6. Check with `asl-tts-ng check-config` and a test call, then remove the old
   program, config and cache.
