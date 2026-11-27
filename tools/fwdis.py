"""Disassembly helpers for the AULA F108Pro firmware image (Cortex-M0, Thumb, linked at 0).

    python tools/fwdis.py IMAGE.bin dis 0x3f00 0x4100       disassemble a range (literal values annotated)
    python tools/fwdis.py IMAGE.bin callers 0x7b82          BL call sites of a function
    python tools/fwdis.py IMAGE.bin lit 0x20001340          code that loads a literal value
    python tools/fwdis.py IMAGE.bin func 0x3ff0             start of the function containing an address (push {..lr})

Import it for scripted analysis: `from fwdis import Image`.
"""
import bisect
import collections
import re
import struct
import sys

from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs


class Image:
    def __init__(self, path, code_end=None):
        self.b = open(path, "rb").read()
        self.end = code_end or self._code_end()
        self.md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
        self.ins = self._sweep()
        self.by = {i.address: i for i in self.ins}
        self.funcs = sorted(i.address for i in self.ins if i.mnemonic == "push" and "lr" in i.op_str)
        self.callers_of = collections.defaultdict(list)
        for i in self.ins:
            t = self.bl_target(i)
            if t is not None:
                self.callers_of[t].append(i.address)

    def _code_end(self):
        i = 0x1C000
        while i > 0 and self.b[i - 1] == 0xFF:
            i -= 1
        return i

    def _sweep(self):
        out, a = [], 0x100
        while a < self.end:
            got = False
            for i in self.md.disasm(self.b[a:a + 4], a, 1):
                out.append(i)
                a += i.size
                got = True
            if not got:
                a += 2
        return out

    def u32(self, a):
        return struct.unpack_from("<I", self.b, a)[0]

    def u16(self, a):
        return struct.unpack_from("<H", self.b, a)[0]

    @staticmethod
    def bl_target(i):
        if i.mnemonic == "bl":
            return int(i.op_str.lstrip("#"), 0)
        return None

    def lit(self, i):
        if i.mnemonic != "ldr":
            return None
        m = re.fullmatch(r"r\d+, \[pc, #(0x[0-9a-f]+|\d+)\]", i.op_str)
        if not m:
            return None
        a = ((i.address + 4) & ~3) + int(m.group(1), 0)
        return self.u32(a) if a + 4 <= len(self.b) else None

    def func_of(self, a):
        k = bisect.bisect_right(self.funcs, a) - 1
        return self.funcs[k] if k >= 0 else None

    def loads_of(self, value):
        return [i.address for i in self.ins if self.lit(i) == value]

    def dis(self, a, b, out=print):
        for i in self.ins:
            if a <= i.address < b:
                v = self.lit(i)
                note = ("   ; =0x%x" % v) if v is not None else ""
                if i.address in self.funcs:
                    out("%05x: ---- function" % i.address)
                out("%05x: %-6s %s%s" % (i.address, i.mnemonic, i.op_str, note))

    def bytes_at(self, a, n):
        return self.b[a:a + n]


def main():
    img = Image(sys.argv[1])
    cmd, args = sys.argv[2], [int(x, 0) for x in sys.argv[3:]]
    if cmd == "dis":
        img.dis(args[0], args[1])
    elif cmd == "callers":
        for t in args:
            cs = img.callers_of.get(t, [])
            print("%#x: %d callers: %s" % (t, len(cs), " ".join("%#x(in %#x)" % (c, img.func_of(c) or 0) for c in cs)))
    elif cmd == "lit":
        for v in args:
            print("%#x loaded at: %s" % (v, " ".join("%#x(in %#x)" % (a, img.func_of(a) or 0) for a in img.loads_of(v))))
    elif cmd == "func":
        for a in args:
            print("%#x is in function %#x" % (a, img.func_of(a) or 0))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
