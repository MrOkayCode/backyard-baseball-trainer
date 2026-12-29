# How it works

The game runs its scripts on an engine that keeps all script variables in one block of memory.
Addresses change every time the game starts, so the trainer searches for them.

## Finding the data (`finder.py`)

1. Find the process named `baseball 2001.exe`.
2. Search its memory for the player table, using values that never change: handedness, stance,
   height, gender and birthday (`rows` in `signatures.json`).
3. Search for the variable block, using variables that always hold the same number (`const`).
4. Find the engine's list of arrays, and check it against the two team line-ups.

`python finder.py --once` prints what it finds. It opens the game with read rights only.

## Changing it (`trainer.py`)

| Feature | What is written |
|---|---|
| Strikes, balls | one variable each |
| Outs | two variables: the outs, and the outs the game has already dealt with. Changing only the first makes the game call up a new batter |
| Infinite stamina | the fatigue of your nine players, set to 0 ten times a second |
| Special hits | the number of uses, the number of kinds held, and a flag that redraws the menu |
| Special pitches | slots 6 to 10 of your team's pitch list |
| Player stats | only the values you changed, for this game only |

Fast forward does four things between pitches:

- It skips the catcher's throw back to the pitcher, by setting the variable the game itself sets when
  Esc skips that throw.
- When you bat, it ends the computer pitcher's three-second wait, by setting its countdown to 0.
- If the only thing left to wait for is the announcer, it presses Esc in the game's window to cut him
  off. The game ignores Esc at that point, so the trainer clears the variable that blocks it and puts
  it back afterwards. This is the only time it sends the game a key.
- It lowers the game's frame time from 6 sixtieths of a second to 1, which speeds up the animations.

The game sets the frame time to 2 when a pitch starts, and the trainer takes that as the signal to
stop. If you turn it on during a pitch, it starts once the play is over.

The first two are room variables, which belong to the screen you are on. The trainer finds them by the
batting order, the batter's place in it and the pitcher, and checks those again before every write.

## Rules it follows

- Before it writes to an array, it checks that array's type and size.
- Strikes and outs stop at 2, balls at 3. The game only acts on a full count when a play ends.
- Count changes are refused while a play is being decided.
- Team features need exactly one human team.
- Every change is refused if the game's online variable is set.
