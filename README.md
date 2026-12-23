# Backyard Baseball Trainer

*apologies for the very Claude vernacular*

An unofficial, open-source trainer for the Windows game **Backyard Baseball 2001**
(sold on Steam as *Backyard Baseball '01*). For offline games only.

![The trainer window](docs/screenshot.png)

## What it does

- Change strikes, balls and outs, with buttons or hotkeys
- Keep your whole team's stamina full
- Add special hits and special pitches
- Edit any player's stats for the current game

| Hotkey | Effect |
|---|---|
| Ctrl+Up / Ctrl+Down | one strike more / fewer |
| Ctrl+Right / Ctrl+Left | one out more / fewer |

High beep: up. Middle beep: down. Low beep: change refused.
These keys belong to the trainer in every program while it is open.

## Get it

**The easy way.** Download `BackyardBaseballTrainer.exe` from the Releases page and run it.
Nothing is installed; delete the file to remove it. (It unpacks to a temporary folder while open.)

**From source.** Install [Python](https://www.python.org/downloads/) 3.10 or newer for Windows,
download this repository, and run `python trainer.py`. Nothing else is needed.

Start it before or after the game. It connects once you are on the field.

## Is it safe?

You don't have to take my word for it.

- **It only opens one program.** It looks for a process named exactly `baseball 2001.exe`,
  reads its memory, and writes only the changes you ask for.
- **It never changes the game's files or your saves.** Stat edits last for the current game.
- **It does not use the internet** or ask for administrator rights.
- **The code is short.** `trainer.py` is the program, `finder.py` finds the data, `xp.py` draws
  the window.

### Warnings you may see

The .exe is not code-signed, so Windows may say it is from an unknown publisher. Antivirus
programs may also flag it: it edits another program's memory and is packed with PyInstaller,
which malware also uses. If that bothers you, run it from source.

### Check your download

GitHub builds each release from this code. To confirm that, use the
[GitHub CLI](https://cli.github.com/):

    gh attestation verify BackyardBaseballTrainer.exe --repo MrOkayCode/backyard-baseball-trainer

Or compare its checksum with the release's `SHA256SUMS.txt`, in PowerShell:

    Get-FileHash BackyardBaseballTrainer.exe

These show where the file came from. The source code shows what it does.

## Known limits

- It has been tested on one copy of the game, not yet on a standard Steam install.
  Please open an issue if you try one.
- The .exe has only been tested against a stand-in, not yet on the real game.
- It refuses to make changes when it detects an online game. That check has not been
  confirmed in a real online match, so please do not use the trainer online.
- The original CD version, ScummVM and other Backyard games are not supported.

## Development

    python tests/test_trainer.py

This runs the trainer against a stand-in for the game, so you do not need the real one. To build
the .exe:

    python -m pip install -r requirements-build.txt
    pyinstaller --noconfirm trainer.spec

[docs/how-it-works.md](docs/how-it-works.md) explains how the game's data is found and changed.

## Licence and credits

[MIT](LICENSE). This is a fan project, not affiliated with or endorsed by the owners of Backyard
Baseball. It contains no game files; `signatures.json` holds character names and the few fixed
values needed to recognise the game's data.
