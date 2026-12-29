"""Runs the trainer against fake_game.py."""
import ctypes, os, subprocess, sys, tempfile, time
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
    # whole team: every stat of your nine players and nothing else, then all of it back
    everything = (*T.RATINGS, *T.ACCURACY)
    s.set_ratings(25, {4: 77}); s.set_ratings(1, {4: 66}); assert s.max_team()[0]
    want = bytearray(before); want[1 * 37 + 4] = 66
    for p in range(20, 29):
        for col in everything: want[p * 37 + col] = 100
    assert s.mem.read(a261, 274 * 37) == want, 'wrong bytes for the team'
    assert s.undo_team()[0] and s.undo(1)[0] and s.mem.read(a261, 274 * 37) == before
    put(T.ONLINE, 1); assert not s.max_team()[0]; put(T.ONLINE, 0)
    s.mem.write(g310, b'\x02'); assert not s.max_team()[0]; s.mem.write(g310, b'\x01')
    assert s.mem.read(a261, 274 * 37) == before
    assert s.max_team(True)[0]                               # four stats beyond 100
    for p in range(20, 29):
        for col in (4, 5, 7, 8): want[p * 37 + col] = 255
    want[1 * 37 + 4] = before[1 * 37 + 4]
    assert s.mem.read(a261, 274 * 37) == want and s.undo_team()[0] and s.mem.read(a261, 274 * 37) == before
    for bad in ({7: 256}, {8: -1}, {9: 101}, {4: -1}, {13: 5}, {31: 5}): assert not s.set_ratings(25, bad)[0]
    assert not s.set_ratings(200, {4: 50})[0]                # not in this game
    s.set_ratings(25, {4: 100}); s.mem.write(a261 + 25 * 37 + 4, b'\x07')   # game resets it
    assert s.undo(25)[0] and s.ratings(25)[4] == 7
    s.mem.write(a261, before)
    # fast forward: V is the game's frame time, which its scripts also write
    V = T.FRAME_TIME; pace = lambda: s.game.var(V)
    assert s.keep_speed() is None and pace() == 6                      # unused: hands off
    put(V, 1); s.keep_speed(); assert pace() == 1; put(V, 6)
    assert s.set_fast(True)[0] and pace() == 1 and s.keep_speed() is None and pace() == 1
    put(V, 2); assert 'pitch' in s.keep_speed() and pace() == 2 and not s.fast    # next pitch
    ok, text = s.set_fast(True)                                        # pressed during the pitch
    assert ok and 'after' in text and pace() == 2 and s.keep_speed() is None and pace() == 2 and s.fast
    assert s.set_fast(False)[0] and pace() == 2 and s.set_fast(True)[0]
    put(V, 6); assert s.keep_speed() is None and pace() == 1 and s.fast
    put(V, 2); assert s.keep_speed() and pace() == 2 and not s.fast
    put(V, 6); s.set_fast(True); assert s.set_fast(False)[0] and pace() == 6      # manual stop
    s.set_fast(True); put(V, 3); assert s.keep_speed() and pace() == 3 and not s.fast   # other screen
    assert not s.set_fast(True)[0] and pace() == 3
    put(V, 1); s.keep_speed(); assert pace() == 6                      # it restored our speed
    s.set_fast(True); put(T.ONLINE, 1); assert s.keep_speed() and pace() == 6 and not s.set_fast(True)[0]
    put(V, 1); s.keep_speed(); assert pace() == 1                      # online: hands off
    put(T.ONLINE, 0); put(V, 6)
    # the waits between pitches, held by the room variables
    room = s.room
    R = lambda n: s.mem.ints(room + n * 4, 1)[0]
    def rput(**kw):
        for n, v in kw.items(): s.mem.write(room + getattr(T, n) * 4, v.to_bytes(4, 'little'))
    assert room and room % 0x2000 == 0x1000, 'took a look-alike'
    block = lambda: s.mem.read(room - 0x1000, 0x2000)
    rput(PITCHER_READY=0, PITCH_WAIT=30); quiet = block()
    s.keep_speed(); assert block() == quiet                            # off: hands off
    s.set_fast(True); s.keep_speed(); assert R(T.SKIP_THROW) == 1 and R(T.PITCH_WAIT) == 30
    rput(SKIP_THROW=0); assert block() == quiet                        # nothing else was touched
    s.keep_speed(); assert R(T.SKIP_THROW) == 1                        # the game cleared it: set again
    rput(PITCHER_READY=1, SKIP_THROW=0, BATTER_READY=0); s.keep_speed()
    assert R(T.SKIP_THROW) == 0 and R(T.PITCH_WAIT) == 30              # batter not ready
    rput(BATTER_READY=1, BALL=2); s.keep_speed(); assert R(T.PITCH_WAIT) == 30      # ball in the air
    rput(BALL=0, SWING=1); s.keep_speed(); assert R(T.PITCH_WAIT) == 30
    rput(SWING=0); put(T.FIELDING_CONTROL, 1); s.keep_speed(); assert R(T.PITCH_WAIT) == 30   # you pitch
    put(T.FIELDING_CONTROL, 2); s.keep_speed(); assert R(T.PITCH_WAIT) == 0
    put(V, 2); assert s.keep_speed(); rput(PITCHER_READY=0); s.keep_speed(); assert R(T.SKIP_THROW) == 0
    s.set_fast(True); s.keep_speed(); assert R(T.SKIP_THROW) == 0      # armed during a pitch: waits
    put(V, 6); s.keep_speed(); assert R(T.SKIP_THROW) == 1; s.set_fast(False)
    # talking holds up the pitch: Esc is enabled and pressed, then the keys come back
    real_esc, escs = T.press_esc, []
    T.press_esc = escs.append
    rput(SKIP_THROW=0, PITCHER_READY=1, KEYS_ON=1, SPEECH_QUEUE=1); s.set_fast(True)
    for _ in range(4): s.keep_speed()
    assert R(T.KEYS_ON) == 0 and escs == [fake.pid] * 2
    rput(SPEECH_QUEUE=0); put(T.SPEECH, 2140); s.keep_speed(); assert R(T.KEYS_ON) == 0
    put(T.SPEECH, 0); s.keep_speed(); assert R(T.KEYS_ON) == 1
    n = len(escs); s.keep_speed(); assert len(escs) == n
    rput(PITCH_DONE=1, SPEECH_QUEUE=1); s.keep_speed(); assert R(T.KEYS_ON) == 1 and len(escs) == n
    rput(PITCH_DONE=0); s.keep_speed(); assert R(T.KEYS_ON) == 0
    s.set_fast(False); assert R(T.KEYS_ON) == 1                        # stopped by hand
    s.set_fast(True); s.keep_speed(); assert R(T.KEYS_ON) == 0
    put(V, 2); s.keep_speed(); assert R(T.KEYS_ON) == 1 and not s.fast # next pitch
    put(V, 6); rput(KEYS_ON=0); s.set_fast(True); s.keep_speed(); rput(SPEECH_QUEUE=0); s.keep_speed()
    assert R(T.KEYS_ON) == 0; s.set_fast(False)                        # was 0 already: left alone
    T.press_esc = real_esc
    win = subprocess.Popen([sys.executable, '-c', 'import tkinter as t;r=t.Tk();r.geometry("120x40+0+0");'
                            'r.bind("<Escape>",lambda e:r.destroy());r.after(8000,lambda:sys.exit(3));import sys;'
                            'r.update();print("up",flush=True);r.mainloop()'], stdout=subprocess.PIPE)
    try:
        win.stdout.readline(); T.press_esc(fake.pid); time.sleep(0.4); assert win.poll() is None, 'Esc went astray'
        T.press_esc(win.pid); assert win.wait(5) == 0, 'Esc did not arrive'
    finally:
        win.kill()
    rput(SKIP_THROW=0, PITCHER=7); assert not s.set_fast(True)[0] and pace() == 6    # block not recognised
    rput(PITCHER=25); assert s.set_fast(True)[0]
    rput(PITCHER=7, PITCHER_READY=0); s.keep_speed(); assert R(T.SKIP_THROW) == 0    # changed meanwhile
    rput(PITCHER=25, PITCHER_READY=1); s.set_fast(False); assert pace() == 6
    beeped = []
    T.winsound.Beep = lambda *a: beeped.append(a)
    T.SETTINGS = os.path.join(tempfile.mkdtemp(), 'settings.json')      # not the user's own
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
    speed_key = [h[3] for h in T.HOTKEYS].index('speed') + 1
    press = lambda: (ctypes.WinDLL('user32').PostThreadMessageW(app.hot.tid, 0x0312, speed_key, 0), spin(0.3))
    assert len(beeped) == 4
    press(); assert pace() == 1 and app.fast.get()
    put(V, 2); spin(0.3); assert pace() == 2 and not app.fast.get(), 'did not stop at the pitch'
    put(V, 6); app.fast.set(True); assert pace() == 1; press(); assert pace() == 6 and not app.fast.get()
    app.fast.set(True); app.close(); assert pace() == 6; app.fast.set(False)
    put(V, 3); app.fast.set(True); assert pace() == 3 and not app.fast.get(); put(V, 6); spin(0.3)
    del beeped[4:]
    # beeps: on at first, silent when switched off, and remembered
    assert len(beeped) == 4 and app.beeps.get() and not os.path.exists(T.SETTINGS)
    app.beeps.set(False); app.bump('balls', 1); app.bump('balls', -1); spin(0.2)
    assert len(beeped) == 4 and T.load_settings() == {'beeps': False}
    app.beeps.set(True); app.bump('balls', 1); app.bump('balls', -1); spin(0.2)
    assert len(beeped) == 6 and T.load_settings() == {'beeps': True}
    for bad in ('', '[]', '{"beeps": 3}'):
        open(T.SETTINGS, 'w').write(bad); assert T.load_settings() == {'beeps': True}
    os.remove(T.SETTINGS); os.rmdir(os.path.dirname(T.SETTINGS))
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
    ed.team_max.invoke(); assert app.session.ratings(20)[14] == 100 and ed.vars[14].get() == '100' and '9 players' in ed.msg['text']
    ed.vars[7].set('101'); ed.apply(); assert 'Power must be from 0 to 100' == ed.msg['text']
    ed.beyond.set(True); ed.apply(); assert app.session.ratings(25)[7] == 101
    for col in (4, 5, 8, 9): ed.max_buttons[col].invoke()
    assert [ed.vars[c].get() for c in (4, 5, 8, 9)] == ['255', '255', '255', '100']
    ed.fill(T.RATINGS); assert [ed.vars[c].get() for c in (7, 8, 9)] == ['255', '255', '100']
    ed.limited[7][1].step(1); assert ed.vars[7].get() == '255'
    ed.vars[9].set('101'); ed.apply(); assert 'Vision must be from 0 to 100' == ed.msg['text']
    ed.team_max.invoke(); r = app.session.ratings(22); assert (r[4], r[5], r[7], r[8], r[9], r[14]) == (255, 255, 255, 255, 100, 100)
    if len(sys.argv) > 1:                                  # save a picture of the window
        from PIL import ImageGrab
        spin(0.4); ImageGrab.grab(window=int(ed.win.frame(), 16)).save(sys.argv[1])
    ed.beyond.set(False); ed.fill([7]); assert ed.vars[7].get() == '100'
    ed.team_undo.invoke(); assert app.session.ratings(20)[14] == before[20 * 37 + 14]
    print('editor shows:', ed.pick.get(), '|', ed.msg['text'], '|', ed.win.geometry())
    fake.kill(); fake.wait(); spin(0.5)
    ed.vars[4].set('5'); ed.apply(); print('editor after game closes:', ed.msg['text'])
    assert app.session is None and not app.fast.get()
    app.fast.set(True); assert not app.fast.get()
    print('after game closes:', app.msg['text'])
    print('ALL PASSED')
finally:
    fake.kill()
