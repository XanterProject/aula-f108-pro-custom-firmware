"""Build the patched AULA F108Pro firmware 1.13 image (lighting patch + screen patch, or either alone).

    python firmware/build.py --stock STOCK_1.13.bin [--variant merged|muji|screen] [--macros FILE] [--out OUT.bin]
                             [--patch-out PATCH.json]

STOCK_1.13.bin is RCDATA 4000 of the official 1.13 updater (python tools/fwimage.py extract UPDATER.exe STOCK.bin),
SHA-256 f634586ac9a5be839905272e636c1303927d5ecb4a524ff9dc4d04bc5bcacee9. Any other image is refused.

Variants:
  muji    Fitertom/Muji1412 lighting patch only. Must be byte-identical to upstream (image 91ebe7e0...); proves the toolchain.
  screen  mantikafasi screen patch only, ported to 1.13.
  merged  both (default).
--macros FILE adds Muji's optional FN macros (docs of Muji1412, 09-fn-macros.md) to muji/merged.

Toolchain: ARM GNU 12.2.Rel1 (arm-none-eabi-gcc, ld, objcopy, nm). Found in ./toolchain/*/bin, in ARM_GNU_BIN, or on PATH.

Credits: lighting patch (custom.c, stub.S, fn_macros*) by Fitertom and Muji1412, screen patch (screen.c, ring table) by
mantikafasi, all MIT. Hook addresses for the screen patch were re-derived for 1.13 (src/fw113.h).
"""
import argparse
import glob
import hashlib
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "src"
ROOT = HERE.parent
BASE = 0x1A600
CODE_END_1_13 = 0x1A408            # last stock byte (rodata) before the free area
TRAILER = 0x3FFFC                  # 55 55 AA AA, must stay
STOCK_SHA = "f634586ac9a5be839905272e636c1303927d5ecb4a524ff9dc4d04bc5bcacee9"
MUJI_SHA = "91ebe7e0cbae124d15cdfe1ecc3b8931c1df4b2860c5399e0c102afc13b53567"
CPU = ["-mcpu=cortex-m0", "-mthumb"]
CFLAGS = ["-Os", "-ffreestanding", "-nostdlib"]               # Muji's flags (needed for a byte-identical muji build)
SCREEN_CFLAGS = CFLAGS + ["-fno-builtin", "-fno-jump-tables", "-Wall"]   # no libgcc: Thumb-1 switch tables need it


def tool_dir():
    if os.environ.get("ARM_GNU_BIN"):
        return os.environ["ARM_GNU_BIN"]
    hits = sorted(glob.glob(str(ROOT / "toolchain" / "*" / "bin" / "arm-none-eabi-gcc*")))
    return os.path.dirname(hits[0]) if hits else ""


BIN = tool_dir()


def run(exe, *a):
    exe = os.path.join(BIN, exe) if BIN else exe
    try:
        return subprocess.check_output([exe, *map(str, a)], text=True, stderr=subprocess.STDOUT)
    except subprocess.CalledProcessError as e:
        sys.exit("%s failed:\n%s" % (os.path.basename(exe), e.output))


def bl(src, dst):                                             # Thumb-2 BL encoding
    off = dst - (src + 4)
    assert off % 2 == 0 and -(1 << 24) <= off < (1 << 24)
    s, i1, i2 = (off >> 24) & 1, (off >> 23) & 1, (off >> 22) & 1
    j1, j2 = (~(i1 ^ s)) & 1, (~(i2 ^ s)) & 1
    return struct.pack("<HH", 0xF000 | (s << 10) | ((off >> 12) & 0x3FF), 0xD000 | (j1 << 13) | (j2 << 11) | ((off >> 1) & 0x7FF))


def bl_target(img, a):
    h1, h2 = struct.unpack_from("<HH", img, a)
    if (h1 & 0xF800) != 0xF000 or (h2 & 0xD000) != 0xD000:
        return None
    s = (h1 >> 10) & 1
    i1, i2 = (~((h2 >> 13) ^ s)) & 1, (~((h2 >> 11) ^ s)) & 1
    off = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
    if s:
        off -= 1 << 25
    return a + 4 + off


class Patcher:
    """Writes into the image, refusing overlaps between hooks and anything outside the allowed areas."""

    def __init__(self, stock):
        self.img = bytearray(stock)
        self.stock = stock
        self.owned = {}                                       # address -> owner

    def write(self, addr, data, owner):
        for a in range(addr, addr + len(data)):
            if a in self.owned:
                sys.exit("overlap at %#x: %s and %s" % (a, self.owned[a], owner))
            self.owned[a] = owner
        self.img[addr:addr + len(data)] = data

    def retarget(self, site, expect, new, owner):
        if bl_target(self.img, site) != expect:
            sys.exit("%s: expected BL %#x at %#x, found %s" % (owner, expect, site, self.img[site:site + 4].hex()))
        self.write(site, bl(site, new), owner)


