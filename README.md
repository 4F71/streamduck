# streamduck

[![checks](https://github.com/4F71/streamduck/actions/workflows/checks.yml/badge.svg)](https://github.com/4F71/streamduck/actions/workflows/checks.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.14](https://img.shields.io/badge/python-3.14-blue.svg)
![Linux, GNOME](https://img.shields.io/badge/linux-GNOME-orange.svg)

Turn an old Android phone into a control panel that sits next to your Linux desktop. The phone connects over USB and only shows the panel; everything runs on the computer.

![Home screen: current song, free RAM, clock and ten shortcuts](docs/screenshots/home.webp)

*This is my own setup. A fresh install starts with Firefox, Text Editor, KeePassXC, Geary and Calculator, and you can change all five.*

## Why

I wanted to see my free RAM and control Spotify without leaving the window I was working in. An old phone already has a good touchscreen, so I put one back to work instead of buying another gadget.

## Features

### Spotify with live lyrics

Lyrics follow the song word by word, with an optional translation under each line and the name of the language it came from. The glow behind every screen takes its colors from the album cover and moves with the beat.

![Lyrics with a translation under each line](docs/screenshots/lyrics.webp)

### Word book

Swipe the lyrics to read ahead or look back. They return to the line being sung a few seconds later. If no lyrics turn up for 45 seconds, the panel goes back to the home screen.

Tap a word in the lyrics to save it with its meaning. It comes back later as a spaced-repetition card.

![Word card showing the word, its meaning and the line it came from](docs/screenshots/word-card.webp)

### System

Free RAM, the programs using the most memory, CPU, GPU, disk, network and running Docker containers.

![System screen](docs/screenshots/system.webp)

### GitHub and git

Your contribution calendar, repositories, issues, pull requests and Actions runs. For repositories on the computer you can also stage, commit, pull and push; commits and pushes ask first.

![GitHub screen with the contribution calendar and streaks](docs/screenshots/github.webp)

### Clock

Five clock faces and a 25/5 focus timer.

![Analog clock face](docs/screenshots/clock.webp)

One tap also opens five programs of your choice, your projects folder and a terminal.

*The songs, repositories and numbers in the screenshots are made up.*

## How it works

A small Python server (aiohttp) runs as a user service on the computer. The phone opens its page through `adb reverse`, so no network is involved. Live data arrives as server-sent events, and every tap is a POST request naming one allowed action. Nothing is measured while no phone is connected.

## Requirements

- A Linux desktop running GNOME, developed on Ubuntu 26.04. Opening, focusing and minimizing windows rely on GNOME; other desktops are untested.
- [uv](https://docs.astral.sh/uv/), which downloads Python 3.14 if you do not have it
- A phone with Android 10 or later, and `adb` on the computer
- Optional: `gh` for GitHub, PipeWire tools for the beat, `nvidia-smi` for the GPU, a free DeepL API key for translations

## Getting started

```bash
git clone https://github.com/4F71/streamduck.git
cd streamduck
uv sync
uv run streamduck          # http://localhost:8420
```

Connect the phone with USB debugging turned on and forward the port. It must be the same on both sides:

```bash
adb reverse tcp:8420 tcp:8420
```

Open `http://localhost:8420` on the phone, or install the full-screen app. Building it needs the Android SDK and a JDK, but not Gradle:

```bash
./android/build.sh
adb install -r android/build/streamduck.apk
```

Create a one-time code on the computer to pair the phone:

```bash
uv run streamduck pair
```

To start the panel when you log in (a user service, no `sudo`):

```bash
./scripts/autostart.sh install <phone-serial>
./scripts/autostart.sh remove   # undo
```

## Configuration

| What | How |
|---|---|
| The five programs on the home screen | The list in `src/streamduck/apps.py`; add more with `uv run streamduck programs` |
| The folder that holds your repositories | `STREAMDUCK_WORKSPACE` (default `~/Projects`) |
| Projects on the Projects screen | `uv run streamduck projects` |
| DeepL key for lyrics translation | `uv run streamduck deepl` |
| Translation language | `STREAMDUCK_TRANSLATE_TO`, a DeepL code such as `ES` or `DE` (default: your desktop language) |
| PIN for changes on GitHub | `uv run streamduck pin` |
| Paired phones | `uv run streamduck devices`; `revoke` removes them all |
| Port | `STREAMDUCK_PORT` (default 8420). The phone app always opens 8420, so change `PANEL` in `MainActivity.java` too |

The Firefox button expects Ubuntu's snap package (`firefox_firefox`). If you use another package, change its desktop ID in `apps.py`.

Pressing the button of a running program closes it. If that would lose work in an X11 or XWayland program, set its `window_class` and the button will minimize the window instead.

## Security and privacy

- The server listens only on `127.0.0.1`. There is no option to expose it to the network.
- Every phone is paired with a one-time code. It never sends commands, only the name of an action defined on the computer.
- GitHub and DeepL credentials stay on the computer.
- There is no code for deleting files, force-pushing, removing Docker containers or running `sudo`.
- Beat detection reads only Spotify's audio output. It stores no audio and never touches the microphone.

What leaves your computer:

- Song details go to [LRCLIB](https://lrclib.net) to find lyrics, and cover art is downloaded from Spotify.
- The GitHub screen uses the GitHub API through your `gh` session.
- If you turn on translation, the lyrics go to DeepL. If you save a word, that word and the lines around it do too.

## Development

```bash
uv run pytest
uv run ruff check
```

The interface is plain HTML, CSS and JavaScript with no build step. It supports the old WebView (80) found on many phones, so avoid `inset`, flex `gap` and `?.`.

## License and credits

[MIT](LICENSE)

Most icons come from [Phosphor Icons](https://phosphoricons.com) (MIT, see `src/streamduck/web/icon/LICENSE.txt`). The padlock, folder and duck were drawn for this project. The font license is in `src/streamduck/web/font/OFL.txt`. Logos and product names in the interface and screenshots belong to their owners. streamduck is not affiliated with Anthropic, DeepL, Elgato, GitHub, Google, KeePassXC, LRCLIB or Spotify.
