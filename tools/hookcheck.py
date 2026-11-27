"""Check both upstream patches' hook sites and free areas against a firmware image (read-only).

    python tools/hookcheck.py IMAGE.bin

Re-implements the expectations asserted by Fitertom/Muji `build_firmware.py` and mantikafasi `build.py`, so we can see
which of them hold on a given image without running the upstream build scripts.
"""
import collections
import struct
import sys


def bl_target(img, a):
    h1, h2 = struct.unpack_from("<HH", img, a)
    if (h1 & 0xF800) != 0xF000 or (h2 & 0xD000) != 0xD000:
        return None
    s = (h1 >> 10) & 1
    i1 = (~((h2 >> 13) ^ s)) & 1
    i2 = (~((h2 >> 11) ^ s)) & 1
    off = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
    if s:
        off -= 1 << 25
    return a + 4 + off


def code_end(img):
    # last non-0xFF byte below 0x1A000 (code + rodata extent before the free gap)
    i = 0x1A000
    while i > 0 and img[i - 1] == 0xFF:
        i -= 1
    return i


def free_runs(img, lo, hi, min_len=256):
    out, i = [], lo
    while i < hi:
        if img[i] == 0xFF:
            j = i
            while j < hi and img[j] == 0xFF:
                j += 1
            if j - i >= min_len:
                out.append((i, j))
            i = j
        else:
            i += 1
    return out


def main(path):
    img = open(path, "rb").read()
    ok = lambda c: "OK  " if c else "FAIL"
    print("image", path, "size %#x, sp %#x, reset %#x" % (len(img), *struct.unpack_from("<II", img, 0)))
    end = code_end(img)
    print("code/rodata end (before 0x1A000): %#x" % end)
    print("free runs >= 256 B in 0x10000..0x40000:", [(hex(a), hex(b), b - a) for a, b in free_runs(img, 0x10000, 0x40000)][:12])

    print("\n-- Fitertom/Muji (lighting) expectations")
    fit = [
        ("0x094C bl 0xE20C (tick)", bl_target(img, 0x94C) == 0xE20C),
        ("0x0910 bl 0xDDC2 (render)", bl_target(img, 0x910) == 0xDDC2),
        ("0x0914 bl 0xEA9C", bl_target(img, 0x914) == 0xEA9C),
        ("0x0918 bl 0x6882", bl_target(img, 0x918) == 0x6882),
        ("0x091C bl 0x10746 (ui)", bl_target(img, 0x91C) == 0x10746),
        ("0x2E84 movs r1,#0xE2 (knob mute)", img[0x2E84:0x2E86] == b"\xe2\x21"),
        ("0x4BC0 bl 0x592A (uart)", bl_target(img, 0x4BC0) == 0x592A),
        ("0x1A28 ldr r1,=..; movs r2,#1 (USB rx)", img[0x1A28:0x1A2C].hex() == "34490122"),
        ("0x333A bl 0x2D5C (fn macros)", bl_target(img, 0x333A) == 0x2D5C),
        ("0x1A600.. free (4.6 KB)", all(b == 0xFF for b in img[0x1A600:0x1A600 + 0x1200])),
    ]
    for n, c in fit:
        print(" ", ok(c), n)

    print("\n-- mantikafasi (screen) expectations")
    sites = collections.Counter()
    for a in range(0x100, end, 2):
        t = bl_target(img, a)
        if t in (0x7B82, 0x3FC0):
            sites[t] += 1
    man = [
        ("72 x bl 0x7B82 (blit)  found %d" % sites[0x7B82], sites[0x7B82] == 72),
        ("1 x bl 0x3FC0 (dispatcher) found %d" % sites[0x3FC0], sites[0x3FC0] == 1),
        ("0x41CA bl 0x3FC0", bl_target(img, 0x41CA) == 0x3FC0),
        ("0xF84E bl 0x12A9E (seconds)", bl_target(img, 0xF84E) == 0x12A9E),
        ("0x0826 bl 0xF156 (ui renderer)", bl_target(img, 0x826) == 0xF156),
        ("0x8CCE bl 0x093C (systick)", bl_target(img, 0x8CCE) == 0x93C),
        ("0x1A000.. free (1.8 KB)", all(b == 0xFF for b in img[0x1A000:0x1A000 + 0x800])),
    ]
    for n, c in man:
        print(" ", ok(c), n)

    # where do the mantikafasi functions / Fitertom functions appear to be in this image? top BL targets
    cnt = collections.Counter(t for a in range(0x100, end, 2) if (t := bl_target(img, a)) is not None and t < end)
    print("\nmost-called BL targets:", [(hex(t), n) for t, n in cnt.most_common(12)])
    print("BL sites at the mantikafasi call addresses point to:",
          {hex(a): hex(bl_target(img, a) or 0) for a in (0x41CA, 0xF84E, 0x826, 0x8CCE)})


if __name__ == "__main__":
    main(sys.argv[1])