def compile_link(sources, macros_header=None):
    build = HERE / "_build"
    build.mkdir(exist_ok=True)
    objs = []
    for src, flags in sources:
        o = build / (Path(src).name + ".o")
        extra = ["-I", build] if macros_header else []
        run("arm-none-eabi-gcc", *CPU, *flags, *extra, "-I", SRC, "-c", src, "-o", o)
        objs.append(o)
    elf, binf = build / "patch.elf", build / "patch.bin"
    run("arm-none-eabi-ld", "-T", HERE / "link.ld", *objs, "-o", elf)
    # no RAM sections allowed: the patch keeps its state at fixed addresses
    hdr = run("arm-none-eabi-objdump", "-h", elf)
    for line in hdr.splitlines():
        p = line.split()
        if len(p) >= 7 and p[0].isdigit() and p[1] not in (".text",) and int(p[2], 16):
            nxt = hdr.splitlines()[hdr.splitlines().index(line) + 1]
            if "ALLOC" in nxt:
                sys.exit("unexpected allocated section %s (size %s): no .data/.bss allowed" % (p[1], p[2]))
    run("arm-none-eabi-objcopy", "-O", "binary", "-j", ".text", elf, binf)
    sym = {}
    for l in run("arm-none-eabi-nm", elf).splitlines():
        p = l.split()
        if len(p) == 3:
            sym[p[2]] = int(p[0], 16)
    return binf.read_bytes(), sym


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stock", required=True)
    ap.add_argument("--variant", choices=["merged", "muji", "screen"], default="merged")
    ap.add_argument("--macros")
    ap.add_argument("--out")
    ap.add_argument("--patch-out")
    a = ap.parse_args()

    stock = Path(a.stock).read_bytes()
    if hashlib.sha256(stock).hexdigest() != STOCK_SHA:
        sys.exit("not the official 1.13 image (sha256 %s)" % hashlib.sha256(stock).hexdigest())
    light = a.variant in ("merged", "muji")
    screen = a.variant in ("merged", "screen")
    if a.macros and not light:
        sys.exit("--macros needs the lighting patch")

    sources = []
    if light:
        sources += [(SRC / "custom.c", CFLAGS), (SRC / "stub.S", [])]
    if screen:
        chain = ["-DCHAIN_LIGHT"] if light else []            # input_hook -> ui_tick, srx_stub -> rx_stub
        sources += [(SRC / "screen.c", SCREEN_CFLAGS + chain), (SRC / "scr_stub.S", chain)]
    macros = None
    if a.macros:
        sys.path.insert(0, str(SRC))
        import fn_macros_cfg
        try:
            macros = fn_macros_cfg.load(a.macros, stock)
        except fn_macros_cfg.MacroError as e:
            sys.exit("macros: %s" % e)
        build = HERE / "_build"
        build.mkdir(exist_ok=True)
        (build / "fn_macros_cfg.h").write_text(fn_macros_cfg.header(macros, a.macros), encoding="utf-8")
        sources += [(SRC / "fn_macros.c", CFLAGS)]
    code, sym = compile_link(sources, macros_header=bool(macros))

    P = Patcher(stock)
    if not all(b == 0xFF for b in stock[BASE:BASE + len(code)]) or BASE < CODE_END_1_13:
        sys.exit("code area not empty")
    if BASE + len(code) > TRAILER:
        sys.exit("code too large")
    P.write(BASE, code, "code")

    if light:                                                  # Fitertom/Muji hooks (see their build_firmware.py)
        if stock[0x6600:0x6608] == b"\xff" * 8 or stock[0x910:0x91C] != bl(0x910, 0xDDC2) + bl(0x914, 0xEA9C) + bl(0x918, 0x6882):
            sys.exit("lighting: unexpected code at 0x910")
        P.write(0x6600, struct.pack("<HHI", 0x4800, 0x4700, sym["zone_draw"] | 1), "light:zone_draw")
        P.retarget(0x94C, 0xE20C, sym["tick"], "light:tick")
        P.write(0x910, bl(0x910, sym["render_all"]) + struct.pack("<HHHH", 0xBF00, 0xBF00, 0xBF00, 0xBF00), "light:render_all")
        # merged: the screen patch's input_hook goes first (host page) and calls ui_tick itself
        P.retarget(0x91C, 0x10746, sym["input_hook" if screen else "ui_tick"], "light:ui_tick" + (" via screen:input" if screen else ""))
        if stock[0x2E84:0x2E86] != b"\xe2\x21":
            sys.exit("lighting: unexpected code at 0x2E84")
        P.write(0x2E84, b"\xcd", "light:knob")
        P.retarget(0x4BC0, 0x592A, sym["uart_hook"], "light:uart")
        if stock[0x1A28:0x1A2C].hex() != "34490122":
            sys.exit("lighting: unexpected code at 0x1A28")
        # merged: the screen fast path (srx_stub) sees the USB packet first and hands everything else to rx_stub
        P.write(0x1A28, bl(0x1A28, sym["srx_stub" if screen else "rx_stub"]), "light:rx_stub" + (" via screen:fast" if screen else ""))
        if macros:
            P.retarget(0x333A, 0x2D5C, sym["fn_hook"], "light:fn_hook")

    if screen:                                                 # mantikafasi hooks, re-derived for 1.13
        blits = [s for s in range(0x100, CODE_END_1_13, 2) if bl_target(stock, s) == 0x7B82]
        disp = [s for s in range(0x100, CODE_END_1_13, 2) if bl_target(stock, s) == 0x3FC8]
        if len(blits) != 73 or disp != [0x41D2]:
            sys.exit("screen: call sites differ (blit %d, dispatcher %s)" % (len(blits), disp))
        for s in blits:
            if s in P.owned:                                   # inside code the lighting patch replaced (0x6600 head)
                sys.exit("screen: blit site %#x overlaps %s" % (s, P.owned[s]))
            P.retarget(s, 0x7B82, sym["blit_hook"], "screen:blit")
        P.retarget(0x41D2, 0x3FC8, sym["cmd_hook"], "screen:cmd")
        P.retarget(0xF8D0, 0x12F4A, sym["sec_hook"], "screen:sec")
        P.retarget(0x920, 0xF1A2, sym["ui_hook"], "screen:ui")
        if not light:
            P.retarget(0x91C, 0x10746, sym["input_hook"], "screen:input")
            if stock[0x1A28:0x1A2C].hex() != "34490122":
                sys.exit("screen: unexpected code at 0x1A28")
            P.write(0x1A28, bl(0x1A28, sym["srx_stub"]), "screen:fast")
        P.retarget(0x8CCE, 0x93C, sym["tick_hook"], "screen:tick")

    img = bytes(P.img)
    assert img[TRAILER:] == stock[TRAILER:] == b"\x55\x55\xaa\xaa", "trailer changed"
    assert img[:0xC0] == stock[:0xC0], "vector table changed"
    changed = [i for i in range(len(img)) if img[i] != stock[i]]
    assert all(i in P.owned for i in changed), "unowned change"
    sha = hashlib.sha256(img).hexdigest()
    out = Path(a.out or (ROOT / "vendor" / "builds" / ("%s_%s.bin" % (a.variant, sha[:8]))))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(img)
    (HERE / "_build" / "patch.syms.json").write_text(json.dumps(sym, indent=1), encoding="utf-8")
    print("variant %s%s: code %d bytes at %#x..%#x, %d bytes changed, image sha256 %s" % (
        a.variant, " +macros" if macros else "", len(code), BASE, BASE + len(code), len(changed), sha))
    if a.variant == "muji" and not macros:
        print("muji reproduction:", "IDENTICAL to upstream" if sha == MUJI_SHA else "DIFFERS from upstream %s" % MUJI_SHA)
    print("wrote", out)

    if a.patch_out:
        writes, i = [], 0
        while i < len(img):
            if img[i] != stock[i]:
                j = i
                while j < len(img) and img[j] != stock[j]:
                    j += 1
                writes.append({"offset": i, "hex": img[i:j].hex()})
                i = j
            else:
                i += 1
        patch = {"format": 1, "variant": a.variant + ("+macros" if macros else ""),
                 "description": "Patch for the official AULA F108 Pro firmware 1.13 image (RCDATA 4000). Only our bytes.",
                 "stock_image_sha256": STOCK_SHA, "stock_image_size": len(stock), "patched_image_sha256": sha,
                 "writes": writes}
        Path(a.patch_out).write_text(json.dumps(patch, indent=1), encoding="utf-8", newline="\n")
        print("patch file: %s, %d runs" % (a.patch_out, len(writes)))


if __name__ == "__main__":
    main()
