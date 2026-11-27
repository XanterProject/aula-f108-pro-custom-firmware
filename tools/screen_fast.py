"""Draw on the AULA F108 Pro screen through the fast path (build with probe flag bit 1; wired, RAM only, no flash writes).

    python tools/screen_fast.py text "HELLO" [--fg FFFF] [--bg 0000] [--hold 5]   1-bit text, ~75 packets for the full screen
    python tools/screen_fast.py image PICTURE.png [--hold 5]                       full-colour 240x135, ~1150 packets
    python tools/screen_fast.py bench [--n 3]                                       full-screen colour frames, timing + drops
    python tools/screen_fast.py release                                             give the screen back (04 92 0)

Protocol: command packets (04 92 / 04 90 / 04 98) go through the main loop: send, wait >= 1 ms, then poll GET_FEATURE until
data[3] is 1 (ack) or 0xFF (nack); never send the next packet earlier (packets would overwrite each other; sending right after the
"ready" GET can hang the transfer for 5 s). Fast packets ('S','C') are drawn in the USB interrupt and get no reply: send them with
a >= 0.5 ms gap (like 'RGBD'); afterwards 04 98 2 tells how many were drawn / dropped / malformed.
Close DeviceDriver.exe and any other program using the keyboard first.
"""
import argparse
import sys
import time

import hid

W, H = 240, 135
GAP = 0.0006              # between fast packets
CMD_GAP = 0.0015          # after a command's "ready" before the next packet
RUN = 29                  # pixels per op-1 packet
BITS = 424                # pixels per op-2 packet


def open_dev():
    devs = [x for x in hid.enumerate(0x0C45, 0x800A) if x["usage_page"] == 0xFF13]
    if not devs:
        sys.exit("keyboard 0C45:800A with usage page 0xFF13 not found (cable connected?)")
    d = hid.device()
    d.open_path(devs[0]["path"])
    return d


def rep(payload):
    b = bytearray(65)
    b[1:1 + len(payload)] = bytes(payload)
    return bytes(b)


def cmd(dev, *payload, timeout=2.0):
    """main-loop command: send once, then poll until processed; -> data[0..63]"""
    dev.send_feature_report(rep(payload))
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        time.sleep(0.002)
        r = bytes(dev.get_feature_report(0, 65))
        d = r[1:] if len(r) == 65 else r
        if d[3] in (1, 0xFF):
            time.sleep(CMD_GAP)
            if d[3] != 1:
                sys.exit("command %s nacked" % bytes(payload[:4]).hex())
            return d
    sys.exit("command %s: no answer" % bytes(payload[:4]).hex())


def counters(dev):
    d = cmd(dev, 4, 0x98, 2)
    return int.from_bytes(d[8:12], "little"), int.from_bytes(d[12:14], "little"), int.from_bytes(d[14:16], "little")


def fast(dev, packets):
    n = err = 0
    t0 = time.perf_counter()
    for p in packets:
        nxt = time.perf_counter() + GAP
        if dev.send_feature_report(rep(p)) != 65:
            err += 1
            time.sleep(0.002)
            if dev.send_feature_report(rep(p)) == 65:  # a STALL means the previous packet was still being drawn
                err -= 1
        n += 1
        while time.perf_counter() < nxt:
            pass
    return n, err, time.perf_counter() - t0


def take(dev, bg=0):
    d = cmd(dev, 4, 0x93)
    if d[8:11] != b"PAT" or not d[12] & 2:
        sys.exit("this firmware has no fast path (probe flags %#x)" % d[12])
    cmd(dev, 4, 0x92, 1, 0)
    cmd(dev, 4, 0x90, 0, 0, W - 1, H - 1, bg >> 8, bg & 0xFF)


def rgb565(r, g, b):
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


def image_packets(im):
    px = im.convert("RGB").resize((W, H)).load()
    for y in range(H):
        for x in range(0, W, RUN):
            run = [rgb565(*px[xx, y]) for xx in range(x, min(x + RUN, W))]
            p = [ord("S"), ord("C"), 1, x, y, len(run)]
            for c in run:
                p += [c >> 8, c & 0xFF]
            yield p


def bitmap_packets(mask, x0, y0, w, h, fg, bg):
    rows = max(1, BITS // w)
    for y in range(y0, y0 + h, rows):
        hh = min(rows, y0 + h - y)
        bits = bytearray((w * hh + 7) // 8)
        for k in range(w * hh):
            if mask[(y - y0 + k // w) * w + k % w]:
                bits[k >> 3] |= 1 << (k & 7)
        yield [ord("S"), ord("C"), 2, x0, y, w, hh, fg >> 8, fg & 0xFF, bg >> 8, bg & 0xFF] + list(bits)


def text_mask(text):
    from PIL import Image, ImageDraw, ImageFont
    size = 120
    while size > 10:
        f = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", size)
        x0, y0, x1, y1 = f.getbbox(text)
        if x1 - x0 <= W - 16 and y1 - y0 <= H - 16:
            break
        size -= 4
    im = Image.new("1", (W, H), 0)
    ImageDraw.Draw(im).text(((W - (x1 - x0)) // 2 - x0, (H - (y1 - y0)) // 2 - y0), text, font=f, fill=1)
    box = im.getbbox() or (0, 0, 1, 1)
    w, h = box[2] - box[0], box[3] - box[1]
    crop = im.crop(box).load()
    return [crop[i % w, i // w] for i in range(w * h)], box[0], box[1], w, h


def report(dev, c0, n, err, dt):
    c1 = counters(dev)
    drawn, dropped, bad = c1[0] - c0[0], c1[1] - c0[1], c1[2] - c0[2]
    print("sent %d fast packets in %.2f s (%.2f ms each), USB errors %d | firmware: drawn %d, dropped %d, malformed %d" % (
        n, dt, dt * 1000 / max(n, 1), err, drawn, dropped, bad))
    return drawn == n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["text", "image", "bench", "release"])
    ap.add_argument("arg", nargs="?")
    ap.add_argument("--fg", default="FFFF")
    ap.add_argument("--bg", default="0000")
    ap.add_argument("--hold", type=float, default=0)
    ap.add_argument("--n", type=int, default=3)
    a = ap.parse_args()
    dev = open_dev()
    try:
        if a.what == "release":
            cmd(dev, 4, 0x92, 0, 0)
            print("released")
            return
        fg, bg = int(a.fg, 16), int(a.bg, 16)
        take(dev, bg)
        c0 = counters(dev)
        if a.what == "text":
            mask, x, y, w, h = text_mask(a.arg or "HELLO")
            report(dev, c0, *fast(dev, list(bitmap_packets(mask, x, y, w, h, fg, bg))))
        elif a.what == "image":
            from PIL import Image
            report(dev, c0, *fast(dev, list(image_packets(Image.open(a.arg)))))
        else:
            from PIL import Image
            for i in range(a.n):
                im = Image.new("RGB", (W, H))
                pxl = im.load()
                for yy in range(H):
                    for xx in range(W):
                        pxl[xx, yy] = ((xx + 40 * i) % 256, (yy * 2) % 256, (40 * i) % 256)
                c0 = counters(dev)
                report(dev, c0, *fast(dev, list(image_packets(im))))
        if a.hold:
            time.sleep(a.hold)
            cmd(dev, 4, 0x92, 0, 0)
            print("released")
    finally:
        dev.close()


if __name__ == "__main__":
    main()
