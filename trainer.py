"""Backyard Baseball 2001 trainer: count, stamina, specials and player stats.

    python trainer.py

Start it before or after the game; it connects by itself once you are on the
field. Hotkeys work while the game has focus. Offline games only.
"""
import argparse, ctypes, json, os, queue, struct, sys, threading, winsound
import tkinter as tk
from tkinter import ttk
from ctypes import wintypes as wt
import finder as F
import xp

VERSION = '1.1.0'
# Created next to the program the first time you change an option
SETTINGS = os.path.join(os.path.dirname(os.path.abspath(sys.executable if getattr(sys, 'frozen', False) else __file__)),
                        'trainer-settings.json')

CTRL, SHIFT, NOREPEAT = 0x0002, 0x0004, 0x4000
# (modifier, virtual key, label, what, change) -- edit here to change hotkeys
HOTKEYS = [
    (CTRL, 0x26, 'Ctrl+Up', 'strikes', +1),
    (CTRL, 0x28, 'Ctrl+Down', 'strikes', -1),
    (CTRL, 0x27, 'Ctrl+Right', 'outs', +1),
    (CTRL, 0x25, 'Ctrl+Left', 'outs', -1),
    (CTRL, 0x20, 'Ctrl+Space', 'speed', 0),
]
COUNTS = {'strikes': (F.STRIKES, 2), 'outs': (F.OUTS, 2), 'balls': (F.BALLS, 3)}  # variable, highest value
ONLINE = 399
# Time per frame, in 1/60 s. On the field the game uses 6, and 2 from the start
# of a pitch until the play is over. 0 would crash it: scripts divide by this.
FRAME_TIME, NORMAL, PITCH, FAST = 2, 6, 2, 1
# Room variables: a second block, used by the scripts of the screen you are on.
# These are the field's. SKIP_THROW is what the game itself sets when Esc skips
# the catcher's throw; PITCH_WAIT counts down to the computer's next pitch.
BALL, SWING, ORDER, SPOT, PITCHER, PITCH_WAIT, BATTER_READY, PITCHER_READY, SKIP_THROW = 4, 5, 6, 7, 8, 13, 17, 25, 54
FIELDING_CONTROL = 443            # 1 = local player, 2 = computer
# Speech holds up the next pitch. Esc cuts it off only while KEYS_ON is 0.
SPEECH_QUEUE, PITCH_DONE, KEYS_ON = 38, 39, 51      # room variables
SPEECH = 323                      # script that is talking, 0 = nobody
# Outs the game has already dealt with. After each pitch, if this differs from
# OUTS, the game assumes the batter was put out and brings up the next one.
OUTS_HANDLED = 311
MENU_FLAG = 415                   # -1 = redraw the batting menu after this pitch
BATTING_CONTROL = 442             # 1 = the batting side is the local player
FATIGUE = 31                      # column of the stats table
BYTE, INT16 = 3, 5                # engine array types
# Array variable: (type, last column, last row), checked before every write
SHAPES = {261: (BYTE, 36, 273), 319: (INT16, 10, 1), 413: (INT16, 4, 1)}
HITS = {1: 'Aluminum Power', 2: 'Screaming Line Drive', 3: 'Undergrounder', 4: 'Crazy Bunt'}
PITCHES = {18: 'Corkscrew', 19: 'Zigzag', 20: 'Big Freeze', 21: 'Fireball', 22: 'Spitball',
           23: 'Crazyball', 24: 'Slo-Mo', 25: 'Elevator', 26: 'Juice Box'}
# Editable columns of the stats table, 0-100 in the normal game
RATINGS = {4: 'Running', 7: 'Power', 8: 'Contact', 9: 'Vision', 5: 'Arm', 6: 'Throwing',
           3: 'Coordination', 1: 'Stamina', 2: 'Intelligence', 10: 'Attention', 12: 'Aggression'}
ACCURACY = {14: 'Heat', 15: 'Slowball', 16: 'Left Hook', 17: 'Right Hook',
            **{n: t for n, t in PITCHES.items() if n < 26}}
# Running, power, contact and arm: the game does not cap these, so more than 100 has an effect
UNCAPPED, BYTE_MAX = (4, 7, 8, 5), 255
SLOTS = range(6, 11)              # special-pitch slots; 1-5 are the regular pitches

F.k32.WriteProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                     ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]


def highest(column, beyond):
    return BYTE_MAX if beyond and column in UNCAPPED else 100


