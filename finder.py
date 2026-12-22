"""Read-only finder for Backyard Baseball 2001.

Locates the player stats table and the script variables in the running game and
prints them live. The process is opened with query + read rights only, so this
program cannot change the game.

    python finder.py              find, then watch until Ctrl+C
    python finder.py --once       find, print once, exit
"""
import argparse, ctypes, json, os, re, struct, sys, time
from ctypes import wintypes as wt

HERE = os.path.dirname(os.path.abspath(__file__))
SIG = json.load(open(os.path.join(HERE, 'signatures.json')))
# player -> {column: value}: only the fixed columns that identify the table
ROWS = {int(k): dict(zip(SIG['columns'], v)) for k, v in SIG['rows'].items()}
NAMES = {int(k): v for k, v in SIG['names'].items()}
CONST = {int(k): v for k, v in SIG['const'].items()}
GAME_EXE = 'baseball 2001.exe'    # exact name, so nothing else is ever opened
COLS, NROWS = 37, 274
BALLS, STRIKES, OUTS, BATTER, BAT_TEAM = 289, 290, 291, 292, 294
FIXED = (13, 26, 27, 28)          # hand, stance, height, gender: not ratings

k32 = ctypes.WinDLL('kernel32', use_last_error=True)
QUERY, READ = 0x0400, 0x0010      # PROCESS_QUERY_INFORMATION | PROCESS_VM_READ


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [('dwSize', wt.DWORD), ('cntUsage', wt.DWORD), ('pid', wt.DWORD),
                ('heap', ctypes.c_size_t), ('module', wt.DWORD), ('threads', wt.DWORD),
                ('parent', wt.DWORD), ('pri', wt.LONG), ('flags', wt.DWORD),
                ('exe', wt.WCHAR * 260)]


class MBI(ctypes.Structure):
    _fields_ = [('base', ctypes.c_size_t), ('alloc', ctypes.c_size_t),
                ('allocprot', wt.DWORD), ('part', wt.WORD), ('size', ctypes.c_size_t),
                ('state', wt.DWORD), ('protect', wt.DWORD), ('type', wt.DWORD)]


k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
k32.OpenProcess.restype = wt.HANDLE
k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
k32.CloseHandle.argtypes = [wt.HANDLE]
k32.VirtualQueryEx.restype = ctypes.c_size_t
k32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.POINTER(MBI), ctypes.c_size_t]
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                  ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]


def find_game():
    snap = k32.CreateToolhelp32Snapshot(2, 0)
    e = PROCESSENTRY32W()
    e.dwSize = ctypes.sizeof(e)
    hits, ok = [], k32.Process32FirstW(snap, ctypes.byref(e))
    while ok:
        if e.exe.lower() == GAME_EXE:
            hits.append((e.pid, e.exe))
        ok = k32.Process32NextW(snap, ctypes.byref(e))
    k32.CloseHandle(snap)
    return hits


class Mem:
    RIGHTS = QUERY | READ

    def __init__(self, pid):
        self.h = k32.OpenProcess(self.RIGHTS, False, pid)
        if not self.h:
            err = ctypes.get_last_error()
            hint = ' The game is probably running as administrator.' if err == 5 else ''
            sys.exit(f'Could not open process {pid} (Windows error {err}).{hint}')

    def read(self, addr, size):
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t()
        if not k32.ReadProcessMemory(self.h, addr, buf, size, ctypes.byref(got)) or got.value != size:
            return None
        return buf.raw

    def ints(self, addr, count, width=4):
        d = self.read(addr, count * width)
        return d and struct.unpack('<%d%s' % (count, {1: 'B', 2: 'h', 4: 'i'}[width]), d)

    def u32(self, addr):
        d = self.read(addr, 4)
        return struct.unpack('<I', d)[0] if d else None

    def snapshot(self):
        """[(base, bytes)] of readable, writable memory below 4 GB."""
        out, a, m = [], 0x10000, MBI()
        while a < 0xFFFF0000 and k32.VirtualQueryEx(self.h, a, ctypes.byref(m), ctypes.sizeof(m)):
            if m.state == 0x1000 and not m.protect & 0x101 and m.protect & 0xCC:
                d = self.read(m.base, m.size)
                if d is not None:
                    if out and out[-1][0] + len(out[-1][1]) == m.base:
                        out[-1] = (out[-1][0], out[-1][1] + d)
                    else:
                        out.append((m.base, d))
            a = m.base + m.size
        return out


