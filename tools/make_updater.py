"""Put a patched 1.13 image into a copy of the user's official AULA F108 Pro updater (Windows).

    python tools/make_updater.py OFFICIAL_UPDATER.exe PATCHED.bin OUT.exe

Checks that the official updater carries the stock 1.13 image (sha256 f634586a...), that PATCHED.bin is 256 KB with the
stock vector table and trailer, writes OUT.exe (the official file is not changed) and reads the image back to verify.
Resource code follows Fitertom/Muji1412 firmware/apply_patch.py (MIT).
"""
import ctypes
import hashlib
import shutil
import sys
from ctypes import wintypes as w
from pathlib import Path

RT_RCDATA, RES_ID = 10, 4000
STOCK_SHA = "f634586ac9a5be839905272e636c1303927d5ecb4a524ff9dc4d04bc5bcacee9"


def read_resource(exe):
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.LoadLibraryExW.restype = w.HMODULE
    k.LoadLibraryExW.argtypes = [w.LPCWSTR, w.HANDLE, w.DWORD]
    k.FindResourceW.restype = w.HANDLE
    k.FindResourceW.argtypes = [w.HMODULE, ctypes.c_void_p, ctypes.c_void_p]
    k.LoadResource.restype = w.HANDLE
    k.LoadResource.argtypes = [w.HMODULE, w.HANDLE]
    k.LockResource.restype = ctypes.c_void_p
    k.LockResource.argtypes = [w.HANDLE]
    k.SizeofResource.restype = w.DWORD
    k.SizeofResource.argtypes = [w.HMODULE, w.HANDLE]
    k.FreeLibrary.argtypes = [w.HMODULE]
    k.EnumResourceLanguagesW.argtypes = [w.HMODULE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    h = k.LoadLibraryExW(str(Path(exe).resolve()), None, 0x2)   # LOAD_LIBRARY_AS_DATAFILE
    if not h:
        sys.exit("cannot open %s as a PE file" % exe)
    try:
        res = k.FindResourceW(h, ctypes.c_void_p(RES_ID), ctypes.c_void_p(RT_RCDATA))
        if not res:
            sys.exit("resource RCDATA/%d not found: not the firmware updater" % RES_ID)
        data = ctypes.string_at(k.LockResource(k.LoadResource(h, res)), k.SizeofResource(h, res))
        langs = []
        cb_t = ctypes.WINFUNCTYPE(w.BOOL, w.HMODULE, ctypes.c_void_p, ctypes.c_void_p, w.WORD, ctypes.c_void_p)
        k.EnumResourceLanguagesW(h, ctypes.c_void_p(RT_RCDATA), ctypes.c_void_p(RES_ID),
                                 cb_t(lambda m, t, n, l, p: (langs.append(l), True)[1]), None)
    finally:
        k.FreeLibrary(h)
    return data, (langs[0] if langs else 0)


def write_resource(exe, data, lang):
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.BeginUpdateResourceW.restype = w.HANDLE
    k.BeginUpdateResourceW.argtypes = [w.LPCWSTR, w.BOOL]
    k.UpdateResourceW.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, w.WORD, ctypes.c_void_p, w.DWORD]
    k.EndUpdateResourceW.argtypes = [w.HANDLE, w.BOOL]
    buf = ctypes.create_string_buffer(data, len(data))
    u = k.BeginUpdateResourceW(str(Path(exe).resolve()), False)
    if not u:
        sys.exit("cannot open %s for resource update (error %d)" % (exe, ctypes.get_last_error()))
    if not k.UpdateResourceW(u, ctypes.c_void_p(RT_RCDATA), ctypes.c_void_p(RES_ID), lang, buf, len(data)):
        sys.exit("UpdateResource failed (error %d)" % ctypes.get_last_error())
    if not k.EndUpdateResourceW(u, False):
        sys.exit("EndUpdateResource failed (error %d)" % ctypes.get_last_error())


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    src, binf, out = sys.argv[1:4]
    stock, lang = read_resource(src)
    if hashlib.sha256(stock).hexdigest() != STOCK_SHA:
        sys.exit("the updater does not carry the stock 1.13 image")
    img = Path(binf).read_bytes()
    if len(img) != len(stock) or img[:0xC0] != stock[:0xC0] or img[-4:] != stock[-4:]:
        sys.exit("patched image: wrong size, vector table or trailer")
    if Path(out).resolve() == Path(src).resolve():
        sys.exit("refusing to overwrite the official updater")
    shutil.copyfile(src, out)
    write_resource(out, img, lang)
    back, _ = read_resource(out)
    if back != img:
        sys.exit("written updater does not contain the patched image")
    print("updater written: %s\n  exe sha256   %s\n  image sha256 %s" % (
        out, hashlib.sha256(Path(out).read_bytes()).hexdigest(), hashlib.sha256(img).hexdigest()))


if __name__ == "__main__":
    main()
