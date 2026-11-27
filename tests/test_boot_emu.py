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
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE  # noqa: E402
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
        # the LCD model only sees bytes sent through the stock byte routine 0x13974; the screen patch's title and fast path
        # write SPI0_DR directly, so feed those writes to the model too (commands still go through the stock 0x7808)
        self.e.uc.hook_add(UC_HOOK_MEM_WRITE, self._spi_dr, begin=0x4001C01C, end=0x4001C01C)

    def _spi_dr(self, uc, acc, addr, size, val, _):
        pc = uc.reg_read(UC_ARM_REG_PC)
        if not (0x13974 <= pc <= 0x1398C) and not self.lcd.in_cmd:
            self.lcd._data(val & 0xFF)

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

    def isr(self, payload):
        """deliver a feature report through the real USB-interrupt hook point 0x1A28 (r4 = USB buffer), like the stock ISR
        does after storing it; -> ('ours' if it continued at 0x19EA, 'stock' if at 0x1A2C, else None), r1, r2 there"""
        from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R4, UC_ARM_REG_SP
        uc = self.e.uc
        self.wr(PKT, bytes(payload) + bytes(64 - len(payload)))
        regs = [UC_ARM_REG_R0 + i for i in range(13)] + [UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC]
        saved = [uc.reg_read(r) for r in regs]
        uc.reg_write(UC_ARM_REG_SP, (saved[13] - 0x100) & ~7)
        uc.reg_write(UC_ARM_REG_R4, USB)
        seen = []

        def stop(u, a, s, _):
            seen.append((a, u.reg_read(UC_ARM_REG_R1), u.reg_read(UC_ARM_REG_R2)))
            u.emu_stop()
        hs = [uc.hook_add(UC_HOOK_CODE, stop, begin=a, end=a) for a in (0x19EA, 0x1A2C)]
        try:
            uc.emu_start(0x1A28 | 1, 0x3FFF0, count=2_000_000)
        except Exception as e:
            print("isr: %s" % e)
            self.fault += 1
        for h in hs:
            uc.hook_del(h)
        for r, v in zip(regs, saved):
            uc.reg_write(r, v)
        if not seen:
            return None, 0, 0
        a, r1, r2 = seen[0]
        return ("ours" if a == 0x19EA else "stock"), r1, r2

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

    # --- fast path: 'S','C' packets drawn from the USB interrupt (entry 0x1A28), host page only
    def fast_counts(b):
        d = b.feature([4, 0x98, 2])
        return int.from_bytes(d[8:12], "little"), int.from_bytes(d[12:14], "little"), int.from_bytes(d[14:16], "little")

    def px(b, x, y):
        fb = b.lcd.fb
        return fb[(y * 240 + x) * 2] << 8 | fb[(y * 240 + x) * 2 + 1]

    r = pat.feature([4, 0x93])
    check("fast path: probe advertises it (data[12] bit 1)", r[12] & 2 == 2, r[12])
    for name, b in (("stock", stock), ("patched", pat)):
        where, r1, r2 = b.isr([4, 0x05])
        check("fast path: vendor packet through 0x1A28 still reaches the stock code (%s)" % name,
              where == "stock" and r1 == FLAGS and r2 == 1, (where, hex(r1), r2))
    run = [0x10, 0x10, 29] + sum(([0xF8, 0x00] for _ in range(29)), [])
    c0 = fast_counts(pat)
    where, _, _ = pat.isr(list(b"SC") + [1] + run)
    c1 = fast_counts(pat)
    check("fast path: outside the host page the packet is consumed but dropped (counted)", where == "ours" and c1[1] == c0[1] + 1
          and c1[0] == c0[0] and px(pat, 16, 16) != 0xF800, (where, c0, c1))
    host_take(pat)
    where, _, _ = pat.isr(list(b"SC") + [1] + run)
    c2 = fast_counts(pat)
    row = [px(pat, x, 16) for x in range(16, 16 + 29)]
    check("fast path: pixel run (29 px) drawn from the interrupt", where == "ours" and set(row) == {0xF800} and c2[0] == c1[0] + 1
          and px(pat, 15, 16) == GREEN and px(pat, 45, 16) == GREEN, (where, set(row), c2))
    bits = bytearray(53)
    w_, h_, x_, y_ = 40, 10, 50, 60
    for k in range(w_ * h_):
        if (k % w_ + k // w_) % 3 == 0:
            bits[k >> 3] |= 1 << (k & 7)
    where, _, _ = pat.isr(list(b"SC") + [2, x_, y_, w_, h_, 0xFF, 0xFF, 0x00, 0x1F] + list(bits))
    good = all(px(pat, x_ + k % w_, y_ + k // w_) == (0xFFFF if (k % w_ + k // w_) % 3 == 0 else 0x001F) for k in range(w_ * h_))
    c3 = fast_counts(pat)
    check("fast path: 1-bit bitmap 40x10 drawn exactly (fg/bg)", where == "ours" and good and c3[0] == c2[0] + 1
          and px(pat, x_ - 1, y_) == GREEN and px(pat, x_ + w_, y_ + h_ - 1) == GREEN, (where, good, c3))
    for name, pk in (("run n=30", list(b"SC") + [1, 0, 0, 30]), ("run past x=239", list(b"SC") + [1, 230, 0, 20]),
                     ("bitmap w*h>424", list(b"SC") + [2, 0, 0, 30, 15]), ("unknown op", list(b"SC") + [7])):
        before = fast_counts(pat)
        where, _, _ = pat.isr(pk + [0] * 4)
        after = fast_counts(pat)
        check("fast path: malformed (%s) rejected and counted, nothing drawn" % name,
              where == "ours" and after[2] == before[2] + 1 and after[0] == before[0], (where, before, after))
    pat.wr(0x200002AC, [0])                                  # a DMA blit still in flight
    before = fast_counts(pat)
    pat.isr(list(b"SC") + [1, 0, 100, 1, 0, 0])
    after = fast_counts(pat)
    pat.wr(0x200002AC, [1])
    check("fast path: display busy (DMA) -> dropped, counted", after[1] == before[1] + 1 and px(pat, 0, 100) == GREEN, (before, after))
    pat.wr(0x20002E00 + 204, [1])                            # S->mdraw: the main loop is drawing
    pat.isr(list(b"SC") + [1, 0, 101, 1, 0, 0])
    after2 = fast_counts(pat)
    pat.wr(0x20002E00 + 204, [0])
    check("fast path: main loop drawing (mdraw) -> dropped, counted", after2[1] == after[1] + 1 and px(pat, 0, 101) == GREEN,
          (after, after2))
    pat.slices(100)
    check("fast path: no fault, main loop still runs", pat.fault == 0, pat.fault)
    pat.feature([4, 0x92, 0, 0])
    pat.slices(400)

if light:
    # a fresh boot: after the long screen checks the emulated keyboard has idled long enough for the stock lighting to
    # take over some LEDs (seen on build #4 too), which would make the direct-RGB checks depend on test order
    lb = boot(PATCHED_P, "patched (fresh boot for the lighting checks)") if screen else pat
    z = [76, 77, 78, 79, 83]
    zs, zp = stock.leds(z), lb.leds(z)
    check("lighting: arrow zone differs from stock (battery gradient drawn)", zs != zp, (zs, zp))
    # direct RGB: hand rx_handler a packet the way rx_stub does (r0 = USB buffer 0x20001340, feature report from +0x14)
    pkt = bytearray(64)
    pkt[0:4] = b"RGBD"
    pkt[4], pkt[5], pkt[6] = 0, 18, 0
    for i in range(18):
        pkt[8 + 3 * i:11 + 3 * i] = bytes((200, 10 * i, 255 - 10 * i))
    lb.wr(PKT, bytes(pkt))
    lb.call(SYMS["rx_handler"], USB)
    lb.slices(20)
    got = lb.leds(range(18))
    check("lighting: direct RGB packet reaches the LED planes", any(g != (0, 0, 0) for g in got) and got[0][0] > 0,
          (got[:4], "flag %d stamp %d ticks %d" % (lb.rd(0x200001FA)[0], lb.rd(0x200001FB)[0], struct.unpack("<H", lb.rd(0x200001F8, 2))[0] >> 6 & 0xFF)))
    pkt[8:11] = bytes((10, 250, 20))                         # the same through the real interrupt entry (merged: fast path first)
    where, _, _ = lb.isr(bytes(pkt))
    now = lb.leds(range(3))
    lb.slices(20)
    got2 = lb.leds(range(3))
    # judged right after the packet: in the emulator the stock code clears some planes again within ~20 slices even with
    # direct mode on (build #4 too; GPIO reads are all zero here). On hardware direct RGB holds (FLASH_LOG #2).
    check("lighting: direct RGB through 0x1A28 still handled (chain to rx_stub)", where == "ours" and now[0] == (10, 250, 20),
          (where, "right after", now, "after 20 slices", got2, "flag %d" % lb.rd(0x200001FA)[0]))
    lb.wr(PAGE, [1])                                        # Muji's ui_test3: home page, let the UI settle, then a knob turn
    lb.slices(300)
    lb.slices(50)
    lb.post(9)
    lb.slices(400)
    check("lighting: knob turn on the home screen opens menu page 0x20", lb.rd(PAGE)[0] == 0x20, hex(lb.rd(PAGE)[0]))
    check("lighting: no fault in menu", lb.fault == 0)

if SHOTS:
    os.makedirs(SHOTS, exist_ok=True)
    pat.lcd.image(2).save(os.path.join(SHOTS, "patched_end.png"))
    stock.lcd.image(2).save(os.path.join(SHOTS, "stock_end.png"))

print("\nALL PASS" if ok else "\nSOME FAILED")
sys.exit(0 if ok else 1)
