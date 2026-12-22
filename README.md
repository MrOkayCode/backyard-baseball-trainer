# Backyard Baseball Trainer

An unofficial, open-source trainer for the Windows game **Backyard Baseball 2001**
(sold on Steam as *Backyard Baseball '01*). For offline games only.

![The trainer window](docs/screenshot.png)

## What it does

- Change the strikes, balls and outs, with buttons or hotkeys
- Keep your whole team's stamina full
- Add special hits and special pitches
- Edit the stats of any player in the current game

| Hotkey | Effect |
|---|---|
| Ctrl+Up / Ctrl+Down | one strike more / fewer |
| Ctrl+Right / Ctrl+Left | one out more / fewer |

A high beep means up, a middle beep means down, and a low beep means the change was refused.
While the trainer is open, these keys belong to it in every program.

## Get it

**The easy way.** Download `BackyardBaseballTrainer.exe` from the Releases page and run it.
Nothing is installed; delete the file to remove it. (While open, it unpacks itself to a temporary
folder, which it clears when you close it.)

**From source.** Install [Python](https://www.python.org/downloads/) 3.10 or newer for Windows,
download this repository, and run `python trainer.py`. No other packages are needed.

Start the trainer before or after the game. It connects once you are on the field.

## Is it safe?

You should not have to take my word for it.

- **It only opens one program.** It looks for a process named exactly `baseball 2001.exe`,
  reads its memory, and writes to it when you ask for a change.
- **It never changes the game's files or your saves.** Stat edits last for the current game.
- **It does not use the internet**, and it does not ask for administrator rights.
- **The code is short.** `trainer.py` is the program, `finder.py` finds the game's data,
  and `xp.py` draws the window.

### Warnings you may see

The .exe is not code-signed, so Windows may say it is from an unknown publisher. Some antivirus
programs may also flag it: it edits another program's memory, and it is packed with PyInstaller,
which malware also uses. If you are not comfortable with that, run it from source.

### Check your download

GitHub builds each release from the code in this repository. With the
[GitHub CLI](https://cli.github.com/) you can confirm a file came from here:

    gh attestation verify BackyardBaseballTrainer.exe --repo MrOkayCode/backyard-baseball-trainer

Or compare its checksum with `SHA256SUMS.txt` on the release page, in PowerShell:

    Get-FileHash BackyardBaseballTrainer.exe

These show where the file came from. The source code shows what it does.

## Known limits

- It has been tested on one copy of the game so far, and not yet on a standard Steam install.
  Please open an issue to say whether yours works.
- The .exe has been tested against a stand-in for the game, but not yet on the real game.
- It refuses to make changes when it detects an online game. That check comes from reading the
  game's scripts and has not been confirmed in a real online match. Please do not use the
  trainer online.
- The original CD version, ScummVM and other Backyard games are not supported.

## Development

    python tests/test_trainer.py

This runs the trainer against `tests/fake_game.py`, a stand-in for the game's memory, so you do
not need the game. To build the .exe:

    python -m pip install -r requirements-build.txt
    pyinstaller --noconfirm trainer.spec

[docs/how-it-works.md](docs/how-it-works.md) explains how the game's data is found and changed.

## Licence and credits

[MIT](LICENSE). This is a fan project. It is not affiliated with or endorsed by the owners of
Backyard Baseball, and it contains no game files. `signatures.json` holds the character names
and the few fixed values needed to recognise the game's data in memory.
