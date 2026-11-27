"""Direct-RGB test for the Fitertom/Muji patched firmware (wired, RAM only, no flash writes).

    python tools/drgb_test.py zones  [-s 5]     side strips red/blue, arrow zone green, LEDs 140-146 white, rest dim grey
    python tools/drgb_test.py rainbow [-s 10]   moving rainbow over all 147 LEDs
    python tools/drgb_test.py solid R G B [-s 5]
    python tools/drgb_test.py soak [-s 120] [--fps 60]   rainbow + timing stats of every SET_FEATURE (stalls, errors)
    python tools/drgb_test.py off               release direct mode now

Packet (feature report, iface 3 / usage page 0xFF13, report id 0): 'RGBD', first, count<=18, flags(0x80 release), pad, R,G,B...
Always releases direct mode on exit. Close DeviceDriver.exe and any other program using the keyboard first.
"""
import argparse
import colorsys
import sys
import time

import hid

N_LED, PER = 147, 18


def open_dev():
    devs = [x for x in hid.enumerate(0x0C45, 0x800A) if x["usage_page"] == 0xFF13]
    if not devs:
        sys.exit("keyboard 0C45:800A with usage page 0xFF13 not found (cable connected?)")
    d = hid.device()
    d.open_path(devs[0]["path"])
    return d


def packet(first, colors, flags=0):
    b = bytearray(65)
    b[1:5] = b"RGBD"
    b[5], b[6], b[7] = first, len(colors), flags
    for i, (r, g, bl) in enumerate(colors):
        b[9 + 3 * i:12 + 3 * i] = bytes((r, g, bl))
    return bytes(b)


class Stats:
    def __init__(self):
        self.n = self.err = self.frames = 0
        self.lat = []

    def send(self, dev, pkt):
        t = time.perf_counter()
        r = dev.send_feature_report(pkt)
        dt = (time.perf_counter() - t) * 1000
        self.n += 1
        self.lat.append(dt)
        if r != len(pkt):
            self.err += 1
            try:
                msg = dev.error()
            except Exception:
                msg = "?"
            if self.err <= 10:
                print("  ERROR: SET_FEATURE returned %r after %.2f ms (packet %d, frame %d, first LED %d): %s" % (
                    r, dt, self.n, self.frames, pkt[5], msg), flush=True)
        if dt > 100:
            print("  STALL: SET_FEATURE took %.1f ms (packet %d, frame %d)" % (dt, self.n, self.frames), flush=True)

    def report(self, seconds):
        if not self.lat:
            return
        s = sorted(self.lat)
        pct = lambda p: s[min(len(s) - 1, int(len(s) * p))]
        print("frames %d in %.1f s (%.1f fps), packets %d, errors %d" % (self.frames, seconds, self.frames / seconds, self.n, self.err))
        print("SET_FEATURE ms: median %.2f  p99 %.2f  p99.9 %.2f  max %.1f  | >20 ms: %d  >100 ms: %d  >1000 ms: %d" % (
            pct(.5), pct(.99), pct(.999), s[-1], sum(x > 20 for x in s), sum(x > 100 for x in s), sum(x > 1000 for x in s)))


GAP = 0.0


def send_frame(dev, st, colors):
    for first in range(0, N_LED, PER):
        st.send(dev, packet(first, colors[first:first + PER]))
        if GAP:
            t = time.perf_counter() + GAP
            while time.perf_counter() < t:
                pass
    st.frames += 1


def rainbow(t):
    return [tuple(int(255 * v) for v in colorsys.hsv_to_rgb((t * 0.5 + i / N_LED) % 1, 1, 1)) for i in range(N_LED)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["zones", "rainbow", "solid", "soak", "off"])
    ap.add_argument("rgb", nargs="*", type=int)
    ap.add_argument("-s", "--seconds", type=float)
    ap.add_argument("--fps", type=float, default=50)
    ap.add_argument("--gap-ms", type=float, default=0, help="busy-wait between packets of a frame")
    a = ap.parse_args()
    global GAP
    GAP = a.gap_ms / 1000
    dur = a.seconds or {"zones": 5, "rainbow": 10, "solid": 5, "soak": 120, "off": 0}[a.mode]
    dev, st = open_dev(), Stats()
    t0 = time.perf_counter()
    try:
        if a.mode == "zones":
            c = [(20, 20, 20)] * N_LED
            for i in range(126, 133): c[i] = (255, 0, 0)
            for i in range(133, 140): c[i] = (0, 0, 255)
            for i in (83, 79, 78, 77, 76): c[i] = (0, 255, 0)
            for i in range(140, 147): c[i] = (255, 255, 255)
        period = 1.0 / a.fps
        nxt = time.perf_counter()
        while a.mode != "off" and time.perf_counter() - t0 < dur:
            t = time.perf_counter() - t0
            if a.mode in ("rainbow", "soak"):
                c = rainbow(t)
            elif a.mode == "solid":
                c = [tuple(a.rgb[:3])] * N_LED
            send_frame(dev, st, c)
            nxt += period
            d = nxt - time.perf_counter()
            if d > 0:
                time.sleep(d)
            else:
                nxt = time.perf_counter()
    except KeyboardInterrupt:
        pass
    finally:
        dev.send_feature_report(packet(0, [], 0x80))
        dev.close()
        st.report(max(time.perf_counter() - t0, 1e-6))
        print("direct mode released")


if __name__ == "__main__":
    main()
