#!/bin/sh
# Install asl-tts-ng on an AllStarLink 3 node. Run as root from the repo.
# Safe to re-run: it never overwrites an existing config file.
set -eu

PREFIX="${PREFIX:-/usr/local}"
CONF=/etc/asl-tts-ng.conf
CACHE=/var/cache/asl-tts-ng
HERE="$(cd "$(dirname "$0")" && pwd)"

if [ "$(id -u)" -ne 0 ]; then
	echo "run as root (sudo $0)" >&2
	exit 1
fi

install -m 0755 "$HERE/asl_tts_ng.py" "$PREFIX/bin/asl-tts-ng"
echo "installed $PREFIX/bin/asl-tts-ng"

if [ ! -e "$CONF" ]; then
	install -m 0640 -o root -g asterisk "$HERE/asl-tts-ng.conf.example" "$CONF"
	echo "created $CONF (add your api_key)"
else
	chown root:asterisk "$CONF"
	chmod 0640 "$CONF"
	echo "kept existing $CONF"
fi

install -d -m 2775 -o asterisk -g asterisk "$CACHE"
echo "cache at $CACHE"

"$PREFIX/bin/asl-tts-ng" check-config || true
