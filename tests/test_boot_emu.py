"""Whole-firmware emulator test: boot the real image, run the main loop with SysTick, drive both patches end to end.

    python -I tests/test_boot_emu.py STOCK_1.13.bin PATCHED.bin [SYMS.json] [--shots DIR]

Uses Muji1412's Unicorn model of the SN32F290 (tests/emu_muji.py, tests/lcd_muji.py; MIT, from Fitertom/Muji1412
dev/). GPIO reads return zeros, so this catches crashes, hangs, wrong addresses and hook mix-ups, not timing.
Checks (each on the stock image too where it makes sense, as a control):
  boot + 600 SysTick slices without UcError / HardFault, main loop keeps running
  stock vendor command through the real main-loop path (0x41A2) still acked identically
  screen: probe 04 93 and fillrect 04 90 through the real path; music overlay frames drawn on the clock page
  lighting: arrow-zone battery gradient, direct RGB packets reach the LED planes, menu page 0x20 opens on a knob turn
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from emu_muji import Emu  # noqa: E402
from lcd_muji import LCD, Blit, ExtFlash  # noqa: E402
from unicorn import UC_HOOK_CODE  # noqa: E402
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R0  # noqa: E402

args = [a for a in sys.argv[1:] if not a.startswith("--")]
STOCK_P, PATCHED_P = args[0], args[1]
SYMS = json.load(open(args[2] if len(args) > 2 else os.path.join(os.path.dirname(__file__), "..", "firmware", "_build", "patch.syms.json")))
SHOTS = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else None

USB, PKT, FLAGS = 0x20001340, 0x20001354, 0x20000040
PAGE, UIQ_BASE, UIQ = 0x2000022E, 0x20000228, 0x20002129
HARDFAULT = 0x9B6
LED = (0x20001842, 0x20001968, 0x20001A8E)
ok = True


def check(name, cond, info=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name, info if not cond or info else "")


class Board:
    def __init__(self, path):
        self.e = Emu(path)
        self.e.reset()
        self.lcd = LCD(self.e)
        self.xf = ExtFlash(self.e)
        self.bl = Blit(self.e, self.lcd, self.xf)
        self.loop = 0
        self.fault = 0
        self.e.uc.hook_add(UC_HOOK_CODE, self._loop, begin=0x8FC, end=0x8FC)       # main loop: bl 0x468 each pass
        self.e.uc.hook_add(UC_HOOK_CODE, self._fault, begin=HARDFAULT, end=HARDFAULT)
        self.systick = struct.unpack_from("<I", self.e.image, 15 * 4)[0] & ~1

    def _loop(self, *a):
        self.loop += 1

    def _fault(self, *a):
        self.fault += 1

    def boot(self):
        self.e.run(30_000_000)
        return self.slices(300)

    def slices(self, n, per=20000):
        return self.e.run_slices(n, per, systick=self.systick)

    def rd(self, a, n=1):
        return bytes(self.e.uc.mem_read(a, n))

    def wr(self, a, b):
        self.e.uc.mem_write(a, bytes(b))

    def post(self, ev):                                      # UI event, like Muji's ui_test3.py
        i = self.rd(UIQ_BASE + 2)[0]
        self.wr(UIQ + i, [ev])
        i += 1
        self.wr(UIQ_BASE + 2, [0 if i > 0x31 else i])

    def call(self, fn, r0=0, limit=3_000_000):
        """run fn(r0) to its return like an interrupt: every register of the interrupted code is saved first"""
        from unicorn import UcError
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_SP
        uc = self.e.uc
        regs = [UC_ARM_REG_R0 + i for i in range(13)] + [UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC]
        saved = [uc.reg_read(r) for r in regs]
        uc.reg_write(UC_ARM_REG_SP, (saved[13] - 0x80) & ~7)  # below the interrupted frame
        uc.reg_write(UC_ARM_REG_R0, r0)
        uc.reg_write(UC_ARM_REG_LR, 0x3FFF0 | 1)
        try:
            uc.emu_start(fn | 1, 0x3FFF0, count=limit)
        except UcError as e:
            print("call %#x: UcError %s" % (fn, e))
            self.fault += 1
        for r, v in zip(regs, saved):
            uc.reg_write(r, v)
        return self.rd(PKT + 3)[0]

    def feature(self, payload):
        """deliver a feature report the way the USB handler leaves it, then run the main-loop command path 0x41A2"""
        self.wr(PKT, bytes(payload) + bytes(64 - len(payload)))
        self.wr(FLAGS, [self.rd(FLAGS)[0] | 1])
        self.call(0x41A2)
        return self.rd(PKT, 64)

    def leds(self, idx):
        return [tuple(struct.unpack("<H", self.rd(p + 2 * i, 2))[0] for p in LED) for i in idx]


def boot(path, name):
    b = Board(path)
    ran = b.boot()
    check("%s: boots and runs 300 SysTick slices" % name, ran and b.fault == 0 and b.loop > 50, "loop passes %d, faults %d" % (b.loop, b.fault))
    return b


stock = boot(STOCK_P, "stock")
pat = boot(PATCHED_P, "patched")
light = "rx_handler" in SYMS
screen = "cmd_hook" in SYMS

# --- a stock vendor command through the real path behaves the same (0x05 = a harmless query in both)
for cmd in (0x05, 0x10, 0x55):
    a = stock.feature([4, cmd])
    p = pat.feature([4, cmd])
    check("stock command 04 %02x: same reply through the real path" % cmd, a[3] == p[3] and a[:16] == p[:16], (a[:8].hex(), p[:8].hex()))

if screen:
    r = pat.feature([4, 0x93])
    check("screen: probe 04 93 acked with PAT v5", r[3] == 1 and r[8:12] == b"PAT\x05", r[:12].hex())
    r = stock.feature([4, 0x93])
    check("control: stock firmware nacks 04 93", r[3] == 0xFF, r[:4].hex())
    pat.wr(0x200002AC, [1])
    pat.lcd.xoff, pat.lcd.yoff = pat.rd(0x20000222)[0], pat.rd(0x20000223)[0]   # real panel offset, not the model's guess
    w0 = pat.lcd.writes
    r = pat.feature([4, 0x90, 10, 20, 19, 24, 0xF8, 0x00])
    fb = pat.lcd.fb
    px = [(fb[(y * 240 + x) * 2] << 8) | fb[(y * 240 + x) * 2 + 1] for y in range(20, 25) for x in range(10, 20)]
    check("screen: fillrect 04 90 acked and painted 10x5 red pixels", r[3] == 1 and set(px) == {0xF800} and pat.lcd.writes - w0 >= 50,
          (r[3], set(px), pat.lcd.writes - w0))
    # music overlay on the clock page while the main loop runs
    pat.wr(PAGE, [1])
    title = b"Merged firmware test title that scrolls"
    pat.feature([4, 0x95, 0, len(title)] + list(title))
    pat.feature([4, 0x97, len(title)])
    pat.feature([4, 0x94, 1, 30, 120, 60])
    pat.slices(400)
    d = pat.feature([4, 0x98, 0])
    w = [int.from_bytes(d[8 + 4 * i:12 + 4 * i], "little") for i in range(14)]
    check("screen: overlay runs in the main loop (ticks, ui calls, frames)", d[3] == 1 and w[0] > 0 and w[6] > 100 and w[7] >= 1,
          "ticks %d ui_calls %d frames %d page %d" % (w[0], w[6], w[7], w[10] & 0xFF))
    check("screen: no fault while overlay runs", pat.fault == 0 and pat.loop > 200, (pat.fault, pat.loop))

    # --- host page (04 92 1): nothing of the stock UI may land on the host picture; mode 0 / knob gives the screen back
    GREEN = 0xF81F                                           # 'host colour': magenta (the overlay bar itself is 0x07E0)

    def green_share(b):
        return len(green_px(b)) / (240 * 135)

    def green_px(b):
        fb = b.lcd.fb
        return [(i // 2 % 240, i // 480) for i in range(0, 240 * 135 * 2, 2) if (fb[i] << 8 | fb[i + 1]) == GREEN]

    def green_box(b):
        p = green_px(b)
        return (min(x for x, _ in p), min(y for _, y in p), max(x for x, _ in p), max(y for _, y in p)) if p else None

    def mode_of(b):
        d = b.feature([4, 0x98, 0])
        return int.from_bytes(d[8 + 40:12 + 40], "little") >> 16 & 0xFF

    def host_take(b):
        r = b.feature([4, 0x92, 1, 0])
        b.wr(0x200002AC, [1])
        f = b.feature([4, 0x90, 0, 0, 239, 134, GREEN >> 8, GREEN & 0xFF])
        return r[3] == 1 and f[3] == 1

    r = pat.feature([4, 0x93])
    check("host page: probe advertises the host page (data[12] bit 0)", r[12] & 1 == 1, r[8:13].hex())
    pat.wr(PAGE, [1])
    pat.slices(300)
    ok_take = host_take(pat)
    check("host page: 04 92 1 switches to page 0x21", ok_take and pat.rd(PAGE)[0] == 0x21, (ok_take, hex(pat.rd(PAGE)[0])))
    pat.call(0x100AE)                                        # the stock page redraw: queues date, battery, clock digits
    pat.slices(400)
    g = green_share(pat)
    check("host page: stock UI draws nothing over the host picture (page redraw queued)", g == 1.0, "green %.4f" % g)
    pat.feature([4, 0x92, 0, 0])
    pat.slices(400)
    g = green_share(pat)
    check("host page: 04 92 0 returns to the clock page and repaints it", pat.rd(PAGE)[0] == 1 and g == 0 and mode_of(pat) == 0,
          (hex(pat.rd(PAGE)[0]), "green %.4f" % g, green_box(pat)))
    host_take(pat)
    pat.post(9)                                              # knob turn while the host owns the screen
    pat.slices(400)
    g = green_share(pat)
    check("host page: knob turn gives the screen back (clock page, mode 0, repainted)",
          pat.rd(PAGE)[0] == 1 and mode_of(pat) == 0 and g == 0, (hex(pat.rd(PAGE)[0]), mode_of(pat), "green %.4f" % g))
    host_take(pat)
    pat.wr(PAGE, [1])                                        # firmware changes page itself (time sync / FN keys)
    pat.slices(50)
    check("host page: a page change by the firmware ends host mode", mode_of(pat) == 0, mode_of(pat))
    pat.slices(300)
    if not light:                                            # screen-only: knob ring clock -> GIF exists without the menu
        pat.post(9)
        pat.slices(400)
        gif = pat.rd(PAGE)[0]
        host_take(pat)
        pat.feature([4, 0x92, 0, 0])
        pat.slices(400)
        check("host page: returns to the GIF page it came from", gif == 12 and pat.rd(PAGE)[0] == 12 and green_share(pat) == 0,
              (gif, hex(pat.rd(PAGE)[0])))
        pat.post(8)
        pat.slices(400)
    else:                                                    # from the lighting menu: back to the clock, menu state cleared
        pat.post(9)
        pat.slices(400)
        menu = pat.rd(PAGE)[0]
        host_take(pat)
        pat.feature([4, 0x92, 0, 0])
        pat.slices(400)
        check("host page: entered from the lighting menu, returns to the clock page with the menu closed",
              menu == 0x20 and pat.rd(PAGE)[0] == 1 and pat.rd(0x200001FC)[0] & 0x80 == 0 and green_share(pat) == 0,
              (hex(menu), hex(pat.rd(PAGE)[0]), hex(pat.rd(0x200001FC)[0])))
    check("host page: no fault", pat.fault == 0, pat.fault)

if light:
    z = [76, 77, 78, 79, 83]
    zs, zp = stock.leds(z), pat.leds(z)
    check("lighting: arrow zone differs from stock (battery gradient drawn)", zs != zp, (zs, zp))
    # direct RGB: hand rx_handler a packet the way rx_stub does (r0 = USB buffer 0x20001340, feature report from +0x14)
    pkt = bytearray(64)
    pkt[0:4] = b"RGBD"
    pkt[4], pkt[5], pkt[6] = 0, 18, 0
    for i in range(18):
        pkt[8 + 3 * i:11 + 3 * i] = bytes((200, 10 * i, 255 - 10 * i))
    pat.wr(PKT, bytes(pkt))
    pat.call(SYMS["rx_handler"], USB)
    pat.slices(20)
    got = pat.leds(range(18))
    check("lighting: direct RGB packet reaches the LED planes", any(g != (0, 0, 0) for g in got) and got[0][0] > 0, got[:4])
    pat.wr(PAGE, [1])                                        # Muji's ui_test3: home page, let the UI settle, then a knob turn
    pat.slices(300)
    pat.slices(50)
    pat.post(9)
    pat.slices(400)
    check("lighting: knob turn on the home screen opens menu page 0x20", pat.rd(PAGE)[0] == 0x20, hex(pat.rd(PAGE)[0]))
    check("lighting: no fault in menu", pat.fault == 0)

if SHOTS:
    os.makedirs(SHOTS, exist_ok=True)
    pat.lcd.image(2).save(os.path.join(SHOTS, "patched_end.png"))
    stock.lcd.image(2).save(os.path.join(SHOTS, "stock_end.png"))

print("\nALL PASS" if ok else "\nSOME FAILED")
sys.exit(0 if ok else 1)