def press_esc(pid):
    """Send Esc to the windows of that process only."""
    u = ctypes.WinDLL('user32')
    u.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    u.IsWindowVisible.argtypes = [wt.HWND]

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def each(h, _):
        owner = wt.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(owner))
        if owner.value == pid and u.IsWindowVisible(h):
            u.PostMessageW(h, 0x0100, 0x1B, 0x00010001)      # key down
            u.PostMessageW(h, 0x0101, 0x1B, 0xC0010001)      # key up
        return True
    u.EnumWindows(each, 0)


class RWMem(F.Mem):
    RIGHTS = F.QUERY | F.READ | 0x0008 | 0x0020     # + VM_OPERATION, VM_WRITE

    def write(self, addr, data):
        n = ctypes.c_size_t()
        return bool(F.k32.WriteProcessMemory(self.h, addr, data, len(data), ctypes.byref(n))) and n.value == len(data)

    def close(self):
        F.k32.CloseHandle(self.h)


class Session:
    """Connection to one running game."""
    def __init__(self, pid):
        self.mem = RWMem(pid)
        self.fast, self.pace = False, None      # pace: the game's own frame time
        self.room = None          # address of the field's room variables
        self.pid, self.keys_off, self.esc_wait = pid, False, 0
        self.edits = {}           # player -> {column: (value before, value written)}
        try:
            snap = self.mem.snapshot()
            stats = F.find_stats(self.mem, snap)
            for _, g, w in F.find_globals(self.mem, snap):
                arr = F.find_arrays(self.mem, snap, g, w, stats)
                if arr:
                    self.game = F.Game(self.mem, g, w, arr['stats'], arr['width'], arr)
                    self.find_room(snap)
                    return
            raise LookupError('Game found. Waiting for you to get on the field...')
        except BaseException:
            self.mem.close()
            raise

    def state(self):
        """Current values. Raises EOFError if the variables are no longer there."""
        if any(self.game.var(n) != F.CONST[n] for n in (29, 30, 31)):
            raise EOFError
        try:
            return F.state(self.game)
        except TypeError:
            raise EOFError

    def put(self, num, value):
        fmt = {2: '<h', 4: '<i'}[self.game.gw]
        return self.mem.write(self.game.g + num * self.game.gw, struct.pack(fmt, value))

    def bump(self, what, change):
        """Change a count by one. Returns (ok, message)."""
        now = self.state()[what]
        num, top = COUNTS[what]
        if self.game.var(ONLINE):
            return False, 'Online game: changes are off'
        if not 0 <= now <= top or (what == 'outs' and self.game.var(OUTS_HANDLED) != now):
            return False, f'{what.capitalize()}: a play is being decided, try again'
        new = now + change
        if not 0 <= new <= top:
            return False, f'{what.capitalize()} already at {now}'
        if what == 'outs' and not self.put(OUTS_HANDLED, new):
            return False, 'Windows refused the change'
        if not self.put(num, new):
            if what == 'outs':
                self.put(OUTS_HANDLED, now)
            return False, 'Windows refused the change'
        return True, f'{what.capitalize()}: {now} -> {new}'


    # --- speed ----------------------------------------------------------------
    def lineup_spot(self):
        """What the room variables must say now: (batting order id, spot, pitcher), or None."""
        bat = self.game.var(F.BAT_TEAM)
        teams, pitching = self.game.array(self.game.var(310)), self.checked(319)
        if bat not in (0, 1) or not teams or not pitching or self.game.gw != 4:
            return None
        order = self.mem.ints(teams + bat * 36 + 5 * 4, 1)
        at = order and self.game.array(order[0])
        width = at and {(BYTE,): 1, (INT16,): 2, (6,): 4}.get(self.mem.ints(at - self.game.arr['header'], 1))
        spots = width and self.mem.ints(at, 9, width)
        batter = self.game.var(F.BATTER)
        if not spots or batter not in spots:
            return None
        return order[0], spots.index(batter), self.mem.ints(pitching + (1 - bat) * 22, 1, 2)[0]

    def room_vars(self, at):
        """The first room variables, or None if this is not the field's block."""
        v, want = at and self.mem.ints(at, 64), self.lineup_spot()
        if v and want and v[ORDER:PITCHER + 1] == want and v[BALL] in (0, 1, 2) and all(
                v[n] in (0, 1) for n in (SWING, BATTER_READY, PITCHER_READY, SKIP_THROW)):
            return v
        return None

    def find_room(self, snap=None):
        want = self.lineup_spot()
        if not want:
            return False
        found, pattern = [], F.enc(want, 4)
        for base, d in snap or self.mem.snapshot():
            i = d.find(pattern)
            while i >= 0:
                at = base + i - ORDER * 4
                if at % 4 == 0 and self.room_vars(at):
                    found.append(at)
                i = d.find(pattern, i + 1)
        self.room = found[0] if len(found) == 1 else None      # unsure: use none
        return bool(self.room)

    def skip_waits(self):
        """Between pitches: drop the throw back to the pitcher and the computer's wait."""
        v = self.room_vars(self.room)
        if not v or v[BALL]:
            return
        self.cut_speech(v)
        if not v[PITCHER_READY]:
            if not v[SKIP_THROW]:
                self.mem.write(self.room + SKIP_THROW * 4, struct.pack('<i', 1))
        elif (v[BATTER_READY] and not v[SWING] and v[PITCH_WAIT] > 1
              and self.game.var(FIELDING_CONTROL) == 2 and self.game.var(BATTING_CONTROL) == 1):
            self.mem.write(self.room + PITCH_WAIT * 4, struct.pack('<i', 0))

    def cut_speech(self, v):
        """When only talking holds up the pitch, let Esc work and press it."""
        ready = v[BATTER_READY] and v[PITCHER_READY] and not v[PITCH_DONE]
        if not ready or not (v[SPEECH_QUEUE] or self.game.var(SPEECH)):
            return self.keys_back()
        if v[KEYS_ON] == 1 and self.mem.write(self.room + KEYS_ON * 4, struct.pack('<i', 0)):
            self.keys_off = True
        if self.esc_wait:             # every 0.3 s: there may be more lines to come
            self.esc_wait -= 1
        else:
            self.esc_wait = 2
            press_esc(self.pid)

    def keys_back(self):
        self.esc_wait = 0
        if self.keys_off:
            v = self.room_vars(self.room)
            if v and v[KEYS_ON] == 0:
                self.mem.write(self.room + KEYS_ON * 4, struct.pack('<i', 1))
            self.keys_off = False

    def set_fast(self, on):
        """Start or stop fast forward. Returns (ok, message)."""
        now = self.game.var(FRAME_TIME)
        if not on:
            self.fast = False
            self.keys_back()
            if now == FAST and self.pace:
                self.put(FRAME_TIME, self.pace)
            return True, 'Normal speed'
        if self.game.var(ONLINE):
            return False, 'Online game: changes are off'
        if now not in (NORMAL, PITCH):
            return False, 'Speed up only works on the field'
        if not self.room_vars(self.room) and not self.find_room():
            return False, 'Cannot fast forward right now, try again after the next pitch'
        if now == PITCH:              # the pitch and the play stay at normal speed
            self.fast, self.pace = True, now
            return True, 'Fast forward starts after this play'
        if not self.put(FRAME_TIME, FAST):
            return False, 'Windows refused the change'
        self.fast, self.pace = True, now
        return True, 'Fast forward'

    def keep_speed(self):
        """Call often. Holds fast forward until the next pitch starts, or the field
        is left. Returns a message when it has just stopped, else None."""
        if self.pace is None:         # never used: leave the game's speed alone
            return None
        now, online = self.game.var(FRAME_TIME), self.game.var(ONLINE)
        if not self.fast:
            # some screens save the speed and restore it later, so ours can come back
            if now == FAST and not online:
                self.put(FRAME_TIME, self.pace)
            return None
        if online:
            return self.set_fast(False)[1]
        if now == FAST:
            self.skip_waits()
            return None
        if now == self.pace == PITCH:     # still waiting for this play to end
            return None
        # the game has just set its own speed
        if now == NORMAL:
            self.pace = now
            self.put(FRAME_TIME, FAST)
            self.skip_waits()
            return None
        self.fast = False
        self.keys_back()
        if now != PITCH:
            return 'Normal speed'
        self.pace = NORMAL
        return 'Normal speed for the pitch'

    # --- your team only -------------------------------------------------------
    def my_team(self):
        """Index of the only human team, else None."""
        human = [t for t in (0, 1) if (self.game.team(t) or {}).get('control') == 1]
        return human[0] if len(human) == 1 and not self.game.var(ONLINE) else None

    def checked(self, num):
        """Address of an array's data, or None if it is not the expected shape."""
        a = self.game.array(self.game.var(num))
        kind, cols, rows = SHAPES[num]
        if a and self.game.arr['header'] == 28 and self.mem.ints(a - 28, 5) == (kind, 0, cols, 0, rows):
            return a
        return None

    def rest_team(self):
        """Set fatigue to 0 for the nine players of the human team. Returns True if active."""
        t, a = self.my_team(), self.checked(261)
        if t is None or not a:
            return False
        for p in self.game.team(t)['ids']:
            at = a + p * F.COLS + FATIGUE
            if 0 < p < F.NROWS and self.mem.read(at, 1) not in (None, b'\0'):
                self.mem.write(at, b'\0')
        return True

    # --- stats of any player in this game --------------------------------------
    def players(self):
        """[(player id, label)] of both lineups."""
        mine, out = self.my_team(), []
        for t in ((1, 0) if mine == 1 else (0, 1)):
            side = f'Team {t + 1}' if mine is None else 'You' if t == mine else 'Opponent'
            for p in (self.game.team(t) or {}).get('ids', ()):
                if 0 < p < F.NROWS:
                    out.append((p, f'{side}: ' + (F.NAMES.get(p) or f'Custom kid #{p}')))
        return out

    def ratings(self, p):
        a = self.checked(261)
        v = a and p in dict(self.players()) and self.mem.read(a + p * F.COLS, F.COLS)
        return {c: v[c] for c in (*RATINGS, *ACCURACY)} if v else None

    def set_ratings(self, p, new):
        """Write {column: value}. Returns (ok, message)."""
        if self.game.var(ONLINE):
            return False, 'Online game: changes are off'
        if any(c not in RATINGS and c not in ACCURACY or not 0 <= v <= highest(c, True) for c, v in new.items()):
            return False, 'That is too high or too low for this stat'
        now, a = self.ratings(p), self.checked(261)
        if not now or not a:
            return False, 'That player is not in the current game'
        new = {c: v for c, v in new.items() if v != now[c]}
        mine = self.edits.setdefault(p, {})
        for c, v in new.items():
            if not self.mem.write(a + p * F.COLS + c, bytes([v])):
                return False, 'Windows refused the change'
            # keep the oldest value unless the game has changed it since our edit
            first = mine[c][0] if c in mine and mine[c][1] == now[c] else now[c]
            mine[c] = (first, v)
        return True, f'{len(new)} stat{"" if len(new) == 1 else "s"} changed'

    def undo(self, p):
        """Put back this player's stats, skipping any the game has since reset."""
        now, mine = self.ratings(p), self.edits.get(p, {})
        if not now:
            return False, 'That player is not in the current game'
        ok, text = self.set_ratings(p, {c: old for c, (old, put) in mine.items() if now[c] == put})
        if ok:
            self.edits.pop(p, None)
        return ok, text

    def whole_team(self, do, done):
        """Run do(player) for each player of the human team. Returns (ok, message)."""
        t = self.my_team()
        if t is None:
            return False, 'This needs one human team, offline'
        team = [p for p in self.game.team(t)['ids'] if 0 < p < F.NROWS]
        for p in team:
            ok, text = do(p)
            if not ok:
                return False, text
        return True, done.format(len(team))

    def max_team(self, beyond=False):
        best = {c: highest(c, beyond) for c in (*RATINGS, *ACCURACY)}
        return self.whole_team(lambda p: self.set_ratings(p, best), 'Your {} players now have 100 in everything'
                               + (', or 255 where allowed' if beyond else ''))

    def undo_team(self):
        return self.whole_team(self.undo, 'Your {} players are back to their own stats')

    def row(self, num):
        """(address, values) of the human team's row, or (None, None)."""
        t, a = self.my_team(), self.checked(num)
        if t is None or not a:
            return None, None
        n = SHAPES[num][1] + 1
        a += t * n * 2
        return a, self.mem.ints(a, n, 2)

    def specials(self):
        """({hit: uses}, {pitch: uses}) for the human team."""
        hits, pitches = self.row(413)[1], self.row(319)[1]
        return ({h: hits[h] for h in HITS} if hits else {},
                {pitches[s] // 10: pitches[s] % 10 + 1 for s in SLOTS if pitches[s]} if pitches else {})

    def add_hit(self, h):
        a, v = self.row(413)
        if not v:
            return False, 'Special hits are not available right now'
        if not all(0 <= x <= 9 for x in v):
            return False, 'Unexpected values, nothing changed'
        if v[h] == 9:
            return False, f'{HITS[h]}: already at 9'
        if v[h] == 0:              # column 0 counts the different hits you hold
            self.mem.write(a, struct.pack('<h', v[0] + 1))
        self.mem.write(a + h * 2, struct.pack('<h', v[h] + 1))
        if self.game.var(BATTING_CONTROL) == 1 and self.game.var(MENU_FLAG) == 0:
            self.put(MENU_FLAG, -1)
        return True, f'{HITS[h]}: {v[h] + 1}. Shows after the next pitch or batter'

    def add_pitch(self, p):
        a, v = self.row(319)
        if not v:
            return False, 'Special pitches are not available right now'
        if v[1] != 140:            # the game fills, and clears, the list on first use
            return False, 'Your team has to take the field once first'
        for s in SLOTS:
            if v[s] // 10 == p:
                if v[s] % 10 == 9:
                    return False, f'{PITCHES[p]}: already at 10'
                new = v[s] + 1
                break
            if v[s] == 0:
                new = p * 10       # stored as pitch * 10 + (uses - 1)
                break
        else:
            return False, 'Pitch menu is full (5 kinds). Use one up first'
        self.mem.write(a + s * 2, struct.pack('<h', new))
        return True, f'{PITCHES[p]}: {new % 10 + 1}. Shows with the next batter'


def load_settings():
    try:
        with open(SETTINGS, encoding='utf-8') as f:
            return {'beeps': json.load(f).get('beeps') is not False}
    except (OSError, ValueError, AttributeError):
        return {'beeps': True}


def save_settings(values):
    try:
        with open(SETTINGS, 'w', encoding='utf-8') as f:
            json.dump(values, f)
        return True
    except OSError:                   # for example a read-only folder
        return False


class Hotkeys(threading.Thread):
    """Global hotkeys, delivered to a queue as (what, change)."""
    def __init__(self, out):
        super().__init__(daemon=True)
        self.out, self.failed, self.ready = out, [], threading.Event()

    def run(self):
        u = ctypes.WinDLL('user32')
        self.tid = F.k32.GetCurrentThreadId()
        for i, (mod, vk, label, *_ ) in enumerate(HOTKEYS):
            if not u.RegisterHotKey(None, i + 1, mod | NOREPEAT, vk):
                self.failed.append(label)
        self.ready.set()
        msg = wt.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312 and 1 <= msg.wParam <= len(HOTKEYS):
                self.out.put(HOTKEYS[msg.wParam - 1][3:])


class StatEditor:
    """Window for editing one player at a time. Nothing is written until Apply."""
    def __init__(self, app):
        self.app, self.ids, self.loaded, self.player = app, [], {}, None
        self.win = tk.Toplevel(app.root)
        rows = max(len(RATINGS), len(ACCURACY))
        box_h = 34 + rows * 23
        x = xp.Window(self.win, 'Player stats', 602, 193 + box_h)
        c, bottom = x.c, 82 + box_h
        x.pane(xp.TITLE_H, x.h - 34)
        self.pick = x.place(ttk.Combobox(c, state='readonly', width=38, style='XP.TCombobox', font=xp.FONT), 14, 42)
        self.pick.bind('<<ComboboxSelected>>', lambda e: self.load())
        self.pick['postcommand'] = self.refresh
        self.vars, self.max_buttons, self.limited = {}, {}, {}
        for left, title, items in ((14, 'Ratings', RATINGS), (306, 'Pitch accuracy', ACCURACY)):
            x.group(left, 74, 282, box_h, title)
            for i, (n, text) in enumerate(items.items()):
                y = 104 + i * 23
                c.create_text(left + 10, y + 10, text=text, anchor='w', font=xp.FONT, fill=xp.NAVY)
                v = self.vars[n] = tk.StringVar(self.win)
                self.limited[n] = (x.place(xp.Meter(c, v), left + 94, y + 2), x.place(xp.Number(c, v), left + 186, y))
                self.max_buttons[n] = x.place(xp.Button(c, '100', lambda k=n: self.fill([k]), 32, 19, font=xp.SMALL), left + 240, y)
        self.beyond = tk.BooleanVar(self.win, value=False)
        x.place(xp.Check(c, 'Up to 255: running, power, contact, arm', self.beyond, 264), 24, 104 + len(RATINGS) * 23)
        self.beyond.trace_add('write', lambda *_: self.set_limits())
        at = 14
        for text, do, width, kind in (('Apply', self.apply, 90, 'green'), ('Fill ratings 100', lambda: self.fill(RATINGS), 112, 'plain'),
                                      ('Fill pitches 100', lambda: self.fill(ACCURACY), 112, 'plain'),
                                      ('Undo my edits', self.undo, 104, 'plain'), ('Reload', self.load, 76, 'plain')):
            x.place(xp.Button(c, text, do, width, 25, kind, '#6779D8', xp.BOLD if kind == 'green' else xp.FONT), at, bottom + 6)
            at += width + 8
        c.create_text(14, bottom + 49, text='Your whole team, right away:', anchor='w', font=xp.FONT, fill='#FFFFFF')
        self.team_max = x.place(xp.Button(c, 'Everyone to 100', lambda: self.team('max_team', self.beyond.get()), 112, 25, 'green', '#6779D8', xp.BOLD), 206, bottom + 37)
        self.team_undo = x.place(xp.Button(c, 'Undo for everyone', lambda: self.team('undo_team'), 118, 25, 'plain', '#6779D8', xp.FONT), 326, bottom + 37)
        x.taskbar(x.h - 34, 34)
        self.msg = xp.CanvasText(c, 14, x.h - 16, 'Changes last for this game only and are not saved.', anchor='w', font=xp.FONT, fill='#FFFFFF')
        r = app.root
        left = r.winfo_x() + r.winfo_width() + 8
        if left + x.w > r.winfo_screenwidth() and r.winfo_x() < r.winfo_screenwidth():
            left = max(0, r.winfo_x() - x.w - 8)
        x.show(left, r.winfo_y())
        self.refresh()
        if self.ids:
            self.pick.current(0)
            self.load()

    def refresh(self):
        def get(s):
            found = s.players()
            self.ids = [p for p, _ in found]
            self.pick['values'] = [t for _, t in found]
        self.guard(get)

    def guard(self, do):
        """Run do(session); returns its result, or None when there is no game."""
        s = self.app.session
        if s:
            try:
                s.state()             # raises if the variables have gone
                return do(s)
            except (EOFError, TypeError):
                pass
        self.ids, self.loaded, self.player = [], {}, None
        self.pick['values'] = []
        self.pick.set('')
        self.msg['text'] = 'Not connected to a game yet'
        return None

    def load(self):
        i = self.pick.current()
        if not 0 <= i < len(self.ids):
            return
        p = self.ids[i]
        got = self.guard(lambda s: s.ratings(p))
        self.player, self.loaded = (p, got) if got else (None, {})
        for c, v in self.vars.items():
            v.set(self.loaded.get(c, ''))

    def set_limits(self):
        for c in UNCAPPED:
            top, b = highest(c, self.beyond.get()), self.max_buttons[c]
            for control in self.limited[c]:
                control.top = top
            self.limited[c][0].show()
            b.args = (str(top), *b.args[1:])
            b.show()
        self.msg['text'] = ('Every 100 button now gives 255 for running, power, contact and arm' if self.beyond.get()
                            else 'Stats go up to 100')

    def fill(self, columns):
        for c in columns:
            self.vars[c].set(highest(c, self.beyond.get()))
        self.msg['text'] = 'Press Apply to use these values'

    def finish(self, result):
        if result:
            self.load()
            self.msg['text'] = result[1]

    def apply(self):
        if self.player is None:
            self.msg['text'] = 'Pick a player first'
            return
        try:                          # only the fields you changed are written
            new = {c: int(v.get()) for c, v in self.vars.items() if v.get().strip() != str(self.loaded[c])}
        except ValueError:
            self.msg['text'] = 'Stats must be whole numbers'
            return
        for c, v in new.items():
            top = highest(c, self.beyond.get())
            if not 0 <= v <= top:
                self.msg['text'] = f'{RATINGS.get(c) or ACCURACY[c]} must be from 0 to {top}'
                return
        self.finish(self.guard(lambda s: s.set_ratings(self.player, new)))

    def team(self, what, *args):
        self.finish(self.guard(lambda s: getattr(s, what)(*args)))

    def undo(self):
        if self.player is not None:
            self.finish(self.guard(lambda s: s.undo(self.player)))


class App:
    def __init__(self, pid=None):
        self.pid, self.session, self.wait = pid, None, 0
        self.root = r = tk.Tk()
        xp.style_combobox(r)
        self.q = queue.Queue()
        self.hot = Hotkeys(self.q)
        self.hot.start()
        self.hot.ready.wait(2)
        warn = 24 if self.hot.failed else 0
        self.x = x = xp.Window(r, 'Backyard Baseball trainer', 508, 506 + warn)
        self.icon = xp.icon()
        r.iconphoto(True, self.icon)
        c = x.c
        x.place(xp.Button(c, '_', x.minimize, 21, 21, 'title', '#0058F0', focus=False), x.w - 50, 5)
        self.build_count(x)
        self.build_team(x, 188)
        if warn:
            c.create_rectangle(0, 472, x.w, 472 + warn, fill='#FFFFE1', outline='#808080')
            c.create_text(12, 484, anchor='w', font=xp.SMALL, text='Hotkeys in use by another program: ' + ', '.join(self.hot.failed))
        x.taskbar(x.h - 34, 34)
        self.editor = None
        x.place(xp.Button(c, 'player stats', self.edit_stats, 112, 30, 'green', '#245DD7', ('Trebuchet MS', -15, 'bold italic')), 2, x.h - 32)
        self.msg = xp.CanvasText(c, 124, x.h - 16, 'Looking for the game...', anchor='w', width=x.w - 132, font=xp.SMALL, fill='#FFFFFF')
        x.show((r.winfo_screenwidth() - x.w) // 2, 80, taskbar=True)
        self.tick()

    def build_count(self, x):
        """Scoreboard with the count, standing on the field."""
        c, top = x.c, xp.TITLE_H
        self.field = xp.field(x.w - 2 * xp.EDGE, 158)
        c.create_image(xp.EDGE, top, image=self.field, anchor='nw')
        for post in (110, x.w - 122):
            c.create_rectangle(post, top + 130, post + 12, top + 152, fill='#7A5230', outline='#4E3218')
        c.create_rectangle(24, top + 14, x.w - 24, top + 136, fill='#FFFFFF', outline='#0B3D1E')
        c.create_rectangle(27, top + 17, x.w - 27, top + 133, fill='#0E5B2C', outline='#0B3D1E')
        keys = {(w, n): label for _, _, label, w, n in HOTKEYS}
        self.nums = {}
        for i, what in enumerate(COUNTS):
            mid = 104 + i * 150
            c.create_text(mid, top + 30, text=what.upper(), font=xp.BOLD, fill='#FFFFFF')
            c.create_rectangle(mid - 22, top + 41, mid + 22, top + 83, fill='#062E16', outline='#3E9A5F')
            self.nums[what] = xp.CanvasText(c, mid, top + 62, '-', font=('Tahoma', -32, 'bold'), fill='#FFE14A')
            for text, change, left, kind in (('-', -1, mid - 54, 'blue'), ('+', 1, mid + 28, 'green')):
                x.place(xp.Button(c, text, lambda w=what, n=change: self.bump(w, n), 26, 26, kind, '#0E5B2C'), left, top + 49)
            hint = ' / '.join(keys[what, n] for n in (-1, 1) if (what, n) in keys) or 'buttons only'
            c.create_text(mid, top + 94, text=hint.replace(' / Ctrl+', ' / '), font=xp.SMALL, fill='#BFE8CB')
        c.create_line(36, top + 106, x.w - 36, top + 106, fill='#3E9A5F')
        self.batter = xp.CanvasText(c, x.w // 2, top + 120, '', font=xp.BOLD, fill='#FFE14A')

    def build_team(self, x, top):
        c = x.c
        x.pane(top, top + 284)
        self.uses = {}
        for left, kind, title, items in ((14, 'hit', 'Special hits', HITS), (260, 'pitch', 'Special pitches', PITCHES)):
            x.group(left, top + 12, 234, 36 + len(items) * 25, title)
            for i, (n, text) in enumerate(items.items()):
                y = top + 43 + i * 25
                c.create_text(left + 12, y + 10, text=text, anchor='w', font=xp.FONT, fill=xp.NAVY)
                self.uses[kind, n] = xp.CanvasText(c, left + 180, y + 10, '-', font=xp.BOLD, fill=xp.LINK)
                x.place(xp.Button(c, '+', lambda k=kind, m=n: self.add(k, m), 24, 21, 'green'), left + 198, y)
        x.group(14, top + 160, 234, 113, 'Options')
        self.rest = tk.BooleanVar(self.root, value=False)
        x.place(xp.Check(c, 'Infinite stamina (your team only)', self.rest, 210), 24, top + 190)
        self.fast = tk.BooleanVar(self.root, value=False)
        key = next((label for _, _, label, what, _ in HOTKEYS if what == 'speed'), None)
        x.place(xp.Check(c, 'Fast forward' + (f' ({key})' if key else ''), self.fast, 210), 24, top + 212)
        c.create_text(44, top + 231, anchor='nw', font=xp.SMALL, fill='#4A5E94', text='Stops by itself at the next pitch.')
        self.fast.trace_add('write', lambda *_: self.fast_clicked())
        self.beeps = tk.BooleanVar(self.root, value=load_settings()['beeps'])
        x.place(xp.Check(c, 'Beeps', self.beeps, 210), 24, top + 248)
        self.beeps.trace_add('write', lambda *_: self.save_options())

    def fast_clicked(self):
        if self.fast.get() != bool(self.session and self.session.fast):
            self.toggle_speed()

    def toggle_speed(self):
        on = not (self.session and self.session.fast)
        self.act(lambda s: s.set_fast(on), on)
        self.fast.set(bool(self.session and self.session.fast))

    def close(self):
        """Do not leave the game running fast after the trainer has gone."""
        if self.session:
            try:
                if self.session.fast:
                    self.session.set_fast(False)
            except (EOFError, TypeError):
                pass

    def save_options(self):
        if not save_settings({'beeps': self.beeps.get()}):
            self.msg['text'] = 'Could not save this option. It lasts until you close the trainer'

    def edit_stats(self):
        if self.editor and self.editor.win.winfo_exists():
            self.editor.win.lift()
        else:
            self.editor = StatEditor(self)

    def add(self, kind, n):
        self.act(lambda s: s.add_hit(n) if kind == 'hit' else s.add_pitch(n), True)

    def lost(self, text):
        if self.session:
            self.session.mem.close()
        self.session, self.wait = None, 20
        self.fast.set(False)
        self.msg['text'] = text
        self.batter['text'] = ''
        for n in (*self.nums.values(), *self.uses.values()):
            n['text'] = '-'

    def connect(self):
        pid = self.pid
        if not pid:
            hits = F.find_game()
            if len(hits) != 1:
                return self.lost('Game not running.' if not hits else 'More than one copy of the game is running.')
            pid = hits[0][0]
        try:
            self.session = Session(pid)
            self.msg['text'] = 'Connected.'
        except (LookupError, SystemExit) as e:
            self.lost(str(e))
        except (EOFError, TypeError):
            self.lost('Game is still loading...')

    def bump(self, what, change):
        self.act(lambda s: s.bump(what, change), change > 0)

    def act(self, do, up):
        ok, text = False, 'Not connected to a game yet'
        if self.session:
            try:
                ok, text = do(self.session)
            except (EOFError, TypeError):
                return self.lost('Lost the game. Reconnecting...')
        self.msg['text'] = text
        if not self.beeps.get():
            return
        # audible confirmation, for when the game covers this window
        freq = (880 if up else 520) if ok else 200
        threading.Thread(target=winsound.Beep, args=(freq, 90), daemon=True).start()

    def tick(self):
        if self.session:
            try:
                s = self.session.state()
                for w, n in self.nums.items():
                    n['text'] = s[w]
                self.batter['text'] = 'Batting: ' + F.name(s['batter'])
                note = self.session.keep_speed()
                if note:
                    self.msg['text'] = note
                    self.fast.set(False)
                if self.rest.get() and not self.session.rest_team():
                    self.rest.set(False)
                    self.msg['text'] = 'Infinite stamina needs one human team, offline'
                hits, pitches = self.session.specials()
                for (kind, n), u in self.uses.items():
                    u['text'] = (hits if kind == 'hit' else pitches).get(n, 0)
            except (EOFError, TypeError):
                self.lost('Lost the game. Reconnecting...')
        elif self.wait:
            self.wait -= 1
        else:
            self.connect()
        while not self.q.empty():
            what, change = self.q.get()
            if what == 'speed':
                self.toggle_speed()
            else:
                self.bump(what, change)
        self.root.after(100, self.tick)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--pid', type=int)
    pid = ap.parse_args().pid
    user = ctypes.WinDLL('user32')
    user.FindWindowW.restype = ctypes.c_void_p
    user.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
    already = user.FindWindowW('TkTopLevel', 'Backyard Baseball trainer')
    if already:                       # started twice: show the one that is open
        user.ShowWindow(ctypes.c_void_p(already), 9)
        user.SetForegroundWindow(ctypes.c_void_p(already))
        sys.exit()
    # own taskbar button with our icon, instead of sharing Python's
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('BackyardBaseball.Trainer')
    try:
        app = App(pid)
        app.root.mainloop()
        app.close()
    except Exception as e:            # there is no console to show it in
        user.MessageBoxW(None, f'The trainer could not start.\n\n{type(e).__name__}: {e}', 'Backyard Baseball trainer', 0x10)
        raise
