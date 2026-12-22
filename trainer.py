"""Backyard Baseball 2001 trainer: count, stamina, specials and player stats.

    python trainer.py

Start it before or after the game; it connects by itself once you are on the
field. Hotkeys work while the game has focus. Offline games only.
"""
import argparse, ctypes, queue, struct, sys, threading, winsound
import tkinter as tk
from tkinter import ttk
from ctypes import wintypes as wt
import finder as F
import xp

VERSION = '1.0.0'

CTRL, SHIFT, NOREPEAT = 0x0002, 0x0004, 0x4000
# (modifier, virtual key, label, what, change) -- edit here to change hotkeys
HOTKEYS = [
    (CTRL, 0x26, 'Ctrl+Up', 'strikes', +1),
    (CTRL, 0x28, 'Ctrl+Down', 'strikes', -1),
    (CTRL, 0x27, 'Ctrl+Right', 'outs', +1),
    (CTRL, 0x25, 'Ctrl+Left', 'outs', -1),
]
COUNTS = {'strikes': (F.STRIKES, 2), 'outs': (F.OUTS, 2), 'balls': (F.BALLS, 3)}  # variable, highest value
ONLINE = 399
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
# Editable columns of the stats table, all 0-100
RATINGS = {4: 'Running', 7: 'Power', 8: 'Contact', 9: 'Vision', 5: 'Arm', 6: 'Throwing',
           3: 'Coordination', 1: 'Stamina', 2: 'Intelligence', 10: 'Attention', 12: 'Aggression'}
ACCURACY = {14: 'Heat', 15: 'Slowball', 16: 'Left Hook', 17: 'Right Hook',
            **{n: t for n, t in PITCHES.items() if n < 26}}
SLOTS = range(6, 11)              # special-pitch slots; 1-5 are the regular pitches

F.k32.WriteProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                     ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]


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
        self.edits = {}           # player -> {column: (value before, value written)}
        try:
            snap = self.mem.snapshot()
            stats = F.find_stats(self.mem, snap)
            for _, g, w in F.find_globals(self.mem, snap):
                arr = F.find_arrays(self.mem, snap, g, w, stats)
                if arr:
                    self.game = F.Game(self.mem, g, w, arr['stats'], arr['width'], arr)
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
        if any(c not in RATINGS and c not in ACCURACY or not 0 <= v <= 100 for c, v in new.items()):
            return False, 'Stats must be whole numbers from 0 to 100'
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
        x = xp.Window(self.win, 'Player stats', 602, 162 + box_h)
        c, bottom = x.c, 82 + box_h
        x.pane(xp.TITLE_H, x.h - 34)
        self.pick = x.place(ttk.Combobox(c, state='readonly', width=38, style='XP.TCombobox', font=xp.FONT), 14, 42)
        self.pick.bind('<<ComboboxSelected>>', lambda e: self.load())
        self.pick['postcommand'] = self.refresh
        self.vars, self.max_buttons = {}, {}
        for left, title, items in ((14, 'Ratings', RATINGS), (306, 'Pitch accuracy', ACCURACY)):
            x.group(left, 74, 282, box_h, title)
            for i, (n, text) in enumerate(items.items()):
                y = 104 + i * 23
                c.create_text(left + 10, y + 10, text=text, anchor='w', font=xp.FONT, fill=xp.NAVY)
                v = self.vars[n] = tk.StringVar(self.win)
                x.place(xp.Meter(c, v), left + 94, y + 2)
                x.place(xp.Number(c, v), left + 186, y)
                self.max_buttons[n] = x.place(xp.Button(c, '100', lambda k=n: self.fill([k]), 32, 19, font=xp.SMALL), left + 240, y)
        at = 14
        for text, do, width, kind in (('Apply', self.apply, 90, 'green'), ('Fill ratings 100', lambda: self.fill(RATINGS), 112, 'plain'),
                                      ('Fill pitches 100', lambda: self.fill(ACCURACY), 112, 'plain'),
                                      ('Undo my edits', self.undo, 104, 'plain'), ('Reload', self.load, 76, 'plain')):
            x.place(xp.Button(c, text, do, width, 25, kind, '#6779D8', xp.BOLD if kind == 'green' else xp.FONT), at, bottom + 6)
            at += width + 8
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

    def fill(self, columns):
        for c in columns:
            self.vars[c].set(100)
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
            self.msg['text'] = 'Stats must be whole numbers from 0 to 100'
            return
        if any(not 0 <= v <= 100 for v in new.values()):
            self.msg['text'] = 'Stats must be whole numbers from 0 to 100'
            return
        self.finish(self.guard(lambda s: s.set_ratings(self.player, new)))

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
        x.group(14, top + 160, 234, 113, 'Stamina')
        self.rest = tk.BooleanVar(self.root, value=False)
        x.place(xp.Check(c, 'Infinite stamina', self.rest, 200), 24, top + 194)
        c.create_text(44, top + 220, anchor='nw', width=190, font=xp.SMALL, fill='#4A5E94', text='Keeps your whole team fresh. The other team still gets tired.')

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
            self.bump(*self.q.get())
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
        App(pid).root.mainloop()
    except Exception as e:            # there is no console to show it in
        user.MessageBoxW(None, f'The trainer could not start.\n\n{type(e).__name__}: {e}', 'Backyard Baseball trainer', 0x10)
        raise