def enc(vals, w):
    return struct.pack('<%d%s' % (len(vals), {1: 'B', 2: 'h', 4: 'i'}[w]), *vals)


def find_stats(mem, snap):
    """[(score, address, width)] for each copy of the player table."""
    found = {}
    test = [r for r in range(1, 31) if r in ROWS]
    for w in (1, 2, 4):
        for r in (1, 6, 14, 24):  # neighbours r, r+1: compare columns 26..30
            pat = re.compile(re.escape(enc([ROWS[r][c] for c in range(26, 31)], w)) + b'.{%d}' % ((COLS - 5) * w) +
                             re.escape(enc([ROWS[r + 1][c] for c in range(26, 31)], w)), re.S)
            for base, d in snap:
                for m in pat.finditer(d):
                    a = base + m.start() - (r * COLS + 26) * w
                    if (a, w) in found:
                        continue
                    t = mem.ints(a, NROWS * COLS, w)
                    if t:
                        good = sum(t[p * COLS + c] == ROWS[p][c] for p in test for c in FIXED)
                        found[a, w] = good / (len(test) * len(FIXED))
    return sorted(((s, a, w) for (a, w), s in found.items() if s >= 0.8), reverse=True)


def find_globals(mem, snap):
    """[(score, address of g0, width)]"""
    found = {}
    for w in (4, 2):
        pat = enc([CONST[29], CONST[30], CONST[31]], w)
        for base, d in snap:
            i = d.find(pat)
            while i >= 0:
                a = base + i - 29 * w
                v = mem.ints(a, 700, w)
                if v:
                    s = sum(v[g] == x for g, x in CONST.items()) / len(CONST)
                    if s >= 0.6:
                        found[a, w] = s
                i = d.find(pat, i + 1)
    return sorted(((s, a, w) for (a, w), s in found.items()), reverse=True)


def aid(v):                       # HE99 may tag array ids with 0x33539000
    v &= 0xFFFFFFFF
    return v & 0xFFF if v >> 12 == 0x33539 else v


def find_arrays(mem, snap, g, gw, stats):
    """Work out array id -> address. Returns a dict describing it, or None."""
    val = lambda n: aid(mem.ints(g + n * gw, 1, gw)[0])
    i261, i310, teams = val(261), val(310), {val(264), val(265)}
    if not i261 or not i310:
        return None
    for _, s, w in stats:
        for h in range(0, 68, 4):
            pat = struct.pack('<I', s - h)
            for base, d in snap:
                i = d.find(pat)
                while i >= 0:
                    t = base + i
                    for stride in range(4, 36, 4):
                        p = mem.u32(t + (i310 - i261) * stride)
                        team = mem.ints(p + h, 27) if p else None
                        if team and {aid(team[4]), aid(team[13])} == teams and 0 not in teams:
                            return dict(table=t - i261 * stride, stride=stride, header=h,
                                        stats=s, width=w)
                    i = d.find(pat, i + 1)
    return None


class Game:
    def __init__(self, mem, g, gw, stats, width, arr):
        self.m, self.g, self.gw, self.stats, self.w, self.arr = mem, g, gw, stats, width, arr

    def var(self, n):
        v = self.m.ints(self.g + n * self.gw, 1, self.gw)
        if v is None:
            raise EOFError
        return v[0]

    def array(self, ident):
        p = self.m.u32(self.arr['table'] + aid(ident) * self.arr['stride'])
        return p + self.arr['header'] if p else None

    def table(self):              # looked up each time: the engine may move arrays
        return self.array(self.var(261)) if self.arr else self.stats

    def kid(self, p):
        return self.m.ints(self.table() + p * COLS * self.w, COLS, self.w)

    def team(self, t):
        a = self.array(self.var(310))
        v = a and self.m.ints(a + t * 36, 9)
        if not v:
            return None
        a = self.array(v[4])
        ids = a and self.m.ints(a, 9, 2)
        return dict(cpu=v[0] == 2, control=v[0], runs=v[7], ids=ids or ())


