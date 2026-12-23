#!/usr/bin/env bash
# Starts the panel and the phone with your desktop session. User services only, no sudo.
#   autostart.sh install [phone-serial]   |   autostart.sh remove
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
config="${XDG_CONFIG_HOME:-$HOME/.config}"
units=(streamduck.service streamduck-phone.service)

case "${1:-}" in
install)
    if [[ -n "${2:-}" ]]; then
        mkdir -p "$config/streamduck"
        (umask 077 && printf '%s\n' "$2" >"$config/streamduck/phone-serial")
    elif [[ ! -s "$config/streamduck/phone-serial" ]]; then
        echo "Phone serial number required: autostart.sh install <serial>" >&2
        exit 1
    fi
    mkdir -p "$config/systemd/user"
    for unit in "${units[@]}"; do
        text=$(<"$root/systemd/$unit")
        printf '%s\n' "${text//@ROOT@/"$root"}" >"$config/systemd/user/$unit"
    done
    systemctl --user daemon-reload
    systemctl --user enable --now "${units[@]}"
    ;;
remove)
    systemctl --user disable --now "${units[@]}"
    for unit in "${units[@]}"; do rm -f "$config/systemd/user/$unit"; done
    systemctl --user daemon-reload
    ;;
*)
    echo "Usage: autostart.sh install [serial] | remove" >&2
    exit 2
    ;;
esac
