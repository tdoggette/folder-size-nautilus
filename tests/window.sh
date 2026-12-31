#!/bin/bash
# Checks in a real Nautilus, on a virtual screen, that sizes stay right while things change:
# "changes" in benchmark/session.sh. Takes about 100 seconds. Not as root. Needs nautilus and its
# bindings, xvfb, xdotool and dbus-run-session.
set -u
HERE=$(cd "$(dirname "$0")/../benchmark" && pwd)
. "$HERE/products.sh"
product folder-size-nautilus
export PRODUCT=folder-size-nautilus COLUMN ATTRIBUTE DISK=- DEVICE=- SET=live KIND=changes \
    SECONDS_=0 COUNT=0 NUMBER=$((2000 + RANDOM % 1000)) FOLDER
FOLDER=$(mktemp -d /dev/shm/live-XXXXXX) || exit   # in memory, as a container's own disk isn't measured
home=/tmp/home/$PRODUCT-probe
trap 'rm -rf "$FOLDER" "$home" "/tmp/run$NUMBER"' EXIT
extensions=$home/.local/share/nautilus-python/extensions
mkdir -p "$extensions" && cp "$FILES" "$HERE/probe.py" "$extensions/" || exit
# Not into a pipe: in Fedora something that GNOME starts goes on for ever, and would keep it open.
timeout 200 bash "$HERE/session.sh" > "$home/output" 2>&1
result=$(grep "^$PRODUCT " "$home/output")
echo "$result"
[ "$(grep -c ' ok: ' <<< "$result")" = "$(grep -c '; expect ' "$HERE/session.sh")" ] &&
    ! grep -q 'WRONG\|error' <<< "$result"
