"""Test stand-in: lays out memory the way the finder expects, then changes the count.
argv: value width of the globals, table stride, array header size, tag ids (0/1)"""
import ctypes, json, os, struct, sys, time
gw, stride, H, tag = map(int, sys.argv[1:5])
still = len(sys.argv) > 5   # any 5th argument: leave the count alone
S = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'signatures.json')))
k = ctypes.WinDLL('kernel32')
k.VirtualAlloc.restype = ctypes.c_void_p
k.VirtualAlloc.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint, ctypes.c_uint]
def alloc(n):
    for hint in range(0x20000000, 0x60000000, 0x1000000):
        p = k.VirtualAlloc(hint, n, 0x3000, 4)
        if p: return p
put = lambda a, b: ctypes.memmove(a, b, len(b))
g, tab, heap = alloc(4096), alloc(65536), alloc(65536)
fmt = {2: '<h', 4: '<i'}[gw]
def var(n, v): put(g + n * gw, struct.pack(fmt, v))
T = 0x33539000 if tag else 0
for n, v in S['const'].items(): var(int(n), v)
def array(i, off, data, shape=(5, 0, 9, 0, 0)):
    if H == 28: put(heap + off, struct.pack('<5i', *shape))
    return place(i, off, data)
def place(i, off, data): put(tab + i * stride, struct.pack('<I', heap + off)); put(heap + off + H, data); return i | T
rows = bytearray(274 * 37)
for p, v in S['rows'].items():
    for c in range(1, 26): rows[int(p) * 37 + c] = 20 + (int(p) * 7 + c * 5) % 60     # made-up ratings
    for c, x in zip(S['columns'], v): rows[int(p) * 37 + c] = x
rows[25 * 37 + 31] = 44
var(261, array(50, 0x100, bytes(rows), (3, 0, 36, 0, 273)))
L0 = array(61, 0x5000, struct.pack('<10h', *range(20, 30))); L1 = array(62, 0x5100, struct.pack('<10h', *range(1, 11)))
var(264, L0); var(265, L1)
O1 = array(63, 0x5500, struct.pack('<9h', 1, 2, 25, 4, 5, 6, 7, 8, 9))
var(310, array(70, 0x5200, struct.pack('<27i', 1,0,0,0,L0,L0,0,3,0, 2,0,0,0,L1,O1,0,5,0, *[0]*9)))
var(319, array(80, 0x5300, struct.pack('<22h', 25,140,150,160,170,270,0,0,0,0,0, *[0]*11), (5, 0, 10, 0, 1)))
var(413, array(81, 0x5400, bytes(20), (5, 0, 4, 0, 1)))
var(442, 1); var(443, 2); var(2, 6)
# room variables of the field, after two look-alikes that must not be used
room = alloc(8192)
for off, bad in ((0, {25: 7}), (1024, {4: 9}), (4096, {})):
    for n, v in {6: O1, 7: 2, 8: 25, 17: 1, 25: 1, 28: 1, **bad}.items(): put(room + off + n * 4, struct.pack('<i', v))
var(294, 1); var(292, 25)
print('ready', flush=True)
for i in range(400):
    if not still: var(290, i % 3); var(291, i // 3 % 3)
    time.sleep(0.4)