def name(p):
    return f'{NAMES.get(p, "kid")} (#{p})'


def state(gm):
    s = dict(balls=gm.var(BALLS), strikes=gm.var(STRIKES), outs=gm.var(OUTS),
             batting=gm.var(BAT_TEAM), batter=gm.var(BATTER))
    if gm.arr:
        s['runs'] = [(gm.team(t) or {}).get('runs') for t in (0, 1)]
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pid', type=int)
    ap.add_argument('--once', action='store_true')
    ap.add_argument('--report', help='also write the output to this file')
    args = ap.parse_args()
    log = open(args.report, 'w', encoding='utf-8') if args.report else None

    def say(s=''):
        print(s, flush=True)
        if log:
            log.write(s + '\n')
            log.flush()

    pid = args.pid
    if not pid:
        hits = find_game()
        if len(hits) != 1:
            sys.exit('Backyard Baseball is not running. Start it, get into a game, then run this again.'
                     if not hits else f'Several matches, choose one with --pid: {hits}')
        pid, exe = hits[0]
        say(f'Found {exe} (process {pid})')
    mem = Mem(pid)
    t0 = time.time()
    snap = mem.snapshot()
    say(f'Read {sum(len(d) for _, d in snap) / 1e6:.0f} MB of game memory')
    stats, globs = find_stats(mem, snap), find_globals(mem, snap)
    for s, a, w in stats[:6]:
        say(f'Stats table candidate: 0x{a:08X}, {w} byte(s) per value, {s:.0%} match')
    for s, a, w in globs[:6]:
        say(f'Variables candidate:   0x{a:08X}, {w} byte(s) per value, {s:.0%} match')
    arr = gl = None
    for gl in globs:
        arr = find_arrays(mem, snap, gl[1], gl[2], stats)
        if arr:
            break
    if arr:
        say('Array lookup: table 0x{table:08X}, stride {stride}, header {header} bytes; '
            'stats table 0x{stats:08X}'.format(**arr))
        say('Array header bytes: ' + (mem.read(arr['stats'] - 32, 32) or b'').hex(' ', 4))
    else:
        say('Array lookup: NOT found (expected if you are not in a game yet)')
    say(f'Search took {time.time() - t0:.1f} s')
    if not globs or not stats:
        say('Not everything was found. Get to the point where a pitch is about to be thrown and retry.')
        if not globs:
            return 1
    if not arr:
        gl = globs[0]
    st = next(((a, w) for _, a, w in stats if not arr or a == arr['stats']), (None, 1))
    gm = Game(mem, gl[1], gl[2], st[0], st[1], arr)
    del snap

    if arr:
        for t in (0, 1):
            tm = gm.team(t)
            if not tm:
                continue
            say(f"\nTeam {t}: {'CPU' if tm['cpu'] else 'human'} (control={tm['control']}), runs {tm['runs']}")
            for p in tm['ids']:
                k = gm.kid(p) if 0 < p < NROWS else None
                say(f'  {name(p):34} ' + (f'stamina {k[1]:3}  fatigue {k[31]:3}  running {k[4]:3}  '
                                          f'power {k[7]:3}  contact {k[8]:3}' if k else '?'))
    say('\nCompare these with the screen. Ctrl+C to stop.')
    last = None
    try:
        while True:
            now = state(gm)
            if now != last:
                last = now
                say(f"{time.strftime('%H:%M:%S')}  balls {now['balls']}  strikes {now['strikes']}  "
                    f"outs {now['outs']}  team {now['batting']} batting  batter {name(now['batter'])}"
                    + (f"  runs {now['runs'][0]}-{now['runs'][1]}" if 'runs' in now else ''))
            if args.once:
                break
            time.sleep(0.1)
    except KeyboardInterrupt:
        say('Stopped.')
    except (EOFError, TypeError):
        say('Lost the game (closed, or its memory moved).')
    return 0


if __name__ == '__main__':
    sys.exit(main())
