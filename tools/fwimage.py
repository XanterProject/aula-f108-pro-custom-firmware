"""Inspect vendor firmware updaters for the AULA F108Pro (read-only on the input files).

    python tools/fwimage.py info  UPDATER.exe|UPDATER.zip ...          list resources, hashes, version strings
    python tools/fwimage.py extract UPDATER.exe|UPDATER.zip OUT.bin    write RCDATA 4000 (the firmware image)
    python tools/fwimage.py compare A.bin B.bin                        byte-level diff summary of two images

Vendor binaries and anything extracted from them stay out of git (see .gitignore).
"""
import hashlib
import re
import sys
import zipfile

import pefile

KNOWN = {
    "f634586ac9a5be839905272e636c1303927d5ecb4a524ff9dc4d04bc5bcacee9": "Fitertom/Muji1412 base (AULA_F108_Pro_Firmware.exe)",
    "69d925913fc52746db7b8c89027aabebb431b595c8fe556d72386ee0b5ba2072": "Fitertom/Muji1412 base updater EXE",
}
KNOWN_PREFIX = {"986b96a324aa05bd": "mantikafasi base (AULA F108PRO Reset, HFD80CP100 V1.08 2025-05-10)"}


def label(sha):
    if sha in KNOWN:
        return KNOWN[sha]
    for p, n in KNOWN_PREFIX.items():
        if sha.startswith(p):
            return n
    return "unknown"


def load(path):
    if path.lower().endswith(".zip"):
        z = zipfile.ZipFile(path)
        names = [n for n in z.namelist() if n.lower().endswith(".exe")]
        if len(names) != 1:
            raise SystemExit("expected exactly one .exe in %s, found %s" % (path, names))
        return z.read(names[0])
    return open(path, "rb").read()


def resources(raw):
    pe = pefile.PE(data=raw)
    pe.parse_data_directories()
    out = []
    root = getattr(pe, "DIRECTORY_ENTRY_RESOURCE", None)
    for t in (root.entries if root else []):
        tname = pefile.RESOURCE_TYPE.get(t.struct.Id, str(t.name or t.struct.Id))
        for e in t.directory.entries:
            for l in e.directory.entries:
                d = l.data.struct
                off = pe.get_offset_from_rva(d.OffsetToData)
                out.append((tname, e.struct.Id if e.name is None else str(e.name), l.struct.Id, off, d.Size))
    return pe, out


def image_of(raw):
    _, res = resources(raw)
    hits = [(o, s) for t, i, _, o, s in res if t == "RT_RCDATA" and i == 4000]
    if len(hits) != 1:
        raise SystemExit("expected one RCDATA 4000, found %d" % len(hits))
    o, s = hits[0]
    return bytes(raw[o:o + s])


def strings(data, n=6):
    return [m.group().decode("ascii") for m in re.finditer(rb"[\x20-\x7e]{%d,}" % n, data)]


def version_info(pe):
    out = {}
    for fi in getattr(pe, "FileInfo", []) or []:
        for e in fi:
            for st in getattr(e, "StringTable", []):
                for k, v in st.entries.items():
                    out[k.decode(errors="replace")] = v.decode(errors="replace")
    return out


def cmd_info(paths):
    for p in paths:
        raw = load(p)
        sha = hashlib.sha256(raw).hexdigest()
        print("== %s\n   size %d  sha256 %s  [%s]" % (p, len(raw), sha, label(sha)))
        pe, res = resources(raw)
        for k, v in version_info(pe).items():
            print("   ver %s = %s" % (k, v))
        for t, i, lang, o, s in res:
            if t in ("RT_ICON", "RT_GROUP_ICON"):
                continue
            print("   res %-12s id=%-6s lang=%-5s off=%#x size=%#x" % (t, i, lang, o, s))
        try:
            img = image_of(raw)
        except SystemExit as e:
            print("   (no firmware image: %s)" % e)
            continue
        isha = hashlib.sha256(img).hexdigest()
        print("   RCDATA 4000: %d bytes  sha256 %s  [%s]" % (len(img), isha, label(isha)))
        hits = [s for s in strings(img) if re.search(r"(?i)v\d|20\d\d|hfd|si-|aula|f108|sonix|ver", s)]
        print("   image strings:", hits[:40])
        exe_hits = [s for s in strings(raw, 5) if re.search(r"(?i)\bv\d+\.\d+|version|HFD|SI-2688|F108", s)]
        print("   updater strings:", sorted(set(exe_hits))[:40])


def cmd_extract(src, out):
    img = image_of(load(src))
    open(out, "wb").write(img)
    sha = hashlib.sha256(img).hexdigest()
    print("wrote %s  %d bytes  sha256 %s  [%s]" % (out, len(img), sha, label(sha)))


def last_used(img):
    i = len(img)
    while i > 0 and img[i - 1] == 0xFF:
        i -= 1
    return i


def cmd_compare(a, b):
    A, B = open(a, "rb").read(), open(b, "rb").read()
    n = min(len(A), len(B))
    diff = sum(1 for i in range(n) if A[i] != B[i]) + abs(len(A) - len(B))
    print("sizes %d / %d, differing bytes %d (%.1f%%)" % (len(A), len(B), diff, 100.0 * diff / max(len(A), len(B))))
    print("last non-FF byte: %#x / %#x" % (last_used(A), last_used(B)))
    runs, i = [], 0
    while i < n:
        if A[i] != B[i]:
            j = i
            while j < n and (A[j] != B[j] or (j + 16 < n and A[j:j + 16] != B[j:j + 16])):
                j += 1
            runs.append((i, j))
            i = j
        else:
            i += 1
    print("diff runs (merged across gaps < 16 B): %d" % len(runs))
    for s, e in runs[:40]:
        print("   %#07x..%#07x  (%d B)" % (s, e, e - s))
    for k in (0x100, 0x1000):
        same = sum(1 for o in range(0, n, k) if A[o:o + k] == B[o:o + k])
        print("identical %d-byte blocks: %d of %d" % (k, same, n // k))


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    c = sys.argv[1]
    if c == "info":
        cmd_info(sys.argv[2:])
    elif c == "extract":
        cmd_extract(sys.argv[2], sys.argv[3])
    elif c == "compare":
        cmd_compare(sys.argv[2], sys.argv[3])
    else:
        raise SystemExit(__doc__)
