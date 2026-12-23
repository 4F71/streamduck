#!/usr/bin/env bash
# Wakes the phone and puts it to sleep together with the computer.
#   phone.sh watch  On every cable connection, forward the port, wake the screen, open the panel.
#   phone.sh sleep  Turn the screen off so the phone can sleep.
# The serial number is kept out of the repository: ~/.config/streamduck/phone-serial
set -u

SERIAL_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/streamduck/phone-serial"
PORT="${STREAMDUCK_PORT:-8420}"
ACTIVITY="local.streamduck/.MainActivity"
SETTLE_SECONDS=2

serial=$(tr -d '[:space:]' 2>/dev/null <"$SERIAL_FILE") || true
if [[ -z "${serial:-}" ]]; then
    echo "No phone serial number in $SERIAL_FILE" >&2
    exit 1
fi

phone() { adb -s "$serial" "$@"; }

# Runs adb in the background, so that a stop signal is handled while it waits.
await() {
    phone "$1" &
    child=$!
    wait "$child"
}

wake() {
    phone reverse "tcp:$PORT" "tcp:$PORT" >/dev/null &&
        phone shell "input keyevent KEYCODE_WAKEUP; wm dismiss-keyguard; am start -n $ACTIVITY" >/dev/null
}

case "${1:-}" in
watch)
    child=""
    trap '[[ -n "$child" ]] && kill "$child" 2>/dev/null; exit 0' TERM INT
    while true; do
        if await wait-for-usb-device && wake; then
            await wait-for-usb-disconnect
        fi
        sleep "$SETTLE_SECONDS" # Keeps a loose cable or a lasting error from spinning the loop.
    done
    ;;
sleep)
    [[ "$(timeout 5 adb -s "$serial" get-state 2>/dev/null)" == device ]] || exit 0
    timeout 5 adb -s "$serial" shell input keyevent KEYCODE_SLEEP
    ;;
*)
    echo "Usage: phone.sh watch|sleep" >&2
    exit 2
    ;;
esac
