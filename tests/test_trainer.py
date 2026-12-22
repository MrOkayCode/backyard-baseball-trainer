"""Runs the trainer against fake_game.py."""
import ctypes, os, subprocess, sys, time
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
import finder as F, trainer as T
assert F.GAME_EXE == 'baseball 2001.exe' and all(e.lower() == F.GAME_EXE for _, e in F.find_game())
fake = subprocess.Popen([sys.executable, os.path.join(here, 'fake_game.py'), '4', '4', '28', '1', 'still'], stdout=subprocess.PIPE)
try:
    fake.stdout.readline()
    s = T.Session(fake.pid)
    before = s.mem.read(s.game.g, 2800)
    for what, top in (('strikes', 2), ('outs', 2), ('balls', 3)):
        assert not s.bump(what, -1)[0]
        for i in range(top):
            assert s.bump(what, 1)[0] and s.state()[what] == i + 1
            assert s.game.var(T.OUTS_HANDLED) == s.game.var(F.OUTS)
        assert not s.bump(what, 1)[0]
        for i in range(top):
            assert s.bump(what, -1)[0]
    assert s.mem.read(s.game.g, 2800) == before, 'something else changed'
    put = lambda n, v: s.mem.write(s.game.g + n * 4, v.to_bytes(4, 'little'))
    put(F.STRIKES, 3); assert not s.bump('strikes', -1)[0]; put(F.STRIKES, 0)
    put(F.OUTS, 1); assert not s.bump('outs', 1)[0]; assert s.bump('strikes', 1)[0]  # real out pending
    put(F.OUTS, 0); put(F.STRIKES, 0)
    put(T.ONLINE, 1); assert not s.bump('outs', 1)[0]; put(T.ONLINE, 0)
    # team-only features: team 0 (players 20-28) is human, Pablo #25 starts at fatigue 44
    a261 = s.checked(261)
    s.mem.write(a261 + 1 * 37 + 31, b'\x32')              # a CPU player, fatigue 50
    table = bytearray(s.mem.read(a261, 274 * 37))
    assert s.my_team() == 0 and table[25 * 37 + 31] == 44 and s.rest_team()
    table[25 * 37 + 31] = 0
    assert s.mem.read(a261, 274 * 37) == table, 'stamina touched something else'
    assert s.add_hit(3)[0] and s.add_hit(3)[0] and s.add_hit(1)[0]
    assert s.row(413)[1] == (2, 1, 0, 2, 0) and s.game.var(T.MENU_FLAG) == -1
    put(T.MENU_FLAG, 0)
    for _ in range(8): assert s.add_hit(1)[0]
    assert not s.add_hit(1)[0]
    for p in (21, 21, 18, 19, 20, 22): assert s.add_pitch(p)[0]
    assert not s.add_pitch(23)[0]                          # five kinds is the limit
    assert s.row(319)[1] == (25, 140, 150, 160, 170, 270, 211, 180, 190, 200, 220)
    assert s.specials()[1] == {21: 2, 18: 1, 19: 1, 20: 1, 22: 1}
    a = s.checked(319)
    assert s.mem.ints(a + 22, 11, 2) == (0,) * 11, 'other team changed'
    assert s.mem.ints(s.checked(413) + 10, 5, 2) == (0,) * 5
    s.mem.write(a + 2, bytes(2)); assert not s.add_pitch(21)[0]; s.mem.write(a + 2, (140).to_bytes(2, 'little'))
    s.mem.write(a - 28 + 8, b'\x0b'); assert not s.add_pitch(21)[0]; s.mem.write(a - 28 + 8, b'\x0a')
    g310 = s.game.array(s.game.var(310))
    s.mem.write(g310, b'\x02'); assert not s.rest_team() and not s.add_hit(2)[0]; s.mem.write(g310, b'\x01')
    # stats: only the chosen bytes change, bad input is refused, undo restores
    table = bytearray(s.mem.read(a261, 274 * 37))
    before = bytes(table)
    assert len(s.players()) == 18 and s.players()[0][1].startswith('You: ')
    assert s.set_ratings(25, {4: 100, 21: 90})[0]
    table[25 * 37 + 4], table[25 * 37 + 21] = 100, 90
    assert s.mem.read(a261, 274 * 37) == table
    assert s.set_ratings(25, {4: 50})[0] and s.undo(25)[0]
    assert s.mem.read(a261, 274 * 37) == before, 'undo did not restore'
    for bad in ({4: 101}, {4: -1}, {13: 5}, {31: 5}): assert not s.set_ratings(25, bad)[0]
    assert not s.set_ratings(200, {4: 50})[0]                # not in this game
    s.set_ratings(25, {4: 100}); s.mem.write(a261 + 25 * 37 + 4, b'\x07')   # game resets it
    assert s.undo(25)[0] and s.ratings(25)[4] == 7
    s.mem.write(a261, before)
    app = T.App(fake.pid)
    def spin(t):
        end = time.time() + t
        while time.time() < end:
            app.root.update(); time.sleep(0.02)
    spin(0.5)
    print('hotkeys unavailable:', app.hot.failed or 'none')
    for i in (1, 1, 3, 2):       # strikes +1 +1, outs +1, strikes -1
        ctypes.WinDLL('user32').PostThreadMessageW(app.hot.tid, 0x0312, i, 0)
    spin(0.6)
    now = s.state()
    assert (now['strikes'], now['outs']) == (1, 1), now
    assert s.game.var(T.OUTS_HANDLED) == 1
    assert app.nums['strikes']['text'] == 1, app.nums['strikes']['text']
    print('window shows:', app.batter['text'], '|', app.msg['text'], '|', app.root.geometry())
    app.rest.set(True); s.mem.write(a261 + 25 * 37 + 31, b'\x14'); spin(0.4)
    assert s.mem.read(a261 + 25 * 37 + 31, 1) == b'\0' and app.rest.get()
    assert app.uses['pitch', 21]['text'] == 2 and app.uses['hit', 3]['text'] == 2
    app.edit_stats(); ed = app.editor; spin(0.2)
    ed.pick.current(ed.ids.index(25)); ed.load()
    assert ed.vars[4].get() == str(before[25 * 37 + 4])
    ed.vars[4].set('abc'); ed.apply(); assert 'whole numbers' in ed.msg['text']
    ed.load(); ed.vars[4].set('12'); ed.apply(); spin(0.1)
    assert app.session.ratings(25)[4] == 12 and ed.msg['text'] == '1 stat changed', ed.msg['text']
    ed.undo(); assert app.session.ratings(25)[4] == before[25 * 37 + 4]
    ed.max_buttons[21].invoke()
    assert ed.vars[21].get() == '100' and ed.vars[4].get() == str(before[25 * 37 + 4])
    assert app.session.ratings(25)[21] == before[25 * 37 + 21]      # not written until Apply
    ed.apply(); assert app.session.ratings(25)[21] == 100 and ed.msg['text'] == '1 stat changed'
    ed.fill(T.RATINGS); ed.apply(); assert all(app.session.ratings(25)[c] == 100 for c in T.RATINGS)
    print('editor shows:', ed.pick.get(), '|', ed.msg['text'], '|', ed.win.geometry())
    fake.kill(); fake.wait(); spin(0.5)
    ed.vars[4].set('5'); ed.apply(); print('editor after game closes:', ed.msg['text'])
    assert app.session is None
    print('after game closes:', app.msg['text'])
    print('ALL PASSED')
finally:
    fake.kill()
