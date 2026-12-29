# Backyard Baseball Trainer

*apologies for the very Claude vernacular*

Trainer for Backyard Baseball 2001 (the Steam one, *Backyard Baseball '01*). Windows only, offline games only.

![screenshot](docs/screenshot.png)

## Features

- Change strikes, balls and outs mid-game
- Infinite stamina for your team
- Give yourself special hits and pitches (Aluminum Power, Fireball, etc.)
- Edit any player's stats. Yes, you can give everyone 100 power, or max out your whole team with one button. There's a checkbox that lets running, power, contact and arm go up to 255, which is as dumb as it sounds
- Fast forward past the boring parts between pitches, like the catcher throwing the ball back
- Looks like Windows XP

## Download

Grab the exe from [Releases](../../releases) and run it. No install.

Or run it from source with Python 3.10+, no dependencies:

```
git clone https://github.com/MrOkayCode/backyard-baseball-trainer
cd backyard-baseball-trainer
python trainer.py
```

It hooks in once you're on the field, so it doesn't matter if you open the game or the trainer first.

## Hotkeys

| Keys | |
|---|---|
| Ctrl+Up / Ctrl+Down | strikes +1 / -1 |
| Ctrl+Right / Ctrl+Left | outs +1 / -1 |
| Ctrl+Space | fast forward on / off |

These are global, so they won't work in your other programs while the trainer is open. To change them, edit `HOTKEYS` at the top of `trainer.py`.

Fast forward turns itself off when the next pitch starts, so you can just tap it after each pitch. It never speeds up the pitch or the play. If the announcer is holding things up, it cuts him off.

A low beep means it didn't work, usually because a play is still going. You can turn the beeps off in the options. That gets saved to a small `trainer-settings.json` next to the trainer.

## Is this a virus?

No, but Windows will probably complain because the exe isn't signed. Your antivirus might too, since it's a PyInstaller exe that messes with another program's memory (which is what a trainer is).

It only touches `baseball 2001.exe`, doesn't go online, doesn't need admin, and doesn't modify your game files or saves. The code's all here if you want to check, and you can always skip the exe and run the Python version.

The release exe is built by GitHub Actions, not on my PC. If you have the GitHub CLI you can verify that:

```
gh attestation verify BackyardBaseballTrainer.exe --repo MrOkayCode/backyard-baseball-trainer
```

## Known issues

- Not tested on a regular Steam install yet. If you try it, open an issue and let me know if it works
- It's supposed to turn itself off in online games, but that's untested. Don't use it online, don't be that guy
- Doesn't work with the old CD version, ScummVM, or the other Backyard games
- Stat edits only last for the current game

## Building

```
pip install -r requirements-build.txt
pyinstaller --noconfirm trainer.spec
```

You can run the tests without the game: `python tests/test_trainer.py`

If you're curious how it finds everything in memory, see [how-it-works.md](docs/how-it-works.md).

## License

MIT. Fan project, not affiliated with whoever owns Backyard Baseball these days. No game files included.
